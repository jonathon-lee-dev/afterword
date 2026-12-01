"""The main window: the list of meetings, and the record, progress and transcript views."""

import json
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.capture import teams
from app.store.db import Database, Meeting
from app.store.paths import DB_FILE, MEETING_JSON, TRANSCRIPT_JSON, app_data_dir
from app.store.transcript import MeetingTranscript

from .consent import withdraw_offer
from .processing import ProcessingView
from .record_view import COUNT_PROMPTS, MODE_LABELS, RecordView, parse_speaker_count
from .settings_dialog import SettingsDialog
from .transcript_view import TranscriptView

STATUS_TEXT = {
    "recording": "recording",
    "recorded": "not processed yet",
    "processing": "processing",
    "done": "",
    "failed": "processing failed",
}

# How often to look for a Teams meeting. A reading takes about 0.03 ms outside a meeting
# (one registry read) and 0.3 ms in one (plus the window titles), so ten a second is cheap.
MEETING_POLL_MS = 100


def meeting_label(meeting: Meeting) -> str:
    try:
        when = datetime.fromisoformat(meeting.started_at).strftime("%a %d %b %Y, %H:%M")
    except (TypeError, ValueError):
        when = Path(meeting.folder).name
    kind = MODE_LABELS.get(meeting.mode, "").split(" (")[0]
    status = STATUS_TEXT.get(meeting.status, meeting.status or "")
    return f"{when}\n{kind}{' · ' + status if status else ''}"


class MainWindow(QMainWindow):
    def __init__(self, data_dir: Path | None = None):
        super().__init__()
        self.setWindowTitle("Afterword")
        self.resize(1200, 760)
        self._data_dir = data_dir or app_data_dir()
        self._db_path = self._data_dir / DB_FILE
        self.db = Database(self._db_path)
        self._queue: list[str] = []  # recorded meetings waiting for the pipeline
        self._probe = None  # set by watch_meetings()
        self._detector = teams.MeetingDetector()
        self._meeting_timer = QTimer(self)
        self._meeting_timer.setInterval(MEETING_POLL_MS)
        self._meeting_timer.timeout.connect(self._poll_meeting)

        self._list = QListWidget()
        self._list.setWordWrap(True)
        self._list.itemClicked.connect(self._meeting_clicked)
        new = QPushButton("New recording")
        new.clicked.connect(self.show_record)
        settings = QPushButton("Settings")
        settings.clicked.connect(self.open_settings)
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.addWidget(new)
        side_layout.addWidget(QLabel("Meetings"))
        side_layout.addWidget(self._list, 1)
        side_layout.addWidget(settings)

        self.record_view = RecordView(self.db)
        self.record_view.recording_started.connect(self._recording_started)
        self.record_view.recorded.connect(self._recorded)
        self.processing_view = ProcessingView()
        self.processing_view.finished.connect(self._processing_finished)
        self.transcript_view = TranscriptView(self.db)
        self.transcript_view.reprocess_requested.connect(self.reprocess)
        self._stack = QStackedWidget()
        for view in (self.record_view, self.processing_view, self.transcript_view):
            self._stack.addWidget(view)

        splitter = QSplitter()
        splitter.addWidget(side)
        splitter.addWidget(self._stack)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([260, 940])
        self.setCentralWidget(splitter)
        self.refresh_meetings()

    # Meetings list

    def refresh_meetings(self) -> None:
        self._list.clear()
        for meeting in self.db.meetings():
            item = QListWidgetItem(meeting_label(meeting))
            item.setData(Qt.ItemDataRole.UserRole, meeting.id)
            self._list.addItem(item)

    def _meeting(self, meeting_id: int) -> Meeting | None:
        return next((m for m in self.db.meetings() if m.id == meeting_id), None)

    def _meeting_for(self, folder: str) -> Meeting | None:
        return next((m for m in self.db.meetings() if m.folder == folder), None)

    def _meeting_clicked(self, item: QListWidgetItem) -> None:
        meeting = self._meeting(item.data(Qt.ItemDataRole.UserRole))
        if meeting is None:
            return
        if (Path(meeting.folder) / TRANSCRIPT_JSON).is_file():
            self.open_transcript(meeting.folder)
        elif meeting.status == "processing" and self.processing_view.is_running:
            self._stack.setCurrentWidget(self.processing_view)
        elif meeting.status == "recording" and self.record_view.is_recording:
            self.show_record()
        else:
            # Recorded but never processed, a failed run, or a recording cut short by a crash.
            answer = QMessageBox.question(self, "Process this meeting?", "This recording has no transcript yet. Process it now?")
            if answer == QMessageBox.StandardButton.Yes:
                self.process(meeting.folder)

    # Views

    def show_record(self) -> None:
        self._stack.setCurrentWidget(self.record_view)

    def open_transcript(self, folder: str) -> None:
        meeting = self._meeting_for(folder)
        self.transcript_view.open(folder, meeting.id if meeting else None)
        self._stack.setCurrentWidget(self.transcript_view)

    def open_settings(self) -> None:
        if SettingsDialog(self.db, self).exec() and self.transcript_view.transcript is not None:
            self.transcript_view.refresh()

    def ensure_owner(self) -> None:
        """First run: ask whose laptop this is. Their name labels their own microphone."""
        if self.db.owner() is not None:
            return
        name, ok = QInputDialog.getText(
            self, "Welcome to Afterword", "Your name, as it should appear in transcripts:"
        )
        if ok and name.strip():
            self.db.set_owner(name)

    # Teams meetings: offer to record when one starts, stop when it ends (plan.md section 17)

    def watch_meetings(self, probe=None) -> None:
        """Start looking for Teams meetings. `probe` answers "in a meeting right now?"; Windows only by default."""
        if probe is None:
            if not teams.available():
                return
            probe = teams.probe
        self._probe = probe
        self._meeting_timer.start()

    def _poll_meeting(self) -> None:
        if self.db.get_setting(teams.DETECT_SETTING, "1") != "1":
            self._detector.reset()  # switched on again mid-meeting, the meeting is noticed afresh
            return
        try:
            reading = self._probe()
        except Exception:
            self._meeting_timer.stop()  # report it once, not ten times a second
            raise
        event = self._detector.update(reading)
        if event == teams.STARTED:
            self._meeting_started()
        elif event == teams.ENDED:
            self._meeting_ended()

    def _meeting_started(self) -> None:
        if self.record_view.is_recording:
            return
        self._bring_forward()
        # The reminder is the offer: nothing is recorded until the user acknowledges it (F2).
        self.record_view.start(detected=True)
        if self.record_view.is_recording:
            self.show_record()

    def _meeting_ended(self) -> None:
        withdraw_offer()
        if not (self.record_view.is_recording and self.record_view.detected):
            return  # a recording the user started by hand is theirs to stop
        self._bring_forward()
        self.record_view.stop()
        if self._detector.active:
            # The next meeting began while the "how many people spoke" prompt was open.
            self._meeting_started()

    def _bring_forward(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        QApplication.alert(self)  # flashes the taskbar button when Windows will not hand over the focus

    # Recording, then processing with no further input (plan.md section 7)

    def _recording_started(self, folder: str) -> None:
        self.db.add_meeting(Path(folder), datetime.now().astimezone().isoformat(timespec="seconds"), self.record_view.mode, "recording")
        self.refresh_meetings()

    def _recorded(self, folder: str) -> None:
        meeting = self._meeting_for(folder)
        if meeting:
            self.db.set_meeting_status(meeting.id, "recorded")
        self.process(folder)

    def reprocess(self, folder: str) -> None:
        """Process a meeting again, for example with the number of speakers now known."""
        path = Path(folder) / MEETING_JSON
        meeting = json.loads(path.read_text(encoding="utf-8"))
        title, question = COUNT_PROMPTS.get(meeting.get("mode"), COUNT_PROMPTS["board-room"])
        text, ok = QInputDialog.getText(
            self,
            "Process again",
            f"{title}\n{question}\n\nProcessing again replaces this transcript, including your corrections "
            "and the names you gave. The recording is kept.",
            text=str(meeting.get("speaker_count") or ""),
        )
        if not ok:
            return
        meeting["speaker_count"] = parse_speaker_count(text)
        path.write_text(json.dumps(meeting, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.process(folder)

    def process(self, folder: str) -> None:
        if self.processing_view.is_running:
            # One meeting at a time: the models need the whole processor.
            if folder not in self._queue:
                self._queue.append(folder)
            self.refresh_meetings()
            return
        meeting = self._meeting_for(folder)
        if meeting:
            self.db.set_meeting_status(meeting.id, "processing")
        self.refresh_meetings()
        self.processing_view.start(folder, self._db_path)
        if not self.record_view.is_recording:
            self._stack.setCurrentWidget(self.processing_view)

    def _processing_finished(self, folder: str, ok: bool, message: str) -> None:
        meeting = self._meeting_for(folder)
        if meeting:
            self.db.set_meeting_status(meeting.id, "done" if ok else "failed")
        if ok:
            MeetingTranscript(Path(folder)).keep_certain_voiceprints(self.db, meeting.id if meeting else None)
        self.refresh_meetings()
        if self._queue:
            self.process(self._queue.pop(0))
        if not ok:
            QMessageBox.warning(self, "Processing failed", f"{message}\n\nThe recording is kept. Click the meeting to try again.")
        elif not self.record_view.is_recording and not self.processing_view.is_running:
            self.open_transcript(folder)

    def closeEvent(self, event) -> None:
        if self.record_view.is_recording:
            answer = QMessageBox.question(self, "Recording in progress", "Stop the recording and close?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.record_view.recorded.disconnect(self._recorded)
            self.record_view.stop()
        self._meeting_timer.stop()
        self.db.close()
        super().closeEvent(event)
