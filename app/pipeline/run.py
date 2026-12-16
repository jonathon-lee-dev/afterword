"""Process one meeting folder into transcript files (plan.md sections 7 and 11)."""

import json
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from app import __version__
from app.export.docx import write_docx
from app.export.txt import header_lines, write_txt
from app.store.files import write_json
from app.store.paths import (
    EMBEDDINGS_NPZ,
    EXPORT_DIR,
    EXPORT_DOCX,
    EXPORT_TXT,
    MEETING_JSON,
    MODELS_DIR,
    TRACK_FILES,
    TRANSCRIPT_JSON,
    TRANSCRIPT_RAW_JSON,
)

from .align import (
    MIN_SEGMENT_SECONDS,
    assign_speakers,
    build_turns,
    coalesce_turns,
    merge_tracks,
    speaker_stretches,
    spoken_segments,
    uncovered,
)
from . import pieces
from .audio import MODEL_SAMPLE_RATE, Track, load_track
from .bleed import remove_bleed
from .flags import LOW_CONFIDENCE_BELOW, flag_turns
from .nemotron import MAX_SPEAKERS as NEMOTRON_MAX_SPEAKERS
from .nemotron import available as nemotron_available
from .offline import blocked as network_attempts
from .pieces import STRETCH_PADDING_SECONDS
from .spelling import australian
from .transcribe import ENGINES, PARAKEET_ENGINES, SpeechDetector, Transcriber, create_transcriber, usable_engine
from .types import SpeakerSegment, Turn, Word
from .vocabulary import Correction, apply_corrections, prompt_terms
from .voiceprints import (
    FAST_SETTING,
    MATCH_MARGIN,
    MATCH_THRESHOLD,
    MIN_PRINT_SECONDS,
    Embedder,
    SpeakerPrint,
    check_segments,
    clean_intervals,
    invited_ids,
    match_people,
    print_audio,
    speaker_print,
)

MODES = ("own-laptop", "board-room")

# Which model separates the speakers. "auto" is Nemotron when its model is
# installed, and pyannote when it is not or when more people spoke than Nemotron
# can tell apart.
DIARIZERS = ("auto", "nemotron", "pyannote")
DEFAULT_DIARIZER = "auto"
# One of DIARIZERS in the settings table: "auto" unless pyannote was chosen in Settings.
DIARIZER_SETTING = "speaker_separation"


def chosen_diarizer(db) -> str:
    """The speaker-separation model chosen in Settings; "auto" when nothing usable is saved."""
    saved = db.get_setting(DIARIZER_SETTING, DEFAULT_DIARIZER)
    return saved if saved in DIARIZERS else DEFAULT_DIARIZER


def fast_voiceprints_chosen(db) -> bool:
    """Whether the faster voiceprint check is on in Settings (voiceprints.FAST_SETTING)."""
    return db.get_setting(FAST_SETTING, "1") == "1"


# The naming clip played for an unknown speaker (plan.md section 8).
CLIP_SECONDS = 8.0

# At most this many speakers' voiceprints are made at once (_speaker_prints).
PRINTS_AT_ONCE = 5
# At most this many pieces are given to the speech engine at once (_HearingAhead).
PIECES_AT_ONCE = 3

# Label for the microphone track in own-laptop mode, where every line is the owner.
_OWNER = "OWNER"

# Counts within a step (_counter) are reported at most this often, so the progress stays a short read.
_COUNT_EVERY_SECONDS = 0.5

# A speaker flag: two separated speakers matched the same saved person.
SAME_PERSON = "same-person"

Progress = Callable[..., None]


@dataclass
class Loaded:
    """Models a caller already has in memory, so that `run` does not load them again.

    The live worker (live.py) has them all by the time the recording stops, and
    loading them is a good part of the wait for a short meeting. Any of them may
    be None. `engine` is the transcribe.ENGINES key of `transcriber`, which is
    used only for a meeting recorded with that engine.
    """

    nemotron: object | None = None
    embedder: object | None = None
    detector: object | None = None
    transcriber: object | None = None
    engine: str | None = None
    # The tracks as the live worker was handed them while they were recorded (audio.RecordedTrack), by
    # name: used instead of reading a file that holds exactly that sound.
    recorded: dict | None = None
    # Each speaker's voiceprint as the live worker made it during the meeting, by track and by the exact samples
    # it was made from (voiceprints.print_audio), with embedder from that same worker's copy of the track.
    made_prints: dict | None = None


class PipelineError(RuntimeError):
    """A problem with the meeting folder or its settings, with a message for the user."""


def diarized_tracks(mode: str) -> tuple[str, ...]:
    """Which tracks need speaker separation in each mode (table in plan.md section 7)."""
    return ("system",) if mode == "own-laptop" else ("mic", "system")


def speaker_hints(
    mode: str, track: str, speaker_count: int | None, attendees: list[str], owner: str | None
) -> dict[str, int]:
    """What the diarizer is told about how many people speak on a track.

    The count the user enters when processing again (F4) is the number of people in the room in
    board-room mode, and the number of other people on the call in own-laptop
    mode. It applies to the track those people are on. Otherwise the attendee
    names, when given, set an upper bound.
    """
    counted_track = "mic" if mode == "board-room" else "system"
    if speaker_count and track == counted_track:
        return {"num_speakers": speaker_count}
    if mode == "own-laptop" and track == "system":
        # The owner's name as typed in the Attendees box may differ in case or spacing (as voiceprints.invited_ids allows).
        expected = len([name for name in attendees if _plain_name(name) != _plain_name(owner)])
    else:
        expected = len(attendees)
    return {"max_speakers": expected} if expected else {}


def _plain_name(name: str | None) -> str:
    """A name as names are compared: single spaces, lower case."""
    return " ".join((name or "").split()).lower()


def one_speaker(hints: dict[str, int]) -> bool:
    """True when a track is known to hold a single person, so there is nothing to separate."""
    return hints.get("num_speakers") == 1 or hints.get("max_speakers") == 1


def choose_diarizer(requested: str, models_dir: Path, hints: dict[str, dict[str, int]]) -> str:
    """Which speaker-separation model to use for these tracks: "nemotron" or "pyannote"."""
    if requested != "auto":
        return requested
    crowded = any(hint.get("num_speakers", 0) > NEMOTRON_MAX_SPEAKERS for hint in hints.values())
    return "nemotron" if nemotron_available(models_dir) and not crowded else "pyannote"


def run(
    folder: Path,
    mode: str | None = None,
    speaker_count: int | None = None,
    engine: str | None = None,
    models_dir: Path = MODELS_DIR,
    corrections: list[Correction] | None = None,
    db_path: Path | None = None,
    progress: Progress = lambda **_: None,
    diarizer: str | None = None,
    use_live: bool = True,
    fast_voiceprints: bool | None = None,
    loaded: Loaded | None = None,
) -> dict:
    """Transcribe a meeting folder and write its transcript files. Returns the transcript.

    `corrections` is the vocabulary list: phrases the speech engine gets wrong
    and what to write instead. `db_path` is the app's database; when given, its
    vocabulary is added, and speakers are named from its saved voiceprints. The
    database is only read.

    `engine` is one of transcribe.ENGINES. Without it, the one saved in
    meeting.json when recording started is used (the app's setting), so the
    work done during the meeting and after it use the same model.

    `diarizer` is one of DIARIZERS, and `fast_voiceprints` says whether the
    voiceprints are made without pyannote and reused from the meeting. Without
    them, the choices saved in the database's settings are used, and without a
    database "auto" and True. `use_live=False` ignores the work done while the
    meeting was recorded (pieces.py) and does everything again. `loaded` holds
    models that are already in memory (see Loaded).
    """
    pools: list[ThreadPoolExecutor] = []
    try:
        return _run(
            pools, folder, mode, speaker_count, engine, models_dir, corrections, db_path, progress, diarizer, use_live,
            fast_voiceprints, loaded,
        )
    except BaseException:
        # Work queued beside the main steps is dropped, so a run that failed does not go on using the
        # processor, or keep its program from exiting, until that work is done.
        for pool in pools:
            pool.shutdown(wait=False, cancel_futures=True)
        raise


def _run(
    pools: list,
    folder: Path,
    mode: str | None,
    speaker_count: int | None,
    engine: str | None,
    models_dir: Path,
    corrections: list[Correction] | None,
    db_path: Path | None,
    progress: Progress,
    diarizer: str | None,
    use_live: bool,
    fast_voiceprints: bool | None,
    loaded: Loaded | None,
) -> dict:
    """`run`, with each thread pool it starts added to `pools`, for `run` to stop if it fails."""
    loaded = loaded or Loaded()
    if diarizer is not None and diarizer not in DIARIZERS:
        raise PipelineError(f"Speaker separation must be one of {', '.join(DIARIZERS)}; got {diarizer!r}")
    corrections = list(corrections or [])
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
    engine = engine or usable_engine(meeting.get("speech_engine"), models_dir)
    if engine not in ENGINES:
        raise PipelineError(f"Speech engine must be one of {', '.join(ENGINES)}; got {engine!r}")
    owner = meeting.get("owner")

    known: list = []
    owner_id = None
    threshold, margin = MATCH_THRESHOLD, MATCH_MARGIN
    if db_path is not None:
        if not Path(db_path).is_file():
            raise PipelineError(f"Database not found: {db_path}")
        from app.store.db import Database

        db = Database(db_path)
        corrections += [Correction(wrong, right) for wrong, right in db.vocabulary()]
        known = db.voiceprints()
        threshold = float(db.get_setting("match_threshold", threshold))
        margin = float(db.get_setting("match_margin", margin))
        diarizer = diarizer or chosen_diarizer(db)
        if fast_voiceprints is None:
            fast_voiceprints = fast_voiceprints_chosen(db)
        owner_person = db.owner()
        if owner_person:
            owner, owner_id = owner_person.name, owner_person.id
        db.close()
    diarizer = diarizer or DEFAULT_DIARIZER
    if fast_voiceprints is None:
        fast_voiceprints = True

    # 1. Read the tracks, both at once. They are the meeting's own recording, so one cut short
    #    by a crash is mended in place.
    tracks = {}
    track_meta: dict[str, dict] = {}
    found = {name: folder / filename for name, filename in TRACK_FILES.items() if (folder / filename).is_file()}
    for name in found:
        progress(stage="load", track=name)
    recorded = loaded.recorded or {}

    def read_track(name: str, path: Path) -> tuple[Track, bool]:
        # The live worker's copy when the finished file holds exactly what it was handed (audio.RecordedTrack).
        copy = recorded.get(name)
        if copy is not None and copy.matches(path):
            track = copy.track(name)
            if track is not None:
                return track, True
        return load_track(path, name, repair_unfinished=True), False

    with ThreadPoolExecutor(max(len(found), 1), thread_name_prefix="load") as pool:
        read = {name: pool.submit(read_track, name, path) for name, path in found.items()}
    for name in TRACK_FILES:
        if name not in read:
            track_meta[name] = {"status": "missing"}
            continue
        try:
            track, from_worker = read[name].result()
        except (RuntimeError, OSError, ValueError) as error:
            # An empty or damaged file (a recording that never got going, a disk that filled up). The
            # other track is still worth a transcript.
            track_meta[name] = {"status": "unreadable", "error": str(error)}
            progress(stage="load", track=name, status="could not be read, skipped")
            continue
        peak = None if track.peak_dbfs == float("-inf") else round(track.peak_dbfs, 1)
        track_meta[name] = {"status": "processed", "duration": round(track.duration, 2), "peak_dbfs": peak}
        if from_worker:
            track_meta[name]["read_during_meeting"] = True
        if track.is_silent:
            track_meta[name]["status"] = "silent"
            progress(stage="load", track=name, status="silent, skipped")
        else:
            tracks[name] = track
    if all(meta["status"] == "missing" for meta in track_meta.values()):
        raise PipelineError(f"No recording found in {folder} (expected {' and '.join(TRACK_FILES.values())})")
    if all(meta["status"] in ("missing", "unreadable") for meta in track_meta.values()):
        unreadable = [TRACK_FILES[name] for name, meta in track_meta.items() if meta["status"] == "unreadable"]
        raise PipelineError(f"The recording in {folder} could not be read ({' and '.join(unreadable)} empty or damaged)")
    if meeting.get("duration") is None:
        # Cut short by a crash, so Stop never wrote it down: the tracks, repaired as they were read, know.
        meeting["duration"] = round(max(meta.get("duration", 0.0) for meta in track_meta.values()), 1)
        _write_json(meeting_path, meeting)
    recorded = loaded.recorded = None  # the worker's copies at the devices' rates: `tracks` has what is needed
    timings["load"] = clock.lap()

    # 2. Speaker separation first, so the speech model can be given one speaker at a
    #    time. Each model is loaded, used for every track, then released.
    #    A track known to hold one person is not separated at all: there is nothing
    #    to separate, and it is the slowest step by far.
    diarizer_name = None
    diarizer_settings = None
    segments: dict[str, list[SpeakerSegment]] = {}
    exclusive: dict[str, list[SpeakerSegment]] = {}
    hints = {
        name: speaker_hints(mode, name, speaker_count, attendees, owner)
        for name in tracks
        if name in diarized_tracks(mode)
    }
    for name, hint in hints.items():
        track_meta[name]["speaker_hint"] = hint
    to_diarize = [name for name, hint in hints.items() if not one_speaker(hint)]
    reuse = use_live and engine in PARAKEET_ENGINES
    # With the speech model already in memory (the live worker's), speech to text does not
    # wait for the speakers. Beside the speaker step it finishes the tracks that hold one
    # person, and the pieces of the other tracks as the speaker passes have them once the first
    # is done: the second pass's labels where the live worker finished it during the meeting,
    # the first's for the rest. The end of the meeting, which the worker could not reach before
    # Stop, keeps the first pass's labels whenever the second pass stops early (nemotron.py). Beside the voiceprints it does
    # the stretches as they are before the check marks any segment. The worker gives each
    # model a few processor cores, so they share the computer. Speech to text then takes the
    # engine's words for every piece it already gave it (pieces.heard), and gives it only the
    # pieces that changed.
    early = loaded.transcriber if loaded.transcriber is not None and loaded.engine == engine else None
    engine_said: dict[str, dict] = {}
    finished_early: dict = {}
    early_prints: dict = {}  # one-speaker tracks' voiceprints made ahead (_one_speaker_print), by track
    owner_print_pool = ThreadPoolExecutor(1, thread_name_prefix="owner-print")
    beside = ThreadPoolExecutor(1, thread_name_prefix="transcribe-early") if early is not None else None
    if beside is not None:
        pools.append(beside)
    if beside is not None and loaded.detector is not None:
        for name in tracks:
            if name not in to_diarize:
                finished_early[name] = beside.submit(_finish_one_speaker, folder, name, tracks[name].samples, early, loaded.detector, reuse)

    def transcribe_first_pass(name: str):
        """Speech to text, beside the second speaker pass, of the pieces as far as they are known (Nemotron.diarize)."""
        from .nemotron import segments_from_logits

        def start(first_logits):
            guess = speaker_stretches(segments_from_logits(first_logits).full)
            cache = (pieces.load_clips(folder, name, early.name) if reuse else None) or pieces.ClipCache(early.name)
            beside.submit(_transcribe_by_speaker, early, tracks[name], guess, cache, engine_said.setdefault(name, {}))

        return start

    if to_diarize and choose_diarizer(diarizer, models_dir, {name: hints[name] for name in to_diarize}) == "nemotron":
        from .nemotron import Nemotron

        # Read each track twice (nemotron.py). The first reading may already be
        # under way: live.py starts it while the meeting is recorded.
        progress(stage="diarize", status="loading model")
        nemotron = loaded.nemotron or Nemotron(models_dir)
        diarizer_name = nemotron.name
        diarizer_settings = {"runtime": "pytorch", "tracks": {}}
        for name in to_diarize:
            progress(stage="diarize", track=name)
            samples = tracks[name].samples
            begun = pieces.load_speaker_pass(folder, name, nemotron, len(samples)) if use_live else None
            second = pieces.load_second_pass(folder, name, nemotron, len(samples)) if use_live else None
            after_first = {"after_first_pass": transcribe_first_pass(name)} if beside is not None else {}
            result, diarizer_settings["tracks"][name] = nemotron.diarize(samples, begun, second, **after_first)
            segments[name], exclusive[name] = result.full, result.exclusive
        del nemotron
    elif to_diarize:
        from .diarize import Diarizer

        progress(stage="diarize", status="loading model")
        pyannote = Diarizer(models_dir)
        diarizer_name = pyannote.name
        diarizer_settings = {"runtime": pyannote.runtime, "step": pyannote.step}
        for name in to_diarize:
            progress(stage="diarize", track=name, **hints[name])
            result = pyannote.diarize(tracks[name].samples, MODEL_SAMPLE_RATE, **hints[name])
            segments[name], exclusive[name] = result.full, result.exclusive
        del pyannote
    loaded.nemotron = None  # the live worker's model: `del` alone frees nothing while `loaded` holds it
    timings["diarize"] = clock.lap()

    # 3. Voiceprints, and a second look at the diarizer's work. Segments with no
    #    speech in them (a ring tone, a notification) are dropped. A segment that
    #    sounds more like another speaker of the meeting is marked, not moved.
    prints: dict[str, dict[str, SpeakerPrint]] = {name: {} for name in tracks}
    stretches: dict[str, list[SpeakerSegment]] = {}
    spoken: dict[str, list[SpeakerSegment]] = {}
    embedder = None
    if tracks:
        progress(stage="voiceprints", status="loading model")
        # The worker's voiceprint model is the fast one, so it stands in only when that is what was chosen.
        embedder = (loaded.embedder if fast_voiceprints else None) or Embedder(models_dir, fast=fast_voiceprints)
        # A track holding one person gets its voiceprint from that person's longest turns, after speech to text
        # and bleed removal (below). Its words are often known long before that (finished early), so the print
        # is made from them now, beside the rest, and used below if the turns choose exactly the same audio.
        for name, done_early in finished_early.items():
            label = _OWNER if mode == "own-laptop" and name == "mic" else "SPEAKER_00"
            done_early.add_done_callback(
                lambda future, name=name, label=label: future.exception() is None and early_prints.update(
                    {name: owner_print_pool.submit(_one_speaker_print, embedder, tracks[name], _copies(future.result()[1]), label)}
                )
            )
        detector = (loaded.detector or SpeechDetector(models_dir)) if to_diarize else None
        for name in to_diarize:
            progress(stage="voiceprints", track=name)
            samples = tracks[name].samples
            # The detector's reading of the track may be all but done: live.py makes it during the meeting.
            listened = pieces.load_speech_pass(folder, name, detector, len(samples)) if use_live else None
            track_meta[name]["speech_found_before_seconds"] = round(listened.scored_seconds, 1) if listened else 0.0
            speech = listened.finish(samples) if listened else detector.speech(samples, MODEL_SAMPLE_RATE)
            usable = spoken_segments(segments[name], speech)
            track_meta[name]["non_speech_segments_dropped"] = (
                sum(s.end - s.start >= MIN_SEGMENT_SECONDS for s in segments[name]) - len(usable)
            )
            if beside is not None:
                guess = speaker_stretches(usable)  # before check_segments marks a segment
                cache = (pieces.load_clips(folder, name, early.name) if reuse else None) or pieces.ClipCache(early.name)
                beside.submit(_transcribe_by_speaker, early, tracks[name], guess, cache, engine_said.setdefault(name, {}))
            # The worker's own prints count only when the track is the worker's copy and its model makes them.
            same_samples = track_meta[name].get("read_during_meeting") and embedder is loaded.embedder
            made = (loaded.made_prints or {}).get(name) if same_samples else None
            prints[name] = _speaker_prints(embedder, samples, usable, made)
            track_meta[name]["speaker_prints_made_before"] = made_count(made, prints[name])
            # Voiceprints the live worker made for these segments during the meeting are reused (pieces.py).
            made_before = pieces.load_prints(folder, name) if use_live and fast_voiceprints else None
            track_meta[name]["speaker_doubt_segments"] = check_segments(
                embedder, samples, usable, prints[name], known=made_before, counted=_counter(progress, "voiceprints", name)
            )
            track_meta[name]["checked_before_segments"] = made_before.reused if made_before is not None else 0
            stretches[name] = speaker_stretches(usable)
            spoken[name] = usable
        del detector
    diarization_raw = {
        name: {"exclusive": [vars(s) for s in exclusive[name]], "full": [vars(s) for s in segments[name]]}
        for name in to_diarize
    }
    timings["voiceprints"] = clock.lap()

    # 4. Speech to text, then turns. Pieces whose words were found while the
    #    meeting was recorded are not transcribed again (pieces.py).
    engine_name = engine
    turns_by_track: dict[str, list[Turn]] = {}
    if tracks:
        progress(stage="transcribe", status="loading model")
        transcriber = loaded.transcriber if loaded.transcriber is not None and loaded.engine == engine else None
        transcriber = transcriber or create_transcriber(engine, models_dir, prompt_terms(attendees, corrections))
        engine_name = transcriber.name
        if beside is not None:
            # The engine is used by one thing at a time. A piece the early start did not
            # reach is transcribed below; one that failed there is simply given again.
            beside.shutdown(wait=True)
        detector = None
        for name, track in tracks.items():
            progress(stage="transcribe", track=name)
            if stretches.get(name):
                cache = (pieces.load_clips(folder, name, engine_name) if reuse else None) or pieces.ClipCache(engine_name)
                track_turns = _transcribe_by_speaker(
                    transcriber, track, stretches[name], cache, engine_said.get(name), _counter(progress, "transcribe", name)
                )
                track_meta[name]["speakers_detected"] = len({t.speaker for t in track_turns})
                track_meta[name]["transcribed_before_seconds"] = round(cache.reused_seconds, 1)
            else:
                # The owner's own track, a track known to hold one person, or one
                # where no speaker was found. Cut at pauses and transcribed piece by piece.
                label = _OWNER if mode == "own-laptop" and name == "mic" else "SPEAKER_00"
                done_early = finished_early.get(name)
                if done_early is not None and done_early.exception() is None:
                    transcript, found = done_early.result()
                else:
                    detector = detector or loaded.detector or SpeechDetector(models_dir)
                    transcript, found = _finish_one_speaker(folder, name, track.samples, transcriber, detector, reuse)
                track_turns = build_turns(found, [label] * len(found), name)
                track_meta[name]["transcribed_before_seconds"] = round(transcript.started_at / MODEL_SAMPLE_RATE, 1)
            track_meta[name]["words"] = sum(len(t.words) for t in track_turns)
            if not track_turns:
                track_meta[name]["status"] = "no-speech"
            turns_by_track[name] = track_turns
        del transcriber, detector
    # The live worker's models are let go of as well, and what still refers to them.
    loaded.transcriber = loaded.detector = early = None
    finished_early.clear()
    timings["transcribe"] = clock.lap()

    # 5. Bleed removal: drop what the microphone heard of the remote attendees.
    bleed: list[Turn] = []
    if turns_by_track.get("mic") and turns_by_track.get("system"):
        progress(stage="bleed")
        turns_by_track["mic"], bleed = remove_bleed(turns_by_track["mic"], turns_by_track["system"])
        track_meta["mic"]["bleed_words_removed"] = sum(len(t.words) for t in bleed)

    # A track that was not separated has one speaker; their voiceprint comes from
    # their longest turns.
    owner_print_pool.shutdown(wait=True)
    for name, track_turns in turns_by_track.items():
        if not prints[name]:
            ahead = early_prints.get(name)
            ahead = ahead.result() if ahead is not None and ahead.exception() is None else (None, None)
            prints[name].update(_one_voice_print(embedder, tracks[name].samples, track_turns, ahead))
            if any(found.embedding is not None and found is ahead[1] for found in prints[name].values()):
                track_meta[name]["speaker_print_made_early"] = True
    del embedder
    loaded.embedder = None

    # 6-9. Merge the tracks, spell the Australian way, apply the vocabulary, flag what is doubtful, name the
    #     known voices. The vocabulary comes after the spelling, so its rules have the last word, and before
    #     the flags: a word it corrects is the user's own spelling, not a doubt.
    progress(stage="merge")
    turns = merge_tracks(*turns_by_track.values())
    respelled = australian(turns)
    corrected = apply_corrections(turns, corrections)
    flag_turns(turns, spoken)
    ids = number_speakers(turns)
    # The people expected at the meeting, among those the app knows: by email from the calendar
    # invite when there is one, and by name from the Attendees box. A voice is compared with them first.
    invite = [person.get("email", "") for person in (meeting.get("calendar") or {}).get("people") or [] if isinstance(person, dict)]
    invited = invited_ids(known, invite, attendees)
    if invited and owner_id is not None:
        invited.add(owner_id)  # the laptop's owner is at their own meeting, though no invite lists them
    speakers = _speakers(turns, ids, prints, known, owner, owner_id, threshold, margin, invited)
    timings["total"] = clock.total()

    transcript = {
        "meta": {
            "app_version": __version__,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mode": mode,
            "speaker_count": speaker_count,
            "engine": engine_name,
            "diarizer": diarizer_name,
            # How the diarizer ran (diarize.py): the runtime is "pytorch" when the ONNX files could not be made.
            "diarizer_settings": diarizer_settings,
            "low_confidence_below": LOW_CONFIDENCE_BELOW,
            "vocabulary_corrections": corrected,
            "australian_spellings": respelled,
            "voiceprints": {
                "known_people": len({v.person_id for v in known}),
                "invited_people": len(invited),  # of the known people; a voice is compared with these first
                "threshold": threshold,
                "margin": margin,
                "fast": fast_voiceprints,
            },
            # Attempts to reach the network that were refused during this run (offline.py). Should be 0.
            "network_attempts_blocked": len(network_attempts),
            "tracks": track_meta,
            "seconds": timings,
        },
        "speakers": speakers,
        "turns": _turn_rows(turns, ids),
    }

    # 10. Write. The raw file is the pipeline's output and is never edited; scoring reads it.
    progress(stage="write")
    raw = {
        **transcript,
        "diarization": diarization_raw,
        "bleed_removed": [{"start": t.start, "end": t.end, "text": t.text} for t in bleed],
    }
    _write_json(folder / TRANSCRIPT_RAW_JSON, raw)
    _write_json(folder / TRANSCRIPT_JSON, transcript)
    np.savez(
        folder / EMBEDDINGS_NPZ,
        **{ids[track, label]: found.embedding for track in prints for label, found in prints[track].items() if (track, label) in ids},
    )
    write_exports(transcript, meeting, folder)
    return transcript


def write_exports(transcript: dict, meeting: dict, folder: Path) -> None:
    """The text and Word copies in the meeting's export folder. They are copies for convenience, written once
    the transcript itself is saved: one that cannot be written (the old copy open in Word, which locks it)
    must not turn a finished meeting into a failed one."""
    header = header_lines(meeting, transcript, folder)
    for write, name in ((write_txt, EXPORT_TXT), (write_docx, EXPORT_DOCX)):
        try:
            write(transcript, folder / EXPORT_DIR / name, header)
        except (OSError, ValueError) as error:
            print(f"Could not write {name} ({error}); the transcript itself is saved.", file=sys.stderr, flush=True)


def _counter(progress: Progress, stage: str, track: str) -> Callable[[int, int], None]:
    """Report how much of a step is done on one track ("done" of "of"), for the meeting's processing page:
    the first and last counts, and the rest no more often than every _COUNT_EVERY_SECONDS."""
    last = None

    def counted(done: int, total: int) -> None:
        nonlocal last
        now = time.monotonic()
        if last is None or done >= total or now - last >= _COUNT_EVERY_SECONDS:
            last = now
            progress(stage=stage, track=track, done=done, of=total)

    return counted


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


def _speaker_prints(embedder, samples: np.ndarray, usable: list[SpeakerSegment], made: dict | None = None) -> dict[str, SpeakerPrint]:
    """One voiceprint per speaker of a track, from their cleanest audio.

    The speakers' prints are made at once, each in its own thread on the one model: a print
    keeps a few cores busy for about a second, and the computer has more. The prints are the
    same as one after another (the model gives the same numbers whichever thread runs it).

    `made` holds prints the live worker made during the meeting (voiceprints.speaker_print)."""
    labels = sorted({s.speaker for s in usable})
    if not labels:
        return {}
    with ThreadPoolExecutor(min(len(labels), PRINTS_AT_ONCE), thread_name_prefix="prints") as pool:
        results = list(pool.map(lambda label: speaker_print(embedder, samples, clean_intervals(usable, label), made), labels))
    return {label: found for label, found in zip(labels, results, strict=True) if found}


def _one_voice_print(embedder, samples: np.ndarray, track_turns: list[Turn], ahead=(None, None)) -> dict[str, SpeakerPrint]:
    """The voiceprint of the one speaker of a track that was not separated, from their longest turns, by their label.

    Nothing for a track whose turns are under more than one label: a separated track none of whose
    speakers got a print of their own. A print of all its turns would mix their voices.

    `ahead` is (the audio it was made from, the print) for a print made before bleed removal
    (_one_speaker_print): used when these turns choose exactly the same audio."""
    if not track_turns or len({turn.speaker for turn in track_turns}) != 1:
        return {}
    intervals = [(turn.start, turn.end) for turn in track_turns]
    chosen, made = ahead
    if chosen is not None and made is not None and chosen == print_audio(intervals):
        found = made
    else:
        found = speaker_print(embedder, samples, intervals)
    return {track_turns[0].speaker: found} if found else {}


def made_count(made: dict | None, prints: dict[str, SpeakerPrint]) -> int:
    """How many of `prints` are ones the live worker made during the meeting (`made`)."""
    if not made:
        return 0
    kept = {id(vector) for vector in made.values()}
    return sum(id(found.embedding) in kept for found in prints.values())


def _copies(words: list[Word]) -> list[Word]:
    return [Word(w.text, w.start, w.end, w.conf) for w in words]


def _one_speaker_print(embedder, track: Track, words: list[Word], label: str):
    """The voiceprint of a track holding one person, from the turns these words make, and the audio it was made
    from (voiceprints.print_audio), so it can stand in for the one made after bleed removal if that is the same."""
    turns = build_turns(words, [label] * len(words), track.name)
    if not turns:
        return None, None
    intervals = [(t.start, t.end) for t in turns]
    return print_audio(intervals), speaker_print(embedder, track.samples, intervals)


def _finish_one_speaker(folder: Path, name: str, samples: np.ndarray, transcriber, detector, reuse: bool):
    """Speech to text of a track that holds one person, cut at pauses, from where the live worker got to.

    Returns the transcript (pieces.PauseCutTranscript) and all its words."""
    begun = pieces.load_single(folder, name, transcriber, detector, transcriber.name, len(samples)) if reuse else None
    transcript = begun or pieces.PauseCutTranscript(transcriber, detector)
    return transcript, transcript.finish(samples)


def _transcribe_by_speaker(
    transcriber: Transcriber,
    track: Track,
    stretches: list[SpeakerSegment],
    cache: pieces.ClipCache | None = None,
    engine_said: dict | None = None,
    counted: Callable[[int, int], None] | None = None,
) -> list[Turn]:
    """Transcribe a track one speaker stretch at a time.

    Every word heard in a stretch belongs to that stretch's speaker. Audio the
    diarizer left out is transcribed as well, in case it missed speech; any words
    found there go to the speaker nearest in time.

    A piece that `cache` already holds the words of is not transcribed again, nor
    one whose exact samples `engine_said` holds the engine's words for (pieces.heard).
    `counted(done, total)` is called as the pieces are done, for the app's progress.
    """
    samples = track.samples
    turns: list[Turn] = []
    gaps = list(uncovered(stretches, track.duration, padding=STRETCH_PADDING_SECONDS))
    total = len(stretches) + len(gaps)
    count = counted or (lambda done, total: None)
    bounds = [
        pieces.clip_bounds(stretch.start - STRETCH_PADDING_SECONDS, stretch.end + STRETCH_PADDING_SECONDS, len(samples))
        for stretch in stretches
    ]
    gap_bounds = [pieces.clip_bounds(start, end, len(samples)) for start, end in gaps]
    engine_said = {} if engine_said is None else engine_said
    wanted = [(first, last, True) for first, last in bounds] + [(first, last, False) for first, last in gap_bounds]
    with _HearingAhead(transcriber, cache, samples, wanted, engine_said) as ahead:
        for done, (stretch, (first, last)) in enumerate(zip(stretches, bounds, strict=True)):
            count(done, total)
            ahead.wait(first, last, True)
            words = pieces.heard(transcriber, cache, samples, first, last, is_speech=True, engine_said=engine_said)
            found = build_turns(words, [stretch.speaker] * len(words), track.name)
            for turn in found:
                turn.suggested = stretch.suggested
            turns += found
        for done, (first, last) in enumerate(gap_bounds, len(stretches)):
            count(done, total)
            ahead.wait(first, last, False)
            words = pieces.heard(transcriber, cache, samples, first, last, is_speech=False, engine_said=engine_said)
            if words:
                turns += build_turns(words, assign_speakers(words, stretches), track.name)
    if total:
        count(total, total)
    return coalesce_turns(turns)


class _HearingAhead:
    """Gives the speech engine the pieces nothing holds the words of yet, a few at once, ahead of the loop
    that takes them in order (_transcribe_by_speaker).

    The engine's words for each piece go into `engine_said` (pieces.engine_words), where pieces.heard finds
    them; `wait` holds the loop until a piece's are there. A piece the cache holds is left to the cache.
    The engine gives the same words for the same samples whichever thread runs it, so the transcript is the
    one the loop would have made alone; it only takes less time, as one piece keeps only a few cores busy.
    """

    def __init__(self, transcriber, cache, samples, wanted, engine_said: dict):
        from concurrent.futures import Future

        self._pending: dict[tuple, Future] = {}
        todo = []
        for key in dict.fromkeys(wanted):
            first, last, is_speech = key
            if key in engine_said or last <= first:
                continue
            if cache is not None and cache.find(first / MODEL_SAMPLE_RATE, last / MODEL_SAMPLE_RATE, is_speech) is not None:
                continue
            todo.append(key)
        # Named after the thread that asked, as in "MainThread-hear_0".
        prefix = f"{threading.current_thread().name}-hear"
        self._pool = ThreadPoolExecutor(PIECES_AT_ONCE, thread_name_prefix=prefix) if len(todo) > 1 else None
        if self._pool is None:
            return

        def hear(key):
            engine_said[key] = pieces.engine_words(transcriber, samples, *key)

        for key in todo:
            self._pending[key] = self._pool.submit(hear, key)

    def wait(self, first: int, last: int, is_speech: bool) -> None:
        future = self._pending.pop((first, last, is_speech), None)
        if future is not None:
            future.result()

    def __enter__(self):
        return self

    def __exit__(self, *_) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=True, cancel_futures=True)


def number_speakers(turns: list[Turn]) -> dict[tuple[str, str], str]:
    """Number the speakers S1, S2, ... in the order they first speak."""
    ids: dict[tuple[str, str], str] = {}
    for turn in turns:
        ids.setdefault((turn.track, turn.speaker), f"S{len(ids) + 1}")
    return ids


def _speakers(
    turns: list[Turn],
    ids: dict[tuple[str, str], str],
    prints: dict[str, dict[str, SpeakerPrint]],
    known: list,
    owner: str | None,
    owner_id: int | None,
    threshold: float,
    margin: float,
    invited: set[int] | None = None,
) -> list[dict]:
    """The transcript's speaker list, with the known voices already named (F6, F8).

    `invited` holds the known people expected at the meeting (voiceprints.invited_ids).
    """
    longest: dict[str, Turn] = {}
    for turn in turns:
        sid = ids[turn.track, turn.speaker]
        if sid not in longest or turn.end - turn.start > longest[sid].end - longest[sid].start:
            longest[sid] = turn

    speakers = []
    for (track, label), sid in ids.items():
        clip = longest[sid]
        found = prints.get(track, {}).get(label)
        speaker = {
            "id": sid,
            "track": track,
            "person_id": None,
            "name": None,
            "auto_named": False,
            "clip": {"start": clip.start, "end": round(min(clip.end, clip.start + CLIP_SECONDS), 2)},
            "voice_seconds": found.seconds if found else 0.0,
            "flags": [],
        }
        if label == _OWNER:
            # The owner's own microphone: no matching needed.
            speaker.update(person_id=owner_id, name=owner or "Owner", auto_named=True)
        elif found and found.seconds >= MIN_PRINT_SECONDS:
            match = match_people(found.embedding, known, threshold, margin, invited)
            if match:
                speaker.update(person_id=match.person_id, name=match.name, auto_named=True)
                speaker["match"] = {"score": match.score, "next": match.next_score}
                if match.invited is not None:
                    speaker["match"]["invited"] = match.invited
        speakers.append(speaker)

    # Two separated speakers that match one person are both named and both
    # flagged; they are never merged silently.
    counts = Counter(s["person_id"] for s in speakers if s["person_id"] is not None)
    for speaker in speakers:
        if counts.get(speaker["person_id"], 0) > 1:
            speaker["flags"].append(SAME_PERSON)
    return speakers


def _turn_rows(turns: list[Turn], ids: dict[tuple[str, str], str]) -> list[dict]:
    rows = []
    for turn in turns:
        row = {
            "start": turn.start,
            "end": turn.end,
            "speaker": ids[turn.track, turn.speaker],
            "track": turn.track,
            "text": turn.text,
            "flags": list(turn.flags),
            "words": [{"w": w.text, "start": w.start, "end": w.end, "conf": w.conf} for w in turn.words],
        }
        if turn.suggested and (turn.track, turn.suggested) in ids:
            row["suggested_speaker"] = ids[turn.track, turn.suggested]
        rows.append(row)
    return rows


def _write_json(path: Path, data: dict) -> None:
    write_json(path, data)  # through a second file: a run stopped part-way never leaves half a transcript
