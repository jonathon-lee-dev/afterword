"""Process one meeting folder into transcript files (plan.md sections 7 and 11)."""

import json
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from app import __version__
from app.export.docx import write_docx
from app.export.txt import write_txt
from app.store.paths import (
    EXPORT_DIR,
    EXPORT_DOCX,
    EXPORT_TXT,
    MEETING_JSON,
    MODELS_DIR,
    TRACK_FILES,
    TRANSCRIPT_JSON,
    TRANSCRIPT_RAW_JSON,
)

from .align import assign_speakers, build_turns, coalesce_turns, merge_tracks, speaker_stretches, uncovered
from .audio import MODEL_SAMPLE_RATE, Track, load_track
from .bleed import remove_bleed
from .flags import LOW_CONFIDENCE_BELOW, flag_turns
from .transcribe import Transcriber, create_transcriber
from .types import SpeakerSegment, Turn, Word
from .vocabulary import Correction, apply_corrections, prompt_terms

MODES = ("own-laptop", "board-room")

# The naming clip played for an unknown speaker (plan.md section 8).
CLIP_SECONDS = 8.0

# Extra audio kept on each side of a speaker stretch, so its first and last
# sounds are not clipped.
STRETCH_PADDING_SECONDS = 0.1

# Label for the microphone track in own-laptop mode, where every line is the owner.
_OWNER = "OWNER"

Progress = Callable[..., None]


class PipelineError(RuntimeError):
    """A problem with the meeting folder or its settings, with a message for the user."""


def diarized_tracks(mode: str) -> tuple[str, ...]:
    """Which tracks need speaker separation in each mode (table in plan.md section 7)."""
    return ("system",) if mode == "own-laptop" else ("mic", "system")


def speaker_hints(
    mode: str, track: str, speaker_count: int | None, attendees: list[str], owner: str | None
) -> dict[str, int]:
    """What the diarizer is told about how many people speak on a track.

    The count the user enters (F4) is the number of people in the room, so it
    applies to the microphone track in board-room mode. Otherwise the attendee
    names, when given, set an upper bound.
    """
    if mode == "board-room" and track == "mic" and speaker_count:
        return {"num_speakers": speaker_count}
    if mode == "own-laptop" and track == "system":
        expected = len([name for name in attendees if name != owner])
    else:
        expected = len(attendees)
    return {"max_speakers": expected} if expected else {}


def run(
    folder: Path,
    mode: str | None = None,
    speaker_count: int | None = None,
    engine: str = "parakeet",
    models_dir: Path = MODELS_DIR,
    corrections: list[Correction] | None = None,
    progress: Progress = lambda **_: None,
) -> dict:
    """Transcribe a meeting folder and write its transcript files. Returns the transcript.

    `corrections` is the vocabulary list: phrases the speech engine gets wrong
    and what to write instead.
    """
    corrections = corrections or []
    clock = _Clock()
    timings: dict[str, float] = {}
    folder = Path(folder)
    meeting_path = folder / MEETING_JSON
    if not meeting_path.is_file():
        raise PipelineError(f"{MEETING_JSON} not found in {folder}")
    meeting = json.loads(meeting_path.read_text(encoding="utf-8"))

    mode = mode or meeting.get("mode")
    if mode not in MODES:
        raise PipelineError(f"Mode must be one of {', '.join(MODES)}; got {mode!r}")
    if speaker_count is None:
        speaker_count = meeting.get("speaker_count")
    attendees = meeting.get("attendee_names") or []
    owner = meeting.get("owner")

    # 1. Read the tracks.
    tracks = {}
    track_meta: dict[str, dict] = {}
    for name, filename in TRACK_FILES.items():
        path = folder / filename
        if not path.is_file():
            track_meta[name] = {"status": "missing"}
            continue
        progress(stage="load", track=name)
        track = load_track(path, name)
        peak = None if track.peak_dbfs == float("-inf") else round(track.peak_dbfs, 1)
        track_meta[name] = {"status": "processed", "duration": round(track.duration, 2), "peak_dbfs": peak}
        if track.is_silent:
            track_meta[name]["status"] = "silent"
            progress(stage="load", track=name, status="silent, skipped")
        else:
            tracks[name] = track
    if all(meta["status"] == "missing" for meta in track_meta.values()):
        raise PipelineError(f"No recording found in {folder} (expected {' and '.join(TRACK_FILES.values())})")

    timings["load"] = clock.lap()

    # 2. Speaker separation first, so the speech model can be given one speaker at a
    #    time. Each model is loaded, used for every track, then released.
    diarizer_name = None
    stretches: dict[str, list[SpeakerSegment]] = {}
    full_segments: dict[str, list[SpeakerSegment]] = {}
    diarization_raw = {}
    to_diarize = [name for name in tracks if name in diarized_tracks(mode)]
    if to_diarize:
        from .diarize import Diarizer

        progress(stage="diarize", status="loading model")
        diarizer = Diarizer(models_dir)
        diarizer_name = diarizer.name
        for name in to_diarize:
            hints = speaker_hints(mode, name, speaker_count, attendees, owner)
            progress(stage="diarize", track=name, **hints)
            result = diarizer.diarize(tracks[name].samples, MODEL_SAMPLE_RATE, **hints)
            stretches[name] = speaker_stretches(result.full)
            full_segments[name] = result.full
            track_meta[name]["speaker_hint"] = hints
            diarization_raw[name] = {
                "exclusive": [vars(s) for s in result.exclusive],
                "full": [vars(s) for s in result.full],
            }
        del diarizer
    timings["diarize"] = clock.lap()

    # 3. Speech to text, then turns.
    engine_name = engine
    turns_by_track: dict[str, list[Turn]] = {}
    if tracks:
        progress(stage="transcribe", status="loading model")
        transcriber = create_transcriber(engine, models_dir, prompt_terms(attendees, corrections))
        engine_name = transcriber.name
        for name, track in tracks.items():
            progress(stage="transcribe", track=name)
            if stretches.get(name):
                track_turns = _transcribe_by_speaker(transcriber, track, stretches[name])
                track_meta[name]["speakers_detected"] = len({t.speaker for t in track_turns})
            else:
                # The owner's own track, or a track where no speaker was found.
                label = "SPEAKER_00" if name in to_diarize else _OWNER
                found = transcriber.transcribe(track.samples, MODEL_SAMPLE_RATE)
                track_turns = build_turns(found, [label] * len(found), name)
            track_meta[name]["words"] = sum(len(t.words) for t in track_turns)
            if not track_turns:
                track_meta[name]["status"] = "no-speech"
            turns_by_track[name] = track_turns
        del transcriber
    timings["transcribe"] = clock.lap()

    # 4. Bleed removal: drop what the microphone heard of the remote attendees.
    bleed: list[Turn] = []
    if turns_by_track.get("mic") and turns_by_track.get("system"):
        progress(stage="bleed")
        turns_by_track["mic"], bleed = remove_bleed(turns_by_track["mic"], turns_by_track["system"])
        track_meta["mic"]["bleed_words_removed"] = sum(len(t.words) for t in bleed)

    # 5-8. Merge the tracks, flag what is doubtful, apply the vocabulary.
    #      (Step 6, the voiceprint match, is not built yet.)
    progress(stage="merge")
    turns = merge_tracks(*turns_by_track.values())
    flag_turns(turns, full_segments)
    corrected = apply_corrections(turns, corrections)
    timings["total"] = clock.total()

    transcript = {
        "meta": {
            "app_version": __version__,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mode": mode,
            "speaker_count": speaker_count,
            "engine": engine_name,
            "diarizer": diarizer_name,
            "low_confidence_below": LOW_CONFIDENCE_BELOW,
            "vocabulary_corrections": corrected,
            "tracks": track_meta,
            "seconds": timings,
        },
        **_speakers_and_turns(turns, owner),
    }

    # 9. Write. The raw file is the pipeline's output and is never edited; scoring reads it.
    progress(stage="write")
    raw = {
        **transcript,
        "diarization": diarization_raw,
        "bleed_removed": [{"start": t.start, "end": t.end, "text": t.text} for t in bleed],
    }
    _write_json(folder / TRANSCRIPT_RAW_JSON, raw)
    _write_json(folder / TRANSCRIPT_JSON, transcript)
    write_txt(transcript, folder / EXPORT_DIR / EXPORT_TXT)
    write_docx(transcript, folder / EXPORT_DIR / EXPORT_DOCX)
    return transcript


class _Clock:
    """Seconds spent in each stage, for meta and scripts/bench.py."""

    def __init__(self):
        self._start = self._last = time.perf_counter()

    def lap(self) -> float:
        now = time.perf_counter()
        seconds, self._last = now - self._last, now
        return round(seconds, 1)

    def total(self) -> float:
        return round(time.perf_counter() - self._start, 1)


def _transcribe_by_speaker(transcriber: Transcriber, track: Track, stretches: list[SpeakerSegment]) -> list[Turn]:
    """Transcribe a track one speaker stretch at a time.

    Every word heard in a stretch belongs to that stretch's speaker. Audio the
    diarizer left out is transcribed as well, in case it missed speech; any words
    found there go to the speaker nearest in time.
    """
    turns: list[Turn] = []
    for stretch in stretches:
        clip, offset = _clip(track, stretch.start - STRETCH_PADDING_SECONDS, stretch.end + STRETCH_PADDING_SECONDS)
        words = _shift(transcriber.transcribe(clip, MODEL_SAMPLE_RATE, is_speech=True), offset)
        turns += build_turns(words, [stretch.speaker] * len(words), track.name)
    for start, end in uncovered(stretches, track.duration):
        clip, offset = _clip(track, start, end)
        words = _shift(transcriber.transcribe(clip, MODEL_SAMPLE_RATE), offset)
        if words:
            turns += build_turns(words, assign_speakers(words, stretches), track.name)
    return coalesce_turns(turns)


def _clip(track: Track, start: float, end: float) -> tuple:
    """The samples between two times, and the time the clip really starts at."""
    first = max(int(start * MODEL_SAMPLE_RATE), 0)
    last = min(int(end * MODEL_SAMPLE_RATE), len(track.samples))
    return track.samples[first:last], first / MODEL_SAMPLE_RATE


def _shift(words: list[Word], offset: float) -> list[Word]:
    for word in words:
        word.start = round(word.start + offset, 2)
        word.end = round(word.end + offset, 2)
    return words


def _speakers_and_turns(turns: list[Turn], owner: str | None) -> dict:
    """Number the speakers S1, S2, ... in the order they first speak."""
    ids: dict[tuple[str, str], str] = {}
    longest: dict[str, Turn] = {}
    turn_rows = []
    for turn in turns:
        sid = ids.setdefault((turn.track, turn.speaker), f"S{len(ids) + 1}")
        if sid not in longest or turn.end - turn.start > longest[sid].end - longest[sid].start:
            longest[sid] = turn
        turn_rows.append(
            {
                "start": turn.start,
                "end": turn.end,
                "speaker": sid,
                "track": turn.track,
                "text": turn.text,
                "flags": list(turn.flags),
                "words": [{"w": w.text, "start": w.start, "end": w.end, "conf": w.conf} for w in turn.words],
            }
        )

    speakers = []
    for (track, label), sid in ids.items():
        is_owner = label == _OWNER
        clip = longest[sid]
        speakers.append(
            {
                "id": sid,
                "track": track,
                "person_id": None,
                "name": (owner or "Owner") if is_owner else None,
                "auto_named": is_owner,
                "clip": {"start": clip.start, "end": round(min(clip.end, clip.start + CLIP_SECONDS), 2)},
            }
        )
    return {"speakers": speakers, "turns": turn_rows}


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
