"""Speaker separation with NVIDIA Nemotron 3 Diarization.

The model reads a recording in pieces of about 27 seconds, in order, and keeps
a memory of every voice it has heard so far. For each hundredth of a second it
says which of up to eight speakers are talking. Two things follow from reading
in order:

1. A pass over the recording can run while the meeting is still being recorded,
   one piece at a time (`SpeakerPass`). What comes out is the same as reading
   the finished recording.
2. Early in a meeting the model has not met everyone yet, and two people can
   share one label until it has. So the recording is read twice. The second
   pass starts with the memory the first pass ended with, and labels the first
   minutes knowing every voice. On the hour-long test meeting this took the
   wrongly labelled words from 216 to 15. The second pass is this app's own
   use of the model, not something NVIDIA documents.

   The second pass stops early. Once the first pass has met every voice it
   labels as the second does, so the second reads on only until the two agree
   (`second_pass`), and the rest of the labels are the first pass's. On the
   hour-long test meeting the fifth voice was told apart at 17 minutes and the
   second pass stops at 18, a third of the work.

Unlike pyannote, the model takes no hint about how many people spoke, and it
returns no voice vectors: voiceprints come from voiceprints.py either way.
"""

import os
from pathlib import Path

import numpy as np

from app.store.paths import NEMOTRON_DIR

from .diarize import Diarization
from .transcribe import ModelMissingError
from .types import SpeakerSegment

NAME = "nvidia/Nemotron-3-Diarization"

# The most people the model can tell apart on one track.
MAX_SPEAKERS = 8

# One row of scores for every hundredth of a second.
FRAME_SECONDS = 0.01

# A speaker counts as talking in a frame when their score is above this probability.
THRESHOLD = 0.5

# How far the second pass reads (`second_pass`).
# The first pass has met a speaker once it has heard them talk for this long in all.
HEARD_SECONDS = 2.0
# The second pass stops after this many pieces in a row that match the first pass,
# counting only pieces that start after the first pass had met everyone.
MATCHING_PIECES = 2
# Two passes never match to the hundredth of a second. A piece matches when no
# more than this much of it is labelled differently.
MATCH_WITHIN_SECONDS = 0.5

_SAMPLE_RATE = 16_000
_MODEL_FILES = ("config.json", "model.safetensors", "processor_config.json")
_PIECE_MODE = "whole-recording"
_STATE_VERSION = 1


def available(models_dir: Path) -> bool:
    return all((models_dir / NEMOTRON_DIR / name).is_file() for name in _MODEL_FILES)


class Nemotron:
    """The loaded model. `threads` limits how many processor cores it uses (all of them when None)."""

    name = NAME

    def __init__(self, models_dir: Path, threads: int | None = None):
        model_dir = models_dir / NEMOTRON_DIR
        if not available(models_dir):
            raise ModelMissingError(
                f"Speaker-separation model folder not found: {model_dir}. Run scripts/setup_models.py."
            )
        # The library must not look anything up online: the files are all here.
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")

        import torch
        from transformers import AutoModelForAudioFrameClassification, AutoProcessor
        from transformers.utils import logging as transformers_logging

        transformers_logging.disable_progress_bar()  # it would write a loading bar into the pipeline's error stream
        self._all_threads = torch.get_num_threads()
        if threads:
            torch.set_num_threads(threads)
        self._torch = torch
        self.processor = AutoProcessor.from_pretrained(str(model_dir), local_files_only=True)
        self.model = AutoModelForAudioFrameClassification.from_pretrained(str(model_dir), local_files_only=True).eval()
        # The piece size the model uses when it is given a whole recording: 27.2
        # seconds, with 3.2 seconds of the next piece to look ahead into.
        config = self.model.config
        self.processor.streaming_modes = {
            **self.processor.streaming_modes,
            _PIECE_MODE: (config.chunk_length, config.chunk_right_context),
        }
        self.processor.set_streaming_mode(_PIECE_MODE)

    def use_all_threads(self) -> None:
        """Go back to every processor core, after starting on a few (`threads`).

        The live worker does this when the recording is over and it goes on to finish the meeting."""
        self._torch.set_num_threads(self._all_threads)

    def new_memory(self):
        """An empty memory of voices, with the queue sizes the model uses for a whole recording."""
        from transformers.models.nemotron3_diarization.modeling_nemotron3_diarization import (
            Nemotron3DiarizationSpeakerCache,
        )

        config = self.model.config
        return Nemotron3DiarizationSpeakerCache(
            config.streaming_config,
            fifo_length=config.fifo_length,
            speaker_cache_update_period=config.speaker_cache_update_period,
        )

    def score(self, piece: np.ndarray, memory, first: bool, last: bool) -> np.ndarray:
        """Score one piece of audio, updating `memory`. Returns (frames, speakers) logits."""
        flags = {"is_streaming": True, "is_first_audio_chunk": first}
        if last:
            flags["is_last_audio_chunk"] = True
        with self._torch.inference_mode():
            inputs = self.processor(piece, sampling_rate=_SAMPLE_RATE, **flags)
            logits = self.model(**inputs, speaker_cache=memory).logits
        return logits[0].float().numpy()

    def diarize(
        self,
        samples: np.ndarray,
        first: "SpeakerPass | None" = None,
        second: "SecondPass | None" = None,
        after_first_pass=None,
    ) -> tuple[Diarization, dict]:
        """Both passes over a finished track. `first` is a first pass already under way, if there is one,
        and `second` a second pass begun during the meeting (live.py). `after_first_pass` is called once
        the first pass is done, before the second goes on, with the scores as far as they are known then:
        the second pass's where it was finished during the meeting, else the first pass's.

        The second pass begun during the meeting started from the memory the first pass had
        then, once it had met everyone it had heard. It is used if the first pass met nobody
        new after that; otherwise the second pass starts afresh from the memory at the end.

        Returns the speaker segments and a few facts about the run for the transcript's meta.
        """
        first = first or SpeakerPass(self)
        ahead = first.scored_seconds
        first.feed(samples[first.needs_from :])
        first_logits = first.finish()
        met_everyone = met_everyone_at(first_logits)
        begun = second is not None and second.met_everyone == met_everyone and second.reading.needs_from <= len(samples)
        read_before = second.reading.scored_seconds if begun else 0.0
        if not begun:
            second = SecondPass(SpeakerPass(self, memory=first.memory_for_second_pass()), met_everyone)
        if after_first_pass is not None:
            after_first_pass(second.logits(first_logits) if second.done else first_logits)
        if not second.done:
            second.reading.feed(samples[second.reading.needs_from :])
        logits, read = second.run(first_logits)
        result = segments_from_logits(logits)
        facts = {
            "passes": 2,
            "first_pass_done_before": round(ahead, 1),
            "second_pass_seconds": round(read, 1),
            "second_pass_done_before": round(read_before, 1),
            "speakers_first_pass": len({s.speaker for s in segments_from_logits(first_logits).full}),
            "speakers": len({s.speaker for s in result.full}),
        }
        return result, facts


class SpeakerPass:
    """One reading of a track, fed as the audio arrives.

    `feed` takes the next samples (16 kHz mono float32); `step` scores one piece
    when enough audio is waiting; `finish` scores what is left at the end.
    `state` and `restore` let a pass begun in one process continue in another.
    """

    def __init__(self, nemotron: Nemotron, memory=None):
        self._nemotron = nemotron
        self._memory = memory if memory is not None else nemotron.new_memory()
        self._mel = 0  # the spectrogram frame the next piece starts at; 0 before the first piece
        self._buffer = np.zeros(0, dtype=np.float32)
        self._buffer_start = 0  # where in the track the buffer begins, in samples
        self._logits: list[np.ndarray] = []
        self._latest = np.zeros((0, MAX_SPEAKERS), dtype=np.float32)
        self._frames = 0
        self._finished = False

    @property
    def needs_from(self) -> int:
        """The sample the next piece starts at. Audio before it is no longer needed."""
        return 0 if self._mel == 0 else self._nemotron.processor.audio_chunk_start(self._mel)

    @property
    def scored_seconds(self) -> float:
        """How much of the track has been scored."""
        return self._frames * FRAME_SECONDS

    @property
    def scored_frames(self) -> int:
        """How many hundredths of a second of the track have been scored."""
        return self._frames

    @property
    def latest(self) -> np.ndarray:
        """The scores of the piece scored last."""
        return self._latest

    @property
    def finished(self) -> bool:
        return self._finished

    def feed(self, samples: np.ndarray) -> None:
        if len(samples):
            self._buffer = np.concatenate([self._buffer, np.asarray(samples, dtype=np.float32)])

    def _piece_samples(self) -> int:
        processor = self._nemotron.processor
        return processor.num_samples_first_audio_chunk if self._mel == 0 else processor.num_samples_per_audio_chunk

    @property
    def missing(self) -> int:
        """How many more samples the next piece needs before it can be scored."""
        return 0 if self._finished else max(self._piece_samples() - len(self._buffer), 0)

    def ready(self) -> bool:
        """Whether a whole piece is waiting."""
        return not self._finished and len(self._buffer) >= self._piece_samples()

    def step(self) -> bool:
        """Score one piece, if a whole one is waiting. Returns whether it did."""
        if not self.ready():
            return False
        piece = self._buffer[: self._piece_samples()]
        self._keep(self._nemotron.score(piece, self._memory, first=self._mel == 0, last=False))
        self._mel += self._nemotron.processor.num_mel_frames_per_step
        drop = self.needs_from - self._buffer_start
        self._buffer, self._buffer_start = self._buffer[drop:], self.needs_from
        return True

    def finish(self) -> np.ndarray:
        """Score everything still waiting, to the end of the track. Returns all the logits."""
        while self.step():
            pass
        if not self._finished:
            # The model needs a few hundredths of a second to say anything at all.
            if len(self._buffer) >= self._nemotron.processor.feature_extractor.win_length:
                self._keep(self._nemotron.score(self._buffer, self._memory, first=self._mel == 0, last=True))
            self._buffer = np.zeros(0, dtype=np.float32)
            self._finished = True
        return self.logits()

    def _keep(self, logits: np.ndarray) -> None:
        self._logits.append(logits)
        self._latest = logits
        self._frames += len(logits)

    def logits(self) -> np.ndarray:
        """The scores so far: (frames, speakers)."""
        if not self._logits:
            return np.zeros((0, MAX_SPEAKERS), dtype=np.float32)
        if len(self._logits) > 1:
            self._logits = [np.concatenate(self._logits)]
        return self._logits[0]

    def memory_for_second_pass(self):
        """The memory of voices this pass ended with, ready to start another pass.

        Only what the model knows about each speaker is carried over. Its queue of
        the most recent sound belongs to the end of the meeting and is emptied.
        """
        self._memory.num_fifo_frames = 0
        return self._memory

    def memory_now_for_second_pass(self):
        """A copy of the memory of voices as it is now, ready to start another pass while this one goes on.

        As `memory_for_second_pass`, the queue of the most recent sound is left out."""
        memory = self._nemotron.new_memory()
        now = self._memory
        if now.is_initialized:
            memory.embeds, memory.probs, memory.fifo = now.embeds.clone(), now.probs.clone(), now.fifo.clone()
            memory.is_initialized = True
        memory.num_cache_frames = now.num_cache_frames
        memory.num_fifo_frames = 0
        memory.is_compressed = now.is_compressed
        return memory

    def state(self) -> dict[str, np.ndarray]:
        """Everything needed to carry on from here, as arrays (see `restore`)."""
        memory = self._memory
        state = {
            "version": np.array(_STATE_VERSION),
            "mel": np.array(self._mel),
            "finished": np.array(self._finished),
            "logits": self.logits(),
            "fifo_length": np.array(memory.fifo_length),
            "update_period": np.array(memory.speaker_cache_update_period),
            "cache_frames": np.array(memory.num_cache_frames),
            "fifo_frames": np.array(memory.num_fifo_frames),
            "compressed": np.array(memory.is_compressed),
            "initialized": np.array(memory.is_initialized),
        }
        if memory.is_initialized:
            state.update(embeds=memory.embeds.numpy(), probs=memory.probs.numpy(), fifo=memory.fifo.numpy())
        return state

    @classmethod
    def restore(cls, nemotron: Nemotron, state) -> "SpeakerPass | None":
        """A pass picked up where `state` left it, or None if the state is not one this version wrote.

        Feed it the track from `needs_from` on.
        """
        try:
            if int(state["version"]) != _STATE_VERSION:
                return None
            import torch

            memory = nemotron.new_memory()
            if int(state["fifo_length"]) != memory.fifo_length or int(state["update_period"]) != memory.speaker_cache_update_period:
                return None
            if bool(state["initialized"]):
                memory.embeds = torch.from_numpy(np.array(state["embeds"]))
                memory.probs = torch.from_numpy(np.array(state["probs"]))
                memory.fifo = torch.from_numpy(np.array(state["fifo"]))
                memory.is_initialized = True
            memory.num_cache_frames = int(state["cache_frames"])
            memory.num_fifo_frames = int(state["fifo_frames"])
            memory.is_compressed = bool(state["compressed"])
            restored = cls(nemotron, memory)
            restored._mel = int(state["mel"])
            restored._finished = bool(state["finished"])
            restored._buffer_start = restored.needs_from
            logits = np.array(state["logits"], dtype=np.float32)
            if logits.ndim != 2 or logits.shape[1] != MAX_SPEAKERS:
                return None
            if len(logits):
                restored._keep(logits)
            return restored
        except (KeyError, ValueError, TypeError):
            return None


def _talking(logits: np.ndarray, threshold: float = THRESHOLD) -> np.ndarray:
    """Which speakers are talking in each frame: (frames, speakers) of True and False."""
    return logits > float(np.log(threshold / (1.0 - threshold)))


def met_everyone_at(logits: np.ndarray) -> int:
    """The frame by which a pass had met every speaker it ever met (HEARD_SECONDS of each). 0 if it met no one."""
    if not len(logits):
        return 0
    talked = np.cumsum(_talking(logits), axis=0)
    needed = int(round(HEARD_SECONDS / FRAME_SECONDS))
    met = [int(np.searchsorted(talked[:, speaker], needed)) for speaker in range(talked.shape[1]) if talked[-1, speaker] >= needed]
    return max(met, default=0)


def second_pass(second: SpeakerPass, first_logits: np.ndarray) -> tuple[np.ndarray, float]:
    """Run the second pass as far as it is needed. Returns the scores for the whole track, and the seconds it read.

    `second` has been fed the whole track; `first_logits` are the first pass's
    scores for it. The second pass only changes labels from before the first
    pass had met everyone: after that the first pass's memory already held every
    voice, and the two label alike. So the second pass stops once MATCHING_PIECES
    pieces in a row, all starting after that moment, match the first pass, and
    the first pass's scores are used from there on. If they never match, it
    reads to the end, as it always did before.
    """
    reading = SecondPass(second, met_everyone_at(first_logits))
    return reading.run(first_logits)


class SecondPass:
    """The second reading of a track (`second_pass`), which can also be made while the meeting is recorded.

    `reading` is a SpeakerPass started from a memory that has met everyone the
    first pass had met by frame `met_everyone`. `step` scores one piece and
    compares it with the first pass; once MATCHING_PIECES pieces in a row match,
    `done_at` is the frame it stopped at, and the first pass's scores are used
    from there on. `state` and `restore` let it continue in another process.
    """

    def __init__(self, reading: SpeakerPass, met_everyone: int, matching: int = 0, done_at: int | None = None):
        self.reading = reading
        self.met_everyone = met_everyone
        self.matching = matching
        self.done_at = done_at

    @property
    def done(self) -> bool:
        return self.done_at is not None

    def step(self, first_logits: np.ndarray) -> bool:
        """Score one piece, if a whole one is waiting and the first pass has scored past it. Returns whether it did."""
        if self.done or self.reading.scored_frames >= len(first_logits) or not self.reading.step():
            return False
        end = self.reading.scored_frames
        start = end - len(self.reading.latest)
        if start >= self.met_everyone and end <= len(first_logits):
            latest = _talking(self.reading.latest)
            differing = int((latest != _talking(first_logits[start:end])).any(axis=1).sum())
            self.matching = self.matching + 1 if differing <= MATCH_WITHIN_SECONDS / FRAME_SECONDS else 0
            if self.matching >= MATCHING_PIECES:
                self.done_at = end
        return True

    def run(self, first_logits: np.ndarray) -> tuple[np.ndarray, float]:
        """Read on, from what it has been fed, until done or to the end of the track. Returns as `second_pass`."""
        while self.step(first_logits):
            pass
        if self.done:
            return self.logits(first_logits), self.done_at * FRAME_SECONDS
        logits = self.reading.finish()
        return logits, len(logits) * FRAME_SECONDS

    def logits(self, first_logits: np.ndarray) -> np.ndarray:
        """The scores for the whole track, once done: this pass's, then the first pass's."""
        return np.concatenate([self.reading.logits(), first_logits[self.done_at :]])

    def state(self) -> dict[str, np.ndarray]:
        return {
            **self.reading.state(),
            "met_everyone": np.array(self.met_everyone),
            "matching": np.array(self.matching),
            "done_at": np.array(-1 if self.done_at is None else self.done_at),
        }

    @classmethod
    def restore(cls, nemotron: Nemotron, state) -> "SecondPass | None":
        try:
            reading = SpeakerPass.restore(nemotron, state)
            if reading is None:
                return None
            done_at = int(state["done_at"])
            return cls(reading, int(state["met_everyone"]), int(state["matching"]), None if done_at < 0 else done_at)
        except (KeyError, ValueError, TypeError):
            return None


def segments_from_logits(logits: np.ndarray, threshold: float = THRESHOLD) -> Diarization:
    """Turn per-frame scores into speaker segments.

    `full` has a segment for every stretch a speaker talks through, so two
    people talking at once give overlapping segments. `exclusive` gives each
    moment to one speaker at most: the one with the higher score.

    Speakers are numbered in the order the model first heard them.
    """
    if not len(logits):
        return Diarization(exclusive=[], full=[])
    active = _talking(logits, threshold)
    full = []
    for speaker in range(active.shape[1]):
        full += [SpeakerSegment(start, end, _label(speaker)) for start, end in _runs(active[:, speaker])]
    full.sort(key=lambda s: (s.start, s.speaker))

    winner = np.where(active.any(axis=1), np.where(active, logits, -np.inf).argmax(axis=1), -1)
    exclusive = []
    for speaker in range(active.shape[1]):
        exclusive += [SpeakerSegment(start, end, _label(speaker)) for start, end in _runs(winner == speaker)]
    exclusive.sort(key=lambda s: (s.start, s.speaker))
    return Diarization(exclusive=exclusive, full=full)


def _label(speaker: int) -> str:
    return f"SPEAKER_{speaker:02d}"


def _runs(mask: np.ndarray) -> list[tuple[float, float]]:
    """The stretches where `mask` is true, as (start, end) in seconds."""
    edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    return [(round(float(start) * FRAME_SECONDS, 2), round(float(end) * FRAME_SECONDS, 2)) for start, end in zip(starts, ends)]
