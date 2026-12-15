"""Voiceprints: recognise known voices, and double-check the diarizer (plan.md sections 3.2 and 8).

A voiceprint is an embedding: a list of numbers that is close for two clips of
the same voice and far apart for different voices. It comes from the embedding
model inside the diarization pipeline, so one model is shipped and prints are
comparable across meetings.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.store.paths import DIARIZATION_DIR

from . import onnx_models
from .align import IntervalIndex
from .transcribe import ModelMissingError
from .types import SpeakerSegment

# A speaker's voiceprint is made from up to this much of their cleanest audio.
PRINT_SECONDS = 30.0

# Pieces shorter than this are not used for a voiceprint while longer ones exist.
MIN_PIECE_SECONDS = 1.0

# A voiceprint made from less audio than this is too weak to name anyone or to keep.
MIN_PRINT_SECONDS = 3.0

# Second pass: a diarizer segment at least this long is compared with the
# meeting's speakers. The plan said two seconds; one second is used because the
# turns the diarizer gets wrong are mostly shorter than two. Flags only.
MIN_CHECK_SECONDS = 1.0

# ...and is flagged when another speaker's voiceprint is closer than its own by this much.
DOUBT_MARGIN = 0.1

# At most this many segments are printed at once for the check (check_segments).
CHECKS_AT_ONCE = 4

# Naming from saved voiceprints: the best person must score at least the
# threshold and beat the next person by the margin. On the synthetic test
# recordings the same person scored 0.95 to 0.97 across two meetings and
# different people at most 0.37. Real voices will sit closer together, so
# calibrate both on real recordings; the app keeps them in its settings.
MATCH_THRESHOLD = 0.7
MATCH_MARGIN = 0.15

_SAMPLE_RATE = 16_000

# "1" or "0" in the settings table; on unless switched off. On: voiceprints are
# made without loading pyannote, and the check's during the meeting (live.py).
# Off: pyannote makes them all, after the meeting. The voiceprints are the same.
FAST_SETTING = "fast_voiceprints"


class Embedder:
    """The speaker-embedding model from the diarization pipeline (WeSpeaker ResNet34).

    Its convolution layers run in ONNX Runtime when the converted file is there
    (onnx_models.py), and in PyTorch otherwise. The voiceprints are the same
    either way, so prints saved by one can be compared with prints from the other.

    Once the ONNX backbone and the last layer are on disk, pyannote is not loaded
    at all: the filterbank, the pooling and the last layer are a few lines here,
    the same arithmetic as pyannote's (WeSpeakerResNet34 and TSTP). That saves
    several seconds on every meeting, now that Nemotron separates the speakers
    and pyannote is needed only for voiceprints. `fast=False` keeps pyannote.
    """

    def __init__(self, models_dir: Path, onnx: bool = True, fast: bool = True, threads: int | None = None):
        model_dir = models_dir / DIARIZATION_DIR / "embedding"
        if not model_dir.is_dir():
            raise ModelMissingError(f"Voiceprint model folder not found: {model_dir}. Run scripts/setup_models.py.")

        self._model = None
        if onnx and fast and onnx_models.embedding_ready(model_dir.parent):
            head = np.load(model_dir.parent / onnx_models.EMBEDDING_HEAD)
            self._weight, self._bias = head["weight"], head["bias"]
            self._backbone = onnx_models.embedding_backbone(model_dir.parent, threads)
            return

        from pyannote.audio import Model

        self._model = Model.from_pretrained(str(model_dir))
        self._model.eval()
        self._backbone = self._model.resnet.forward_frames
        if onnx and onnx_models.ensure(model_dir.parent):
            self._backbone = onnx_models.embedding_backbone(model_dir.parent)
            try:
                onnx_models.save_head(model_dir.parent, self._model.resnet)  # so the next meeting needs no pyannote
            except OSError:
                pass

    def embed(self, samples: np.ndarray) -> np.ndarray | None:
        """The voiceprint of 16 kHz mono audio, scaled to length one. None if there is too little."""
        import torch

        if len(samples) < _SAMPLE_RATE // 2:
            return None
        with torch.inference_mode():
            waveform = torch.from_numpy(np.ascontiguousarray(samples, dtype=np.float32))[None, None, :]
            if self._model is None:
                vector = self._embed_without_pyannote(waveform)
            else:
                fbank = self._model.compute_fbank(waveform)
                vector = self._model.resnet.forward_embedding(self._backbone(fbank))[1][0].numpy()
        norm = float(np.linalg.norm(vector))
        if not np.isfinite(norm) or norm == 0.0:
            return None
        return (vector / norm).astype(np.float32)


    def _embed_without_pyannote(self, waveform) -> np.ndarray:
        """What pyannote's compute_fbank and forward_embedding do, for one clip (WeSpeakerResNet34's settings)."""
        import torch
        from torchaudio.compliance import kaldi

        fbank = kaldi.fbank(
            waveform[0] * (1 << 15),
            num_mel_bins=80,
            frame_length=25,
            round_to_power_of_two=True,
            frame_shift=10,
            snip_edges=True,
            dither=0.0,
            sample_frequency=_SAMPLE_RATE,
            window_type="hamming",
            use_energy=False,
        )[None]
        fbank = fbank - torch.mean(fbank, dim=1, keepdim=True)
        frames = self._backbone(fbank)  # (1, channels, frequencies, time)
        frames = frames.reshape(frames.shape[0], -1, frames.shape[-1])
        stats = torch.cat([frames.mean(dim=-1), frames.std(dim=-1, correction=1)], dim=-1)[0].numpy()
        return self._weight @ stats + self._bias


def clean_intervals(segments: list[SpeakerSegment], speaker: str) -> list[tuple[float, float]]:
    """The times when `speaker` talks and nobody else does, longest first."""
    others = sorted((s.start, s.end) for s in segments if s.speaker != speaker)
    index = IntervalIndex(others)  # only the others near a segment can cut it
    result = []
    for segment in segments:
        if segment.speaker != speaker:
            continue
        position = segment.start
        for start, end in others[slice(*index.between(segment.start, segment.end))]:
            if end <= position or start >= segment.end:
                continue
            if start > position:
                result.append((position, start))
            position = max(position, end)
        if position < segment.end:
            result.append((position, segment.end))
    return sorted(result, key=lambda interval: interval[0] - interval[1])


def choose_audio(
    intervals: list[tuple[float, float]], seconds: float = PRINT_SECONDS, min_piece: float = MIN_PIECE_SECONDS
) -> list[tuple[float, float]]:
    """Pick the longest intervals, up to `seconds` in total, for a voiceprint."""
    usable = [i for i in intervals if i[1] - i[0] >= min_piece] or intervals
    chosen, total = [], 0.0
    for start, end in sorted(usable, key=lambda interval: interval[0] - interval[1]):
        if total >= seconds:
            break
        end = min(end, start + seconds - total)
        chosen.append((start, end))
        total += end - start
    return chosen


@dataclass
class SpeakerPrint:
    embedding: np.ndarray
    seconds: float  # how much audio it was made from


def print_audio(intervals: list[tuple[float, float]]) -> tuple[tuple[int, int], ...]:
    """The samples a speaker's voiceprint is made from (choose_audio), as (first, last) sample pairs: what
    `speaker_print` cuts out of the track, and the key a print made earlier is kept under."""
    return tuple((int(start * _SAMPLE_RATE), int(end * _SAMPLE_RATE)) for start, end in choose_audio(intervals))


def speaker_print(
    embedder, samples: np.ndarray, intervals: list[tuple[float, float]], made: dict | None = None
) -> SpeakerPrint | None:
    """One voiceprint from the chosen intervals of a track.

    `made` holds voiceprints already made from exactly these samples of this track by this model, by
    `print_audio`: the live worker makes them during the meeting (live.py). One found there is used as it is."""
    chosen = print_audio(intervals)
    if not chosen:
        return None
    inside = all(0 <= first <= last <= len(samples) for first, last in chosen)
    embedding = made.get(chosen) if made is not None and inside else None
    if embedding is not None:
        length = sum(last - first for first, last in chosen)
    else:
        audio = np.concatenate([samples[first:last] for first, last in chosen])
        length = len(audio)
        embedding = embedder.embed(audio)
    if embedding is None:
        return None
    return SpeakerPrint(embedding, round(length / _SAMPLE_RATE, 1))


def check_segments(
    embedder,
    samples: np.ndarray,
    segments: list[SpeakerSegment],
    prints: dict[str, SpeakerPrint],
    min_seconds: float = MIN_CHECK_SECONDS,
    margin: float = DOUBT_MARGIN,
    known=None,
    counted=None,
) -> int:
    """Second pass over one track: does each segment sound like the speaker it was given?

    Sets `suggested` on the segments where another speaker of the meeting is a
    clearly better match. Nothing is relabelled. Returns how many were flagged.

    `known` (pieces.PrintCache) holds voiceprints made during the meeting for
    segments with nearly the same edges; those segments are not embedded again.
    `counted(done, total)` is called after each segment checked, for the app's progress.
    """
    if len(prints) < 2:
        return 0
    labels = list(prints)
    matrix = np.stack([prints[label].embedding for label in labels])
    flagged = 0

    # A "speaker" heard for only a few seconds in total is more often a piece of
    # someone else that the diarizer split off than a real extra person. All its
    # segments are flagged, with the closest established voice as the suggestion.
    established = [label for label in labels if prints[label].seconds >= MIN_PRINT_SECONDS]
    for label in labels:
        if label in established or not established:
            continue
        scores = {other: float(np.dot(prints[label].embedding, prints[other].embedding)) for other in established}
        closest = max(scores, key=scores.get)
        for segment in segments:
            if segment.speaker == label:
                segment.suggested = closest
                flagged += 1

    to_check = [
        segment
        for segment in segments
        if not segment.suggested and segment.end - segment.start >= min_seconds and segment.speaker in prints
    ]
    # The segments the live worker did not print during the meeting (usually those near the end) are printed a
    # few at once, each in its own thread on the one model: the prints are the same whichever thread makes them.
    made_before = [known.find(segment.start, segment.end) if known is not None else None for segment in to_check]
    missing = [i for i, vector in enumerate(made_before) if vector is None]
    pool = ThreadPoolExecutor(min(len(missing), CHECKS_AT_ONCE), thread_name_prefix="check") if len(missing) > 1 else None

    def make(segment):
        return embedder.embed(samples[int(segment.start * _SAMPLE_RATE) : int(segment.end * _SAMPLE_RATE)])

    try:
        ahead = {i: pool.submit(make, to_check[i]) for i in missing} if pool is not None else {}
        for done, segment in enumerate(to_check, 1):
            if counted is not None:
                counted(done - 1, len(to_check))
            embedding = made_before[done - 1]
            if embedding is None:
                embedding = ahead[done - 1].result() if ahead else make(segment)
            if embedding is None:
                continue
            flagged += _doubt(segment, embedding, matrix, labels, margin)
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
    if counted is not None and to_check:
        counted(len(to_check), len(to_check))
    return flagged


def _doubt(segment: SpeakerSegment, embedding: np.ndarray, matrix: np.ndarray, labels: list[str], margin: float) -> int:
    """Mark the segment when another speaker's voiceprint is closer than its own by `margin`; 1 if marked."""
    scores = matrix @ embedding
    best = int(scores.argmax())
    own = float(scores[labels.index(segment.speaker)])
    if labels[best] != segment.speaker and float(scores[best]) - own >= margin:
        segment.suggested = labels[best]
        return 1
    return 0


@dataclass
class Match:
    person_id: int
    name: str
    score: float
    next_score: float | None  # the best score of any other person it was weighed against
    invited: bool | None = None  # whether the person was expected at the meeting; None when nobody was


def invited_ids(known: list, emails: list[str], names: list[str]) -> set[int]:
    """Which of the known people were expected at a meeting.

    `emails` come from the calendar invite and `names` from the Attendees box.
    An email identifies a person whatever their name is written as; a name
    counts only when it is exactly the person's name.
    """
    wanted_emails = {email.strip().lower() for email in emails if email and email.strip()}
    wanted_names = {" ".join(name.split()).lower() for name in names if name and name.strip()}
    return {
        item.person_id
        for item in known
        if (getattr(item, "email", None) or "").lower() in wanted_emails
        or " ".join(item.name.split()).lower() in wanted_names
    }


def match_people(
    embedding: np.ndarray,
    known: list,
    threshold: float = MATCH_THRESHOLD,
    margin: float = MATCH_MARGIN,
    invited: set[int] | None = None,
) -> Match | None:
    """Name a voice from the saved voiceprints, or return None when unsure.

    `known` holds saved voiceprints (anything with person_id, name and
    embedding). A person is scored by their best print.

    `invited` holds the people expected at the meeting (invited_ids). The voice
    is compared with them first: one of them is named when they pass the
    threshold and beat every other invited person by the margin, however close
    somebody who was not invited comes. That is the gain: the more people the
    app knows, the more often a stranger to the meeting sounds nearly as close
    as the right person and spoils the margin. Somebody who was not invited
    still wins when they are the clearly better match (by the margin), so a
    person who walks in is not given an invited person's name; such a match
    carries `invited=False`.
    """
    best: dict[int, tuple[float, str]] = {}
    for item in known:
        score = float(np.dot(item.embedding, embedding))
        if item.person_id not in best or score > best[item.person_id][0]:
            best[item.person_id] = (score, item.name)
    if not best:
        return None
    ranked = sorted(best.items(), key=lambda entry: -entry[1][0])

    expected = [entry for entry in ranked if entry[0] in (invited or ())]
    if expected:
        others = [entry for entry in ranked if entry[0] not in invited]
        person_id, (score, name) = expected[0]
        next_score = expected[1][1][0] if len(expected) > 1 else None
        clear_inside = score >= threshold and (next_score is None or score - next_score >= margin)
        beaten_outside = bool(others) and others[0][1][0] - score >= margin
        if clear_inside and not beaten_outside:
            return Match(person_id, name, round(score, 3), None if next_score is None else round(next_score, 3), True)

    person_id, (score, name) = ranked[0]
    next_score = ranked[1][1][0] if len(ranked) > 1 else None
    if score < threshold or (next_score is not None and score - next_score < margin):
        return None
    was_invited = (person_id in invited) if expected else None
    return Match(person_id, name, round(score, 3), None if next_score is None else round(next_score, 3), was_invited)
