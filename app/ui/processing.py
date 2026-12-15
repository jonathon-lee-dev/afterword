"""Runs the pipeline as a child process and shows its progress (plan.md section 5).

A separate process keeps the window responsive, means a crash in a model
cannot take the app down, and frees the models' memory when processing ends.

A meeting that has just been recorded has such a process already: its live
worker (app/pipeline/live.py), with the models in memory. It is asked to finish
the meeting, and its progress is read from its log. If it has gone, or goes
part way, the pipeline is started in the usual way and does the rest.

The progress sits in a panel in the sidebar, so it stays in view while another
meeting is being recorded or reviewed. The panel is hidden when nothing is running.

When Settings says meetings are processed on the processing server (app/remote.py), the meeting is sent
there instead, and the server's progress shows here the same way. If the server cannot be used, the
pipeline runs here after all, or, if Settings says to wait for the server, server_unavailable is emitted.
"""

import json
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app import remote
from app.capture.live_feed import models_ready
from app.pipeline.pieces import UNKNOWN_SPEAKER
from app.store.files import write_json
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
_REASSURANCE_SERVER = (
    "Processed on your organisation's processing server; the recording stays on this laptop too. "
    "You can keep working; the transcript opens when it is ready."
)

STAGE_TEXT = {
    "load": "Reading the recording",
    "diarize": "Working out who spoke when (the longest step)",
    "voiceprints": "Checking the voices",
    "transcribe": "Turning speech into text",
    "bleed": "Removing remote voices picked up by the microphone",
    "merge": "Putting the transcript together",
    "write": "Saving the transcript",
    "done": "Done",
    # On the processing server (app/remote.py)
    "connect": "Connecting to the processing server",
    "upload": "Sending the recording to the processing server",
    "queued": "Waiting its turn on the processing server",
    "download": "Collecting the transcript",
}


# The steps the page of a meeting being processed lists (pending_view.py): each one's name there,
# and the pipeline stages it covers, in the order the pipeline reports them.
STEPS = (
    ("Reading the recording", ("load",)),
    ("Working out who spoke when", ("diarize",)),
    ("Checking the voices", ("voiceprints",)),
    ("Turning speech into text", ("transcribe",)),
    ("Putting the transcript together", ("bleed", "merge", "write")),
)
TRACK_NAMES = {"mic": "Microphone", "system": "Computer sound"}


class Steps:
    """How far the processing of one meeting has got, step by step (STEPS), from the pipeline's reports.

    A step the pipeline passes over without a word (no track to separate, say) counts as not needed.
    Within a step, a report may say how much of one track is done ("done" of "of"): `count` keeps the last.
    """

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.reset()

    def reset(self) -> None:
        """Start again from the first step, as when the pipeline takes over from a live worker that went."""
        self.current = -1  # the step under way; len(STEPS) once the transcript is written
        self.started: list[float | None] = [None] * len(STEPS)
        self.took: list[float | None] = [None] * len(STEPS)  # seconds, for each step finished
        self.count: tuple[str, int, int] | None = None  # (track, done, of) within the step under way

    def take(self, event: dict) -> None:
        stage = event.get("stage")
        if stage == "done":
            self._move_to(len(STEPS))
            return
        index = next((i for i, (_, stages) in enumerate(STEPS) if stage in stages), None)
        if index is None or index < self.current:
            return
        if index > self.current:
            self._move_to(index)
        if "done" in event and "of" in event:
            try:
                self.count = (str(event.get("track") or ""), int(event["done"]), int(event["of"]))
            except (TypeError, ValueError):
                pass
        elif event.get("track"):
            self.count = None  # the step has moved on to another track: its count starts again

    def _move_to(self, index: int) -> None:
        now = self._clock()
        if 0 <= self.current < len(STEPS) and self.started[self.current] is not None:
            self.took[self.current] = now - self.started[self.current]
        if index < len(STEPS):
            self.started[index] = now
        self.current, self.count = index, None

    def state(self, index: int) -> str:
        """"done", "skipped" (passed over: not needed for this meeting), "now" or "to do"."""
        if index < self.current:
            return "done" if self.took[index] is not None else "skipped"
        return "now" if index == self.current else "to do"

    def seconds(self, index: int) -> float | None:
        """How long the step took, or has taken so far."""
        if self.took[index] is not None:
            return self.took[index]
        if index == self.current and self.started[index] is not None:
            return self._clock() - self.started[index]
        return None

    def fraction(self) -> float | None:
        """How much of the current track the step under way has done, when the pipeline says."""
        if self.count is None or self.count[2] <= 0:
            return None
        return min(1.0, self.count[1] / self.count[2])


def draft_lines(turns: list[dict], owner: str) -> list[str]:
    """The live worker's draft (pieces.load_draft) as text: one line per turn, with its time, its speaker,
    numbered in the order they first speak, and its words."""
    numbers: dict[tuple[str, str], int] = {}
    lines = []
    for turn in turns:
        key = (turn["track"], turn["speaker"])
        if turn["speaker"] == "OWNER":
            who = owner
        elif turn["speaker"] == UNKNOWN_SPEAKER:
            who = "Speaker ?"  # said moments ago: the speaker pass has not reached it yet
        else:
            who = f"Speaker {numbers.setdefault(key, len(numbers) + 1)}"
        lines.append(f"{clock_text(turn['start'])}  {who}: {turn['text']}")
    return lines


def clock_text(seconds: float) -> str:
    """A time into the recording, as the transcript shows it: 1:05, or 1:01:40 past the hour."""
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}" if seconds >= 3600 else f"{seconds // 60}:{seconds % 60:02d}"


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


# The message stored in a meeting's meeting.json when processing it failed, so its page can say why later.
LAST_ERROR = "last_error"
_STOPPED = "Processing stopped unexpectedly."
_ERROR_LINE = re.compile(r"^(?:[A-Za-z_][\w.]*\.)?([A-Z]\w*(?:Error|Exception|Exit|Interrupt))(?::\s*(.*))?$")
_MAX_ERROR = 300  # characters: a message longer than this is cut, as no one reads past it


def readable_error(output: str) -> str:
    """What to tell the user when the processing program ended with an error but did not say why itself:
    the words of the error at the end of its output, without the traceback or the error's code name."""
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    if not lines:
        return _STOPPED
    found = _ERROR_LINE.match(lines[-1])
    if not found:
        return _STOPPED  # a warning from a library, or part of a traceback: nothing the user can act on
    kind, words = found.group(1), (found.group(2) or "").strip()
    if kind == "MemoryError":
        return "The laptop ran out of memory while processing. Close other programs and try again."
    if not words:
        return _STOPPED
    if len(words) > _MAX_ERROR:
        words = words[: _MAX_ERROR - 1].rstrip() + "…"
    return f"{_STOPPED[:-1]}: {words}"


def last_error(folder: str | Path) -> str:
    """Why processing the meeting last failed (LAST_ERROR), or "" if it has not failed or the reason is lost."""
    try:
        meeting = json.loads((Path(folder) / MEETING_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    message = meeting.get(LAST_ERROR) if isinstance(meeting, dict) else None
    return message if isinstance(message, str) else ""


def keep_error(folder: str | Path, message: str | None) -> None:
    """Write why processing failed into the meeting's meeting.json, or with None take the reason out."""
    path = Path(folder) / MEETING_JSON
    try:
        meeting = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return  # no meeting.json to keep it in: the message box and the list still say it failed
    if not isinstance(meeting, dict) or meeting.get(LAST_ERROR) == message or (message is None and LAST_ERROR not in meeting):
        return
    if message is None:
        meeting.pop(LAST_ERROR, None)
    else:
        meeting[LAST_ERROR] = message
    try:
        write_json(path, meeting)  # through a second file, as every meeting.json is written
    except OSError:
        pass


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
    ahead = event.get("ahead")
    if stage == "queued" and isinstance(ahead, int) and not isinstance(ahead, bool) and ahead > 0:
        return f"{STAGE_TEXT['queued']} ({ahead} ahead)", None
    return STAGE_TEXT.get(stage), None


class ProcessingView(QFrame):
    finished = Signal(str, bool, str)  # meeting folder, succeeded, error message
    progress = Signal(str)  # what it is doing now, as the panel says it
    server_unavailable = Signal(str, str)  # meeting folder, why: it waits for the processing server (Settings)
    stop_requested = Signal()  # the panel's Stop button: the main window asks first, then calls cancel()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self._process: QProcess | None = None
        self._worker = None  # the LiveFeed whose worker is finishing the meeting, in place of a process
        self._remote: remote.RemoteRun | None = None  # sending it to the processing server, in place of a process
        self._fallback = remote.LAPTOP  # what to do if the server cannot be used
        self._server_note = ""  # why the server was not used, when this laptop took over
        self._log_position = 0
        self._done = False
        self._db_path: Path | None = None
        self._folder = ""
        self._error = ""
        self._buffer = b""
        self._began = 0.0
        self._recording_seconds: float | None = None
        self.steps = Steps()  # step by step, for the meeting's own page (pending_view.py)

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
        # Beside the caption, so it costs no height in a short window.
        self.stop_button = QPushButton("Stop")
        self.stop_button.setProperty("small", "true")
        self.stop_button.setAccessibleName("Stop processing")
        self.stop_button.setToolTip("Stop processing this meeting. The recording is kept, and you can process it later.")
        self.stop_button.clicked.connect(self.stop_requested)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(caption)
        top.addStretch(1)
        top.addWidget(self.stop_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addLayout(top)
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
        self._remote_timer = QTimer(self)
        self._remote_timer.setInterval(WORKER_POLL_MS)
        self._remote_timer.timeout.connect(self._poll_remote)

    @property
    def is_running(self) -> bool:
        return self._process is not None or self._worker is not None or self._remote is not None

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
        extras.append(self._server_note)
        reassurance = _REASSURANCE_SERVER if self._remote is not None else _REASSURANCE
        self.setToolTip(plain_tip("\n\n".join([text for text in extras if text] + [reassurance])))  # titles may be invite subjects

    def start(self, folder: str, db_path: Path, title: str = "", worker=None, server: bool = False, fallback: str = remote.LAPTOP) -> None:
        """Process the meeting in `folder`. `worker` is its live worker (a LiveFeed), if it has just
        been recorded and the worker is still there: it finishes the meeting, which is quicker.
        `server`: send it to the processing server, and if that cannot be used, do as `fallback` says
        (remote.LAPTOP or remote.WAIT)."""
        self._folder, self._error, self._buffer = folder, "", b""
        self._db_path, self._done = db_path, False
        self._fallback, self._server_note = fallback, ""
        self._began = time.monotonic()
        self.steps.reset()
        self._recording_seconds = recording_seconds(folder)
        self._title.setText(title)
        self._title.setVisible(bool(title))
        self._stage.setText("Starting…")
        self._tick()
        self.show()
        self._timer.start()
        if worker is not None and self._start_worker(worker):
            return
        if server:
            self._start_remote()
        else:
            self._start_process()

    def _start_remote(self) -> None:
        self._remote = remote.RemoteRun(self._folder, self._db_path, self._db_path.parent)
        self._show_extras()
        self._remote.start()
        self._remote_timer.start()

    def _poll_remote(self) -> None:
        run = self._remote
        if run is None:
            return
        alive = run.is_alive()  # looked at before the lines, so that its last lines are not missed
        while not run.lines.empty():
            self._take(run.lines.get_nowait().encode("utf-8") + b"\n")
        if alive:
            return
        self._remote_timer.stop()
        self._remote = None
        if run.outcome == remote.DONE:
            self._done = True
            self._worker_finished()
        elif run.outcome == remote.FAILED:
            self._error = run.message or "Processing failed on the processing server."
            self._worker_finished()
        elif run.outcome == remote.CANCELLED:
            pass
        elif self._fallback == remote.LAPTOP and models_ready():
            # The server could not be used: this laptop does it, as it always did.
            self._server_note = f"Processed on this laptop instead. {run.message}"
            self._show_extras()
            self._stage.setText("Processing on this laptop…")
            self.progress.emit(self._stage.text())
            self._buffer = b""
            self.steps.reset()  # the laptop starts from the first step, whatever the server reported
            self._start_process()
        elif run.unreachable:
            # No answer at all: it is sent once the server answers again (Settings: wait, or no models here).
            self._timer.stop()
            self.hide()
            self.server_unavailable.emit(self._folder, run.message)
        else:
            # The server answered and refused. Waiting would only repeat that, so say why; the recording is kept.
            self._error = run.message
            self._worker_finished()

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
            self.steps.reset()  # the pipeline starts again from the first step, reusing what the worker saved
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
            line = line.decode("utf-8", errors="replace")
            try:
                event = json.loads(line)
            except ValueError:
                event = None
            if isinstance(event, dict):
                self.steps.take(event)
            text, error = describe(line)
            if error:
                self._error = error
            elif text:
                self._done = self._done or text == STAGE_TEXT["done"]
                self._stage.setText(text + "…")
                self.progress.emit(self._stage.text())

    def _failed_to_start(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._error = "The processing program could not be started."
            # Reported once start() has returned: the window is still setting up the meeting's page
            # inside it, and would otherwise do so after hearing that the meeting had failed.
            QTimer.singleShot(0, self, self._report_failed_start)

    def _report_failed_start(self) -> None:
        self._finished(1)

    def cancel(self) -> None:
        """Stop processing now, because the app is quitting or the user stopped it. Nothing is
        reported: the caller says what becomes of the meeting, whose recording is kept."""
        run, self._remote = self._remote, None
        if run is not None:
            run.cancel()  # its thread stops at its next step and tells the server to delete the job
            self._remote_timer.stop()
            self._timer.stop()
            self.hide()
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
        process.deleteLater()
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
        # The pipeline says what went wrong in plain words when it can; otherwise only the last line of
        # its error output is any use, and only the words of it (readable_error), never a traceback.
        message = "" if ok else (self._error or readable_error(stderr))
        self.finished.emit(self._folder, ok, message)
