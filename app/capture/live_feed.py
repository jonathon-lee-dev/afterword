"""Hands the recording to the live worker while it is being made (app/pipeline/live.py).

The worker is a separate program, started when recording starts. Each track
writer passes on the sound it writes to disk (`tap`), and a thread of its own
writes that to the worker's pipe, so recording never waits for the worker.

When the recording stops the worker is told, and it stays, with its models in
memory, to be asked to finish the meeting (`finish`): the processing panel
(app/ui/processing.py) then follows its progress in its log. Anyone who does
not want it for that calls `close`, and it saves and goes.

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
        self._stopped = False  # no more sound is accepted: the recording is over, or the worker was given up on
        self._failed = False  # the worker stopped reading, or has gone: it cannot be asked to finish the meeting
        self._closed = False

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    @property
    def log_path(self) -> Path:
        """Where the worker's output goes: a line of JSON for each thing it reports."""
        return self._folder / LIVE_DIR / WORKER_LOG

    def start(self, rates: dict[str, int]) -> bool:
        """Start the worker for tracks with these sample rates. Returns False if it could not be started."""
        self._names = list(rates)
        command = self._command(rates)
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "wb") as log:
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
            self._process, self._stopped, self._failed = None, True, True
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
                self._stopped = self._failed = True  # the worker is not reading; the pipeline does the work afterwards

        return push

    def _write(self) -> None:
        pipe = self._process.stdin
        try:
            while True:
                block = self._queue.get()
                if block is None:
                    break
                pipe.write(live_wire.pack_command(block) if isinstance(block, dict) else live_wire.pack(*block))
        except (OSError, ValueError):
            self._stopped = self._failed = True  # the worker has gone
        finally:
            try:
                pipe.close()
            except OSError:
                pass

    def recording_stopped(self) -> None:
        """No more sound will come. The worker is told, does what it still can, saves, and waits to be
        asked to finish the meeting (`finish`) or to be let go (`close`)."""
        if self._process is None or self._closed or self._stopped:
            return
        self._stopped = True
        self._send({"do": "stop"})

    def finish(self, db_path: Path | None = None) -> bool:
        """Ask the worker to process the meeting itself, now, with the models it has in memory.

        `db_path` is the app's database, as the pipeline's --db. Returns False if the worker is not
        there to ask; the meeting is then processed the usual way. After True, the worker's progress
        is in `log_path`, a line for each step as the pipeline gives them, and it exits when done."""
        if not self.running or self._closed or self._failed:
            return False
        self._stopped = True
        if not self._send({"do": "finish", "db": str(db_path) if db_path else None}):
            return False
        self.close()  # the pipe closes behind the message; the worker has read it by then
        return not self._failed

    def _send(self, command: dict) -> bool:
        try:
            self._queue.put_nowait(command)
        except queue.Full:
            self._failed = True
            return False
        return True

    def close(self) -> None:
        """The worker is not wanted any more, or has been given its last message. Unless that was to
        finish the meeting, it saves what it has and exits; this does not wait for it."""
        if self._process is None or self._closed:
            return
        self._closed = self._stopped = True
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            self._process.kill()

    def kill(self) -> None:
        """Stop the worker at once, whatever it is doing (the app is quitting)."""
        self._closed = self._stopped = self._failed = True
        if self._process is not None and self._process.poll() is None:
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
