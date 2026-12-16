"""The main window: the rail (Meetings, People, Settings), the calendar, the meetings and processing, and the view of the one picked."""

import json
import os
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QFile, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from app import keep_recordings, library_sync, remote, single_instance, updates
from app.capture import teams
from app.store.db import Database, Meeting
from app.store.files import write_json
from app.store.forget import forget_meeting
from app.store.ids import meeting_uid_in
from app.store.paths import DB_FILE, MEETING_JSON, MEETINGS_DIR, TRACK_FILES, TRANSCRIPT_JSON, app_data_dir, meeting_folder_time
from app.store.transcript import MeetingTranscript
from app.windows_name import windows_email, windows_name

from . import meeting_header, meeting_list, plain_tip, rail, slide, teams_naming, theme
from .meeting_header import MeetingHeader
from .meeting_preview import MeetingPreview
from .message_box import Badge, Initials, MessageBox
from .badges import badge_width, draw_badge
from .process_dialog import ask_to_process
from .processing import ProcessingView, keep_error, last_error
from .rail import Rail
from .record_view import COUNT_PROMPTS, MODE_LABELS, RecordView, parse_speaker_count
from .pending_view import PendingView
from .people_view import PeopleView, owner_renamed_text
from .settings_dialog import SettingsDialog
from .ai_service import AIService
from .transcript_view import TranscriptView
from .tray import IDLE, PROCESSING, RECORDING, Tray
from .widgets import FlowLayout

# Every meeting in the list carries a badge saying where it is: its words, its colour and its icon.
# The icon tells the states apart without colour. The words also go in the list's text, after
# a "·", so they are in lower case here; the badge shows them in sentence case.
# "waiting" and "interrupted" are not stored: see meeting_status().
STATUS_TEXT = {
    "recording": "recording",
    "waiting": "waiting",
    "recorded": "not processed yet",
    "processing": "processing",
    "done": "processed",
    "failed": "processing failed",
    "interrupted": "interrupted",
    "server-wait": "waiting for server",  # the processing server could not be reached (app/remote.py)
}

STATUS_INKS = {
    "recording": "doubt_ink",
    "waiting": "info_ink",
    "recorded": "ink_2",
    "processing": "info_ink",
    "done": "ok_ink",  # green, for finished and fine; the accent is blue, like waiting and processing
    "failed": "cross_ink",
    "interrupted": "cross_ink",
    "server-wait": "info_ink",
}

# A badge's background, where it is not the usual light wash of its own colour.
STATUS_WASHES = {
    "done": "accent_soft",  # green words on the app's pale blue
}

STATUS_ICONS = {
    "recording": "dot",  # pulses while recording
    "waiting": "clock",
    "recorded": "ring",
    "processing": "spinner",  # turns while processing
    "done": "check",
    "failed": "alert",
    "interrupted": "alert",
    "server-wait": "server",
}

# What clicking does, for the tooltip.
STATUS_HINTS = {
    "recording": "Recording now. Click to see the recording.",
    "waiting": "Recorded. It is processed as soon as the meeting before it is done.",
    "recorded": "Recorded but not processed yet. Click to process it.",
    "processing": "Being processed now. Click to see how far it has got.",
    "done": "Processed. Click to see its summary and transcript.",
    "failed": "Processing failed. The recording is kept: click to see why and try again.",
    "interrupted": "The app closed before this meeting was finished. The recording is kept: click to process it.",
    "server-wait": "Recorded, and waiting for the processing server. It is sent as soon as the server can be reached. Click to try now.",
}

# Where an unexpected problem is written down (as app/main.py does), when it is not worth a message box.
LOG_FILE = "afterword.log"

# Set once the owner has been given their Windows work address (ensure_owner), so one cleared by hand stays cleared.
_OWNER_EMAIL_SETTING = "owner_email_from_windows"

# While a meeting waits for the processing server, how often to see whether the server answers again.
SERVER_CHECK_MS = 60_000

ANIMATED = {"recording", "processing"}
ANIMATION_MS = 50  # 20 frames a second, and only while a badge is moving
ANIMATION_STEPS = 32  # frames to one breath of the recording light or one turn of the spinner

# How often to look for a Teams meeting. A reading takes about 0.03 ms outside a meeting
# (one registry read) and 0.3 ms in one (plus the window titles), so ten a second is cheap.
MEETING_POLL_MS = 100
# Teams' pre-join screen is looked for on every this many checks for a meeting (once a second), while not
# recording: seen, the live worker is started ahead of the meeting (record_view.prepare_live).
PREJOIN_EVERY_POLLS = 10

# Set once the first "still running in the notification area" note has been shown.
TRAY_HINT_SETTING = "tray_hint_shown"

# Below this width the window shows one thing at a time: the sidebar, or the view picked from it.
NARROW_BELOW = 720
SHORT_BELOW = 640  # a window shorter than this keeps the sidebar's processing panel brief
READY_AFTER_MS = 300  # how long a meeting's Summary stays in front before its transcript is built out of sight
SIDEBAR_WIDTH, SIDEBAR_MAX = 272, 380
# From this width the calendar sits in its own column left of the meetings, as in Outlook; below
# it, the calendar button beside the search opens it instead.
CALENDAR_PANE_FROM = 1240  # the rail, the calendar, the meetings, and a preview wide enough for two columns of cards
_NO_LIMIT = 16_777_215  # Qt's "no maximum size"

_DETAILS = Qt.ItemDataRole.UserRole + 1  # (first line, second line, status, status text, first line's right) for the list's drawing
_HEADING = Qt.ItemDataRole.UserRole + 2  # on a group's heading: (heading, meetings in it, open, can be folded)

# A processed meeting needs no badge in the list: it is how most meetings are, so a badge on each
# would only repeat itself down the list. The others say what is still to come or what went wrong.
QUIET_STATUSES = {"done"}


def meeting_when(meeting: Meeting) -> str:
    try:
        return datetime.fromisoformat(meeting.started_at).strftime("%a %d %b %Y, %H:%M")
    except (TypeError, ValueError):
        return Path(meeting.folder).name


def is_meeting_folder(folder: Path) -> bool:
    """Whether a folder looks like one the app made for a meeting, so deleting it cannot take
    anything else with it if the database ever points somewhere unexpected."""
    names = [MEETING_JSON, TRANSCRIPT_JSON, *TRACK_FILES.values()]
    return any((folder / name).is_file() for name in names)


def meeting_title(meeting: Meeting) -> tuple[str, str]:
    """A meeting's name and the line under it, as its heading shows them: its subject (or kind, or date),
    then when, what kind and how long."""
    info = meeting_list.meeting_info(meeting.folder)
    kind = meeting_kind(meeting)
    when = meeting_when(meeting)
    title = info.subject or (f"{kind} meeting" if kind else when)
    details = " · ".join(part for part in (when, kind if info.subject else "", meeting_list.short_length(info.duration)) if part)
    return title, details


def confirm_delete(parent: QWidget, when: str, voices: list[str], about: tuple[str, str] | None = None) -> tuple[bool, bool]:
    """Ask before deleting a meeting. Returns (delete it, also forget the voices saved from it)."""
    box = MessageBox(parent, "Delete meeting", "Delete this meeting?" if about else f"Delete the meeting on {when}?",
                     tone="danger", icon="trash")
    if about:
        # The meeting itself, by its subject and when and how long, in a card as on its own page.
        title, details = about
        meeting_card = QFrame()
        meeting_card.setObjectName("message_card")
        row = QHBoxLayout(meeting_card)
        row.setContentsMargins(10, 8, 12, 8)
        row.setSpacing(10)
        row.addWidget(Badge("calendar", "ask", 30), 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(0)
        name = QLabel(title)  # a subject from the invite: plain text, as every label is
        name.setProperty("role", "strong")
        name.setWordWrap(True)
        words.addWidget(name)
        if details:
            line = QLabel(details)
            line.setObjectName("message_note")
            line.setWordWrap(True)
            words.addWidget(line)
        row.addLayout(words, 1)
        box.add_widget(meeting_card)
    body = QLabel(
        "Its recording, transcript and exported files go to the Recycle Bin, where you can restore them "
        "until it is emptied. It leaves the list straight away."
    )
    body.setObjectName("message_body")
    body.setWordWrap(True)
    box.add_widget(body)
    forget = None
    if voices:
        # In a card of its own, with each person's badge, as on the People page.
        card = QFrame()
        card.setObjectName("message_card")
        inside = QVBoxLayout(card)
        inside.setContentsMargins(12, 10, 12, 10)
        inside.setSpacing(8)
        forget = QCheckBox("Also forget the voices learned from it")
        forget.setAccessibleDescription(", ".join(voices))
        forget.setToolTip(
            "Left unticked, these people are still named automatically in later meetings. "
            "Ticked, only their voiceprints from this meeting are deleted."
        )
        inside.addWidget(forget)
        people = FlowLayout(spacing=6)
        for index, name in enumerate(voices):
            chip = QFrame()
            chip.setObjectName("message_chip")
            row = QHBoxLayout(chip)
            row.setContentsMargins(2, 2, 10, 2)
            row.setSpacing(6)
            row.addWidget(Initials(name, index, 20))
            row.addWidget(QLabel(name))
            people.addWidget(chip)
        inside.addLayout(people)
        unticked = QLabel("Left unticked, they are still named automatically in later meetings.")
        unticked.setObjectName("message_note")
        unticked.setWordWrap(True)
        inside.addWidget(unticked)
        box.add_widget(card)
    delete = box.add_button("Delete", QMessageBox.StandardButton.Yes, "destructive")
    cancel = box.add_button("Cancel", QMessageBox.StandardButton.Cancel)
    box.set_default(cancel)
    box.set_escape(cancel)
    box.exec()
    answer = box.clickedButton() is delete, bool(forget and forget.isChecked())
    box.deleteLater()  # one is made for each question: none is kept with the window
    return answer


def open_folder(folder: str) -> None:
    """Show a meeting's folder in Explorer, or open a file such as a log. A function of its own, so tests can stand in for it."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def log_problem(data_dir: Path, what: str) -> None:
    """Write the error being handled to the log in the data folder, quietly: for a problem the user
    need not stop for, such as one failed check for a Teams meeting."""
    try:
        with (Path(data_dir) / LOG_FILE).open("a", encoding="utf-8") as log:
            log.write(f"\n{datetime.now().isoformat(timespec='seconds')} {what}\n{traceback.format_exc()}")
    except OSError:
        pass


def _folder_key(folder: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(folder)))


def restore_returned_meetings(db: Database, meetings_dir: Path) -> list[str]:
    """Put back in the list any meeting folder that is on disk but not in the database: one restored
    from the Recycle Bin after it was deleted. It is processed if it has a transcript, otherwise not
    processed yet. Only the folders not in the database are read, so a long list costs one look at
    the folder. Returns the folders put back."""
    try:
        folders = [entry for entry in os.scandir(meetings_dir) if entry.is_dir()]
    except OSError:
        return []  # no meetings folder yet
    known = {_folder_key(meeting.folder) for meeting in db.meetings()}
    restored = []
    for entry in folders:
        folder = Path(entry.path)
        if _folder_key(folder) in known or not (folder / MEETING_JSON).is_file():
            continue
        try:
            meeting = json.loads((folder / MEETING_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meeting = {}
        meeting = meeting if isinstance(meeting, dict) else {}
        started = meeting.get("started_at") if isinstance(meeting.get("started_at"), str) else None
        if started is None:
            try:  # the folder is named after when the recording began (record_view.py)
                started = meeting_folder_time(folder.name).astimezone().isoformat(timespec="seconds")
            except ValueError:
                pass
        mode = meeting.get("mode") if isinstance(meeting.get("mode"), str) else None
        status = "done" if (folder / TRANSCRIPT_JSON).is_file() else "recorded"
        db.add_meeting(folder, started, mode, status, uid=meeting.get("uid"))  # the same meeting as before it went
        restored.append(str(folder))
    return restored


def library_origin(meeting: Meeting, library: dict) -> str | None:
    """The computer that recorded a meeting from the shared library, if another one did; else None."""
    known = library.get(meeting.uid) if meeting.uid else None
    if known is None or known[2]:
        return None
    return known[1] or "another computer"


def has_sound(meeting: Meeting) -> bool:
    return any((Path(meeting.folder) / name).is_file() for name in TRACK_FILES.values())


# Meetings left unfinished when the app closed are processed at the next start (MainWindow.process_unfinished).
# Both settings hold a JSON list of meeting folders.
LEFT_AT_CLOSE_SETTING = "left_at_close"  # recorded, and stopped or still waiting as the app closed
TRIED_AT_START_SETTING = "tried_at_start"  # already started by itself once: never a second time
TRIED_KEPT = 200


def _folders_in(setting: str | None) -> list[str]:
    """The meeting folders a setting lists; none if it is missing or cannot be read."""
    try:
        found = json.loads(setting) if setting else []
    except ValueError:
        return []
    return [folder for folder in found if isinstance(folder, str)] if isinstance(found, list) else []


def meeting_kind(meeting: Meeting) -> str:
    return MODE_LABELS.get(meeting.mode, "").split(" (")[0]


def meeting_status(meeting: Meeting, queued: bool = False, recording: bool = True, processing: bool = True) -> str:
    """The badge to show, from the stored status and what is happening now.

    `queued`: the meeting is in line behind the one being processed, so it is "waiting" (also when
    it is being processed again). `recording` and `processing`: this meeting is the one being
    recorded, or processed, right now. One stored as recording or processing that is not (the app
    closed part way) is "interrupted"."""
    status = meeting.status or ""
    if queued and status != "recording":
        return "waiting"
    if (status == "recording" and not recording) or (status == "processing" and not processing):
        return "interrupted"
    return status


def meeting_label(meeting: Meeting, status: str | None = None) -> str:
    text = STATUS_TEXT.get(status or meeting.status, status or meeting.status or "")
    return f"{meeting_when(meeting)}\n{meeting_kind(meeting)}{' · ' + text if text else ''}"


def trash_icon(colour_name: str = "doubt_ink", size: int = 16) -> QIcon:
    """A bin, drawn in one of the look's colours, for the Delete action."""
    scale = 3  # drawn large, so it stays sharp on a high-resolution screen
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale * size / 16, scale * size / 16)
    pen = QPen(theme.colour(colour_name), 1.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.drawLine(QPointF(2.8, 4.4), QPointF(13.2, 4.4))  # the lid
    painter.drawPolyline([QPointF(6.2, 4.4), QPointF(6.2, 2.6), QPointF(9.8, 2.6), QPointF(9.8, 4.4)])  # its handle
    painter.drawPolyline([QPointF(4.2, 4.4), QPointF(5.0, 13.4), QPointF(11.0, 13.4), QPointF(11.8, 4.4)])  # the bin
    painter.drawLine(QPointF(6.9, 6.9), QPointF(6.9, 11.0))
    painter.drawLine(QPointF(9.1, 6.9), QPointF(9.1, 11.0))
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return QIcon(pixmap)


def show_menu(menu: QMenu, position: QPoint) -> None:
    """Open a menu and wait until it closes. A function of its own, so tests can stand in for it."""
    menu.exec(position)


class _MeetingDelegate(QStyledItemDelegate):
    """Draws the list, as Outlook's mail list. A group's heading: an arrow showing whether it is open or
    folded, its name, and how many meetings it holds in a small pill. A meeting: a flat row with a fine
    line under it; its subject (or day) in bold with the time (or day) at the right; under it the rest,
    and a badge while it is not yet processed. The selected row is washed pale blue with a short bar at its
    left edge. The "⋯" button that opens the meeting's menu shows on the selected row and under the pointer."""

    PAD, GAP = 9, 0
    HEADING_HEIGHT = 34
    MORE_WIDTH, MORE_HEIGHT = 26, 22  # the "⋯" button

    def __init__(self, parent=None):
        super().__init__(parent)
        self.phase = 0.0  # 0 to 1, moved on by the main window while a badge is animated
        self.hover_more = -1  # the row whose "⋯" button the pointer is over
        self.menu_row = -1  # the row whose menu is open, so its button stays lit

    @classmethod
    def more_rect(cls, rect: QRect) -> QRectF:
        """Where the "⋯" button is in a row: at the right of the second line, under the time."""
        box = QRectF(rect).adjusted(0.5, 0.5, -0.5, -cls.GAP - 0.5)
        line = (box.height() - 2 * cls.PAD - 6) / 2  # one line of text (sizeHint: two lines, 6 apart, padded)
        middle = box.bottom() - cls.PAD - line / 2
        return QRectF(box.right() - 6 - cls.MORE_WIDTH, middle - cls.MORE_HEIGHT / 2, cls.MORE_WIDTH, cls.MORE_HEIGHT)

    def _paint_more(self, painter: QPainter, area: QRectF, active: bool) -> None:
        if active:
            shade = QColor(theme.colour("ink"))
            shade.setAlphaF(0.1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(shade)
            painter.drawRoundedRect(area, 4, 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.colour("ink" if active else "muted"))
        centre = area.center()
        for step in (-5, 0, 5):
            painter.drawEllipse(QPointF(centre.x() + step, centre.y()), 1.7, 1.7)

    def sizeHint(self, option, index) -> QSize:
        if index.data(_HEADING) is not None:
            return QSize(120, self.HEADING_HEIGHT)
        line = option.fontMetrics.height()
        return QSize(120, line * 2 + 6 + 2 * self.PAD + self.GAP)

    def _paint_heading(self, painter: QPainter, option, heading: tuple) -> None:
        name, count, is_open, foldable = heading
        box = QRectF(option.rect).adjusted(0.5, 2.5, -0.5, -2.5)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if foldable and option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("raised"))
            painter.drawRoundedRect(box, 4, 4)
        ink = theme.colour("ink_2")
        left = box.left() + 10
        if foldable:  # an arrow: down while open, right while folded
            pen = QPen(ink, 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            x, y = left + 4, box.center().y()
            if is_open:
                points = [QPointF(x - 3.5, y - 1.8), QPointF(x, y + 1.8), QPointF(x + 3.5, y - 1.8)]
            else:
                points = [QPointF(x - 1.8, y - 3.5), QPointF(x + 1.8, y), QPointF(x - 1.8, y + 3.5)]
            painter.drawPolyline(points)
            left += 16
        # The count in a small grey pill just after the name, so the two read together.
        small = QFont(option.font)
        small.setPointSizeF(max(option.font.pointSizeF() - 1.5, 7))
        small.setWeight(QFont.Weight.DemiBold)
        small_metrics = QFontMetrics(small)
        number = str(count)
        pill_height = small_metrics.height() + 2
        pill_width = max(small_metrics.horizontalAdvance(number) + 12, pill_height)
        font = QFont(option.font)
        font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        room = int(box.right() - 10 - pill_width - 8 - left)
        shown = metrics.elidedText(name, Qt.TextElideMode.ElideRight, max(room, 0))
        painter.setFont(font)
        painter.setPen(ink)
        painter.drawText(QRectF(left, box.top(), room, box.height()), Qt.AlignmentFlag.AlignVCenter, shown)
        pill = QRectF(left + metrics.horizontalAdvance(shown) + 8, box.center().y() - pill_height / 2, pill_width, pill_height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.colour("chip_bg"))
        painter.drawRoundedRect(pill, pill_height / 2, pill_height / 2)
        painter.setFont(small)
        painter.setPen(ink)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, number)
        painter.restore()

    def paint(self, painter: QPainter, option, index) -> None:
        heading = index.data(_HEADING)
        if heading is not None:
            self._paint_heading(painter, option, heading)
            return
        title, detail, status, status_text, aside = index.data(_DETAILS)
        box = QRectF(option.rect).adjusted(0, 0, 0, -self.GAP)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        pointed_at = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if selected:
            painter.setBrush(theme.colour("accent_soft"))
            painter.drawRect(box)
            bar = box.height() * 0.45
            painter.setBrush(theme.colour("accent"))
            painter.drawRoundedRect(QRectF(box.left(), box.center().y() - bar / 2, 3, bar), 1.5, 1.5)
        elif pointed_at:
            painter.setBrush(theme.colour("raised"))
            painter.drawRect(box)
        painter.fillRect(QRectF(box.left(), box.bottom() - 0.5, box.width(), 1), theme.colour("line_soft"))

        left = box.left() + 14
        right = box.right() - 8
        more = self.more_rect(option.rect)
        if selected or pointed_at or index.row() == self.menu_row:
            self._paint_more(painter, more, index.row() in (self.hover_more, self.menu_row))
        strong = QFont(option.font)
        strong.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(strong)
        top = box.top() + self.PAD
        small = QFont(option.font)
        small.setPointSizeF(max(option.font.pointSizeF() - 0.5, 7))
        small_metrics = QFontMetrics(small)
        # The time (or day) at the right of the first line, and the subject (or day) up to it.
        aside_width = small_metrics.horizontalAdvance(aside) if aside else 0
        if aside:
            painter.setFont(small)
            painter.setPen(theme.colour("ink_2"))
            painter.drawText(QRectF(right - aside_width, top, aside_width, metrics.height()),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, aside)
        room = int(right - (aside_width + 10 if aside else 0) - left)
        painter.setFont(strong)
        painter.setPen(theme.colour("ink"))
        painter.drawText(QRectF(left, top, room, metrics.height()), Qt.AlignmentFlag.AlignVCenter,
                         metrics.elidedText(title, Qt.TextElideMode.ElideRight, room))

        metrics = small_metrics
        top += option.fontMetrics.height() + 6
        room = int(more.left() - 4 - left)  # the second line stops short of the "⋯" button
        painter.setFont(small)
        painter.setPen(theme.colour("muted"))
        words = status_text[:1].upper() + status_text[1:] if status_text and status not in QUIET_STATUSES else ""
        label = QFont(small)
        label.setWeight(QFont.Weight.Medium)  # as the transcript's badges: a filled badge needs no extra weight
        icon = STATUS_ICONS.get(status, "ring")
        # The badge matters more than the line beside it, so the line gives way to it.
        text_room = max(room - badge_width(words, label, icon) - 8, 0) if words else room
        shown = metrics.elidedText(detail, Qt.TextElideMode.ElideRight, text_room) if detail else ""
        painter.drawText(QRectF(left, top, text_room, metrics.height()), Qt.AlignmentFlag.AlignVCenter, shown)
        if words:
            draw_badge(
                painter, left + (metrics.horizontalAdvance(shown) + 8 if shown else 0), top - 2, words,
                label, STATUS_INKS.get(status, "ink_2"), icon,
                phase=self.phase, max_right=left + room, wash=STATUS_WASHES.get(status),
            )
        painter.restore()


class _LibraryRelay(QObject):
    """Brings word from the shared library's thread (app/library_sync.py) to the window's: people changed."""

    changed = Signal()


class _ServerCheck(QThread):
    """Asks the processing server whether it answers now, off the window's thread. True when it answers,
    even to refuse: the meetings waiting are then sent, and fail with its words or are processed here,
    rather than wait for ever."""

    done = Signal(bool)

    def __init__(self, client: remote.Client, parent=None):
        super().__init__(parent)
        self._client = client

    def run(self) -> None:
        try:
            remote.check_server(self._client)
        except remote.Unreachable:
            self.done.emit(False)
        except Exception:  # noqa: BLE001 - it answered, or something else is wrong: waiting will not help
            self.done.emit(True)
        else:
            self.done.emit(True)


class MainWindow(QMainWindow):
    def __init__(self, data_dir: Path | None = None):
        super().__init__()
        self.setWindowTitle("Afterword")
        self._data_dir = data_dir or app_data_dir()
        self._db_path = self._data_dir / DB_FILE
        self.db = Database(self._db_path)
        # The look follows the computer's own setting until Light or Dark is picked, and again once
        # Match Windows is; while it does, a change to Windows' setting changes it here too.
        theme.apply(QApplication.instance(), theme.chosen_look(self.db.get_setting(theme.THEME_SETTING)))
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._windows_look_changed)
        # A meeting deleted to the Recycle Bin and restored from it comes back to the list.
        restore_returned_meetings(self.db, self._data_dir / MEETINGS_DIR)
        self._queue: list[str] = []  # recorded meetings waiting for the pipeline
        self._recording_folder: str | None = None  # the meeting being recorded now, if any
        self._processing_folder: str | None = None  # the meeting being processed now, if any
        self._probe = None  # set by watch_meetings()
        self._about_to_join = None  # set by watch_meetings(): is Teams showing its pre-join screen?
        self._polls = 0
        self._probe_failing = False  # the last check for a Teams meeting failed (and was logged)
        self._probe_noted: str | None = None  # the recording a failed check has been mentioned for, by the clock
        self._detector = teams.MeetingDetector()
        self._meeting_timer = QTimer(self)
        self._meeting_timer.setInterval(MEETING_POLL_MS)
        self._meeting_timer.timeout.connect(self._poll_meeting)
        self._selected_id: int | None = None  # the meeting whose transcript is open
        self._show_side = False  # in a narrow window: the sidebar is in front, not the view
        self._tray: Tray | None = None  # set by use_tray(): closing the window then hides it
        self._quitting = False  # Quit was chosen, so closing the window ends the app
        self._shut = False  # shut_down() has run
        self._ready_folder: str | None = None  # the transcript a "Transcript ready" notification opens
        # Meetings waiting for the processing server are sent once it answers again (app/remote.py).
        self._server_timer = QTimer(self)
        self._server_timer.setInterval(SERVER_CHECK_MS)
        self._server_timer.timeout.connect(self._check_server)
        self._server_check: _ServerCheck | None = None
        self._server_message = ""  # why the last meeting is waiting for the server, for its tooltip
        # Recordings kept longer than Settings says are deleted (app/keep_recordings.py): soon after starting,
        # then every hour. Timers of the window's own, so none outlives it.
        self._recordings_first = QTimer(self)
        self._recordings_first.setSingleShot(True)
        self._recordings_first.setInterval(keep_recordings.FIRST_CHECK_MS)
        self._recordings_first.timeout.connect(self.drop_old_recordings)
        self._recordings_timer = QTimer(self)
        self._recordings_timer.setInterval(keep_recordings.CHECK_EVERY_MS)
        self._recordings_timer.timeout.connect(self.drop_old_recordings)
        self._closing_dialogs: list[QWidget] = []  # closed Settings, deleted once their threads end
        self._watched_threads: set = set()

        # The rail down the left edge, as in Outlook: Meetings and People, then Settings (the look is chosen there).
        self._look_on_trial: str | None = None  # a look picked in Settings and shown, not yet saved
        self._stale_look: set[QWidget] = set()  # pages still in the look before the last switch (_restyle_when_shown)
        self._rail = Rail()
        self._rail.meetings.clicked.connect(self.show_meetings)
        self._rail.people.clicked.connect(self.show_people)
        self._rail.settings.clicked.connect(self.open_settings)
        self._people, self._settings = self._rail.people, self._rail.settings
        self._view_before_people: tuple[QWidget | None, str | None] = (None, None)  # where Meetings goes back to

        # The sidebar's meetings, top to bottom: the heading and New recording, finding a meeting, the meetings.
        # Processing goes under them, and under the list of people on the People page.
        name = QLabel("Meetings")
        name.setProperty("role", "appname")
        self._new = QPushButton("New recording")
        self._new.setProperty("kind", "primary")
        self._new.clicked.connect(self.show_record)
        head = QHBoxLayout()
        head.addWidget(name)
        head.addStretch()
        head.addWidget(self._new)

        # Find a meeting: by words (subject, attendees, kind, date), or by the days picked on a calendar.
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search meetings")
        self._search.setAccessibleName("Search meetings")
        self._search.setToolTip("Search the subjects, attendees, kinds of meeting and dates")
        self._search.setClearButtonEnabled(True)
        self._search_icon = self._search.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition)
        self._search.textChanged.connect(self._search_changed)
        self._dates = QPushButton()
        self._dates.setAccessibleName("Pick dates")
        self._dates.setToolTip("Show the meetings of a day, a week or a month")
        self._dates.clicked.connect(self._open_dates)
        self._dates_shown: meeting_list.DateRange | None = None  # the days the list is cut down to
        self._pane_turned_to: object = ()  # the dates the pane's calendar last turned its page for; () for none yet
        self._meeting_days: set = set()  # the days with a meeting, for the calendar's dots
        self._date_popup: meeting_list.DatePopup | None = None  # made the first time it opens
        self._shown_dates = QPushButton()  # names the days shown; clicking it shows them all again
        self._shown_dates.setProperty("kind", "accent")
        self._shown_dates.setProperty("small", "true")
        self._shown_dates.setToolTip("Show every meeting again")
        self._shown_dates.clicked.connect(self._show_all_dates)
        self._shown_dates.hide()
        # Says that the boxes under the calendar leave meetings out, even while the calendar's column is
        # hidden; clicking it shows them all again.
        self._filtered = QPushButton("Filtered · Show all")
        self._filtered.setProperty("kind", "accent")
        self._filtered.setProperty("small", "true")
        self._filtered.setAccessibleName("Some meetings are hidden by the boxes under the calendar. Show all")
        self._filtered.setToolTip("Show every kind of meeting again, not only some")
        self._filtered.clicked.connect(self._clear_filters)
        self._filtered.hide()
        for chip in (self._shown_dates, self._filtered):
            chip.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # the close icon (_refresh_icons) after the words
        # Beside it, as in Outlook: how many meetings the list holds, and a step to today, earlier or later.
        self._count = QLabel()
        self._count.setProperty("role", "small")
        self._today = QPushButton("Today")
        self._today.setProperty("small", "true")
        self._today.clicked.connect(self._show_today)
        self._earlier, self._later = QPushButton(), QPushButton()
        for button, direction in ((self._earlier, -1), (self._later, 1)):
            button.setProperty("nav", "true")  # a square the height of a small button (theme.py)
            button.clicked.connect(lambda _=False, step=direction: self._step_dates(step))
        # The three stay together: in a narrow sidebar, or with long dates, they move to a line of their own.
        # With the calendar's column in view they are hidden: its calendar and rows do the same.
        self._steps = steps = QWidget()
        steps_row = QHBoxLayout(steps)
        steps_row.setContentsMargins(0, 0, 0, 0)
        steps_row.setSpacing(4)
        for button in (self._today, self._earlier, self._later):
            steps_row.addWidget(button)
        shown = FlowLayout()
        shown.addWidget(self._shown_dates)
        shown.addWidget(self._filtered)
        shown.addWidget(self._count)
        shown.addStretch()
        shown.addWidget(steps)
        self._open_groups: dict[str, bool] = {}  # groups opened or folded by hand, by heading
        find = QHBoxLayout()
        find.setSpacing(6)
        find.addWidget(self._search, 1)
        find.addWidget(self._dates)
        self._no_match = QLabel("No meetings match.")
        self._no_match.setProperty("role", "muted")
        self._no_match.setWordWrap(True)
        self._no_match.hide()
        self._list = meeting_list.MeetingList()
        self._list.setAccessibleName("Meetings")
        self._list.setAccessibleDescription(
            "Arrow keys show a meeting, Enter opens it, and the Menu key or Shift+F10 opens its other actions."
        )
        self._delegate = _MeetingDelegate(self._list)
        self._list.setItemDelegate(self._delegate)
        self._frame = 0
        self._animation = QTimer(self)  # runs only while a meeting is recording or processing
        self._animation.setInterval(ANIMATION_MS)
        self._animation.timeout.connect(self._animate_badges)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._list.itemClicked.connect(self._meeting_clicked)
        self._list.itemDoubleClicked.connect(self._meeting_double_clicked)
        # The arrow keys show the meeting moved to, as a click does.
        self._list.moved_by_keys.connect(self._show_current)
        # Enter opens the selected meeting's transcript, as a double-click does.
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            enter = QShortcut(QKeySequence(key), self._list)
            enter.setContext(Qt.ShortcutContext.WidgetShortcut)
            enter.activated.connect(self._open_current)
        # Each meeting's "⋯" button opens its menu; the list's viewport handles the clicks on it. The
        # right mouse button, the Menu key and Shift+F10 open the same menu.
        self._list.viewport().setMouseTracking(True)
        self._list.viewport().installEventFilter(self)
        self._list.menu_asked.connect(self._open_meeting_menu)
        # Or select a meeting and press Delete.
        delete_key = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self._list)
        delete_key.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete_key.activated.connect(self._delete_current)
        self.processing_view = ProcessingView()
        self.processing_view.finished.connect(self._processing_finished)
        self.processing_view.server_unavailable.connect(self._waiting_for_server)
        self.processing_view.stop_requested.connect(self._stop_current)
        meetings_side = QWidget()
        meetings_layout = QVBoxLayout(meetings_side)
        meetings_layout.setContentsMargins(0, 0, 0, 0)
        meetings_layout.setSpacing(12)
        meetings_layout.addLayout(head)
        meetings_layout.addLayout(find)
        meetings_layout.addLayout(shown)
        meetings_layout.addWidget(self._no_match)
        meetings_layout.addWidget(self._list, 1)

        self.record_view = RecordView(self.db)
        self.record_view.recording_started.connect(self._recording_started)
        self.record_view.recorded.connect(self._recorded)
        self.record_view.recorded.connect(self._name_new_button)  # kept apart: quitting disconnects _recorded
        self.record_view.recording_problem.connect(self._recording_problem)
        # The AI service's summaries and word corrections, asked for in the background; it also notices when the computer comes online.
        self.ai = AIService(self.db, self._data_dir, self)
        self.transcript_view = TranscriptView(self.db, ai_service=self.ai)
        self.transcript_view.flags_changed.connect(self._flags_changed)
        self.transcript_view.reprocess_requested.connect(self.reprocess)
        self.transcript_view.settings_requested.connect(self.open_ai_settings)
        self._teams_worker: teams_naming.TeamsNamesWorker | None = None
        self.transcript_view.teams_names_requested.connect(lambda folder: self.name_from_teams(folder, asked=True))
        self.pending_view = PendingView()  # a meeting with no transcript yet: being processed, or waiting its turn
        self.pending_view.action.connect(self._pending_action)
        self.people_view = PeopleView(self.db, self._data_dir, lambda: self.record_view.is_recording)
        self.people_view.open_meeting.connect(self.open_preview)
        self.people_view.person_picked.connect(self._person_picked)
        # People and voices in step with the shared library on the processing server, once ticked in Settings.
        self._library_relay = _LibraryRelay(self)
        self._library_relay.changed.connect(self._library_changed)
        self._library_sync: library_sync.LibrarySync | None = None
        self._start_library_sync()
        # A processed meeting at a glance: who spoke and its summary.
        self.meeting_preview = MeetingPreview(self.db, self.ai)
        self.meeting_preview.try_again.connect(self._try_again_from_preview)
        # Over the summary and the transcript, which are a processed meeting's two tabs: its name, the
        # tabs, and Focus, which hides the calendar and the meetings list to give the meeting the window.
        self._meeting_header = MeetingHeader(self.db)  # the database says who is You and whose voices are known
        # The transcript's name is the heading's; its tools for the whole meeting sit beside the tabs.
        self._meeting_header.set_tools(self.transcript_view.use_window_heading())
        self._meeting_header.set_tools(self.meeting_preview.tools, meeting_header.SUMMARY)  # Copy, Edit prompt, Summarise
        self._meeting_header.tab_picked.connect(self._tab_picked)
        self._meeting_header.focus_changed.connect(self._set_focus)
        self._focus = False
        self._meeting_tab = meeting_header.SUMMARY  # the tab a meeting picked in the list opens on: the last one shown
        self.processing_view.progress.connect(self._processing_progress)
        self._stack = QStackedWidget()
        for view in (self.record_view, self.transcript_view, self.pending_view, self.people_view, self.meeting_preview):
            self._stack.addWidget(view)

        # The sidebar's column, as in Outlook, belongs to the page in front: the meetings, or on the People
        # page its list of people. Processing stays at its foot on both.
        self._side_pages = QStackedWidget()
        self._side_pages.addWidget(meetings_side)
        self._side_pages.addWidget(self.people_view.side_panel)
        self._side = QFrame()
        self._side.setObjectName("sidebar")
        self._side.setMinimumWidth(232)
        side_layout = QVBoxLayout(self._side)
        side_layout.setContentsMargins(12, 14, 12, 12)
        side_layout.setSpacing(12)
        side_layout.addWidget(self._side_pages, 1)
        side_layout.addWidget(self.processing_view)

        # The calendar's own column, in a wide window: the month, and which meetings to show.
        self._calendar_pane = meeting_list.CalendarPane({key: label.split(" (")[0] for key, label in MODE_LABELS.items()})
        self._calendar_pane.picked.connect(self.show_dates)
        self._calendar_pane.filters_changed.connect(self.refresh_meetings)

        # In a narrow window the sidebar and the view take turns; the rail's Meetings brings the sidebar back.
        self._content = QWidget()
        content_layout = QVBoxLayout(self._content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self._meeting_header)
        content_layout.addWidget(self._stack, 1)

        splitter = QSplitter()
        splitter.setHandleWidth(1)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._calendar_pane)
        splitter.addWidget(self._side)
        splitter.addWidget(self._content)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 0)
        splitter.setStretchFactor(2, 1)
        pane = meeting_list.CalendarPane.WIDTH
        splitter.setSizes([pane, SIDEBAR_WIDTH, 1280 - rail.WIDTH - SIDEBAR_WIDTH - pane])
        # The rail stays put, outside the splitter: it is never dragged narrower or wider.
        central = QWidget()
        central_layout = QHBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        central_layout.addWidget(self._rail)
        central_layout.addWidget(splitter, 1)
        self.setCentralWidget(central)
        self._splitter = splitter
        self._slide: slide.ColumnSlide | None = None  # the columns sliding away or back (_sliding)
        # A meeting's transcript is built out of sight a moment after its Summary shows (_get_transcript_ready); a
        # click on another meeting before then puts it off again, so going down the list builds none on the way.
        self._ready_folder: str | None = None
        self._ready_timer = QTimer(self)
        self._ready_timer.setSingleShot(True)
        self._ready_timer.setInterval(READY_AFTER_MS)
        self._ready_timer.timeout.connect(self._get_transcript_ready)
        self._sliding_depth = 0

        # Fit the screen it opens on: a small laptop or a tablet gets a smaller window, never one that hangs off the edge.
        self.setMinimumSize(360, 480)
        screen = QGuiApplication.primaryScreen()
        room = screen.availableGeometry().size() if screen else QSize(1320, 860)
        self.resize(min(1280, room.width() - 40), min(800, room.height() - 60))

        self._refresh_icons()
        self._apply_layout()
        self.refresh_meetings()
        # Meetings still waiting for a summary from an earlier session, once the window is up.
        QTimer.singleShot(0, self.ai.run_pending)
        self._recordings_first.start()
        self._recordings_timer.start()

    # The look

    def set_theme(self, name: str) -> None:
        """Switch to the light or the dark look, or with theme.SYSTEM to Windows' own, and remember the choice."""
        choice = name if name in (theme.LIGHT, theme.DARK, theme.SYSTEM) else theme.DARK
        self.db.set_setting(theme.THEME_SETTING, choice)
        self._use_look(theme.chosen_look(choice))

    def preview_look(self, choice: str | None) -> None:
        """Show a look picked in Settings (theme.LIGHT, theme.DARK or theme.SYSTEM) before it is saved;
        None goes back to the saved one. Settings saves the choice itself with Save."""
        self._look_on_trial = choice
        look = theme.chosen_look(self._look_choice())
        if look != theme.current():
            self._use_look(look)

    def _look_choice(self) -> str | None:
        """The look being tried in Settings, or else the saved one."""
        return self._look_on_trial if self._look_on_trial is not None else self.db.get_setting(theme.THEME_SETTING)

    def _use_look(self, name: str) -> None:
        theme.apply(QApplication.instance(), name)
        self._rail.restyle()
        self._refresh_icons()
        self.transcript_view.restyle()  # its icon, and its row and name colours, belong to the look
        # Each page draws itself again in the new look's colours: now if it is in view, else when next shown,
        # so the switch waits only for what can be seen.
        for page in (self.people_view, self.record_view, self.meeting_preview, self._meeting_header):
            self._restyle_when_shown(page)
        self._calendar_pane.restyle()

    def _restyle_when_shown(self, page: QWidget) -> None:
        if page.isVisible():
            self._stale_look.discard(page)
            page.restyle()
        elif page not in self._stale_look:
            self._stale_look.add(page)
            page.installEventFilter(self)  # its Show event restyles it (eventFilter)

    def _windows_look_changed(self, *_) -> None:
        """Windows was switched between light and dark: follow it, unless Light or Dark was picked here."""
        if self._shut:
            return
        look = theme.chosen_look(self._look_choice())
        if look != theme.current():
            self._use_look(look)

    def _refresh_icons(self) -> None:
        self._new.setIcon(theme.icon("mic" if self.record_view.is_recording else "plus", "on_accent"))
        self._search_icon.setIcon(theme.icon("search", "muted"))
        self._dates.setIcon(theme.icon("calendar", "accent_ink" if self._dates_shown else "ink_2"))
        self._earlier.setIcon(theme.icon("back", "ink_2"))
        self._later.setIcon(theme.icon("next", "ink_2"))
        for chip in (self._shown_dates, self._filtered):  # a drawn cross at the end, not a typed "×"
            chip.setIcon(theme.icon("close", "accent_ink", size=12))

    # Fitting the window

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._end_slide()  # the picture is of the old size
        self._apply_layout()

    def _sliding(self, change) -> None:
        """Run `change`, and if it hid or showed the calendar or the meetings column, slide them away or back
        (slide.py) rather than have everything right of them jump in one frame. A change made inside another
        one slides with it."""
        if self._sliding_depth:
            change()
            return
        self._end_slide()
        splitter = self._splitter
        before = self._content.x()
        # Only the columns are pictured, not the meeting beside them: drawing all of it would add to the wait.
        moving = self.isVisible() and self._content.isVisible() and slide.motion_on()
        picture = splitter.grab(QRect(0, 0, before, splitter.height())) if moving else None
        self._sliding_depth += 1
        try:
            change()
        finally:
            self._sliding_depth -= 1
        if picture is None:
            return
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)  # the columns' new places, now
        after = self._content.x()
        if after == before or not self._content.isVisible():
            return
        showing = after > before
        now = splitter.grab(QRect(0, 0, max(before, after) + slide.MARGIN_ROOM, splitter.height()))
        wide = now if showing else picture  # the columns shown: as they will be, or as they were
        at = QRect(splitter.mapTo(self.centralWidget(), QPoint(0, 0)), QSize(max(before, after), splitter.height()))
        self._slide = slide.ColumnSlide(self.centralWidget(), at, wide, now, abs(after - before), showing)
        self._slide.ended.connect(self._slide_ended)
        self.transcript_view.hold_fitting(True)  # its lines out of sight wait: fitting them would hold frames back

    def _slide_ended(self) -> None:
        self.transcript_view.hold_fitting(False)
        if self._slide is self.sender():
            self._slide = None

    def _end_slide(self) -> None:
        if self._slide is not None:
            self._slide.end()  # its ended clears _slide
            self._slide = None

    def _apply_layout(self, current: QWidget | None = None) -> None:
        """Show or hide the columns for the page in front, or for `current`, the page about to be."""
        narrow = self.width() < NARROW_BELOW
        current = self._stack.currentWidget() if current is None else current
        # A processed meeting's summary or transcript: the heading with its tabs goes over it, and Focus
        # can hide the calendar and the meetings list. A narrow window shows one thing at a time anyway.
        meeting_shown = current in (self.meeting_preview, self.transcript_view)
        focused = self._focus and meeting_shown and not narrow
        self._meeting_header.setVisible(meeting_shown)
        self._meeting_header.focus_button.setVisible(not narrow)
        # The calendar's column goes with the meetings: beside a transcript or the People page, which
        # need the width, the calendar button opens it instead.
        browsing = current in (self.record_view, self.meeting_preview, self.pending_view)
        wide = self.width() >= CALENDAR_PANE_FROM and browsing and not focused
        self._calendar_pane.setVisible(wide)
        self._dates.setVisible(not wide)  # the pane's calendar is always in view
        self._steps.setVisible(not wide)
        self._filtered.setVisible(self._calendar_pane.filtering() and not wide)
        people = current is self.people_view
        self._side_pages.setCurrentIndex(1 if people else 0)  # on People, the column lists the people
        self._side.setMaximumWidth(_NO_LIMIT if narrow else SIDEBAR_MAX)
        self._side.setVisible((not narrow or self._show_side) and not focused)
        self._content.setVisible(not narrow or not self._show_side)
        if self._rail.compact != narrow:
            self._rail.set_compact(narrow)
        self._rail.show_page(people)  # its list in the column, or the person picked
        self.processing_view.set_compact(self.height() < SHORT_BELOW)

    def show_sidebar(self) -> None:
        """In a narrow window, bring the sidebar back in front of the view."""
        self._show_side = True
        self._apply_layout()

    def show_meetings(self) -> None:
        """The rail's Meetings: from the People page, back to the meeting that was open before it (or
        New recording); in a narrow window, the meetings list in front. In Focus, it brings back the
        calendar and the meetings list."""
        if self._focus:
            self._set_focus(False)
        if self._stack.currentWidget() is self.people_view:
            view, folder = self._view_before_people
            meeting = self._meeting_for(folder) if folder else None
            if meeting is None:
                self.show_record()
            elif view is self.transcript_view and self._showing(folder):
                self._show_transcript_again(folder)
            elif (Path(folder) / TRANSCRIPT_JSON).is_file():
                self.open_preview(folder)
            elif view is self.pending_view:
                self.open_pending(folder)
            else:
                self.show_record()
        if self.width() < NARROW_BELOW:
            self.show_sidebar()
        else:
            self._apply_layout()

    def _show_view(self, view: QWidget) -> None:
        # A line or clip playing on the page being left stops with it.
        if view is not self.transcript_view:
            self.transcript_view.stop_playback()
        if view is not self.people_view:
            self.people_view.stop_playback()
        if view is self.transcript_view or view is self.meeting_preview:
            self._meeting_tab = meeting_header.TRANSCRIPT if view is self.transcript_view else meeting_header.SUMMARY
            self._meeting_header.set_tab(self._meeting_tab)
        elif self._focus:
            self._set_focus(False)  # Focus is for a meeting: any other page has the meetings list beside it
        self._show_side = False
        if view is self.transcript_view and self._stack.currentWidget() is not view:
            # The transcript is the costly page to lay out: the columns it gives up go first, so that it is laid out
            # once, at the width it keeps, and not first squeezed beside the calendar (another layout, and its lines
            # fitted again).
            self._apply_layout(view)
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        self._stack.setCurrentWidget(view)
        self._apply_layout()

    def _set_focus(self, on: bool) -> None:
        """Focus: hide the calendar and the meetings list beside a meeting, or bring them back. They slide."""
        def change():
            self._focus = on
            self._meeting_header.set_focus(on)
            self._apply_layout()

        self._sliding(change)

    def _tab_picked(self, tab: str) -> None:
        """A click on the meeting's Summary or Transcript tab. The calendar, which the transcript gives up
        for its width, slides away or back."""
        folder = self._meeting_header.folder
        if not folder:
            return
        if tab == meeting_header.TRANSCRIPT:
            self._sliding(lambda: self._open_transcript_tab(folder))
        else:
            self._sliding(lambda: self.open_preview(folder))

    def _flags_changed(self, flagged: int) -> None:
        """The transcript was drawn again: its tab says how many lines are left to check."""
        transcript = self.transcript_view.transcript
        if transcript is not None and self._meeting_header.folder and Path(self._meeting_header.folder) == transcript.folder:
            self._meeting_header.set_flagged(flagged)

    # Meetings list

    def refresh_meetings(self) -> None:
        """List the meetings in their groups, newest first, cut down to the search and the dates picked.

        The list is built afresh each time, and kept where it was scrolled to: only a meeting newly
        picked (from a note by the clock, say) is scrolled into view."""
        place = self._list.verticalScrollBar().value()
        before = self._list.currentItem()
        selected_before = before.data(Qt.ItemDataRole.UserRole) if before is not None else None
        self._list.clear()
        moving = waiting_for_server = False
        now = meeting_list.today()
        query = self._search.text().strip()
        pane = self._calendar_pane
        hidden_kinds, attention_only = pane.hidden_kinds(), pane.attention_only()
        filtering = bool(query) or self._dates_shown is not None or pane.filtering()
        meetings = self.db.meetings()
        library = self.db.library_meetings()  # the shared library's meetings (app/library_meetings.py)
        sound_gone = self.db.sound_gone_from_library()
        sound_kept = self.db.sound_in_library()
        self._meeting_days = {when.date() for when in map(meeting_list.started, meetings) if when}
        pane_entries: list[meeting_list.PaneEntry] = []  # every meeting, for the counts in the calendar's column
        groups: dict[str, list] = {}  # by heading, in the order they first come: newest first
        for meeting in meetings:
            status = meeting_status(
                meeting,
                queued=meeting.folder in self._queue,
                recording=meeting.folder == self._recording_folder,
                processing=meeting.folder == self._processing_folder,
            )
            moving = moving or status in ANIMATED
            waiting_for_server = waiting_for_server or status == "server-wait"  # hidden by a search or not
            info = meeting_list.meeting_info(meeting.folder)
            kind, words = meeting_kind(meeting), STATUS_TEXT.get(status, status)
            when = meeting_list.started(meeting)
            pane_entries.append(meeting_list.PaneEntry(when.date() if when else None, meeting.mode, status not in QUIET_STATUSES))
            if filtering and not (
                meeting_list.in_range(meeting, self._dates_shown)
                and meeting.mode not in hidden_kinds
                and not (attention_only and status in QUIET_STATUSES)
                and meeting_list.matches(query, meeting_list.search_text(meeting, info, kind, words))
            ):
                continue
            groups.setdefault(meeting_list.group_of(meeting, now), []).append((meeting, status, info, kind, words))

        showing, matching = 0, sum(len(rows) for rows in groups.values())
        picked = None  # the selected meeting's row
        for heading, rows in groups.items():
            # While searching, every group is open. Otherwise the newest are, up to OPEN_UP_TO
            # meetings, and the group holding the open meeting, unless opened or folded by hand.
            holds_selected = any(meeting.id == self._selected_id for meeting, *_ in rows)
            is_open = filtering or self._open_groups.get(heading, showing < meeting_list.OPEN_UP_TO or holds_selected)
            count = f"{len(rows)} meeting{'' if len(rows) == 1 else 's'}"
            header = QListWidgetItem(f"{heading}, {count}{'' if is_open else ', folded'}")
            header.setFlags(Qt.ItemFlag.ItemIsEnabled)  # not a meeting: it cannot be selected
            header.setData(_HEADING, (heading, len(rows), is_open, not filtering))
            if not filtering:
                header.setToolTip(f"Click to {'fold' if is_open else 'show'} {count}")
            self._list.addItem(header)
            if not is_open:
                continue
            showing += len(rows)
            for meeting, status, info, kind, words in rows:
                item = QListWidgetItem(meeting_label(meeting, status))
                title, aside, detail = meeting_list.row_text(meeting, info, kind, Path(meeting.folder).name)
                elsewhere = library_origin(meeting, library)
                if (elsewhere and not has_sound(meeting)) or keep_recordings.deleted_here(self.db, meeting):
                    # Another computer's, fetched when opened; or this one's, deleted after the time in Settings.
                    on_server = meeting.uid not in sound_gone and (bool(elsewhere) or meeting.uid in sound_kept)
                    where = "sound on the server" if on_server else "sound no longer kept"
                    detail = f"{detail} · {where}" if detail else where
                item.setData(Qt.ItemDataRole.UserRole, meeting.id)
                item.setData(_DETAILS, (title, detail, status, words, aside))
                hint = STATUS_HINTS.get(status, "")
                if elsewhere:
                    hint = f"Recorded on {elsewhere}. {hint}".strip()
                if status == "server-wait" and self._server_message:
                    hint = f"{hint}\n\n{self._server_message}"
                if info.subject:
                    hint = f"{title}\n{meeting_when(meeting)} · {kind}\n{hint}"
                # The subject and the server's words come from outside: never read as rich text.
                item.setToolTip(plain_tip(hint))
                self._list.addItem(item)
                if meeting.id == self._selected_id:
                    picked = item
                    self._list.setCurrentItem(item)

        # Back to where the list was scrolled (setting the current row scrolls to it), unless a meeting
        # was picked from somewhere other than the list and is out of sight.
        self._list.doItemsLayout()  # the rows are laid out now, so the scroll bar has its full range
        self._list.verticalScrollBar().setValue(place)
        if picked is not None and self._selected_id != selected_before:
            self._list.scrollToItem(picked, QAbstractItemView.ScrollHint.EnsureVisible)
        self._no_match.setVisible(filtering and not groups)
        self._filtered.setVisible(pane.filtering() and pane.isHidden())  # in view, the column's rows say so themselves
        # The pane's calendar marks the days with meetings, and the days shown; its page turns only when they change.
        turn = self._pane_turned_to != self._dates_shown
        self._pane_turned_to = self._dates_shown
        pane.picker.show_days(self._meeting_days, self._dates_shown, turn_page=turn)
        pane.set_meetings(pane_entries, self._dates_shown)  # its rows' counts, and the row shown marked
        self._shown_dates.setVisible(self._dates_shown is not None)
        self._count.setVisible(self._dates_shown is None)
        counted = f"{matching} meeting{'' if matching == 1 else 's'}"
        self._count.setText(counted)
        if self._dates_shown is not None:
            words = meeting_list.range_words(self._dates_shown)
            self._shown_dates.setText(f"{meeting_list.short_range(self._dates_shown, now)} · {matching}")
            self._shown_dates.setAccessibleName(f"Showing {words}, {counted}. Show every meeting")
        # The steps say what they lead to; nothing is recorded later than today, so "later" stops there.
        span = meeting_list.span_of(self._dates_shown)
        this = {"day": "today", "month": "this month"}.get(span, "this week")
        self._today.setToolTip(f"Show {this}")
        before, after = (
            ("This week", "This week") if self._dates_shown is None
            else (f"The {span} before", f"The {span} after") if span != "days"
            else ("The days before", "The days after")
        )
        for button, words in ((self._earlier, before), (self._later, after)):
            button.setToolTip(words)
            button.setAccessibleName(words)
        self._later.setEnabled(self._dates_shown is None or self._dates_shown[1] < now)
        if moving and not self._animation.isActive():
            self._animation.start()
        elif not moving:
            self._animation.stop()
            self._delegate.phase = 0.0
        if waiting_for_server and not self._server_timer.isActive() and not self._shut:
            self._server_timer.start()
        elif not waiting_for_server:
            self._server_timer.stop()
        self._update_tray()

    def show_dates(self, chosen: "meeting_list.DateRange | None") -> None:
        """Show only the meetings on these days (first and last, both included), or all with None."""
        self._dates_shown = chosen
        theme.restyle(self._dates, kind="accent" if chosen else "")
        self._refresh_icons()
        self.refresh_meetings()

    def _show_all_dates(self) -> None:
        self.show_dates(None)

    def _show_today(self) -> None:
        self.show_dates(meeting_list.around_today(self._dates_shown, meeting_list.today()))

    def _step_dates(self, direction: int) -> None:
        self.show_dates(meeting_list.stepped(self._dates_shown, direction, meeting_list.today()))

    def _search_changed(self, _text: str) -> None:
        self.refresh_meetings()

    def _open_dates(self) -> None:
        if self._date_popup is None:
            self._date_popup = meeting_list.DatePopup(self)
            self._date_popup.picked.connect(self.show_dates)
        self._date_popup.open_under(self._dates, self._meeting_days, self._dates_shown)

    def _clear_filters(self) -> None:
        self._calendar_pane.clear_filters()  # its filters_changed lists the meetings again

    def _toggle_group(self, heading: tuple) -> None:
        name, _, is_open, foldable = heading
        if foldable:
            self._open_groups[name] = not is_open
            self.refresh_meetings()
            # The list stays where it was; the heading clicked stays in view, and keeps the keyboard's place.
            row = next((self._list.item(i) for i in range(self._list.count())
                        if (self._list.item(i).data(_HEADING) or ("",))[0] == name), None)
            if row is not None:
                self._list.scrollToItem(row, QAbstractItemView.ScrollHint.EnsureVisible)
                if self._list.currentItem() is None or self._list.currentItem().data(_HEADING) is not None:
                    self._list.setCurrentItem(row)

    def _animate_badges(self) -> None:
        self._frame = (self._frame + 1) % ANIMATION_STEPS
        self._delegate.phase = self._frame / ANIMATION_STEPS
        self._list.viewport().update()

    # A meeting's "⋯" button and menu

    def _more_at(self, point: QPoint) -> int:
        """The row whose "⋯" button is at this point in the list, or -1."""
        index = self._list.indexAt(point)
        if not index.isValid() or index.data(_HEADING) is not None:
            return -1
        area = self._delegate.more_rect(self._list.visualRect(index))
        return index.row() if area.contains(QPointF(point)) else -1

    def _set_hover_more(self, row: int) -> None:
        if row != self._delegate.hover_more:
            self._delegate.hover_more = row
            self._list.viewport().update()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Show and watched in self._stale_look:
            # A page left in the old look by a look switch (_restyle_when_shown), now coming into view.
            self._stale_look.discard(watched)
            watched.removeEventFilter(self)
            watched.restyle()
            return False
        if watched is self._list.viewport():
            kind = event.type()
            if kind in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
                self._set_hover_more(self._more_at(event.position().toPoint()))
            elif kind in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
                self._set_hover_more(-1)
            elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
                row = self._more_at(event.position().toPoint())
                if row >= 0:
                    # The button's click is its own: it neither selects the meeting nor opens it.
                    if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                        self._open_meeting_menu(row)
                    return True
            elif kind == QEvent.Type.ToolTip and self._more_at(event.pos()) >= 0:
                QToolTip.showText(event.globalPos(), "More actions", self._list.viewport())
                return True
        return super().eventFilter(watched, event)

    def meeting_menu(self, meeting_id: int) -> QMenu:
        """The menu behind a meeting's "⋯" button (also the list's right-click and Menu key): what can be
        done with it now, then Delete. Each action carries what it does and the meeting (_menu_chosen)."""
        menu = QMenu(self)  # drawn by the theme's stylesheet, as every menu is
        meeting = self._meeting(meeting_id)
        if meeting is not None:
            folder = meeting.folder
            processed = (Path(folder) / TRANSCRIPT_JSON).is_file()
            on_its_way = folder == self._processing_folder or folder in self._queue
            if processed:
                menu.addAction("Open transcript").setData(("open", meeting_id))
            if folder == self._processing_folder and self.processing_view.is_running:
                menu.addAction("Stop processing…").setData(("stop", meeting_id))
            elif folder in self._queue:
                menu.addAction("Remove from the queue").setData(("unqueue", meeting_id))
            if processed and not on_its_way and folder != self._recording_folder:
                menu.addAction("Process again…").setData(("again", meeting_id))
            if Path(folder).is_dir():
                menu.addAction("Show in folder").setData(("folder", meeting_id))
            if menu.actions():
                menu.addSeparator()
        menu.addAction(trash_icon(), "Delete meeting…").setData(("delete", meeting_id))
        menu.triggered.connect(self._menu_chosen)
        return menu

    def _menu_chosen(self, action) -> None:
        what, meeting_id = action.data() or (None, None)
        meeting = self._meeting(meeting_id) if meeting_id is not None else None
        if meeting is None:
            return
        if what == "delete":
            self.delete_meeting(meeting_id)
        elif what == "open" and (Path(meeting.folder) / TRANSCRIPT_JSON).is_file():
            self.open_transcript(meeting.folder)
        elif what == "again":
            self.reprocess(meeting.folder)
        elif what == "stop":
            self.stop_processing(meeting.folder)
        elif what == "unqueue":
            self.remove_from_queue(meeting.folder)
        elif what == "folder":
            open_folder(meeting.folder)

    def _open_meeting_menu(self, row: int, where: QPoint | None = None) -> None:
        """Open a meeting's menu: at `where` on the screen (a right-click), or else under its "⋯" button."""
        item = self._list.item(row)
        if item is None or item.data(Qt.ItemDataRole.UserRole) is None:
            return
        menu = self.meeting_menu(item.data(Qt.ItemDataRole.UserRole))
        if where is None:
            self._list.scrollToItem(item)  # chosen from the keyboard, it may be out of sight
            area = self._delegate.more_rect(self._list.visualItemRect(item))
            # Under the button, lined up with its right edge.
            corner = QPoint(int(area.right()) - menu.sizeHint().width(), int(area.bottom()) + 4)
            where = self._list.viewport().mapToGlobal(corner)
        self._delegate.menu_row = row
        self._list.viewport().update()
        show_menu(menu, where)
        self._delegate.menu_row = -1
        self._list.viewport().update()
        menu.deleteLater()  # one is made each time: none is kept with the window

    def _delete_current(self) -> None:
        item = self._list.currentItem()
        if item is not None and item.data(Qt.ItemDataRole.UserRole) is not None:
            self.delete_meeting(item.data(Qt.ItemDataRole.UserRole))

    def delete_meeting(self, meeting_id: int) -> bool:
        """Delete a meeting, once confirmed: its folder (recordings, transcript, exports) goes to the
        Recycle Bin and it leaves the list. The voices saved from it are kept unless the person
        ticks the box to forget them too. Returns whether it was deleted."""
        meeting = self._meeting(meeting_id)
        if meeting is None:
            return False
        if meeting.folder == self._recording_folder:
            QMessageBox.information(self, "Still recording", "This meeting is being recorded. Stop the recording first, then delete it.")
            return False
        if meeting.folder == self._processing_folder:
            QMessageBox.information(self, "Still processing", "This meeting is being processed. Wait until it has finished, or stop processing it, then delete it.")
            return False
        delete, forget = confirm_delete(self, meeting_when(meeting), self.db.meeting_voices(meeting.id), meeting_title(meeting))
        if not delete:
            return False

        folder = Path(meeting.folder)
        self._release_audio()  # Windows will not move a file the player still has open
        if forget:
            forget_meeting(folder)  # the Recycle Bin must not keep the voices being forgotten
        if folder.is_dir() and is_meeting_folder(folder) and not QFile.moveToTrash(str(folder)):
            answer = QMessageBox.warning(
                self, "Could not delete the meeting",
                f"The folder could not be moved to the Recycle Bin:\n{folder}\n\n"
                "Close any program that has one of its files open, such as an exported transcript, and try again.",
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Open,
            )
            if answer == QMessageBox.StandardButton.Open:
                open_folder(str(folder))
            return False
        self.db.delete_meeting(meeting.id, forget_voices=forget)
        self.ai.forget(meeting.folder)
        if meeting.folder in self._queue:
            self._queue.remove(meeting.folder)
            self._show_waiting()
        if self._selected_id == meeting.id or self._stack.currentWidget() is self.transcript_view and self._showing(meeting.folder):
            self.show_record()
        self.refresh_meetings()
        return True

    def _showing(self, folder: str) -> bool:
        transcript = self.transcript_view.transcript  # a property
        return transcript is not None and transcript.folder == Path(folder)

    def _release_audio(self) -> None:
        """Stop any clip and let go of the file it came from."""
        for player in self.transcript_view.findChildren(QMediaPlayer):
            player.stop()
            player.setSource(QUrl())

    def _meeting(self, meeting_id: int) -> Meeting | None:
        return next((m for m in self.db.meetings() if m.id == meeting_id), None)

    def _meeting_for(self, folder: str) -> Meeting | None:
        return next((m for m in self.db.meetings() if m.folder == folder), None)

    def _meeting_clicked(self, item: QListWidgetItem) -> None:
        if item.data(_HEADING) is not None:
            self._toggle_group(item.data(_HEADING))
            return
        meeting = self._meeting(item.data(Qt.ItemDataRole.UserRole))
        if meeting is None:
            return
        if (Path(meeting.folder) / TRANSCRIPT_JSON).is_file():
            self._open_meeting(meeting)  # on the tab last shown; a double-click opens the transcript
        elif meeting.folder == self._processing_folder or meeting.folder in self._queue:
            self.open_pending(meeting.folder)  # no transcript yet: show where it has got to
        elif meeting.folder == self._recording_folder:
            self.show_record()
        elif meeting.status in ("failed", "server-wait"):
            self.open_pending(meeting.folder)  # why it failed, or why it waits, with Try again
        else:
            # Recorded but never processed, or a recording cut short by a crash.
            self._ask_to_process(meeting.folder)

    def _ask_to_process(self, folder: str) -> None:
        ok, _ = ask_to_process(self, folder, busy=self.processing_view.is_running, server=remote.use_server(self.db))
        if ok:
            self.process(folder)

    def _show_current(self) -> None:
        """The arrow keys moved to a meeting: show it as a click does, but never ask anything. A meeting
        not processed yet shows its own page, with its Process button."""
        item = self._list.currentItem()
        if item is None or item.data(_HEADING) is not None:
            return
        meeting = self._meeting(item.data(Qt.ItemDataRole.UserRole))
        if meeting is None:
            return
        if (Path(meeting.folder) / TRANSCRIPT_JSON).is_file():
            self._open_meeting(meeting)
        elif meeting.folder == self._recording_folder:
            self._selected_id = meeting.id
            self._show_view(self.record_view)
        else:
            self.open_pending(meeting.folder)

    def _meeting_double_clicked(self, item: QListWidgetItem) -> None:
        meeting = self._meeting(item.data(Qt.ItemDataRole.UserRole)) if item.data(_HEADING) is None else None
        if meeting is not None and (Path(meeting.folder) / TRANSCRIPT_JSON).is_file():
            self.open_transcript(meeting.folder)

    def _open_current(self) -> None:
        """Enter in the list: a meeting with a transcript opens it, any other does what a click does;
        a heading folds or opens its group."""
        item = self._list.currentItem()
        if item is None:
            return
        if item.data(_HEADING) is not None:
            self._toggle_group(item.data(_HEADING))
            return
        meeting = self._meeting(item.data(Qt.ItemDataRole.UserRole))
        if meeting is not None and (Path(meeting.folder) / TRANSCRIPT_JSON).is_file():
            self.open_transcript(meeting.folder)
        else:
            self._meeting_clicked(item)

    # Views

    def _open_meeting(self, meeting: Meeting) -> None:
        """A processed meeting picked in the list: on the tab shown last, so going down the list on the
        Transcript tab shows each transcript. One whose processing again failed shows its summary,
        which says why, with Try again."""
        if self._meeting_tab == meeting_header.TRANSCRIPT and meeting.status != "failed":
            self._open_transcript_tab(meeting.folder)
        else:
            self.open_preview(meeting.folder)

    def _open_transcript_tab(self, folder: str) -> None:
        """The Transcript tab: the transcript already open (or got ready behind the Summary) stays as it is (the
        line picked, Undo); another, or one written since by something else, is read from its file."""
        if self._held_as_is(folder):
            self._show_transcript_again(folder)
        else:
            self.open_transcript(folder)

    def _held_as_is(self, folder: str) -> bool:
        """The transcript view holds this meeting's transcript, as its file still is, and it is not being processed again."""
        return (self._showing(folder) and folder != self._processing_folder and folder not in self._queue
                and not self.transcript_view.transcript.changed_on_disk())

    def _get_transcript_ready(self) -> None:
        """Build the transcript of the meeting whose Summary is in front, out of sight, so that its tab opens at once
        rather than after a fifth of a second of building on a long meeting. It replaces the transcript held before
        (and its Undo), as opening the tab would."""
        folder = self._ready_folder
        if (self._stack.currentWidget() is not self.meeting_preview or self._meeting_header.folder != folder
                or self._held_as_is(folder) or folder == self._processing_folder or folder in self._queue
                or not (Path(folder) / TRANSCRIPT_JSON).is_file()):
            return
        meeting = self._meeting_for(folder)
        try:
            self.transcript_view.open(folder, meeting.id if meeting else None)
        except (OSError, ValueError, KeyError):
            return  # it is read again, and says what is wrong, when its tab is opened

    def _prepare_sound(self, meeting: Meeting | None) -> None:
        """What playing a line will find: a library meeting's sound is fetched now, and what to say while there is none."""
        if meeting is not None and self._library_sync is not None and not has_sound(meeting):
            self._library_sync.want_sound(meeting.uid)  # a meeting from the library: its sound is fetched now
        # What playing a line says while there is no sound here: on its way, or no longer kept.
        self.transcript_view.sound_on_server = (
            meeting is None or not keep_recordings.deleted_here(self.db, meeting) or self._sound_on_server(meeting)
        )

    def _show_transcript_again(self, folder: str) -> None:
        """Bring back the transcript that is still open, with its meeting picked in the list."""
        meeting = self._meeting_for(folder)
        self._prepare_sound(meeting)
        self._selected_id = meeting.id if meeting else None
        self._show_heading(folder, meeting, len(self.transcript_view.transcript.flagged()))
        self._select_in_list(meeting)
        self._show_view(self.transcript_view)

    def _show_heading(self, folder: str, meeting: Meeting | None, flagged: int) -> None:
        """The heading over a processed meeting: its subject (or kind, or date) and, under it, when, what
        kind and how long."""
        if meeting is None:
            self._meeting_header.show_meeting(folder, Path(folder).name, "", flagged)
            return
        title, details = meeting_title(meeting)
        elsewhere = library_origin(meeting, self.db.library_meetings())
        if elsewhere:
            details = f"{details} · recorded on {elsewhere}"
        self._meeting_header.show_meeting(folder, title, details, flagged)

    def _select_in_list(self, meeting: Meeting | None) -> None:
        """Select a meeting's row without rebuilding the list: a rebuild between the two clicks of a
        double-click would lose the row, and the double-click with it."""
        row = None if meeting is None else next((self._list.item(i) for i in range(self._list.count())
                                                 if self._list.item(i).data(Qt.ItemDataRole.UserRole) == meeting.id), None)
        if row is not None:
            self._list.setCurrentItem(row)
        else:
            self.refresh_meetings()  # in a folded group, or hidden by the search

    def open_preview(self, folder: str) -> None:
        """Show a processed meeting's Summary tab: who spoke and its summary."""
        meeting = self._meeting_for(folder)
        if meeting is None:
            return
        # Processed before, then processing it again failed: the old transcript is still there, and so is why.
        failed = meeting.status == "failed" and folder != self._processing_folder and folder not in self._queue
        failure = f"Processing it again failed. {last_error(folder)}".strip() if failed else None
        self.meeting_preview.show_meeting(folder, failure=failure)
        self._show_heading(folder, meeting, self.meeting_preview.flagged())
        self._selected_id = meeting.id
        self._select_in_list(meeting)
        self._show_view(self.meeting_preview)
        self._ready_folder = folder
        self._ready_timer.start()  # once the summary is on screen: its transcript, out of sight

    def show_record(self) -> None:
        self._selected_id = None
        self._list.setCurrentRow(-1)
        self._show_view(self.record_view)

    def open_transcript(self, folder: str) -> None:
        if folder == self._processing_folder or folder in self._queue:
            # Being processed again: its transcript is about to be replaced, so show how far it has got instead.
            self.open_pending(folder)
            return
        meeting = self._meeting_for(folder)
        self._prepare_sound(meeting)
        self._show_heading(folder, meeting, 0)  # first, so the count the transcript sends when drawn is its own
        self.transcript_view.open(folder, meeting.id if meeting else None)
        self._selected_id = meeting.id if meeting else None
        self._select_in_list(meeting)
        self._show_view(self.transcript_view)

    def open_pending(self, folder: str) -> None:
        """Open a meeting that has no transcript yet, because it is being processed or waiting its turn."""
        meeting = self._meeting_for(folder)
        self.pending_view.open(folder, *self._pending_state(folder))
        self._selected_id = meeting.id if meeting else None
        self.refresh_meetings()
        self._show_view(self.pending_view)

    def _pending_state(self, folder: str) -> tuple:
        """(state, when processing began, how far it has got: processing.Steps) for the pending page."""
        if folder == self._processing_folder and self.processing_view.is_running:
            return "processing", self.processing_view.began, self.processing_view.steps
        if folder in self._queue:
            return "waiting", None, None
        meeting = self._meeting_for(folder)
        status = meeting_status(meeting, recording=folder == self._recording_folder, processing=False) if meeting else ""
        return (status if status in ("failed", "server-wait", "interrupted") else "recorded"), None, None

    def _pending_action(self, folder: str, state: str) -> None:
        """The button on a meeting's own page (pending_view.ACTIONS)."""
        if state == "processing":
            self.stop_processing(folder)
        elif state == "waiting":
            self.remove_from_queue(folder)
        elif state in ("failed", "server-wait"):
            self.process(folder)  # the click is the go-ahead: nothing more to ask
        else:
            self._ask_to_process(folder)

    def _stop_current(self) -> None:
        """The processing panel's Stop button."""
        if self._processing_folder:
            self.stop_processing(self._processing_folder)

    def stop_processing(self, folder: str) -> bool:
        """Stop processing a meeting, once confirmed. Its recording is kept and it shows as not processed
        yet, to be processed later; the next meeting waiting goes ahead. Returns whether it stopped."""
        if folder != self._processing_folder or not self.processing_view.is_running:
            return False
        answer = QMessageBox.question(
            self, "Stop processing", "Stop processing this meeting? The recording is kept, and you can process it later."
        )
        if answer != QMessageBox.StandardButton.Yes or folder != self._processing_folder:
            return False  # also when it finished while the question was open
        self.processing_view.cancel()
        self._processing_folder = None
        # Being processed again, it keeps the transcript it had; otherwise it is not processed yet.
        had_transcript = (Path(folder) / TRANSCRIPT_JSON).is_file()
        meeting = self._meeting_for(folder)
        if meeting:
            self.db.set_meeting_status(meeting.id, "done" if had_transcript else "recorded")
        keep_error(folder, None)  # it did not fail: it was stopped
        if self._showing_pending(folder):
            if had_transcript:
                self.open_preview(folder)
            else:
                self.pending_view.set_state("recorded")
        self.refresh_meetings()
        if self._queue:
            self.process(self._queue.pop(0))
        self._show_waiting()
        return True

    def remove_from_queue(self, folder: str) -> None:
        """Take a meeting out of the line waiting to be processed. It stays as it was: not processed yet,
        failed, or processed before."""
        if folder not in self._queue:
            return
        self._queue.remove(folder)
        self._show_waiting()
        if self._showing_pending(folder):
            if (Path(folder) / TRANSCRIPT_JSON).is_file():
                self.open_preview(folder)  # it was waiting to be processed again
            else:
                self.pending_view.set_state(*self._pending_state(folder))
        self.refresh_meetings()

    def _showing_pending(self, folder: str) -> bool:
        return self._stack.currentWidget() is self.pending_view and self.pending_view.folder == folder

    def _processing_progress(self, stage: str) -> None:
        if self._processing_folder and self._showing_pending(self._processing_folder):
            self.pending_view.show_steps()

    def show_people(self) -> None:
        """Open the People page: who the app knows, and their saved voices."""
        current = self._stack.currentWidget()
        if current is not self.people_view:
            meeting = self._meeting(self._selected_id) if self._selected_id is not None else None
            self._view_before_people = (current, meeting.folder if meeting else None)
        self._selected_id = None
        self._list.setCurrentRow(-1)
        self.people_view.refresh()  # a voice named in a transcript since it was last open is there now
        self._show_view(self.people_view)
        if self.width() < NARROW_BELOW:
            self.show_sidebar()  # the list of people first, as the rail's Meetings shows the meetings

    def _person_picked(self) -> None:
        """Someone was clicked in the list of people: in a narrow window, their profile comes in front of it."""
        if self.width() < NARROW_BELOW and self._stack.currentWidget() is self.people_view:
            self._show_side = False
            self._apply_layout()

    def _start_library_sync(self) -> None:
        """Start keeping people and voices in step with the shared library, once sharing is ticked. The thread
        then runs until the app quits, resting while sharing is off; a change in Settings wakes it."""
        if self._library_sync is not None:
            self._library_sync.wake()
            return
        if not library_sync.is_on(self.db):
            return
        self._library_sync = library_sync.LibrarySync(self._db_path, self._data_dir, changed=self._library_relay.changed.emit)
        self._library_sync.start()

    def _library_changed(self) -> None:
        """People, voices or meetings came from, or went because of, the shared library."""
        if self._shut:
            return
        folders = {meeting.folder for meeting in self.db.meetings()}
        transcript = self.transcript_view.transcript
        if self._stack.currentWidget() is self.transcript_view and transcript is not None and str(transcript.folder) not in folders:
            self.show_record()  # the meeting open here was deleted on another computer
        elif self._stack.currentWidget() is self.meeting_preview and self._selected_id not in {m.id for m in self.db.meetings()}:
            self.show_record()
        self.refresh_meetings()
        self._note_owner_renamed()
        if self._stack.currentWidget() is not self.people_view:
            return  # the People page reads them again when it is next opened
        focus = QApplication.focusWidget()
        if isinstance(focus, QLineEdit) and self.people_view.isAncestorOf(focus):
            return  # something is being typed there: not swept away
        self.people_view.refresh()

    def _note_owner_renamed(self) -> None:
        """Once, a note by the clock when the shared library made the owner "Alex (2)" for someone else's Alex.
        A note and not a message box: it can come in the middle of a call. The People page says it too."""
        renamed = self.db.get_setting(library_sync.OWNER_RENAMED_SETTING)
        owner = self.db.owner()
        if not renamed or owner is None or owner.name != renamed or self._tray is None:
            return
        if self.db.get_setting(library_sync.OWNER_RENAMED_NOTED_SETTING) == renamed:
            return
        self.db.set_setting(library_sync.OWNER_RENAMED_NOTED_SETTING, renamed)
        self._ready_folder = None  # clicking this note just opens the window
        self._tray.notify("Choose a name of your own", owner_renamed_text(renamed))

    def _sound_on_server(self, meeting: Meeting) -> bool:
        """Whether the shared library keeps a meeting's recording, to fetch when it is wanted here."""
        if not meeting.uid or meeting.uid in self.db.sound_gone_from_library():
            return False
        return bool(library_origin(meeting, self.db.library_meetings())) or meeting.uid in self.db.sound_in_library()

    def drop_old_recordings(self) -> int:
        """Delete the recordings kept longer than Settings says, leaving alone the meetings being recorded,
        processed, waiting or open. The number of meetings whose recording went."""
        if self._shut or not keep_recordings.days(self.db):
            return 0
        keep = {self._recording_folder, self._processing_folder, *self._queue}
        if self.transcript_view.transcript is not None:
            keep.add(str(self.transcript_view.transcript.folder))
        try:
            gone = keep_recordings.delete_old_recordings(self.db, keep)
        except Exception:  # noqa: BLE001 - tried again at the next look; never stops the app
            log_problem(self._data_dir, "Old recordings could not be deleted")
            return 0
        if gone:
            self.refresh_meetings()  # their rows now say the sound is no longer kept
        return gone

    def open_ai_settings(self) -> None:
        """Settings, open at the AI service's page."""
        self.open_settings(ai_page=True)

    def open_settings(self, *_, ai_page: bool = False) -> None:
        """`*_` takes the checked flag of the button that opens it."""
        status =self._library_sync.status if self._library_sync is not None else ""
        dialog = SettingsDialog(self.db, self, busy=self.update_blocker, library_status=status, preview_look=self.preview_look)
        if ai_page:
            dialog.show_ai_page()
        try:
            saved = dialog.exec()
            update = dialog.update_to_install
        finally:
            self.preview_look(None)  # the look saved with Save, or back to the one before on Cancel
            # A new one is made each time: once closed it goes, rather than staying with the window
            # until the app quits.
            self._closing_dialogs.append(dialog)
            self._delete_closed_dialogs()
        if saved:
            if update:
                self.install_update(*update)
                return
            if self.transcript_view.transcript is not None:
                self.transcript_view.refresh()
            self.people_view.refresh()  # the owner's name may have changed
            self.ai.run_pending()  # a key fixed, say, lets waiting work go ahead
            self._start_library_sync()  # sharing ticked or unticked, or the server changed
            self.drop_old_recordings()  # a shorter time for keeping recordings, already confirmed

    def _delete_closed_dialogs(self) -> None:
        """Delete the closed dialogs whose work in the background (a sign-in, an update check) has ended.
        Deleting one sooner would take a thread down while it runs, which ends the app; so a dialog still
        waiting for an answer goes once the answer comes."""
        for dialog in list(self._closing_dialogs):
            threads = dialog.findChildren(QThread)
            # A thread that has just said it finished may take a moment more to end.
            if all(not thread.isRunning() or thread.wait(50) for thread in threads):
                self._closing_dialogs.remove(dialog)
                self._watched_threads.difference_update(threads)
                dialog.deleteLater()
                continue
            for thread in threads:
                if thread.isRunning() and thread not in self._watched_threads:
                    self._watched_threads.add(thread)
                    thread.finished.connect(self._delete_closed_dialogs)

    # Updating to a newer version (app/updates.py): Restart to update in Settings

    def update_blocker(self) -> str | None:
        """Why the app cannot close to update just now, in words for the user, or None."""
        if self.record_view.is_recording:
            return "A meeting is being recorded. Restart to update after it ends."
        if self.processing_view.is_running or self._queue:
            return "A meeting is being processed. Restart to update once it has finished."
        return None

    def install_update(self, zip_path: Path, version: str) -> None:
        """Start the updater, which installs the new version once this app has closed, then quit."""
        reason = self.update_blocker()
        if reason:
            QMessageBox.information(self, "Update", reason)
            return
        try:
            updates.start_install(zip_path, version)
        except updates.UpdateError as error:
            QMessageBox.warning(self, "Update", str(error))
            return
        self._quitting = True
        self.shut_down()
        self.hide()
        QApplication.quit()

    def report_update(self, result: dict | None) -> None:
        """Say how the update that started this run went (updates.take_result)."""
        if not result:
            return
        self._bring_forward()
        if result.get("ok"):
            QMessageBox.information(self, "Afterword updated", f"Afterword is updated to {result.get('version')}.")
            return
        log = result.get("log")
        answer = QMessageBox.warning(
            self,
            "Update did not work",
            f"Afterword could not be updated to {result.get('version')}. {result.get('message', '')}"
            + (f"\n\nThe details are in {log}" if log else ""),
            QMessageBox.StandardButton.Ok | (QMessageBox.StandardButton.Open if log else QMessageBox.StandardButton.NoButton),
        )
        if log and answer == QMessageBox.StandardButton.Open:
            open_folder(str(log))  # the log itself, in the program that opens text files

    def ensure_owner(self) -> None:
        """First run: ask whose laptop this is. Their name labels their own microphone.

        The box starts with the name of the person signed in to Windows. Cancelled or left empty, that name is
        used anyway, so the microphone is never labelled "Owner" and its voiceprints are kept; it can be
        changed under Settings > General > Your name.

        The owner is also given the work address they signed in to Windows with, where there is one, so the
        shared library tells them apart from someone else of the same name. An owner from before this gets it
        once, at the next start; one who clears it on the People page is not given it again."""
        owner = self.db.owner()
        if owner is not None:
            if owner.email is None and self.db.get_setting(_OWNER_EMAIL_SETTING) is None:
                self.db.set_email(owner.id, windows_email() or None)  # False, and left be, when someone else has it
            self.db.set_setting(_OWNER_EMAIL_SETTING, "1")
            return
        suggested = windows_name()
        name, ok = QInputDialog.getText(
            self, "Welcome to Afterword", "Your name, as it should appear in transcripts:", text=suggested
        )
        name = (name.strip() if ok else "") or suggested
        if name:
            self.db.set_owner(name, windows_email() or None)
            self.db.set_setting(_OWNER_EMAIL_SETTING, "1")

    # Teams meetings: offer to record when one starts, stop when it ends (plan.md section 17)

    def watch_meetings(self, probe=None, about_to_join=None) -> None:
        """Start looking for Teams meetings. `probe` answers "in a meeting right now?", and `about_to_join`
        "on the pre-join screen?" (or is None); Windows only by default."""
        if probe is None:
            if not teams.available():
                return
            probe, about_to_join = teams.probe, teams.about_to_join
        self._probe, self._about_to_join = probe, about_to_join
        self._meeting_timer.start()

    def _poll_meeting(self) -> None:
        if self.db.get_setting(teams.DETECT_SETTING, "1") != "1":
            self._detector.reset()  # switched on again mid-meeting, the meeting is noticed afresh
            return
        try:
            reading = self._probe()
        except Exception:
            # Keep watching: one failed check must not quietly switch off "stops by itself" for the rest of
            # the meeting. The first failure in a row is written to afterword.log, never in a message box,
            # which would pop up in the middle of the call; a recording that should stop by itself gets one
            # note by the clock, once.
            if not self._probe_failing:
                self._probe_failing = True
                log_problem(self._data_dir, "Could not check for a Teams meeting:")
                recording = self._recording_folder
                if (self.record_view.is_recording and self.record_view.detected and self._tray is not None
                        and recording != self._probe_noted):
                    self._probe_noted = recording
                    self._ready_folder = None  # clicking this note just opens the window
                    self._tray.notify(
                        "Check the recording",
                        "Afterword could not check whether the Teams meeting is still on. "
                        "If it does not stop by itself, stop the recording when the meeting ends.",
                    )
            return
        self._probe_failing = False
        event = self._detector.update(reading)
        if event == teams.STARTED:
            self._meeting_started()
        elif event == teams.ENDED:
            self._meeting_ended()
        elif not reading and not self.record_view.is_recording and self._about_to_join is not None:
            self._polls += 1
            if self._polls % PREJOIN_EVERY_POLLS == 0:
                try:
                    joining = self._about_to_join()
                except Exception:  # noqa: BLE001 - only a head start is lost
                    joining = False
                if joining:
                    self.record_view.prepare_live()

    def _meeting_started(self) -> None:
        if self.record_view.is_recording:
            return
        # Recording starts without a question, so the window stays behind Teams;
        # a note in the corner of the screen says it has started (recording_notice.py).
        self.record_view.start(detected=True)
        if self.record_view.is_recording:
            self.show_record()

    def _meeting_ended(self) -> None:
        if not (self.record_view.is_recording and self.record_view.detected):
            return  # a recording the user started by hand is theirs to stop
        self._bring_forward()
        self.record_view.stop()
        if self._detector.active:
            # The next meeting has already begun.
            self._meeting_started()

    def _bring_forward(self) -> None:
        if self.isMinimized():
            self.showNormal()
        elif not self.isVisible():
            self.show()  # hidden in the notification area
        self.raise_()
        self.activateWindow()
        QApplication.alert(self)  # flashes the taskbar button when Windows will not hand over the focus

    # Recording, then processing with no further input (plan.md section 7)

    def _recording_started(self, folder: str) -> None:
        started = datetime.now().astimezone().isoformat(timespec="seconds")
        self.db.add_meeting(Path(folder), started, self.record_view.mode, "recording", uid=meeting_uid_in(Path(folder)))
        self._recording_folder = folder
        self._name_new_button()
        self.refresh_meetings()

    def _name_new_button(self, *_) -> None:
        """The button at the top of the meetings says "Recording now" while a meeting is recorded, and
        brings the recording back into view; otherwise it is "New recording"."""
        recording = self.record_view.is_recording
        self._new.setText("Recording now" if recording else "New recording")
        self._new.setToolTip("Show the recording under way" if recording else "")
        self._refresh_icons()

    def _recorded(self, folder: str) -> None:
        self._recording_folder = None
        meeting = self._meeting_for(folder)
        if meeting:
            self.db.set_meeting_status(meeting.id, "recorded")
        self.process(folder)

    def process_unfinished(self) -> list[str]:
        """Process the meetings an earlier run of the app left unfinished, without being asked: one whose
        recording a crash or a power cut ended, one being processed when the app closed, and one the app
        stopped recording or had waiting as it closed (Windows restarting for updates in the middle of a
        meeting). Called once, shortly after the app starts (app/main.py). Returns the folders taken on.

        Each meeting gets one go by itself. If that is cut short too it waits for a click, as it did
        before, so a meeting that cannot be processed never starts work again at every start. A meeting
        whose processing the user stopped, or that failed, is left alone: that was said, or needs a look."""
        if self._shut:
            return []
        left = set(_folders_in(self.db.get_setting(LEFT_AT_CLOSE_SETTING)))
        tried = _folders_in(self.db.get_setting(TRIED_AT_START_SETTING))
        taken = []
        for meeting in reversed(self.db.meetings()):  # oldest first
            folder = meeting.folder
            stopped_part_way = meeting.status in ("recording", "processing")
            if not (stopped_part_way or (meeting.status == "recorded" and folder in left)):
                continue
            if folder in tried or folder in (self._recording_folder, self._processing_folder) or folder in self._queue:
                continue
            if (Path(folder) / TRANSCRIPT_JSON).is_file() or not has_sound(meeting):
                continue  # it has a transcript to read (it was being processed again), or nothing to process
            taken.append(folder)
        self.db.set_setting(LEFT_AT_CLOSE_SETTING, "[]")
        if taken:
            self.db.set_setting(TRIED_AT_START_SETTING, json.dumps((tried + taken)[-TRIED_KEPT:]))
        for folder in taken:
            self.process(folder)
        return taken

    def _note_left_at_close(self, folders: list[str]) -> None:
        """Remember the meetings the app is closing on, for process_unfinished at the next start."""
        left = _folders_in(self.db.get_setting(LEFT_AT_CLOSE_SETTING))
        self.db.set_setting(LEFT_AT_CLOSE_SETTING, json.dumps(left + [f for f in folders if f and f not in left]))

    def reprocess(self, folder: str) -> None:
        """Process a meeting again, for example with the number of speakers now known."""
        meeting = self._meeting_for(folder)
        if meeting is not None and not has_sound(meeting) and self._sound_on_server(meeting):
            if self._library_sync is not None and meeting.uid:
                self._library_sync.want_sound(meeting.uid)
            QMessageBox.information(
                self, "Process again",
                "This meeting's recording is not on this computer yet. It is fetched from the processing server when "
                "the meeting is opened and the server can be reached; then it can be processed again.",
            )
            return
        if meeting is not None and keep_recordings.deleted_here(self.db, meeting):
            QMessageBox.information(
                self, "Process again",
                "This meeting's recording is no longer kept, so it cannot be processed again. Its transcript is kept.",
            )
            return
        path = Path(folder) / MEETING_JSON
        try:
            meeting = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            if not isinstance(meeting, dict):
                raise ValueError("not a meeting's details")
        except (OSError, ValueError):
            QMessageBox.warning(
                self, "Process again",
                "This meeting's details file (meeting.json) could not be read, so it cannot be processed again.",
            )
            return
        ok, text = ask_to_process(
            self,
            folder,
            again=True,
            busy=self.processing_view.is_running,
            count_prompt=COUNT_PROMPTS.get(meeting.get("mode"), COUNT_PROMPTS["board-room"]),
            count=meeting.get("speaker_count"),
        )
        if not ok:
            return
        meeting["speaker_count"] = parse_speaker_count(text)
        write_json(path, meeting)
        self.process(folder)
        if self._stack.currentWidget() is self.transcript_view and self._showing(folder):
            # The transcript on screen is about to be replaced: show the progress instead, so nothing is edited
            # meanwhile that the new transcript would undo, or that would be saved over it afterwards.
            self.open_pending(folder)

    def process(self, folder: str) -> None:
        if self.processing_view.is_running:
            # One meeting at a time: the models need the whole processor.
            if folder not in self._queue:
                self._queue.append(folder)
            self._show_waiting()
            self.refresh_meetings()
            if self._showing_pending(folder):  # Try again on its page: now it waits its turn
                self.pending_view.set_state(*self._pending_state(folder))
            return
        meeting = self._meeting_for(folder)
        if meeting:
            self.db.set_meeting_status(meeting.id, "processing")
        self._processing_folder = folder
        self.refresh_meetings()
        self._show_waiting()
        # The progress shows in the sidebar; the view in front stays where it is. A meeting that has
        # just been recorded is finished by its live worker, which has the models in memory already.
        # Otherwise it goes to the processing server, if that is chosen in Settings.
        self.processing_view.start(
            folder,
            self._db_path,
            meeting_when(meeting) if meeting else "",
            self.record_view.take_worker(folder),
            server=remote.use_server(self.db),
            fallback=remote.fallback(self.db),
        )
        if self._showing_pending(folder) and folder == self._processing_folder:  # it was waiting its turn on screen: now it has begun
            self.pending_view.set_state(*self._pending_state(folder))

    def _show_waiting(self) -> None:
        waiting = [self._meeting_for(folder) for folder in self._queue]
        self.processing_view.set_waiting([meeting_when(m) for m in waiting if m])

    def _processing_finished(self, folder: str, ok: bool, message: str) -> None:
        self._processing_folder = None
        showing = self._showing_pending(folder)  # its page is open, waiting for the transcript
        meeting = self._meeting_for(folder)
        if meeting:
            self.db.set_meeting_status(meeting.id, "done" if ok else "failed")
        # Why it failed stays with the meeting, for its page to say until it is processed.
        keep_error(folder, None if ok else message)
        hidden = self._tray is not None and not self.isVisible()
        when = meeting_when(meeting) if meeting else Path(folder).name
        if ok:
            MeetingTranscript(Path(folder)).keep_certain_voiceprints(self.db, meeting.id if meeting else None)
            self.ai.transcript_ready(folder)  # checked and summarised now, or once online, if that is automatic
            if hidden:
                # The window is hidden, so say so by the clock; clicking the note opens the transcript.
                self._ready_folder = folder
                self._tray.notify("Transcript ready", f"The meeting on {when} is ready to check. Click to open it.")
        # Where the user is looking at this meeting, or at the recording they just stopped, the transcript
        # takes over. Anywhere else (another transcript, People, a clip playing) it stays put: the list's
        # badge, or the note by the clock, says the transcript is ready.
        take_over = showing or self._on_record_page()
        self.refresh_meetings()
        if self._queue:
            self.process(self._queue.pop(0))
        if not ok:
            if showing:
                self.pending_view.set_state("failed")
            elif self._stack.currentWidget() is self.meeting_preview and self.meeting_preview.folder == folder:
                self.open_preview(folder)  # processed before: it says why processing it again failed
            if hidden:
                # Not a message box on a hidden window: a note by the clock, which opens the meeting's page.
                self._ready_folder = folder
                self._tray.notify("Processing failed", f"The meeting on {when} could not be processed. Click to see why.")
            else:
                answer = QMessageBox.warning(
                    self, "Processing failed",
                    f"{message}\n\nThe recording is kept. Open the meeting to see why, and to try again.",
                    QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Open,
                )
                if answer == QMessageBox.StandardButton.Open:
                    self._ready_folder = folder
                    self._open_ready()  # as the note by the clock does: the page saying why
        elif take_over:
            self.open_transcript(folder)
        if ok:
            self.name_from_teams(folder)

    def _on_record_page(self) -> bool:
        """Whether the Record page is in front, with no recording running: the meeting just recorded
        and stopped there may open there once processed."""
        in_front = self._stack.currentWidget() is self.record_view and not (self.width() < NARROW_BELOW and self._show_side)
        return in_front and not self.record_view.is_recording

    def _try_again_from_preview(self, folder: str) -> None:
        self.process(folder)
        self.open_preview(folder)  # without the failure, now that it is on its way again

    # The processing server (app/remote.py)

    def _waiting_for_server(self, folder: str, message: str) -> None:
        """The server could not be used and Settings says to wait for it: the meeting is sent once it answers."""
        self._processing_folder = None
        self._server_message = message
        meeting = self._meeting_for(folder)
        if meeting:
            self.db.set_meeting_status(meeting.id, "server-wait")
        if self._showing_pending(folder):
            self.pending_view.set_state("server-wait")
        self.refresh_meetings()
        if self._queue:
            self.process(self._queue.pop(0))

    def _check_server(self) -> None:
        """While meetings wait for the server, see now and then whether it answers again."""
        if self._server_check is not None or self._shut:
            return
        try:
            if not remote.use_server(self.db):
                raise remote.ServerError("switched back to this laptop")
            client = remote.client_for(self.db, self._data_dir)
        except remote.ServerError:
            # Switched back to this laptop, or the server's settings are not complete: waiting will not
            # help, so they go now, and are processed here or fail saying what is missing.
            self._server_checked(True)
            return
        self._server_check = _ServerCheck(client, self)
        self._server_check.done.connect(self._server_checked)
        self._server_check.start()

    def _server_checked(self, ok: bool) -> None:
        check, self._server_check = self._server_check, None
        if check is not None:
            check.wait()
            check.deleteLater()
        if not ok or self._shut:
            return
        for meeting in self.db.meetings():
            if meeting.status == "server-wait" and meeting.folder != self._processing_folder:
                self.process(meeting.folder)

    # Names for the people on a Teams call, from the transcript Teams made (teams_naming.py). Off unless chosen.

    def name_from_teams(self, folder: str, asked: bool = False) -> None:
        """Ask Microsoft 365 who the remote voices of a meeting are. `asked`: the user clicked for it."""
        meeting_path = Path(folder) / MEETING_JSON
        if self._teams_worker is not None and self._teams_worker.isRunning():
            return
        try:
            meeting = json.loads(meeting_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not teams_naming.available(self.db, meeting):
            return
        owner = self.db.owner()
        self._teams_worker = teams_naming.TeamsNamesWorker(
            folder, teams_naming.calendar_lookup(self.db), owner.name if owner else None, self
        )
        self._teams_worker.done.connect(self._teams_names_found)
        self._teams_worker.start()
        if self._showing(folder):
            self.transcript_view.set_teams_note("Asking Microsoft 365 for the Teams transcript…", busy=True)

    def _teams_names_found(self, folder: str, result) -> None:
        if self._shut or not (Path(folder) / TRANSCRIPT_JSON).is_file():
            return  # the app is closing, or the meeting was deleted meanwhile
        if isinstance(result, teams_naming.CalendarError):
            text = str(result)
        else:
            given, saved = [], []
            if result is not None and result.names:
                meeting = self._meeting_for(folder)
                given = MeetingTranscript(Path(folder)).name_from_teams(result.names, self.db, meeting.id if meeting else None, saved)
            text = teams_naming.message(result, given, saved)
            if given and self._showing(folder):
                self.open_transcript(folder)  # read again from the file, which now has the names
        if self._showing(folder):
            self.transcript_view.set_teams_note(text)

    # The icon in the notification area: closing the window hides it, Quit ends the app

    def use_tray(self, tray: Tray) -> None:
        self._tray = tray
        tray.open_requested.connect(self._bring_forward)
        tray.record_requested.connect(self._record_from_tray)
        tray.quit_requested.connect(self.quit_app)
        tray.message_clicked.connect(self._open_ready)
        tray.show()
        self._update_tray()

    def handle_request(self, request: bytes) -> None:
        """A request from a copy of the app started while this one runs (app/single_instance.py)."""
        if request == single_instance.SHOW:
            self._bring_forward()
        elif request == single_instance.QUIT_IF_IDLE and self.idle():
            self.quit_app()

    def idle(self) -> bool:
        """Nothing would be cut short or lost by quitting now: no recording, no meeting being processed or
        waiting to be, no AI work under way, no dialog open, and the window is not the one being used."""
        return (
            not self.record_view.is_recording
            and not self.processing_view.is_running
            and not self._queue
            and not self.ai.running_jobs
            and QApplication.activeModalWidget() is None
            and QApplication.activeWindow() is None
        )

    def _update_tray(self) -> None:
        if self._tray is None:
            return
        if self.record_view.is_recording:
            self._tray.set_state(RECORDING)
        elif self.processing_view.is_running or self._queue:
            self._tray.set_state(PROCESSING)
        else:
            self._tray.set_state(IDLE)

    def _record_from_tray(self) -> None:
        self._bring_forward()
        if self.record_view.is_recording:
            self.record_view.stop()
        else:
            self.show_record()
            self.record_view.start()

    def _open_ready(self) -> None:
        """A note by the clock was clicked: the window comes back, with the transcript the note said was
        ready, or the page saying why a meeting could not be processed."""
        folder, self._ready_folder = self._ready_folder, None
        self._bring_forward()
        meeting = self._meeting_for(folder) if folder else None
        if meeting is None:
            return
        processed = (Path(folder) / TRANSCRIPT_JSON).is_file()
        if meeting.status == "failed" and not processed:
            self.open_pending(folder)
        elif meeting.status == "failed":
            self.open_preview(folder)  # processed before: the preview says why processing it again failed
        elif processed:
            self.open_transcript(folder)

    def _recording_problem(self, text: str) -> None:
        """A track stopped being written mid-meeting: the window may be closed, so the note by the clock says so."""
        if self._tray is not None:
            self._ready_folder = None  # clicking this note just opens the window
            self._tray.notify("Recording problem", text)

    def _hint_tray_once(self) -> None:
        if self.db.get_setting(TRAY_HINT_SETTING) == "1":
            return
        self.db.set_setting(TRAY_HINT_SETTING, "1")
        self._ready_folder = None  # clicking this note just opens the window
        self._tray.notify(
            "Afterword is still running",
            "It keeps watching for Teams meetings, and any recording or processing carries on. "
            "To quit, right-click this icon and choose Quit Afterword.",
        )

    def quit_app(self) -> None:
        """End the app, after asking if a meeting is still being recorded or processed."""
        if not self._confirm_quit():
            return
        self._quitting = True
        self.shut_down()
        self.hide()
        QApplication.quit()

    def _confirm_quit(self) -> bool:
        if self.record_view.is_recording:
            self._bring_forward()
            answer = QMessageBox.question(self, "Recording in progress", "Stop the recording and quit?")
            if answer != QMessageBox.StandardButton.Yes:
                return False
            self._stop_recording_to_quit()
        elif self.processing_view.is_running or self._queue:
            self._bring_forward()
            answer = QMessageBox.question(
                self, "Processing in progress",
                "A meeting is still being processed. Quit anyway? The recording is kept, "
                "and it is processed the next time you open Afterword.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return True

    def _stop_recording_to_quit(self) -> None:
        """Stop the recording properly, its files finished and its length written, without processing it now.
        It is then "not processed yet", not "interrupted", which is for a recording the app never stopped.
        It is processed when the app next starts (process_unfinished)."""
        folder = self._recording_folder
        self._note_left_at_close([folder])  # first: Windows may end the app before the files are closed
        try:
            self.record_view.recorded.disconnect(self._recorded)
        except (RuntimeError, TypeError):
            pass  # already disconnected
        self.record_view.stop()
        self._recording_folder = None
        meeting = self._meeting_for(folder) if folder else None
        if meeting:
            self.db.set_meeting_status(meeting.id, "recorded")

    def shut_down(self) -> None:
        """Stop any recording, stop watching for meetings, stop any processing and close the database. Runs once.

        Also what runs when Windows ends the session (a restart for updates in the middle of a meeting): the
        recording is stopped here, so the sound still waiting to be written reaches its files."""
        if self._shut:
            return
        self._shut = True
        # What is cut short here is taken up again at the next start (process_unfinished). Noted before
        # anything is stopped, so it is on disk even if Windows ends the app before this is through.
        self._note_left_at_close(self._queue)
        if self.record_view.is_recording:
            self._stop_recording_to_quit()
        self._meeting_timer.stop()
        self.record_view.wait_for_scan()  # a look at the sound devices still under way restarts the sound system
        self.record_view.drop_standby()
        self._server_timer.stop()
        self._recordings_first.stop()
        self._recordings_timer.stop()
        if self._server_check is not None:
            # It is only waiting for the server's answer. Give it a moment, then stop it: nothing is half-written.
            self._server_check.done.disconnect()
            if not self._server_check.wait(3000):
                self._server_check.terminate()
                self._server_check.wait(1000)
        self.processing_view.cancel()
        if self._library_sync is not None:
            # It may be waiting on the server; it ends with the app, and what it had not sent is sent next time.
            self._library_sync.stop()
        self.people_view.shut_down()
        self.ai.shut_down()
        if self._teams_worker is not None and self._teams_worker.isRunning():
            # It is only waiting for Microsoft 365 to answer. Give it a moment, then stop it: nothing is half-written.
            self._teams_worker.done.disconnect()
            if not self._teams_worker.wait(3000):
                self._teams_worker.terminate()
                self._teams_worker.wait(1000)
        if self._tray is not None:
            self._tray.hide()
        self.db.close()

    def closeEvent(self, event) -> None:
        if self._tray is not None and not self._quitting:
            event.ignore()  # the app keeps running by the clock
            self.hide()
            self._hint_tray_once()
            return
        if not self._quitting and not self._confirm_quit():
            event.ignore()
            return
        self.shut_down()
        super().closeEvent(event)
