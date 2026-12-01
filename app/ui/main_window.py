"""The main window: the sidebar (look, meetings, processing, settings) and the record and transcript views."""

import json
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from app.capture import teams
from app.store.db import Database, Meeting
from app.store.paths import DB_FILE, MEETING_JSON, TRANSCRIPT_JSON, app_data_dir
from app.store.transcript import MeetingTranscript

from . import theme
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

# The colours of a meeting's status chip in the list: background, then text.
STATUS_COLOURS = {
    "recording": ("doubt_bg", "doubt_ink"),
    "processing": ("info_bg", "info_ink"),
    "failed": ("cross_bg", "cross_ink"),
}

# How often to look for a Teams meeting. A reading takes about 0.03 ms outside a meeting
# (one registry read) and 0.3 ms in one (plus the window titles), so ten a second is cheap.
MEETING_POLL_MS = 100

# Below this width the window shows one thing at a time: the sidebar, or the view picked from it.
NARROW_BELOW = 720
# Below this height the processing panel drops its standing note, so the meetings list keeps its room.
SHORT_BELOW = 680
SIDEBAR_WIDTH, SIDEBAR_MAX = 272, 380
_NO_LIMIT = 16_777_215  # Qt's "no maximum size"

_DETAILS = Qt.ItemDataRole.UserRole + 1  # (when, kind, status, status text) for the list's drawing


def meeting_when(meeting: Meeting) -> str:
    try:
        return datetime.fromisoformat(meeting.started_at).strftime("%a %d %b %Y, %H:%M")
    except (TypeError, ValueError):
        return Path(meeting.folder).name


def meeting_kind(meeting: Meeting) -> str:
    return MODE_LABELS.get(meeting.mode, "").split(" (")[0]


def meeting_label(meeting: Meeting) -> str:
    status = STATUS_TEXT.get(meeting.status, meeting.status or "")
    return f"{meeting_when(meeting)}\n{meeting_kind(meeting)}{' · ' + status if status else ''}"


class _MeetingDelegate(QStyledItemDelegate):
    """Draws a meeting in the list: when it was, what kind, and a chip for a status worth knowing."""

    PAD, GAP = 8, 4

    def sizeHint(self, option, index) -> QSize:
        line = option.fontMetrics.height()
        return QSize(120, line * 2 + 4 + 2 * self.PAD + self.GAP)

    def paint(self, painter: QPainter, option, index) -> None:
        when, kind, status, status_text = index.data(_DETAILS)
        box = QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -self.GAP - 0.5)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(QPen(theme.colour("accent_line"), 1))
            painter.setBrush(theme.colour("accent_soft"))
            painter.drawRoundedRect(box, 8, 8)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("raised"))
            painter.drawRoundedRect(box, 8, 8)

        left, width = box.left() + 10, box.width() - 20
        strong = QFont(option.font)
        strong.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(strong)
        painter.setFont(strong)
        painter.setPen(theme.colour("ink"))
        top = box.top() + self.PAD
        painter.drawText(QRectF(left, top, width, metrics.height()), Qt.AlignmentFlag.AlignVCenter,
                         metrics.elidedText(when, Qt.TextElideMode.ElideRight, int(width)))

        small = QFont(option.font)
        small.setPointSizeF(max(option.font.pointSizeF() - 0.5, 7))
        metrics = QFontMetrics(small)
        top += option.fontMetrics.height() + 4
        painter.setFont(small)
        painter.setPen(theme.colour("muted"))
        painter.drawText(QRectF(left, top, width, metrics.height()), Qt.AlignmentFlag.AlignVCenter, kind)
        if status_text:
            background, ink = STATUS_COLOURS.get(status, ("chip_bg", "ink_2"))
            small.setWeight(QFont.Weight.DemiBold)
            metrics = QFontMetrics(small)
            chip = QRectF(left + metrics.horizontalAdvance(kind) + 8, top - 1, metrics.horizontalAdvance(status_text) + 14, metrics.height() + 2)
            chip.setRight(min(chip.right(), box.right() - 6))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour(background))
            painter.drawRoundedRect(chip, 4, 4)
            painter.setFont(small)
            painter.setPen(theme.colour(ink))
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter,
                             metrics.elidedText(status_text, Qt.TextElideMode.ElideRight, int(chip.width() - 8)))
        painter.restore()


class MainWindow(QMainWindow):
    def __init__(self, data_dir: Path | None = None):
        super().__init__()
        self.setWindowTitle("Afterword")
        self._data_dir = data_dir or app_data_dir()
        self._db_path = self._data_dir / DB_FILE
        self.db = Database(self._db_path)
        # The look follows the computer's own setting until one is picked with the switch.
        theme.apply(QApplication.instance(), self.db.get_setting(theme.THEME_SETTING) or theme.system_theme())
        self._queue: list[str] = []  # recorded meetings waiting for the pipeline
        self._probe = None  # set by watch_meetings()
        self._detector = teams.MeetingDetector()
        self._meeting_timer = QTimer(self)
        self._meeting_timer.setInterval(MEETING_POLL_MS)
        self._meeting_timer.timeout.connect(self._poll_meeting)
        self._selected_id: int | None = None  # the meeting whose transcript is open
        self._show_side = False  # in a narrow window: the sidebar is in front, not the view

        # Sidebar, top to bottom: the look, the app's name and New recording, the meetings, processing, settings.
        self._theme_buttons = {theme.LIGHT: QPushButton("Light"), theme.DARK: QPushButton("Dark")}
        looks = QButtonGroup(self)
        switch = QHBoxLayout()
        switch.setSpacing(0)
        for (name, button), edge in zip(self._theme_buttons.items(), ("left", "right")):
            button.setCheckable(True)
            button.setProperty("segmented", "true")
            button.setProperty("seg", edge)
            button.setToolTip(f"Use the {name} look")
            button.clicked.connect(lambda _=False, n=name: self.set_theme(n))
            looks.addButton(button)
            switch.addWidget(button)
        switch.addStretch()
        self._theme_buttons[theme.current()].setChecked(True)

        name = QLabel("Afterword")
        name.setProperty("role", "appname")
        self._new = QPushButton("New recording")
        self._new.setProperty("kind", "primary")
        self._new.clicked.connect(self.show_record)
        head = QHBoxLayout()
        head.addWidget(name)
        head.addStretch()
        head.addWidget(self._new)

        caption = QLabel("MEETINGS")
        caption.setProperty("role", "caption")
        self._list = QListWidget()
        self._list.setItemDelegate(_MeetingDelegate(self._list))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._list.itemClicked.connect(self._meeting_clicked)
        self.processing_view = ProcessingView()
        self.processing_view.finished.connect(self._processing_finished)
        self._settings = QPushButton("Settings")
        self._settings.setProperty("kind", "ghost")
        self._settings.clicked.connect(self.open_settings)

        self._side = QFrame()
        self._side.setObjectName("sidebar")
        self._side.setMinimumWidth(232)
        side_layout = QVBoxLayout(self._side)
        side_layout.setContentsMargins(12, 14, 12, 12)
        side_layout.setSpacing(12)
        side_layout.addLayout(switch)
        side_layout.addLayout(head)
        side_layout.addWidget(caption)
        side_layout.addWidget(self._list, 1)
        side_layout.addWidget(self.processing_view)
        side_layout.addWidget(self._settings)

        self.record_view = RecordView(self.db)
        self.record_view.recording_started.connect(self._recording_started)
        self.record_view.recorded.connect(self._recorded)
        self.transcript_view = TranscriptView(self.db)
        self.transcript_view.reprocess_requested.connect(self.reprocess)
        self._stack = QStackedWidget()
        for view in (self.record_view, self.transcript_view):
            self._stack.addWidget(view)

        # Shown only in a narrow window, where the sidebar and the view take turns.
        self._back = QPushButton("Meetings")
        self._back.setProperty("kind", "ghost")
        self._back.clicked.connect(self.show_sidebar)
        self._back_bar = QFrame()
        self._back_bar.setObjectName("bar")
        back_layout = QHBoxLayout(self._back_bar)
        back_layout.setContentsMargins(12, 8, 12, 8)
        back_layout.addWidget(self._back)
        back_layout.addStretch()
        self._content = QWidget()
        content_layout = QVBoxLayout(self._content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self._back_bar)
        content_layout.addWidget(self._stack, 1)

        splitter = QSplitter()
        splitter.setHandleWidth(1)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._side)
        splitter.addWidget(self._content)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([SIDEBAR_WIDTH, 1200 - SIDEBAR_WIDTH])
        self.setCentralWidget(splitter)

        # Fit the screen it opens on: a small laptop or a tablet gets a smaller window, never one that hangs off the edge.
        self.setMinimumSize(360, 480)
        screen = QGuiApplication.primaryScreen()
        room = screen.availableGeometry().size() if screen else QSize(1200, 760)
        self.resize(min(1200, room.width() - 40), min(760, room.height() - 60))

        self._refresh_icons()
        self._apply_layout()
        self.refresh_meetings()

    # The look

    def set_theme(self, name: str) -> None:
        """Switch between the light and the dark look, and remember the choice."""
        theme.apply(QApplication.instance(), name)
        self.db.set_setting(theme.THEME_SETTING, theme.current())
        self._theme_buttons[theme.current()].setChecked(True)
        self._refresh_icons()
        if self.transcript_view.transcript is not None:
            self.transcript_view.refresh()  # its row and name colours belong to the look

    def _refresh_icons(self) -> None:
        self._theme_buttons[theme.LIGHT].setIcon(theme.icon("sun", "ink_2", checked="accent_ink"))
        self._theme_buttons[theme.DARK].setIcon(theme.icon("moon", "ink_2", checked="accent_ink"))
        self._new.setIcon(theme.icon("plus", "on_accent"))
        self._settings.setIcon(theme.icon("settings"))
        self._back.setIcon(theme.icon("back"))

    # Fitting the window

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_layout()

    def _apply_layout(self) -> None:
        narrow = self.width() < NARROW_BELOW
        self._back_bar.setVisible(narrow)
        self._side.setMaximumWidth(_NO_LIMIT if narrow else SIDEBAR_MAX)
        self._side.setVisible(not narrow or self._show_side)
        self._content.setVisible(not narrow or not self._show_side)
        self.processing_view.set_compact(self.height() < SHORT_BELOW)

    def show_sidebar(self) -> None:
        """In a narrow window, bring the sidebar back in front of the view."""
        self._show_side = True
        self._apply_layout()

    def _show_view(self, view: QWidget) -> None:
        self._show_side = False
        self._stack.setCurrentWidget(view)
        self._apply_layout()

    # Meetings list

    def refresh_meetings(self) -> None:
        self._list.clear()
        for meeting in self.db.meetings():
            item = QListWidgetItem(meeting_label(meeting))
            item.setData(Qt.ItemDataRole.UserRole, meeting.id)
            status = STATUS_TEXT.get(meeting.status, meeting.status or "")
            item.setData(_DETAILS, (meeting_when(meeting), meeting_kind(meeting), meeting.status, status))
            self._list.addItem(item)
            if meeting.id == self._selected_id:
                self._list.setCurrentItem(item)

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
            pass  # its progress is already in view, in the sidebar
        elif meeting.status == "recording" and self.record_view.is_recording:
            self.show_record()
        else:
            # Recorded but never processed, a failed run, or a recording cut short by a crash.
            answer = QMessageBox.question(self, "Process this meeting?", "This recording has no transcript yet. Process it now?")
            if answer == QMessageBox.StandardButton.Yes:
                self.process(meeting.folder)

    # Views

    def show_record(self) -> None:
        self._selected_id = None
        self._list.setCurrentRow(-1)
        self._show_view(self.record_view)

    def open_transcript(self, folder: str) -> None:
        meeting = self._meeting_for(folder)
        self.transcript_view.open(folder, meeting.id if meeting else None)
        self._selected_id = meeting.id if meeting else None
        self.refresh_meetings()
        self._show_view(self.transcript_view)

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
            self._show_waiting()
            self.refresh_meetings()
            return
        meeting = self._meeting_for(folder)
        if meeting:
            self.db.set_meeting_status(meeting.id, "processing")
        self.refresh_meetings()
        self._show_waiting()
        # The progress shows in the sidebar; the view in front stays where it is.
        self.processing_view.start(folder, self._db_path, meeting_when(meeting) if meeting else "")

    def _show_waiting(self) -> None:
        waiting = [self._meeting_for(folder) for folder in self._queue]
        self.processing_view.set_waiting([meeting_when(m) for m in waiting if m])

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
