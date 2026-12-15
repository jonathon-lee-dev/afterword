"""The recorder: two sources, two FLAC files, one timeline (plan.md section 6, F1 and F3).

Each source's callback only hands its frames to a queue. A writer thread per
track mixes them down to mono and appends them to a FLAC file at the device's
own sample rate. Nothing is resampled and no model runs in this process while
recording: a separate program may start on the processing meanwhile, fed by
live_feed.py, and the recording does not depend on it.

A watcher looks out for a microphone that stops sending sound part way through
(unplugged, a Bluetooth headset switching over, the laptop waking from sleep):
it says so through errors() and opens the device once more.
"""

import ctypes
import math
import queue
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import soundfile as sf

from app.pipeline.audio import STORED_SUBTYPE  # the live worker's copy of a track relies on it
from app.store.paths import MEETING_JSON, TRACK_FILES

from . import CaptureError, Source

# A track is behind the clock when it is missing more than this much sound. The
# gap is then filled with silence, so both files stay on one timeline. Windows
# delivers no computer sound at all while nothing is playing.
GAP_TOLERANCE_SECONDS = 0.2

# Sound that arrives behind the clock is held this long before silence goes in front of it. A device
# that was held up (a busy computer) hands over what it kept back all at once, and when that makes up
# the gap no sound was lost, so none is added: silence there would shift the rest of the track. Only
# what such a burst does not make up is silence. The clock alone cannot tell the two apart.
LATE_BURST_SECONDS = 1.0

# With no data for this long, silence is written without waiting for sound to resume...
IDLE_FILL_AFTER_SECONDS = 2.0
# ...up to this far behind the clock, leaving room for a buffer still on its way.
IDLE_FILL_MARGIN_SECONDS = 1.0

FLUSH_EVERY_SECONDS = 5.0

# A device that sends sound all the time, silence included (the microphone: a source with `steady` set),
# and has sent nothing for this long has stopped. It is reported, and opened again once.
STALLED_SECONDS = 5.0
WATCH_EVERY_SECONDS = 0.5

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
        self._last_arrival = 0.0  # clock time, from the start, of the last sound the device sent
        # Sound that arrived behind the clock, held for LATE_BURST_SECONDS to see whether more follows at once.
        self._held: list[np.ndarray] = []
        self._held_frames = 0
        self._held_since = 0.0
        self._least_gap = 0  # the least the file was behind while the sound was held: what was really lost
        self._lock = threading.Lock()

    def push(self, frames: np.ndarray) -> None:
        """Called from the sound system's thread. Once writing has failed nothing more is queued, so the
        sound of a long meeting does not pile up in memory with nothing left to write it."""
        if self.error is None and not self._finishing:
            arrival = self._clock() - self._zero
            self._last_arrival = arrival
            self._queue.put((arrival, frames))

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

    def quiet_seconds(self) -> float:
        """How long it is since the device last sent any sound, silent or not."""
        return max(self._clock() - self._zero - self._last_arrival, 0.0)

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
                    self._release_held()
                    self._write_silence(round(arrival * self.sample_rate) - self._frames)
                    break
                self._take(arrival, frames if frames.ndim == 1 else frames.mean(axis=1))
                if self._clock() - last_flush >= FLUSH_EVERY_SECONDS:
                    self._file.flush()
                    last_flush = self._clock()
        except Exception as error:  # the UI reports it; the other track keeps recording
            self.error = str(error)
        finally:
            self._file.close()

    def _take(self, arrival: float, mono: np.ndarray) -> None:
        """Write a chunk where it belongs on the timeline, or hold it while it is not yet clear whether
        sound was lost in front of it (LATE_BURST_SECONDS)."""
        peak = float(np.abs(mono).max()) if len(mono) else 0.0
        with self._lock:
            self._peak = max(self._peak, peak)
        if self._held and arrival - self._held_since >= LATE_BURST_SECONDS:
            self._release_held()
        gap = silence_needed(self._frames + self._held_frames, len(mono), arrival, self.sample_rate)
        if not gap and not self._held:
            self._write(mono)
            return
        if not self._held:
            self._held_since, self._least_gap = arrival, gap
        self._held.append(mono)
        self._held_frames += len(mono)
        self._least_gap = min(self._least_gap, gap)
        if not gap:
            self._release_held()  # the held-up sound has caught up with the clock: nothing was lost

    def _release_held(self) -> None:
        """Write the held sound, after the silence the device really did not deliver."""
        if not self._held:
            return
        self._write_silence(self._least_gap)
        held, self._held, self._held_frames = self._held, [], 0
        for mono in held:
            self._write(mono)

    def _write(self, mono: np.ndarray) -> None:
        self._file.write(mono)
        self._frames += len(mono)
        self._pass_on(mono)
        if mono.any():
            with self._lock:
                self._last_sound = self.seconds_written

    def _fill_while_idle(self) -> None:
        if self._held:
            if self._clock() - self._zero - self._held_since >= LATE_BURST_SECONDS:
                self._release_held()
                self._file.flush()
            return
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

    def __init__(self, folder: Path, mic: Source, system: Source | None, live=None, clock: Callable[[], float] = time.monotonic):
        """`live` is a LiveFeed (live_feed.py) to hand the sound to as it is recorded, or None."""
        self.folder = Path(folder)
        self._sources: dict[str, Source] = {"mic": mic}
        if system is not None:
            self._sources["system"] = system
        self._live = live
        self._clock = clock
        self._writers: dict[str, TrackWriter] = {}
        self._stop_errors: dict[str, str] = {}  # a device that would not stop cleanly
        self._stalled: dict[str, str] = {}  # a device that stopped sending sound (check_sources)
        self._reopened: set[str] = set()
        self._started: float | None = None
        self._awake = _KeepAwake()
        self._watch_lock = threading.Lock()  # held while the watcher looks at the devices, and opens one again
        self._stalled_lock = threading.Lock()  # held only to change or read _stalled, so errors() never waits long
        self._stopping = threading.Event()
        self._watcher: threading.Thread | None = None

    @property
    def devices(self) -> dict[str, str]:
        return {name: source.device_name for name, source in self._sources.items()}

    def start(self) -> None:
        """Start both tracks from one clock reading. Raises CaptureError if a device will not open, or
        a file cannot be made; whatever had started is stopped again first, so nothing goes on recording,
        and a folder made for this recording is removed again, so no meeting is left half made.

        A folder that already holds a meeting is never recorded into: its recording would be lost."""
        if any((self.folder / name).exists() for name in (*TRACK_FILES.values(), MEETING_JSON)):
            raise CaptureError(f"A meeting has already been recorded in {self.folder}. Try again.")
        fresh = not self.folder.exists() or not any(self.folder.iterdir())
        self.folder.mkdir(parents=True, exist_ok=True)
        if self._live is not None and not self._live.start({n: s.sample_rate for n, s in self._sources.items()}):
            self._live = None
        self._started = self._clock()
        try:
            for name, source in self._sources.items():
                tap = self._live.tap(name) if self._live is not None else None
                writer = TrackWriter(self.folder / TRACK_FILES[name], source.sample_rate, self._started, self._clock, tap)
                self._writers[name] = writer
                writer.start()
                source.start(writer.push)
        except Exception as error:
            self.stop()
            if self._live is not None:
                # Nothing was recorded, so there is nothing for it to finish. It is stopped and waited
                # for, as it has a file open in the folder.
                self._live.kill()
                self._live.wait()
                self._live = None
            if fresh:
                shutil.rmtree(self.folder, ignore_errors=True)
            if isinstance(error, CaptureError):
                raise
            raise CaptureError(f"Recording could not start: {error}") from error
        self._awake.start()
        self._watcher = threading.Thread(target=self._watch, daemon=True, name="recorder-watch")
        self._watcher.start()

    def stop(self) -> float:
        """Stop recording and close the files. Returns the length of the recording in seconds.

        Every device is told to stop and every file is closed even if one device fails to stop (one
        unplugged mid-meeting, say): that failure is reported in errors(), never left recording."""
        self._stopping.set()
        if self._watcher is not None and self._watcher is not threading.current_thread():
            self._watcher.join(timeout=5.0)
        self._awake.stop()
        with self._watch_lock:  # not while the watcher is opening a device again
            for name, source in self._sources.items():
                try:
                    source.stop()
                except Exception as error:  # noqa: BLE001 - the files must still be closed
                    self._stop_errors[name] = f"the device did not stop cleanly ({error})"
        stopped = self._clock()  # one reading for every track, so they all end at the same moment
        for writer in self._writers.values():
            writer.finish(at=stopped)
        if self._live is not None:
            self._live.recording_stopped()
        return self.elapsed()

    def _watch(self) -> None:
        while not self._stopping.wait(WATCH_EVERY_SECONDS):
            self.check_sources()

    def check_sources(self) -> None:
        """Look for a device that has stopped sending sound while recording (unplugged, a Bluetooth headset
        switching over, the laptop waking from sleep): its stream simply stops calling back, and the track
        would be padded with silence for the rest of the meeting without a word. It is reported in errors()
        and opened once more on the same device; the report goes when sound comes again.

        Only a device that sends sound all the time, silence included, is watched (a source with `steady`
        set): Windows sends no computer sound at all while nothing plays. The watcher thread calls this."""
        with self._watch_lock:
            if self._stopping.is_set():
                return
            for name, source in self._sources.items():
                writer = self._writers.get(name)
                follow = getattr(source, "follow_default", None)
                if follow is not None and writer is not None and not writer.error:
                    # The computer sound moves with Windows' default output device when that changes part
                    # way through (a headset put on mid-call): system_win.SystemSource.follow_default.
                    try:
                        if follow():
                            self._report_stalled(name, None)
                    except Exception as error:  # noqa: BLE001 - reported, and the other track records on
                        self._report_stalled(name, f"the sound moved to another output device, which could not be recorded ({error})")
                if writer is None or writer.error or not getattr(source, "steady", False):
                    continue
                if writer.quiet_seconds() < STALLED_SECONDS:
                    self._report_stalled(name, None)  # sound again
                    continue
                if name in self._stalled:
                    continue
                stalled = (
                    f'no sound has come from "{source.device_name}" for {STALLED_SECONDS:.0f} seconds: '
                    "it may have been unplugged or disconnected"
                )
                self._report_stalled(name, stalled)
                if name in self._reopened:
                    continue
                self._reopened.add(name)
                try:
                    source.stop()
                except Exception:  # noqa: BLE001 - gone already; opening it again is what counts
                    pass
                try:
                    source.start(writer.push)
                except Exception as error:  # noqa: BLE001 - reported, and the other track records on
                    self._report_stalled(name, f"{stalled}, and it could not be opened again ({error})")

    def _report_stalled(self, track: str, problem: str | None) -> None:
        with self._stalled_lock:
            if problem is None:
                self._stalled.pop(track, None)
            else:
                self._stalled[track] = problem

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
        return 0.0 if self._started is None else self._clock() - self._started

    def levels(self) -> dict[str, float]:
        """Peak level of each track in dBFS since the last call."""
        return {name: writer.level_dbfs() for name, writer in self._writers.items()}

    def silent_seconds(self, track: str) -> float:
        writer = self._writers.get(track)
        return writer.silent_seconds() if writer else 0.0

    def errors(self) -> dict[str, str]:
        with self._stalled_lock:
            found = dict(self._stalled)
        found.update(self._stop_errors)
        found.update({name: writer.error for name, writer in self._writers.items() if writer.error})
        return found


class _ReasonContext(ctypes.Structure):
    """Windows' REASON_CONTEXT holding a plain reason, which `powercfg /requests` shows."""

    _fields_ = [("Version", ctypes.c_ulong), ("Flags", ctypes.c_ulong), ("SimpleReasonString", ctypes.c_wchar_p)]


class _KeepAwake:
    """Stops the laptop sleeping during a recording (F1). The screen may still turn off.

    On Windows a power request, as media players make, asking for the system and for this program to keep
    running: the older SetThreadExecutionState may not keep a laptop with Modern Standby from going into
    its low-power idle. Where a request cannot be made, the older call is used. `kernel32` is for tests."""

    _ES_CONTINUOUS = 0x80000000
    _ES_SYSTEM_REQUIRED = 0x00000001
    _SYSTEM_REQUIRED, _EXECUTION_REQUIRED = 1, 3  # POWER_REQUEST_TYPE; the second is Windows 8 and later
    _SIMPLE_STRING = 0x1  # POWER_REQUEST_CONTEXT_SIMPLE_STRING
    REASON = "Afterword is recording a meeting"

    def __init__(self, kernel32=None):
        self._process = None
        self._kernel32 = kernel32
        self._request = None
        self._kinds: list[int] = []
        self._reason = None  # kept while the request is, as Windows reads its text then
        self._fallback = False

    def start(self) -> None:
        if self._kernel32 is not None or sys.platform == "win32":
            try:
                self._start_windows()
            except (OSError, AttributeError):
                pass  # the recording matters more than staying awake
        elif sys.platform == "darwin":
            self._process = subprocess.Popen(["caffeinate", "-i"])

    def stop(self) -> None:
        if self._kernel32 is not None or sys.platform == "win32":
            try:
                self._stop_windows()
            except (OSError, AttributeError):
                pass
        elif self._process is not None:
            self._process.terminate()
            self._process = None

    def _windows(self):
        if self._kernel32 is None:
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # our own, so the types set here affect nobody else
            kernel32.PowerCreateRequest.restype = wintypes.HANDLE
            kernel32.PowerCreateRequest.argtypes = [ctypes.POINTER(_ReasonContext)]
            kernel32.PowerSetRequest.restype = wintypes.BOOL
            kernel32.PowerSetRequest.argtypes = [wintypes.HANDLE, ctypes.c_int]
            kernel32.PowerClearRequest.restype = wintypes.BOOL
            kernel32.PowerClearRequest.argtypes = [wintypes.HANDLE, ctypes.c_int]
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.SetThreadExecutionState.restype = ctypes.c_uint32
            kernel32.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
            self._kernel32 = kernel32
        return self._kernel32

    def _start_windows(self) -> None:
        kernel32 = self._windows()
        if self._request is not None or self._fallback:
            return
        reason = _ReasonContext(0, self._SIMPLE_STRING, self.REASON)
        request = kernel32.PowerCreateRequest(ctypes.byref(reason))
        if request and request != ctypes.c_void_p(-1).value:  # INVALID_HANDLE_VALUE
            kinds = [kind for kind in (self._SYSTEM_REQUIRED, self._EXECUTION_REQUIRED) if kernel32.PowerSetRequest(request, kind)]
            if kinds:
                self._request, self._kinds, self._reason = request, kinds, reason
                return
            kernel32.CloseHandle(request)
        kernel32.SetThreadExecutionState(self._ES_CONTINUOUS | self._ES_SYSTEM_REQUIRED)
        self._fallback = True

    def _stop_windows(self) -> None:
        if self._request is None and not self._fallback:
            return
        kernel32 = self._windows()
        if self._request is not None:
            for kind in self._kinds:
                kernel32.PowerClearRequest(self._request, kind)
            kernel32.CloseHandle(self._request)
            self._request, self._kinds, self._reason = None, [], None
        if self._fallback:
            kernel32.SetThreadExecutionState(self._ES_CONTINUOUS)
            self._fallback = False
