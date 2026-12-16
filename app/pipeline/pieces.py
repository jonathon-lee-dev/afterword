"""Processing a track in pieces, so most of it can be done while the meeting is still being recorded.

Two kinds of work do not need the whole recording:

- **Speaker separation, first pass.** nemotron.py reads a track in order, so the
  first pass can follow the recording (`save_speaker_pass`, `load_speaker_pass`).
- **Speech to text.** A track with several speakers is transcribed one speaker
  stretch at a time. Most stretches the first pass finds are the stretches the
  finished result has: on the hour-long test meeting, 98% of the speech. So the
  words of each piece are kept under the piece's start and end (`ClipCache`),
  and after the meeting only the pieces that changed are transcribed again.
  A track with one speaker is cut at pauses instead (`PauseCutTranscript`).
- **The voiceprint check.** Each speaker segment of a second or more is compared
  with the meeting's voices (voiceprints.check_segments). Its voiceprint
  depends only on the segment's audio, so it is kept the same way (`PrintCache`).
- **Finding the speech.** The speech detector reads a track in order too
  (transcribe.SpeechPass), so its reading follows the recording
  (`save_speech_pass`, `load_speech_pass`).

live.py does this work during the recording and leaves it in the meeting's
`live` folder. run.py picks it up and does the rest. With nothing in that
folder, run.py does all of it after the meeting and the result is the same.
"""

import json
import os
from pathlib import Path

import numpy as np

from app.store.paths import LIVE_DIR

from .align import TURN_GAP_SECONDS, speaker_stretches, uncovered
from .audio import MODEL_SAMPLE_RATE
from .types import SpeakerSegment, Word

_VERSION = 1

# Extra audio kept on each side of a speaker stretch, so its first and last
# sounds are not clipped.
STRETCH_PADDING_SECONDS = 0.1

# A piece transcribed earlier is reused when its start and its end are each
# within this of the piece asked for. The padding above is the same size, so a
# piece that moved this little still holds the same words.
CLIP_TOLERANCE_SECONDS = 0.1

# During the meeting, a stretch is transcribed once this much has been scored
# past the pause that closes it: later audio can then no longer extend it.
SETTLE_SECONDS = _SETTLE_SECONDS = TURN_GAP_SECONDS + 0.5

# One-speaker tracks: a cut is looked for every this many seconds of audio...
# (5 rather than 30 lets the live notes keep closer to the meeting, with the same
# accuracy: solution sooner-live-notes in benchmarks/README.md.)
CHECK_SECONDS = 5.0
# ...at the last pause at least this long...
MIN_PAUSE_SECONDS = 0.6
# ...and when someone has talked this long without one, at the longest shorter pause.
MAX_WAIT_SECONDS = 90.0


def clip_bounds(start: float, end: float, total_samples: int) -> tuple[int, int]:
    """The first and one-past-last sample of the audio between two times, kept inside the track."""
    first = max(int(start * MODEL_SAMPLE_RATE), 0)
    last = min(int(end * MODEL_SAMPLE_RATE), total_samples)
    return first, max(last, first)


class ClipCache:
    """The words already found in pieces of one track, by one speech engine.

    A piece is known by where it starts and ends, and by whether it was given to
    the engine as known speech (a speaker stretch) or to be searched for speech
    (the audio between stretches).
    """

    def __init__(self, engine: str, tolerance: float = CLIP_TOLERANCE_SECONDS):
        self.engine = engine
        self._tolerance = tolerance
        self._clips: list[tuple[float, float, bool, list[Word]]] = []
        self.reused_seconds = 0.0  # audio whose words were already here when asked for
        self.transcribed_seconds = 0.0  # audio given to the engine because they were not

    def __len__(self) -> int:
        return len(self._clips)

    def find(self, start: float, end: float, is_speech: bool) -> list[Word] | None:
        """The words of this piece if it was transcribed before, as fresh copies."""
        for clip_start, clip_end, clip_is_speech, words in self._clips:
            if (
                clip_is_speech == is_speech
                and abs(clip_start - start) <= self._tolerance
                and abs(clip_end - end) <= self._tolerance
            ):
                return [Word(w.text, w.start, w.end, w.conf) for w in words]
        return None

    def add(self, start: float, end: float, is_speech: bool, words: list[Word]) -> None:
        self._clips.append((start, end, is_speech, [Word(w.text, w.start, w.end, w.conf) for w in words]))

    def words(self) -> list[Word]:
        """Every word found so far, in time order, as fresh copies."""
        found = [Word(w.text, w.start, w.end, w.conf) for _, _, _, words in self._clips for w in words]
        return sorted(found, key=lambda w: (w.start, w.end))

    def to_json(self) -> dict:
        return {
            "version": _VERSION,
            "engine": self.engine,
            "clips": [[start, end, is_speech, _word_rows(words)] for start, end, is_speech, words in self._clips],
        }

    @classmethod
    def from_json(cls, data: dict, engine: str) -> "ClipCache | None":
        """The saved pieces, or None unless this version and this engine wrote them."""
        try:
            if data["version"] != _VERSION or data["engine"] != engine:
                return None
            cache = cls(engine)
            for start, end, is_speech, rows in data["clips"]:
                cache._clips.append((float(start), float(end), bool(is_speech), _words(rows)))
            return cache
        except (KeyError, TypeError, ValueError):
            return None


def heard(
    transcriber,
    cache: ClipCache | None,
    samples: np.ndarray,
    first: int,
    last: int,
    is_speech: bool,
    base: int = 0,
    engine_said: dict | None = None,
) -> list[Word]:
    """The words between samples `first` and `last` of a track, with times counted from the track's start.

    Taken from `cache` when this piece was transcribed before; otherwise the
    engine is run and the cache is told. `samples` starts at track sample `base`.

    `engine_said` keeps what the engine gave for each exact piece of the track
    (its first and last sample, and whether it was known speech). A piece found
    there is not given to the engine again: the same samples give the same words.
    """
    start, end = first / MODEL_SAMPLE_RATE, last / MODEL_SAMPLE_RATE
    if cache is not None:
        words = cache.find(start, end, is_speech)
        if words is not None:
            cache.reused_seconds += end - start
            return words
    key = (first, last, is_speech)
    if engine_said is not None and key in engine_said:
        words = [Word(w.text, w.start, w.end, w.conf) for w in engine_said[key]]
    else:
        words = engine_words(transcriber, samples, first, last, is_speech, base)
        if engine_said is not None:
            engine_said[key] = [Word(w.text, w.start, w.end, w.conf) for w in words]
    if cache is not None:
        cache.transcribed_seconds += end - start
        cache.add(start, end, is_speech, words)
    return words


def engine_words(transcriber, samples: np.ndarray, first: int, last: int, is_speech: bool, base: int = 0) -> list[Word]:
    """What the engine hears between samples `first` and `last` of a track, with times counted from the track's start."""
    start = first / MODEL_SAMPLE_RATE
    words = transcriber.transcribe(samples[first - base : last - base], MODEL_SAMPLE_RATE, is_speech=is_speech)
    for word in words:
        word.start = round(word.start + start, 2)
        word.end = round(word.end + start, 2)
    return words


def settled_clips(
    segments: list[SpeakerSegment], scored_seconds: float
) -> tuple[list[tuple[float, float, bool]], float]:
    """The pieces of a track that are ready to transcribe while it is still being recorded.

    `segments` are the speaker segments of the first `scored_seconds`. Returns
    (start, end, is_speech) in seconds for every speaker stretch, and every gap
    between stretches, that audio still to come cannot change: a stretch can
    only grow while the pause after it is shorter than a turn gap.

    Also returns the time the first piece that can still change starts at. The
    audio before it is needed only for the pieces returned here.
    """
    stretches = speaker_stretches(segments)
    gaps = uncovered(stretches, scored_seconds, padding=STRETCH_PADDING_SECONDS)  # as run.py asks for them
    settled_until = scored_seconds - _SETTLE_SECONDS
    clips = [
        (s.start - STRETCH_PADDING_SECONDS, s.end + STRETCH_PADDING_SECONDS, True)
        for s in stretches
        if s.end <= settled_until
    ]
    clips += [(start, end, False) for start, end in gaps if end <= settled_until]
    open_starts = [s.start - STRETCH_PADDING_SECONDS for s in stretches if s.end > settled_until]
    open_starts += [start for start, end in gaps if end > settled_until]
    return sorted(clips), max(min(open_starts + [settled_until]), 0.0)


def settled_segments(
    segments: list[SpeakerSegment], scored_seconds: float, min_seconds: float
) -> list[tuple[float, float]]:
    """The speaker segments at least `min_seconds` long that audio still to come cannot change, as (start, end)."""
    settled_until = scored_seconds - _SETTLE_SECONDS
    return [(s.start, s.end) for s in segments if s.end <= settled_until and s.end - s.start >= min_seconds]


class PrintCache:
    """Voiceprints already made for speaker segments of one track, by where each segment starts and ends."""

    def __init__(self, tolerance: float = CLIP_TOLERANCE_SECONDS):
        self._tolerance = tolerance
        self._items: list[tuple[float, float, np.ndarray]] = []
        self.reused = 0

    def __len__(self) -> int:
        return len(self._items)

    def find(self, start: float, end: float) -> np.ndarray | None:
        for item_start, item_end, vector in self._items:
            if abs(item_start - start) <= self._tolerance and abs(item_end - end) <= self._tolerance:
                self.reused += 1
                return vector
        return None

    def add(self, start: float, end: float, vector: np.ndarray) -> None:
        self._items.append((start, end, np.asarray(vector, dtype=np.float32)))

    def arrays(self) -> dict[str, np.ndarray]:
        return {
            "version": np.array(_VERSION),
            "edges": np.array([(start, end) for start, end, _ in self._items], dtype=np.float64).reshape(-1, 2),
            "vectors": np.stack([vector for _, _, vector in self._items]) if self._items else np.zeros((0, 0), np.float32),
        }

    @classmethod
    def from_arrays(cls, data) -> "PrintCache":
        cache = cls()
        for (start, end), vector in zip(data["edges"], data["vectors"], strict=True):
            cache.add(float(start), float(end), vector)
        return cache


def find_cut(
    speech: list[tuple[float, float]], length: float, min_pause: float | None = None, max_wait: float | None = None
) -> float | None:
    """Where to cut `length` seconds of one person's audio so that no word is cut in two.

    `speech` is where the voice activity detector heard speech. Returns the
    middle of the last pause that is long enough, or None to wait for more
    audio. With no speech at all the whole length can go. `min_pause` and
    `max_wait` stand in for MIN_PAUSE_SECONDS and MAX_WAIT_SECONDS.
    """
    min_pause = MIN_PAUSE_SECONDS if min_pause is None else min_pause
    max_wait = MAX_WAIT_SECONDS if max_wait is None else max_wait
    if not speech:
        return length
    pauses = [(a_end, b_start) for (_, a_end), (b_start, _) in zip(speech, speech[1:])]
    for start, end in reversed(pauses + [(speech[-1][1], length)]):
        if end - start >= min_pause:
            return (start + end) / 2
    if length >= max_wait:
        if not pauses:
            return length
        start, end = max(pauses, key=lambda pause: pause[1] - pause[0])
        return (start + end) / 2
    return None


class PauseCutTranscript:
    """Speech to text for a track with one speaker, a piece at a time.

    Every `CHECK_SECONDS` of audio, the part not yet transcribed is searched for
    a pause, and everything before the pause goes to the speech engine. Where
    the cuts fall depends only on the audio, not on when it arrived, so a track
    transcribed during the meeting and one transcribed afterwards read the same.

    `done` is how many samples are transcribed, `checked` the last place a cut
    was looked for, and `words` what was found, with times from the track's start.

    `check_seconds`, `min_pause` and `max_wait` stand in for CHECK_SECONDS,
    MIN_PAUSE_SECONDS and MAX_WAIT_SECONDS: the live notes' quick draft
    (live.QuickNotes) cuts sooner than the transcript does.
    """

    def __init__(
        self,
        transcriber,
        detector,
        done: int = 0,
        checked: int = 0,
        words: list[Word] | None = None,
        check_seconds: float | None = None,
        min_pause: float | None = None,
        max_wait: float | None = None,
    ):
        self._transcriber = transcriber
        self._detector = detector
        self.done = done
        self.checked = checked
        self.words: list[Word] = list(words or [])
        self.started_at = done  # where this process took over; everything before was already done
        self._check_seconds = check_seconds
        self._min_pause = min_pause
        self._max_wait = max_wait

    def step(self, samples: np.ndarray, base: int = 0) -> bool:
        """Look for the next cut. `samples` is the track from sample `base` (no later than `done`) to
        the newest audio. Returns False when the next place to look has not been recorded yet."""
        every = CHECK_SECONDS if self._check_seconds is None else self._check_seconds
        check = self.checked + int(every * MODEL_SAMPLE_RATE)
        if base + len(samples) < check:
            return False
        self.checked = check
        window = samples[self.done - base : check - base]
        if len(window):
            speech = self._detector.speech(window, MODEL_SAMPLE_RATE)
            cut = find_cut(speech, len(window) / MODEL_SAMPLE_RATE, self._min_pause, self._max_wait)
            if not speech:
                self.done += len(window)  # nothing said: no need to ask the speech engine
            elif cut is not None:
                self._transcribe(window[: min(int(cut * MODEL_SAMPLE_RATE), len(window))])
        return True

    def finish(self, samples: np.ndarray, base: int = 0) -> list[Word]:
        """Transcribe to the end of the track. Returns every word of the track."""
        while self.step(samples, base):
            pass
        self._transcribe(samples[self.done - base :])
        return self.words

    def _transcribe(self, piece: np.ndarray) -> None:
        if not len(piece):
            return
        offset = self.done / MODEL_SAMPLE_RATE
        for word in self._transcriber.transcribe(piece, MODEL_SAMPLE_RATE):
            self.words.append(Word(word.text, round(word.start + offset, 2), round(word.end + offset, 2), word.conf))
        self.done += len(piece)

    def to_json(self, engine: str) -> dict:
        return {
            "version": _VERSION,
            "engine": engine,
            "done": self.done,
            "checked": self.checked,
            "words": _word_rows(self.words),
        }


# The meeting's live folder


def live_dir(folder: Path) -> Path:
    return Path(folder) / LIVE_DIR


def _write(path: Path, write) -> None:
    """Write a file so that a reader never sees half of it: to a second name, then renamed. It is on the
    disk before the rename, so a power cut leaves the old file or the new one, never an empty one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    with open(partial, "wb") as file:
        write(file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, path)


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_hints(folder: Path, one_speaker: list[str]) -> None:
    """What the app knows when recording starts: the tracks that hold one person (from the attendees)."""
    text = json.dumps({"version": _VERSION, "one_speaker": sorted(one_speaker)})
    _write(live_dir(folder) / "hints.json", lambda file: file.write(text.encode("utf-8")))


def load_hints(folder: Path) -> list[str]:
    data = _read_json(live_dir(folder) / "hints.json")
    if not data or data.get("version") != _VERSION:
        return []
    return [name for name in data.get("one_speaker") or [] if isinstance(name, str)]


def save_prints(folder: Path, track: str, cache: PrintCache) -> None:
    arrays = cache.arrays()
    _write(live_dir(folder) / f"{track}.prints.npz", lambda file: np.savez(file, **arrays))


def load_prints(folder: Path, track: str) -> PrintCache | None:
    path = live_dir(folder) / f"{track}.prints.npz"
    try:
        with np.load(path) as data:
            if int(data["version"]) != _VERSION:
                return None
            return PrintCache.from_arrays(data)
    except Exception:  # noqa: BLE001 - damaged (empty or cut short by a power cut): do that work again
        return None


def save_clips(folder: Path, track: str, cache: ClipCache) -> None:
    text = json.dumps(cache.to_json(), ensure_ascii=False)
    _write(live_dir(folder) / f"{track}.clips.json", lambda file: file.write(text.encode("utf-8")))


def load_clips(folder: Path, track: str, engine: str) -> ClipCache | None:
    data = _read_json(live_dir(folder) / f"{track}.clips.json")
    return ClipCache.from_json(data, engine) if data else None


DRAFT_FILE = "draft.json"

# The speaker of draft words the speaker pass has not reached yet (live.QuickNotes).
UNKNOWN_SPEAKER = ""


def save_draft(folder: Path, turns: list, unless: str | None = None, heard: float | None = None) -> str:
    """The transcript so far, for the app to show while the meeting is processed: each turn's start
    and end, its track, the speaker as the first speaker pass has them, and its words. A speaker of
    "" (UNKNOWN_SPEAKER) is someone the speaker pass has not reached yet. `heard`: how far into the
    recording the live notes have got, words or not, so the app can say when a busy computer holds them back.

    Returns the text written. Nothing is written when it is the same as `unless`, so the app does not
    read the same draft again."""
    rows = [
        {"start": t.start, "end": t.end, "track": t.track, "speaker": t.speaker, "text": t.text}
        for t in sorted(turns, key=lambda t: (t.start, t.end))
    ]
    data = {"version": _VERSION, "turns": rows}
    if heard is not None:
        data["heard"] = round(heard, 1)
    text = json.dumps(data, ensure_ascii=False)
    if text != unless:
        _write(live_dir(folder) / DRAFT_FILE, lambda file: file.write(text.encode("utf-8")))
    return text


def load_draft(folder: Path) -> list[dict] | None:
    """The turns `save_draft` wrote, or None if there are none to show."""
    return load_draft_info(folder)[0] or None


def load_draft_info(folder: Path) -> tuple[list[dict] | None, float | None]:
    """The turns `save_draft` wrote (None if it cannot be read), and how far the live notes had got (None if
    the draft does not say)."""
    data = _read_json(live_dir(folder) / DRAFT_FILE)
    try:
        if not data or data["version"] != _VERSION:
            return None, None
        turns = [
            {"start": float(row["start"]), "end": float(row["end"]), "track": str(row["track"]),
             "speaker": str(row["speaker"]), "text": str(row["text"])}
            for row in data["turns"]
        ]  # fmt: skip
        heard = data.get("heard")
        return turns, float(heard) if heard is not None else None
    except (KeyError, TypeError, ValueError, AttributeError):
        return None, None


def save_single(folder: Path, track: str, transcript: PauseCutTranscript, engine: str) -> None:
    text = json.dumps(transcript.to_json(engine), ensure_ascii=False)
    _write(live_dir(folder) / f"{track}.single.json", lambda file: file.write(text.encode("utf-8")))


def load_single(
    folder: Path, track: str, transcriber, detector, engine: str, total_samples: int
) -> PauseCutTranscript | None:
    """The one-speaker transcript begun during the meeting, or None if there is none that fits this track."""
    data = _read_json(live_dir(folder) / f"{track}.single.json")
    try:
        if not data or data["version"] != _VERSION or data["engine"] != engine:
            return None
        done, checked = int(data["done"]), int(data["checked"])
        if not 0 <= done <= checked <= total_samples:
            return None
        return PauseCutTranscript(transcriber, detector, done, checked, _words(data["words"]))
    except (KeyError, TypeError, ValueError):
        return None


def save_speaker_pass(folder: Path, track: str, speaker_pass) -> None:
    state = speaker_pass.state()
    _write(live_dir(folder) / f"{track}.speakers.npz", lambda file: np.savez(file, **state))


def load_speaker_pass(folder: Path, track: str, nemotron, total_samples: int):
    """The first pass begun during the meeting, or None if there is none that fits this track."""
    from .nemotron import SpeakerPass

    path = live_dir(folder) / f"{track}.speakers.npz"
    if not path.is_file():
        return None
    try:
        with np.load(path) as state:
            restored = SpeakerPass.restore(nemotron, state)
    except Exception:  # noqa: BLE001 - damaged (empty or cut short by a power cut): do that work again
        return None
    if restored is None or restored.finished or restored.needs_from > total_samples:
        return None
    return restored


def save_second_pass(folder: Path, track: str, second) -> None:
    state = second.state()
    _write(live_dir(folder) / f"{track}.second.npz", lambda file: np.savez(file, **state))


def remove_second_pass(folder: Path, track: str) -> None:
    """Forget a second pass begun during the meeting: someone new spoke after it started."""
    try:
        (live_dir(folder) / f"{track}.second.npz").unlink()
    except OSError:
        pass


def load_second_pass(folder: Path, track: str, nemotron, total_samples: int):
    """The second speaker pass begun during the meeting (nemotron.SecondPass), or None if there is none that fits."""
    from .nemotron import SecondPass

    path = live_dir(folder) / f"{track}.second.npz"
    if not path.is_file():
        return None
    try:
        with np.load(path) as state:
            restored = SecondPass.restore(nemotron, state)
    except Exception:  # noqa: BLE001 - damaged (empty or cut short by a power cut): do that work again
        return None
    if restored is None or restored.reading.needs_from > total_samples:
        return None
    return restored


def save_speech_pass(folder: Path, track: str, speech_pass) -> None:
    state = speech_pass.state()
    _write(live_dir(folder) / f"{track}.speech.npz", lambda file: np.savez(file, **state))


def load_speech_pass(folder: Path, track: str, detector, total_samples: int):
    """The speech detector's reading begun during the meeting, or None if there is none that fits this track."""
    from .transcribe import SpeechPass

    path = live_dir(folder) / f"{track}.speech.npz"
    if not path.is_file():
        return None
    try:
        with np.load(path) as state:
            restored = SpeechPass.restore(detector, state)
    except Exception:  # noqa: BLE001 - damaged (empty or cut short by a power cut): do that work again
        return None
    if restored is None or round(restored.scored_seconds * MODEL_SAMPLE_RATE) > total_samples:
        return None
    return restored


def _word_rows(words: list[Word]) -> list[list]:
    return [[w.text, w.start, w.end, w.conf] for w in words]


def _words(rows: list[list]) -> list[Word]:
    return [Word(str(text), float(start), float(end), None if conf is None else float(conf)) for text, start, end, conf in rows]
