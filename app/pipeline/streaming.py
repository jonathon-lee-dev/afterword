"""Speech to text that keeps up with the sound, for the live notes alone.

A streaming (cache-aware) model reads each slice of sound once, as it arrives, and never takes back a
word it has given: a word shows a fraction of a second after it is said, for about the work the
quick draft's pieces cost (benchmarks, solution streaming-live-notes). The transcript proper is still
made by the pipeline's own engine from longer pieces; these words only fill the live notes until it
reaches them, as the quick draft's did (live.QuickNotes), and are never saved as work.

The model is NVIDIA's Nemotron Speech Streaming (English, 0.6B, 8-bit), as sherpa-onnx exports it,
in models/STREAMING_DIR. Without it, or without sherpa-onnx, the live notes use the quick draft.
"""

import threading
from pathlib import Path

import numpy as np

from .audio import MODEL_SAMPLE_RATE
from .types import Word

STREAMING_DIR = "nemotron-speech-streaming-en-0.6b-560ms-int8"

# A stream is begun again in the first pause of this long once it has heard this much, so its words stay
# few, given the last few seconds of sound again first. One stream for a whole meeting gave the fewest
# wrong words, but its punctuation fades; one begun again cold at every pause lost its first word or two.
RESTART_SECONDS = 60.0
RESTART_PAUSE_SECONDS = 1.0
WARM_SECONDS = 4.0

# Sound this far behind (a slow or busy computer) is skipped: those words show later, from the transcript.
MAX_BEHIND_SECONDS = 20.0

_FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")


def available(models_dir: Path) -> bool:
    folder = models_dir / STREAMING_DIR
    if not all((folder / name).is_file() for name in _FILES):
        return False
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError:
        return False
    return True


class StreamingModel:
    """One recognizer, shared by every track's StreamingTrack; its work is done on one thread of its own."""

    def __init__(self, models_dir: Path, threads: int):
        import sherpa_onnx

        folder = models_dir / STREAMING_DIR
        self._recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(folder / "tokens.txt"),
            encoder=str(folder / "encoder.int8.onnx"),
            decoder=str(folder / "decoder.int8.onnx"),
            joiner=str(folder / "joiner.int8.onnx"),
            num_threads=threads,
            sample_rate=MODEL_SAMPLE_RATE,
            decoding_method="greedy_search",
            enable_endpoint_detection=False,  # streams are begun again here, warm (StreamingTrack._new_stream)
        )
        self._tracks: list[StreamingTrack] = []
        self._lock = threading.Condition()
        self._closed = False
        self._thread = threading.Thread(target=self._run, daemon=True, name="live-notes")
        self._thread.start()

    def track(self) -> "StreamingTrack":
        track = StreamingTrack(self._recognizer, self._lock)
        with self._lock:
            self._tracks.append(track)
        return track

    def drop(self, track: "StreamingTrack") -> None:
        with self._lock:
            self._tracks.remove(track)

    def _run(self) -> None:
        try:
            while not self._closed:
                worked = False
                for track in list(self._tracks):
                    worked = track.work() or worked
                if not worked:
                    with self._lock:
                        if not self._closed:
                            self._lock.wait(0.5)
        except Exception:  # noqa: BLE001 - the notes go without these words; the transcript is unaffected
            pass

    def close(self, wait: float = 5.0) -> None:
        with self._lock:
            self._closed = True
            self._lock.notify_all()
        self._thread.join(wait)


class StreamingTrack:
    """One track's stream: sound in (`feed`, from the pipe as it is read), words out, with times from the
    start of the track. In place of live.QuickNotes for the worker's tracks, whose `receive` it ignores."""

    def __init__(self, recognizer, lock: threading.Condition, behind=lambda: False):
        self._recognizer = recognizer
        self._lock = lock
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
        self._recent = np.zeros(0, dtype=np.float32)  # the last WARM_SECONDS of sound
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
        self._decode(samples)
        heard_to = self._fed / MODEL_SAMPLE_RATE
        last = self._current[-1].end if self._current else self._offset
        if heard_to - self._offset >= RESTART_SECONDS and heard_to - last >= RESTART_PAUSE_SECONDS:
            self._new_stream(self._recent)
        return True

    def _decode(self, samples: np.ndarray) -> None:
        recognizer, stream = self._recognizer, self._stream
        stream.accept_waveform(MODEL_SAMPLE_RATE, samples)
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        self._current = [w for w in self._words(recognizer.get_result_all(stream)) if w.start >= self._keep_from]

    def _new_stream(self, warm: np.ndarray) -> None:
        """Begin a stream again from here, first given `warm`, the sound just before, whose words the stream
        before has already given. Begun cold, with no sound before, a stream loses its first word or two."""
        self._done += self._current
        self._current = []
        self._stream = self._recognizer.create_stream()
        self._offset = (self._fed - len(warm)) / MODEL_SAMPLE_RATE
        self._keep_from = self._fed / MODEL_SAMPLE_RATE - 0.1
        if len(warm):
            self._decode(warm)

    def _words(self, result) -> list[Word]:
        words: list[Word] = []
        for token, stamp in zip(result.tokens, result.timestamps):
            at = self._offset + float(stamp)
            if token.startswith((" ", "▁")) or not words:
                text = token.replace("▁", " ").strip()
                if text:
                    words.append(Word(text, at, at + 0.08))
                continue
            words[-1].text += token
            words[-1].end = at + 0.08
        return words

    def close(self, wait: float = 0.0) -> None:  # the model's thread is closed with the model
        pass

    def words_from(self, seconds: float) -> list[Word]:
        """The words said from `seconds` on, as fresh copies."""
        words = self._done + self._current
        return [Word(w.text, w.start, w.end, w.conf) for w in words if (w.start + w.end) / 2 >= seconds]
