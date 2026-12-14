"""The recorder: two sources, two FLAC files, one timeline (plan.md section 6, F1 and F3).

Each source's callback only hands its frames to a queue. A writer thread per
track mixes them down to mono and appends them to a FLAC file at the device's
own sample rate. Nothing is resampled and no model runs in this process while
recording: a separate program may start on the processing meanwhile, fed by
live_feed.py, and the recording does not depend on it.
"""

import math
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import soundfile as sf

from app.pipeline.audio import STORED_SUBTYPE  # the live worker's copy of a track relies on it
from app.store.paths import TRACK_FILES

from . import CaptureError, Source

# A track is behind the clock when it is missing more than this much sound. The
# gap is then filled with silence, so both files stay on one timeline. Windows
# delivers no computer sound at all while nothing is playing.
GAP_TOLERANCE_SECONDS = 0.2

# With no data for this long, silence is written without waiting for sound to resume...
IDLE_FILL_AFTER_SECONDS = 2.0
# ...up to this far behind the clock, leaving room for a buffer still on its way.
IDLE_FILL_MARGIN_SECONDS = 1.0

FLUSH_EVERY_SECONDS = 5.0

_SILENCE_FLOOR_DBFS = -120.0


def silence_needed(frames_written: int, chunk_frames: int, arrival_seconds: float, sample_rate: int) -> int:
    """How many frames of silence to write before a chunk that arrived at `arrival_seconds`.

    The chunk's last frame was captured about when it arrived, so it should start
    at `arrival * rate - chunk_frames`. If the file is further behind than the
    tolerance, the difference is silence the device never delivered.
    """
    gap = round(arrival_seconds * sample_rate) - chunk_frames - frames_written
    return gap if gap > GAP_TOLERANCE_SECONDS * sample_rate else 0


class TrackWriter(threading.Thread):
    """Writes one track to disk and keeps it level with the shared clock."""

    def __init__(
        self,
        path: Path,
        sample_rate: int,
        started: float,
        clock: Callable[[], float] = time.monotonic,
        tap: Callable[[np.ndarray], None] | None = None,
    ):
        """`tap` is called with every block written to the file, silence included, in order:
        the sound exactly as the file holds it (live_feed.py listens here)."""
        super().__init__(daemon=True, name=f"writer-{path.stem}")
        self.path = path
        self.sample_rate = sample_rate
        self.error: str | None = None
        self._finishing = False
        self._tap = tap
        self._zero = started
        self._clock = clock
        self._queue: queue.Queue = queue.Queue()
        self._file = sf.SoundFile(str(path), "w", samplerate=sample_rate, channels=1, format="FLAC", subtype=STORED_SUBTYPE)
        self._frames = 0
        self._peak = 0.0
        self._last_sound = 0.0  # track time of the last frame that was not silent
        self._lock = threading.Lock()

    def push(self, frames: np.ndarray) -> None:
        """Called from the sound system's thread. Once writing has failed nothing more is queued, so the
        sound of a long meeting does not pile up in memory with nothing left to write it."""
        if self.error is None and not self._finishing:
            self._queue.put((self._clock() - self._zero, frames))

    def finish(self, at: float | None = None) -> None:
        """Stop after everything queued is written, padded to the moment of this call (or to the clock
        reading `at`, so several tracks end together). Sound pushed after this (from a device that would
        not stop) is let go."""
        self._finishing = True
        self._queue.put(((self._clock() if at is None else at) - self._zero, None))
        self.join()

    def level_dbfs(self) -> float:
        """The loudest sample since the last call, for the level meter."""
        with self._lock:
            peak, self._peak = self._peak, 0.0
        return 20 * math.log10(peak) if peak > 0 else _SILENCE_FLOOR_DBFS

    def silent_seconds(self) -> float:
        """How long the track has held nothing but zeros."""
        with self._lock:
            return max(self._clock() - self._zero - self._last_sound, 0.0)

    @property
    def seconds_written(self) -> float:
        return self._frames / self.sample_rate

    def run(self) -> None:
        last_flush = self._clock()
        try:
            while True:
                try:
                    arrival, frames = self._queue.get(timeout=0.5)
                except queue.Empty:
                    self._fill_while_idle()
                    continue
                if frames is None:
                    self._write_silence(round(arrival * self.sample_rate) - self._frames)
                    break
                mono = frames if frames.ndim == 1 else frames.mean(axis=1)
                self._write_silence(silence_needed(self._frames, len(mono), arrival, self.sample_rate))
                self._file.write(mono)
                self._frames += len(mono)
                self._pass_on(mono)
                peak = float(np.abs(mono).max()) if len(mono) else 0.0
                with self._lock:
                    self._peak = max(self._peak, peak)
                    if peak > 0:
                        self._last_sound = self.seconds_written
                if self._clock() - last_flush >= FLUSH_EVERY_SECONDS:
                    self._file.flush()
                    last_flush = self._clock()
        except Exception as error:  # the UI reports it; the other track keeps recording
            self.error = str(error)
        finally:
            self._file.close()

    def _fill_while_idle(self) -> None:
        behind = self._clock() - self._zero - self.seconds_written
        if behind > IDLE_FILL_AFTER_SECONDS:
            self._write_silence(round((behind - IDLE_FILL_MARGIN_SECONDS) * self.sample_rate))
            self._file.flush()

    def _write_silence(self, frames: int) -> None:
        while frames > 0:
            block = min(frames, self.sample_rate)
            silence = np.zeros(block, dtype=np.float32)
            self._file.write(silence)
            self._frames += block
            self._pass_on(silence)
            frames -= block

    def _pass_on(self, mono: np.ndarray) -> None:
        if self._tap is None:
            return
        try:
            self._tap(mono)
        except Exception:  # a listener's trouble must never reach the recording
            self._tap = None


class Recorder:
    """Records the microphone and, when available, the computer sound into a meeting folder."""

    def __init__(self, folder: Path, mic: Source, system: Source | None, live=None):
        """`live` is a LiveFeed (live_feed.py) to hand the sound to as it is recorded, or None."""
        self.folder = Path(folder)
        self._sources: dict[str, Source] = {"mic": mic}
        if system is not None:
            self._sources["system"] = system
        self._live = live
        self._writers: dict[str, TrackWriter] = {}
        self._stop_errors: dict[str, str] = {}  # a device that would not stop cleanly
        self._started: float | None = None
        self._awake = _KeepAwake()

    @property
    def devices(self) -> dict[str, str]:
        return {name: source.device_name for name, source in self._sources.items()}

    def start(self) -> None:
        """Start both tracks from one clock reading. Raises CaptureError if a device will not open, or
        a file cannot be made; whatever had started is stopped again first, so nothing goes on recording."""
        self.folder.mkdir(parents=True, exist_ok=True)
        if self._live is not None and not self._live.start({n: s.sample_rate for n, s in self._sources.items()}):
            self._live = None
        self._started = time.monotonic()
        try:
            for name, source in self._sources.items():
                tap = self._live.tap(name) if self._live is not None else None
                writer = TrackWriter(self.folder / TRACK_FILES[name], source.sample_rate, self._started, tap=tap)
                self._writers[name] = writer
                writer.start()
                source.start(writer.push)
        except Exception as error:
            self.stop()
            if self._live is not None:
                self._live.close()  # nothing was recorded, so there is nothing for it to finish
                self._live = None
            if isinstance(error, CaptureError):
                raise
            raise CaptureError(f"Recording could not start: {error}") from error
        self._awake.start()

    def stop(self) -> float:
        """Stop recording and close the files. Returns the length of the recording in seconds.

        Every device is told to stop and every file is closed even if one device fails to stop (one
        unplugged mid-meeting, say): that failure is reported in errors(), never left recording."""
        self._awake.stop()
        for name, source in self._sources.items():
            try:
                source.stop()
            except Exception as error:  # noqa: BLE001 - the files must still be closed
                self._stop_errors[name] = f"the device did not stop cleanly ({error})"
        stopped = time.monotonic()  # one reading for every track, so they all end at the same moment
        for writer in self._writers.values():
            writer.finish(at=stopped)
        if self._live is not None:
            self._live.recording_stopped()
        return self.elapsed()

    @property
    def live(self):
        """The live worker (a LiveFeed) working on this recording, or None: none was asked for, it could
        not start, or it has been handed over. To look at only; `hand_over_live` gives it away."""
        return self._live

    def hand_over_live(self):
        """The live worker (a LiveFeed), still running, for whoever will ask it to finish the meeting.
        None if there is none. Call after `stop`; the caller must finish it or close it."""
        live, self._live = self._live, None
        return live

    def finish_live(self) -> None:
        """Let the live worker go, and wait, briefly, for it to save what it found. For after `stop`,
        when it is not to be handed over."""
        if self._live is not None:
            self._live.close()
            self._live.wait()
            self._live = None

    def elapsed(self) -> float:
        return 0.0 if self._started is None else time.monotonic() - self._started

    def levels(self) -> dict[str, float]:
        """Peak level of each track in dBFS since the last call."""
        return {name: writer.level_dbfs() for name, writer in self._writers.items()}

    def silent_seconds(self, track: str) -> float:
        writer = self._writers.get(track)
        return writer.silent_seconds() if writer else 0.0

    def errors(self) -> dict[str, str]:
        found = dict(self._stop_errors)
        found.update({name: writer.error for name, writer in self._writers.items() if writer.error})
        return found


class _KeepAwake:
    """Stops the laptop sleeping during a recording (F1). The screen may still turn off."""

    _ES_CONTINUOUS = 0x80000000
    _ES_SYSTEM_REQUIRED = 0x00000001

    def __init__(self):
        self._process = None

    def start(self) -> None:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetThreadExecutionState(self._ES_CONTINUOUS | self._ES_SYSTEM_REQUIRED)
        elif sys.platform == "darwin":
            self._process = subprocess.Popen(["caffeinate", "-i"])

    def stop(self) -> None:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetThreadExecutionState(self._ES_CONTINUOUS)
        elif self._process is not None:
            self._process.terminate()
            self._process = None
