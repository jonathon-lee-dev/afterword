"""Runs the pipeline as a child process and shows its progress (plan.md section 5).

A separate process keeps the window responsive, means a crash in a model
cannot take the app down, and frees the models' memory when processing ends.

A meeting that has just been recorded has such a process already: its live
worker (app/pipeline/live.py), with the models in memory. It is asked to finish
the meeting, and its progress is read from its log. If it has gone, or goes
part way, the pipeline is started in the usual way and does the rest.

The progress sits in a panel in the sidebar, so it stays in view while another
meeting is being recorded or reviewed. The panel is hidden when nothing is running.
"""

import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Signal
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from app.store.paths import APP_EXE, MEETING_JSON, PROCESSING_EXE, REPO_ROOT, TRACK_FILES

from . import plain_tip, theme
from .widgets import BusyBar

# Processing time for each second recorded. On the build PC (plan.md, the risks table) a 61-minute
# board-room meeting takes 15 minutes, a quarter of its length. No laptop has been timed yet, so
# the estimate allows twice that.
PROCESSING_PER_RECORDED_SECOND = 0.5

# How often a live worker's log is read for its next step, in milliseconds.
WORKER_POLL_MS = 200

# The standing reassurance, shown when the pointer rests on the panel, so the panel stays short.
_REASSURANCE = "Everything runs on this laptop. You can keep working; the transcript opens when it is ready."

STAGE_TEXT = {
    "load": "Reading the recording",
    "diarize": "Working out who spoke when (the longest step)",
    "voiceprints": "Checking the voices",
    "transcribe": "Turning speech into text",
    "bleed": "Removing remote voices picked up by the microphone",
    "merge": "Putting the transcript together",
    "write": "Saving the transcript",
    "done": "Done",
}


def pipeline_python(executable: str | None = None) -> str:
    """The Python to run the pipeline with.

    The app itself is started with Afterword.exe or pythonw.exe on Windows, which
    have no console and may have no output stream. The pipeline reports progress on
    its output, so it runs with the console Python beside it: AfterwordProcessing.exe,
    which Task Manager shows as "Afterword processing", or else python.exe. Qt gives
    it no console window.
    """
    path = Path(executable or sys.executable)
    console_twins = {"pythonw.exe": ["python.exe"], APP_EXE.lower(): [PROCESSING_EXE, "python.exe"]}
    for twin in console_twins.get(path.name.lower(), []):
        if path.with_name(twin).is_file():
            return str(path.with_name(twin))
    return str(path)


def recording_seconds(folder: str | Path) -> float | None:
    """How long the meeting's recording is: from meeting.json, or else from the sound files themselves
    (a recording cut short by a crash has no length written down)."""
    folder = Path(folder)
    try:
        duration = json.loads((folder / MEETING_JSON).read_text(encoding="utf-8")).get("duration")
        if duration:
            return float(duration)
    except (OSError, ValueError, AttributeError):
        pass
    import soundfile

    from app.pipeline.audio import unfinished

    lengths = []
    for name in TRACK_FILES.values():
        if unfinished(folder / name):
            continue  # its length is not known until processing repairs it
        try:
            lengths.append(soundfile.info(str(folder / name)).duration)
        except (OSError, RuntimeError):  # missing, or too damaged to read
            continue
    return max(lengths) if lengths and max(lengths) > 0 else None


def estimate_text(seconds: float | None) -> str:
    """Roughly how long processing a recording this long takes, in words: "about 25 minutes"."""
    if not seconds:
        return "about half as long as the meeting lasted"
    minutes = seconds * PROCESSING_PER_RECORDED_SECOND / 60
    # Exact to the minute only while it is short; beyond that, to five minutes, as the figure is rough.
    minutes = max(1, round(minutes)) if minutes < 10 else 5 * round(minutes / 5)
    if minutes < 60:
        return f"about {minutes} minute{'' if minutes == 1 else 's'}"
    hours, rest = divmod(minutes, 60)
    text = f"about {hours} hour{'' if hours == 1 else 's'}"
    return text + (f" {rest} minutes" if rest else "")


def describe(line: str) -> tuple[str | None, str | None]:
    """Turn one line of pipeline output into (progress text, error message)."""
    try:
        event = json.loads(line)
    except ValueError:
        return None, None
    if not isinstance(event, dict):
        return None, None
    stage = event.get("stage")
    if stage == "error":
        return None, str(event.get("message", "Processing failed."))
    return STAGE_TEXT.get(stage), None


class ProcessingView(QFrame):
    finished = Signal(str, bool, str)  # meeting folder, succeeded, error message
    progress = Signal(str)  # what it is doing now, as the panel says it

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self._process: QProcess | None = None
        self._worker = None  # the LiveFeed whose worker is finishing the meeting, in place of a process
        self._log_position = 0
        self._done = False
        self._db_path: Path | None = None
        self._folder = ""
        self._error = ""
        self._buffer = b""
        self._began = 0.0
        self._recording_seconds: float | None = None

        caption = QLabel("PROCESSING")
        caption.setProperty("role", "caption")
        caption.setFont(theme.spaced_capitals(caption.font()))
        self._title = QLabel()
        self._title.setProperty("role", "strong")
        self._stage = QLabel()
        self._elapsed = QLabel()
        self._elapsed.setProperty("role", "small")
        self.setToolTip(_REASSURANCE)
        self._compact = False  # in a short window: the time taken and the queue go to the tooltip, to leave room for the meetings
        self._waiting = QLabel()
        self._waiting.setProperty("role", "small")
        self._rule = QFrame()
        self._rule.setObjectName("rule")
        self._rule.setFixedHeight(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(caption)
        layout.addWidget(self._title)
        layout.addWidget(self._stage)
        layout.addWidget(BusyBar())
        for label in (self._title, self._stage, self._elapsed, self._waiting):
            label.setWordWrap(True)
        layout.addWidget(self._elapsed)
        layout.addWidget(self._rule)
        layout.addWidget(self._waiting)
        self.set_waiting([])
        self.hide()

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._worker_timer = QTimer(self)
        self._worker_timer.setInterval(WORKER_POLL_MS)
        self._worker_timer.timeout.connect(self._poll_worker)

    @property
    def is_running(self) -> bool:
        return self._process is not None or self._worker is not None

    @property
    def began(self) -> float:
        """When the meeting being processed now started, by time.monotonic()."""
        return self._began

    @property
    def stage(self) -> str:
        return self._stage.text()

    def set_waiting(self, titles: list[str]) -> None:
        """Name the meetings queued behind the one being processed."""
        self._waiting.setText("Waiting: " + "; ".join(titles) if titles else "")
        self._show_extras()

    def set_compact(self, compact: bool) -> None:
        """In a short window, keep to the meeting, its stage and the bar; the rest shows when the pointer rests on the panel."""
        self._compact = compact
        self._show_extras()

    def _show_extras(self) -> None:
        waiting = bool(self._waiting.text())
        self._elapsed.setVisible(not self._compact)
        self._waiting.setVisible(waiting and not self._compact)
        self._rule.setVisible(waiting and not self._compact)
        extras = [self._elapsed.text(), self._waiting.text()] if self._compact else []
        self.setToolTip(plain_tip("\n\n".join([text for text in extras if text] + [_REASSURANCE])))  # titles may be invite subjects

    def start(self, folder: str, db_path: Path, title: str = "", worker=None) -> None:
        """Process the meeting in `folder`. `worker` is its live worker (a LiveFeed), if it has just
        been recorded and the worker is still there: it finishes the meeting, which is quicker."""
        self._folder, self._error, self._buffer = folder, "", b""
        self._db_path, self._done = db_path, False
        self._began = time.monotonic()
        self._recording_seconds = recording_seconds(folder)
        self._title.setText(title)
        self._title.setVisible(bool(title))
        self._stage.setText("Starting…")
        self._tick()
        self.show()
        self._timer.start()
        if worker is None or not self._start_worker(worker):
            self._start_process()

    def _start_worker(self, worker) -> bool:
        """Ask the live worker to finish the meeting. False if it is not there to ask."""
        try:
            position = worker.log_path.stat().st_size  # what it reported during the meeting is not progress
        except OSError:
            position = 0
        if not worker.finish(self._db_path):
            worker.close()
            worker.wait()  # it may be saving what it found: the pipeline must not start before that is done
            return False
        self._worker, self._log_position = worker, position
        self._worker_timer.start()
        return True

    def _poll_worker(self) -> None:
        worker = self._worker
        if worker is None:
            return
        running = worker.running  # looked at before the log, so that its last lines are not missed
        try:
            with open(worker.log_path, "rb") as log:
                log.seek(self._log_position)
                found = log.read()
        except OSError:
            found = b""
        self._log_position += len(found)
        self._take(found)
        if self._done or self._error:
            self._worker_finished()
        elif not running:
            # It went without finishing the meeting. The pipeline does it, from what the worker saved.
            self._worker = None
            self._worker_timer.stop()
            self._buffer = b""
            self._start_process()

    def _worker_finished(self) -> None:
        self._worker = None  # it exits by itself once it has reported
        self._worker_timer.stop()
        self._timer.stop()
        self.hide()
        ok = self._done and not self._error
        self.finished.emit(self._folder, ok, "" if ok else (self._error or "Processing stopped unexpectedly."))

    def _start_process(self) -> None:
        folder, db_path = self._folder, self._db_path
        process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYTHONUTF8", "1")
        process.setProcessEnvironment(environment)
        process.setWorkingDirectory(str(REPO_ROOT))
        process.setProgram(pipeline_python())
        process.setArguments(["-m", "app.pipeline", folder, "--db", str(db_path)])
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._failed_to_start)
        self._process = process
        process.start()

    def _tick(self) -> None:
        seconds = int(time.monotonic() - self._began)
        text = f"Working for {seconds // 60} min {seconds % 60:02d} s."
        if self._recording_seconds:
            text += f" Expect {estimate_text(self._recording_seconds)} in total."
        self._elapsed.setText(text)
        if self._compact:
            self._show_extras()  # the time taken is in the tooltip

    def _read(self) -> None:
        self._take(bytes(self._process.readAllStandardOutput()))

    def _take(self, output: bytes) -> None:
        """Show the steps reported in `output`, the pipeline's or a live worker's."""
        self._buffer += output
        *lines, self._buffer = self._buffer.split(b"\n")
        for line in lines:
            text, error = describe(line.decode("utf-8", errors="replace"))
            if error:
                self._error = error
            elif text:
                self._done = self._done or text == STAGE_TEXT["done"]
                self._stage.setText(text + "…")
                self.progress.emit(self._stage.text())

    def _failed_to_start(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._error = "The processing program could not be started."
            self._finished(1)

    def cancel(self) -> None:
        """Stop processing now, because the app is quitting. Nothing is reported: the meeting
        shows as interrupted next time, with its recording kept."""
        worker, self._worker = self._worker, None
        if worker is not None:
            self._worker_timer.stop()
            self._timer.stop()
            worker.kill()
            self.hide()
        process, self._process = self._process, None
        if process is None:
            return
        self._timer.stop()
        process.kill()
        process.waitForFinished(3000)
        self.hide()

    def _finished(self, exit_code: int, *_) -> None:
        if self._process is None:
            return
        self._timer.stop()
        stderr = bytes(self._process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        self._process.deleteLater()
        self._process = None
        self.hide()
        ok = exit_code == 0 and not self._error
        message = "" if ok else (self._error or (stderr.splitlines()[-1] if stderr else "Processing stopped unexpectedly."))
        self.finished.emit(self._folder, ok, message)
