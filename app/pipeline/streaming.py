"""Speech to text that keeps up with the sound, for the live notes alone.

A streaming (cache-aware) model reads each slice of sound once, as it arrives, and never takes back a
word it has given: a word shows a fraction of a second after it is said, for about the work the
quick draft's pieces cost (benchmarks, solution streaming-live-notes). The transcript proper is still
made by the pipeline's own engine from longer pieces; these words only fill the live notes until it
reaches them, as the quick draft's did (live.QuickNotes), and are never saved as work.

The model is NVIDIA's Nemotron Speech Streaming (English, 0.6B, 8-bit), as sherpa-onnx exports it,
in models/STREAMING_DIR. Without it, or without sherpa-onnx, the live notes use the quick draft.
"""

import os
import threading
from collections import deque
from pathlib import Path

import numpy as np

from .audio import MODEL_SAMPLE_RATE
from .types import Word

STREAMING_DIR = "nemotron-speech-streaming-en-0.6b-560ms-int8"

# Other streaming models tried (benchmarks), chosen with AFTERWORD_STREAMING_MODEL: folder, file stem, threads.
# Kroko (Banafo's community English zipformer) costs a tenth of the work for about the quick draft's
# accuracy, but its licence is CC-BY-SA, described for hobby, research and free tiers.
_MODELS = {
    "nemotron": (STREAMING_DIR, ".int8.onnx", None),
    "kroko": ("kroko-streaming-zipformer-en-2025-08-06", ".onnx", 1),
}


def _chosen() -> tuple[str, str, int | None]:
    return _MODELS.get(os.environ.get("AFTERWORD_STREAMING_MODEL", "nemotron"), _MODELS["nemotron"])


# A stream is begun again in the first pause of this long once it has heard this much, so its words stay
# few, given the last few seconds of sound again first. One stream for a whole meeting gave the fewest
# wrong words, but its punctuation fades; one begun again cold at every pause lost its first word or two.
RESTART_SECONDS = float(os.environ.get("AFTERWORD_STREAMING_RESTART", "30"))
RESTART_PAUSE_SECONDS = 0.5  # of quiet on the track (_measure), not since the last word: words can come seconds late
RESTART_AT_MOST_SECONDS = 90.0  # with no such pause, begun again anyway
WARM_SECONDS = 3.0
OVERLAP_WORDS = 12  # the most words of the stream before that are looked for at the start of a new one

# The model that says where sentences end (Punctuator), as sherpa-onnx publishes it, in models/PUNCT_DIR.
# Without it the words show as the streaming model gives them.
PUNCT_DIR = "online-punct-en-2024-08-06"
PUNCT_FILES = ("model.int8.onnx", "bpe.vocab")
PUNCTUATE = os.environ.get("AFTERWORD_STREAMING_PUNCT", "1") == "1"
PUNCT_WINDOW = 40  # words asked about at a time,
PUNCT_BEFORE = 10  # with this many before them
PUNCT_AFTER = 5  # and after them, for the model to see how the sentence runs on
PUNCT_QUIET_SECONDS = 1.0  # the newest word can end a sentence once the track has been quiet this long
_ENDS = (".", "?", "!")
# Silence given to a stream before it ends, without which it keeps its last words.
TAIL_SECONDS = 0.8

# Processor threads for each track's stream, which has a thread of its own. One kept up with a track at about
# half a core; two cost twice that for a fifth less time, the second mostly waiting (spinning), and three
# held the speaker pass back (benchmarks).
THREADS = 1

# Sound this far behind (a slow or busy computer) is skipped: those words show later, from the transcript.
MAX_BEHIND_SECONDS = 20.0

# A track quiet for this long is not read until it is louder again; a stream is then begun again, warm,
# from the last GATE_WARM_SECONDS. Quiet: every tenth of a second below GATE_RATIO times the track's
# usual floor (the 20th percentile of the last GATE_FLOOR_SECONDS), or below GATE_MIN_RMS.
GATE = os.environ.get("AFTERWORD_STREAMING_GATE", "0") == "1"
GATE_AFTER_SECONDS = 2.0
GATE_WARM_SECONDS = 1.5
GATE_RATIO = 2.0
GATE_MIN_RMS = 1e-4
GATE_FLOOR_SECONDS = 30.0
_FRAME = MODEL_SAMPLE_RATE // 10


def available(models_dir: Path) -> bool:
    name, stem, _ = _chosen()
    files = [f"{part}{stem}" for part in ("encoder", "decoder", "joiner")] + ["tokens.txt"]
    if not all((models_dir / name / file).is_file() for file in files):
        return False
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError:
        return False
    return True


def _plain(word: str) -> str:
    """A word without its capitals and punctuation, to tell whether two streams gave the same one."""
    return "".join(c for c in word.lower() if c.isalnum())


def _bare(word: str) -> str:
    """A word as the punctuation model is given it: lower case, no marks but an apostrophe's."""
    return "".join(c for c in word.lower() if c.isalnum() or c == "'")


class Punctuator:
    """Where sentences end among the live notes' words, for those the streaming model gave no full stop.

    The streaming model's own punctuation fades a few seconds into a stream (benchmarks, solution
    streaming-live-notes): the newest lines read as one run-on sentence until the transcript reaches them.
    A small model made for the job (sherpa-onnx's English CNN-BiLSTM, from Edge-Punct-Casing, 7 MB) reads
    the words and says where sentences end. Only its sentence ends are used: its commas and capitals were
    wrong too often. A few milliseconds for a screenful of words, and asked again only for words that changed."""

    def __init__(self, models_dir: Path):
        import sherpa_onnx

        folder = models_dir / PUNCT_DIR
        self._model = sherpa_onnx.OnlinePunctuation(
            sherpa_onnx.OnlinePunctuationConfig(
                model_config=sherpa_onnx.OnlinePunctuationModelConfig(
                    cnn_bilstm=str(folder / PUNCT_FILES[0]), bpe_vocab=str(folder / PUNCT_FILES[1])
                )
            )
        )
        self._known: dict[tuple, list[str]] = {}  # what the model said of the pieces last asked about

    def ends(self, texts: list[str], first: int = 0) -> list[str]:
        """For each word of `texts` from the `first` on, the sentence end the model puts after it: ".", "?",
        "!" or "".

        The words are asked about PUNCT_WINDOW at a time, each piece with a few words either side so the
        model sees how the sentence runs on. The pieces fall in the same places whatever `first` is, so a
        word keeps its mark as the words before it leave the notes, and only the newest piece is new to the model."""
        ends: list[str] = []
        begin = start = first - first % PUNCT_WINDOW
        while start < len(texts):
            high = min(start + PUNCT_WINDOW, len(texts))
            low = max(0, start - PUNCT_BEFORE)
            piece = tuple(texts[low : high + PUNCT_AFTER])
            found = self._known.get(piece)
            if found is None:
                if len(self._known) >= 64:
                    self._known.clear()
                found = self._known[piece] = self._ask(piece)
            ends += found[start - low : high - low]
            start += PUNCT_WINDOW
        return ends[first - begin :]

    def _ask(self, piece: tuple) -> list[str]:
        bare = [_bare(text) or "and" for text in piece]  # a word of marks alone still counts as a word
        marked = self._model.add_punctuation_with_case(" ".join(bare)).split()
        if len(marked) != len(bare):
            return [""] * len(bare)  # it joined or split a word: no saying which mark is whose
        return [word[-1] if word.endswith(_ENDS) else "" for word in marked]


def punctuation_available(models_dir: Path) -> bool:
    return all((models_dir / PUNCT_DIR / name).is_file() for name in PUNCT_FILES)


class StreamingModel:
    """One recognizer, shared by every track's StreamingTrack, each of which is worked on a thread of its own."""

    def __init__(self, models_dir: Path, threads: int):
        import sherpa_onnx

        self._punctuator = None
        if PUNCTUATE and punctuation_available(models_dir):
            try:
                self._punctuator = Punctuator(models_dir)
            except Exception:  # noqa: BLE001 - the notes go without the full stops
                pass

        name, stem, own_threads = _chosen()
        folder = models_dir / name
        self._recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(folder / "tokens.txt"),
            encoder=str(folder / f"encoder{stem}"),
            decoder=str(folder / f"decoder{stem}"),
            joiner=str(folder / f"joiner{stem}"),
            num_threads=own_threads or threads,
            sample_rate=MODEL_SAMPLE_RATE,
            decoding_method="greedy_search",
            enable_endpoint_detection=False,  # streams are begun again here, warm (StreamingTrack._new_stream)
        )
        self._lock = threading.Condition()
        self._closed = False
        self._threads: dict[StreamingTrack, threading.Thread] = {}

    def track(self) -> "StreamingTrack":
        """A new track's stream, worked on a thread of its own: two tracks are read at once, each on one
        processor thread, rather than one after the other on two (whose second thread mostly waits)."""
        track = StreamingTrack(self._recognizer, self._lock, punctuator=self._punctuator)
        thread = threading.Thread(target=self._run, args=(track,), daemon=True, name="live-notes")
        with self._lock:
            self._threads[track] = thread
        thread.start()
        return track

    def drop(self, track: "StreamingTrack") -> None:
        with self._lock:
            self._threads.pop(track, None)
            self._lock.notify_all()

    def _run(self, track: "StreamingTrack") -> None:
        try:
            while not self._closed and track in self._threads:
                if not track.work():
                    with self._lock:
                        if not self._closed and track in self._threads and not track.waiting:
                            self._lock.wait(0.5)
        except Exception:  # noqa: BLE001 - the notes go without these words; the transcript is unaffected
            pass

    def close(self, wait: float = 5.0) -> None:
        with self._lock:
            self._closed = True
            for track in self._threads:
                track.stopping = True  # the meeting's processing should not wait for sound nobody will read
            self._lock.notify_all()
            threads = list(self._threads.values())
        for thread in threads:
            thread.join(wait)


class StreamingTrack:
    """One track's stream: sound in (`feed`, from the pipe as it is read), words out, with times from the
    start of the track. In place of live.QuickNotes for the worker's tracks, whose `receive` it ignores."""

    def __init__(self, recognizer, lock: threading.Condition, behind=lambda: False, punctuator=None):
        self._recognizer = recognizer
        self._lock = lock
        self._punctuator = punctuator  # adds the sentence ends the stream leaves out (Punctuator), or None
        self.behind = behind  # says when the track's own work is behind: the stream then skips to the newest sound
        self._waiting: list[np.ndarray] = []
        self._waiting_samples = 0
        self._received = 0  # track samples received
        self._fed = 0  # track samples given to the stream (or skipped)
        self._stream = recognizer.create_stream()
        self._offset = 0.0  # where the current stream began, in track seconds
        self._done: list[Word] = []  # words of the streams already ended
        self._current: list[Word] = []  # words of the stream in progress
        self._keep_from = 0.0  # its words before this were given by the stream before it
        self._before: list[Word] = []  # that stream's last words, in the sound this one heard again
        self._recent = np.zeros(0, dtype=np.float32)  # the last WARM_SECONDS of sound
        self._levels: deque = deque(maxlen=int(GATE_FLOOR_SECONDS * 10))  # each tenth of a second's level
        self._quiet_for = 0.0
        self._unmeasured = np.zeros(0, dtype=np.float32)  # the samples since the last whole tenth of a second
        self._paused = False  # quiet: not being read (GATE)
        self._finished = False  # the stream has been told its sound is over (_finish_stream)
        self.stopping = False  # the live notes are over: what is still waiting is left (StreamingModel.close)
        self._heard_sound = False
        # The same interface as live.QuickNotes, for the tracks.
        self.own_thread = True

    def receive(self, samples: np.ndarray) -> None:
        """The worker's tracks hand on their sound; this stream has had it already, from the pipe."""

    def feed(self, samples: np.ndarray) -> None:
        with self._lock:
            self._waiting.append(samples)
            self._waiting_samples += len(samples)
            self._received += len(samples)
            self._lock.notify_all()

    @property
    def waiting(self) -> bool:
        """Whether sound has arrived that the stream has not had. Read with the lock held."""
        return bool(self._waiting)

    def work(self) -> bool:
        """Give the stream the sound that has arrived and decode what it can. False when there was none."""
        with self._lock:
            if not self._waiting:
                return False
            samples = np.concatenate(self._waiting)
            self._waiting, self._waiting_samples = [], 0
        self._fed += len(samples)
        if not self._heard_sound:
            if not samples.any():
                self._offset = self._fed / MODEL_SAMPLE_RATE  # nothing played yet: the stream starts later
                return True
            self._heard_sound = True
        if self.behind() or len(samples) / MODEL_SAMPLE_RATE > MAX_BEHIND_SECONDS:
            self._new_stream(np.zeros(0, dtype=np.float32))  # skipped: the transcript proper has these words
            return True
        self._recent = np.concatenate([self._recent, samples])[-int(WARM_SECONDS * MODEL_SAMPLE_RATE) :]
        self._measure(samples)
        if GATE and self._quiet_for >= GATE_AFTER_SECONDS:
            if not self._paused:
                self._finish_stream()
                self._done += self._current
                self._current = []
                self._paused = True
            return True
        if self._paused:
            self._paused = False
            self._new_stream(self._recent[-int(GATE_WARM_SECONDS * MODEL_SAMPLE_RATE) :])
            return True  # the warm sound ends with these samples
        self._decode(samples)
        age = self._fed / MODEL_SAMPLE_RATE - self._offset
        if (age >= RESTART_SECONDS and self._quiet_for >= RESTART_PAUSE_SECONDS) or age >= RESTART_AT_MOST_SECONDS:
            self._new_stream(self._recent)
        return True

    def _measure(self, samples: np.ndarray) -> None:
        """Note how long the track has been quiet (`_quiet_for`), these samples included."""
        samples = np.concatenate([self._unmeasured, samples])  # blocks come in all sizes
        frames = len(samples) // _FRAME
        self._unmeasured = samples[frames * _FRAME :]
        if frames == 0:
            return
        levels = np.sqrt(np.mean(samples[: frames * _FRAME].reshape(frames, _FRAME) ** 2, axis=1))
        self._levels.extend(levels.tolist())
        floor = float(np.percentile(self._levels, 20))
        loud = np.flatnonzero(levels >= max(GATE_RATIO * floor, GATE_MIN_RMS))
        if len(loud):
            self._quiet_for = (frames - 1 - loud[-1]) / 10
        else:
            self._quiet_for += frames / 10

    def _decode(self, samples: np.ndarray) -> None:
        recognizer, stream = self._recognizer, self._stream
        stream.accept_waveform(MODEL_SAMPLE_RATE, samples)
        while not self.stopping and recognizer.is_ready(stream):  # a chunk at a time: stopping waits for one
            recognizer.decode_stream(stream)
        self._current = self._kept(self._words(recognizer.get_result_all(stream)))

    def _finish_stream(self) -> None:
        """Have the stream read the sound it still holds, less than a chunk, for the words in it. Once."""
        if self._finished or self.stopping:
            return
        self._finished = True
        recognizer, stream = self._recognizer, self._stream
        stream.accept_waveform(MODEL_SAMPLE_RATE, np.zeros(int(TAIL_SECONDS * MODEL_SAMPLE_RATE), dtype=np.float32))
        stream.input_finished()
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        self._current = self._kept(self._words(recognizer.get_result_all(stream)))

    def _new_stream(self, warm: np.ndarray) -> None:
        """Begin a stream again from here, first given `warm`, the sound just before, whose words the stream
        before has already given. Begun cold, with no sound before, a stream loses its first word or two."""
        self._finish_stream()
        self._done += self._current
        self._current = []
        self._stream = self._recognizer.create_stream()
        self._finished = False
        self._offset = (self._fed - len(warm)) / MODEL_SAMPLE_RATE
        # The new stream's words count from where the old one's ended, not from here: a model can hold its
        # newest words back two seconds and more, and the old stream may end without giving them.
        self._before = [w for w in self._done[-OVERLAP_WORDS:] if w.end >= self._offset - 0.5]
        self._keep_from = max(self._offset, self._before[-1].end - 0.04) if self._before else self._offset
        if len(warm):
            self._decode(warm)

    def _kept(self, words: list[Word]) -> list[Word]:
        """The stream's words from where the stream before it left off.

        Both streams heard the last seconds before this one began. Where this one's first words repeat the
        end of what that one gave, they are told by the words themselves: a word's time is when the model
        gave it, which can differ by a second between two streams. Otherwise, by the time."""
        before = self._before
        if not before:
            return words
        old = [_plain(w.text) for w in before]
        new = [_plain(w.text) for w in words[: len(before) + OVERLAP_WORDS]]
        for drop in (0, 1):  # the old stream's very last word can be one it got wrong as its sound ran out
            ending = old[: len(old) - drop]
            for size in range(len(ending), 0, -1):
                for at in range(len(new) - size + 1):
                    if new[at : at + size] != ending[-size:]:
                        continue
                    if size > 1 or abs(words[at].start - before[len(ending) - 1].start) < 1.0:  # one word: nearby
                        return words[at + size :]
        return [w for w in words if w.start >= self._keep_from]

    def _words(self, result) -> list[Word]:
        words: list[Word] = []
        for token, stamp in zip(result.tokens, result.timestamps):
            at = self._offset + float(stamp)
            if token.startswith((" ", "▁")) or not words:
                # A new word; the token may be the space alone, the word's letters coming in the next ones.
                words.append(Word(token.replace("▁", " ").strip(), at, at + 0.08))
                continue
            words[-1].text += token
            words[-1].end = at + 0.08
        return [word for word in words if word.text]

    def close(self, wait: float = 0.0) -> None:  # the model's thread is closed with the model
        pass

    @property
    def heard_seconds(self) -> float:
        """How far into the track the stream has read, words or not (skipped sound included)."""
        return self._fed / MODEL_SAMPLE_RATE

    def words_from(self, seconds: float) -> list[Word]:
        """The words said from `seconds` on, as fresh copies, with the sentence ends the stream left out."""
        words = self._done + self._current
        chosen = [Word(w.text, w.start, w.end, w.conf) for w in words if (w.start + w.end) / 2 >= seconds]
        if self._punctuator is not None and chosen:
            try:
                self._end_sentences(chosen, words)
            except Exception:  # noqa: BLE001 - the words go as the stream gave them
                self._punctuator = None
        return chosen

    def _end_sentences(self, chosen: list[Word], words: list[Word]) -> None:
        """Add the punctuation model's sentence ends to `chosen`, the last of the stream's `words`, where
        they have no mark, and a capital to the word after a sentence end."""
        earlier = len(words) - len(chosen)
        back = 1 if earlier else 0  # the word before them too, to know whether it ended a sentence
        ends = self._punctuator.ends([word.text for word in words], earlier - back)
        if self._quiet_for < PUNCT_QUIET_SECONDS:
            # The model ends whatever it is given with a full stop. The newest word gets one only once
            # nothing has followed it for a moment: otherwise it would come and go with every word.
            ends[-1] = ""
        ended = False
        if back:
            before = words[earlier - 1].text
            ended = before.endswith(_ENDS) or bool(ends[0] and before[-1:].isalnum())
            ends = ends[1:]
        for word, end in zip(chosen, ends):
            if end and word.text[-1:].isalnum():
                word.text += end
            if ended and word.text[:1].islower():
                word.text = word.text[:1].upper() + word.text[1:]
            ended = word.text.endswith(_ENDS)
