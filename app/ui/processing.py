"""Runs the pipeline as a child process and shows its progress (plan.md section 5).

A separate process keeps the window responsive, means a crash in a model
cannot take the app down, and frees the models' memory when processing ends.
"""

import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Signal
from PySide6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget

from app.store.paths import MEETING_JSON, REPO_ROOT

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

    The app itself is started with pythonw.exe on Windows, which has no console
    and may have no output stream. The pipeline reports progress on its output,
    so it runs with the python.exe beside it. Qt gives it no console window.
    """
    path = Path(executable or sys.executable)
    if path.name.lower() == "pythonw.exe" and path.with_name("python.exe").is_file():
        return str(path.with_name("python.exe"))
    return str(path)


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


class ProcessingView(QWidget):
    finished = Signal(str, bool, str)  # meeting folder, succeeded, error message

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._process: QProcess | None = None
        self._folder = ""
        self._error = ""
        self._buffer = b""
        self._began = 0.0
        self._recording_seconds: float | None = None

        self._stage = QLabel()
        self._stage.setWordWrap(True)
        self._elapsed = QLabel()
        self._note = QLabel("Everything runs on this laptop. You can keep working; the transcript opens when it is ready.")
        self._note.setWordWrap(True)
        bar = QProgressBar()
        bar.setRange(0, 0)  # busy indicator: the pipeline reports stages, not percentages

        layout = QVBoxLayout(self)
        layout.addStretch()
        layout.addWidget(self._stage)
        layout.addWidget(bar)
        layout.addWidget(self._elapsed)
        layout.addWidget(self._note)
        layout.addStretch()

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    @property
    def is_running(self) -> bool:
        return self._process is not None

    def start(self, folder: str, db_path: Path) -> None:
        self._folder, self._error, self._buffer = folder, "", b""
        self._began = time.monotonic()
        self._recording_seconds = self._read_duration(folder)
        self._stage.setText("Starting…")
        self._tick()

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
        self._timer.start()
        process.start()

    @staticmethod
    def _read_duration(folder: str) -> float | None:
        try:
            return json.loads((Path(folder) / MEETING_JSON).read_text(encoding="utf-8")).get("duration")
        except (OSError, ValueError):
            return None

    def _tick(self) -> None:
        seconds = int(time.monotonic() - self._began)
        text = f"Working for {seconds // 60} min {seconds % 60:02d} s."
        if self._recording_seconds:
            text += f" Expect roughly {max(round(self._recording_seconds / 60), 1)} min in total: about as long as the meeting."
        self._elapsed.setText(text)

    def _read(self) -> None:
        self._buffer += bytes(self._process.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b"\n")
        for line in lines:
            text, error = describe(line.decode("utf-8", errors="replace"))
            if error:
                self._error = error
            elif text:
                self._stage.setText(text + "…")

    def _failed_to_start(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._error = "The processing program could not be started."
            self._finished(1)

    def _finished(self, exit_code: int, *_) -> None:
        if self._process is None:
            return
        self._timer.stop()
        stderr = bytes(self._process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        self._process.deleteLater()
        self._process = None
        ok = exit_code == 0 and not self._error
        message = "" if ok else (self._error or (stderr.splitlines()[-1] if stderr else "Processing stopped unexpectedly."))
        self.finished.emit(self._folder, ok, message)
