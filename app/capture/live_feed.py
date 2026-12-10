"""Hands the recording to the live worker while it is being made (app/pipeline/live.py).

The worker is a separate program, started when recording starts. Each track
writer passes on the sound it writes to disk (`tap`), and a thread of its own
writes that to the worker's pipe, so recording never waits for the worker.

Nothing here can stop a recording. If the worker cannot start, falls far behind
or dies, the sound simply stops being sent, and the meeting is processed after
it ends, as it would be without this.
"""

import os
import queue
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import numpy as np

from app.pipeline import live_wire
from app.store.paths import LIVE_DIR, MODELS_DIR, PARAKEET_DIR, REPO_ROOT, SILERO_VAD_DIR

# "1" or "0" in the settings table; on unless switched off.
LIVE_SETTING = "live_processing"

WORKER_LOG = "worker.log"

# Blocks allowed to wait for the worker to read them: about three minutes of
# both tracks. Beyond that the worker is taken to be stuck and is left alone.
_MAX_WAITING_BLOCKS = 40_000

# After the recording stops, the worker has this long to save and exit. It saves
# every few seconds as it goes, so one that is stopped at this point loses little.
STOP_SECONDS = 8.0


def models_ready(models_dir: Path = MODELS_DIR) -> bool:
    """The worker needs the speech model. Without the Nemotron model it still transcribes one-speaker tracks."""
    return (models_dir / PARAKEET_DIR).is_dir() and (models_dir / SILERO_VAD_DIR).is_dir()


class LiveFeed:
    def __init__(
        self,
        folder: Path,
        mode: str,
        python: str | None = None,
        models_dir: Path = MODELS_DIR,
        engine: str = "parakeet",
        diarizer: str = "auto",
        voiceprints: bool = True,
    ):
        self._folder = Path(folder)
        self._mode = mode
        self._python = python or sys.executable
        self._models_dir = models_dir
        self._engine = engine
        self._diarizer = diarizer
        self._voiceprints = voiceprints
        self._names: list[str] = []
        self._process: subprocess.Popen | None = None
        self._queue: queue.Queue = queue.Queue(maxsize=_MAX_WAITING_BLOCKS)
        self._thread: threading.Thread | None = None
        self._stopped = False  # no more sound is accepted: closed, or the worker was given up on
        self._closed = False

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self, rates: dict[str, int]) -> bool:
        """Start the worker for tracks with these sample rates. Returns False if it could not be started."""
        self._names = list(rates)
        command = self._command(rates)
        try:
            log_dir = self._folder / LIVE_DIR
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / WORKER_LOG, "wb") as log:
                self._process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    bufsize=0,
                    cwd=str(REPO_ROOT),
                    env={**os.environ, "PYTHONUTF8": "1"},
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        except OSError:
            self._process, self._stopped = None, True
            return False
        self._thread = threading.Thread(target=self._write, daemon=True, name="live-feed")
        self._thread.start()
        return True

    def _command(self, rates: dict[str, int]) -> list[str]:
        command = [self._python, "-m", "app.pipeline.live", str(self._folder), "--mode", self._mode]
        for name, rate in rates.items():
            command += ["--track", f"{name}={rate}"]
        command += ["--models", str(self._models_dir), "--engine", self._engine, "--diarizer", self._diarizer]
        return command if self._voiceprints else command + ["--no-voiceprints"]

    def tap(self, track: str) -> Callable[[np.ndarray], None]:
        """A function for the track's writer to call with each block of sound it writes."""
        index = self._names.index(track)

        def push(frames: np.ndarray) -> None:
            if self._stopped:
                return
            try:
                self._queue.put_nowait((index, np.array(frames, dtype=np.float32)))
            except queue.Full:
                self._stopped = True  # the worker is not reading; the pipeline does the work afterwards

        return push

    def _write(self) -> None:
        pipe = self._process.stdin
        try:
            while True:
                block = self._queue.get()
                if block is None:
                    break
                pipe.write(live_wire.pack(*block))
        except (OSError, ValueError):
            self._stopped = True  # the worker has gone
        finally:
            try:
                pipe.close()
            except OSError:
                pass

    def close(self) -> None:
        """The recording has stopped. The worker saves what it has and exits; this does not wait for it."""
        if self._process is None or self._closed:
            return
        self._closed = self._stopped = True
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            self._process.kill()

    def wait(self, timeout: float = STOP_SECONDS) -> None:
        """Wait for the worker to exit after `close`, and stop it if it takes too long."""
        if self._process is None:
            return
        try:
            self._process.wait(timeout)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait(5)
        if self._thread is not None:
            self._thread.join(2)
