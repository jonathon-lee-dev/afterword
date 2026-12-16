"""The People page: who the app knows, each shown as a profile, with the voiceprints it names them by
(plan.md section 8).

A person gets a voiceprint in one of two ways. Either a voice is named in a transcript, which has
always saved it; or, here, the person reads a short passage to the microphone (or a recording of
them is chosen) before any meeting, so the app can name them the first time it hears them.

A voiceprint is a list of numbers and cannot be played, so a few seconds of the speech it was made
from are kept with it (app/store/voice_clips.py), and that is what each voiceprint's tile plays.

The list of people is not on the page itself: it is `side_panel`, which the main window shows in the
sidebar's column in place of the meetings while the page is in front, as Outlook's People does, so
the page has the window's width for the person picked. The page is their profile card (their badge,
name and email, which its Edit button turns into a form), and beside it the meetings they were in,
their voiceprints as tiles, the card to teach the app their voice, and a row of everyone's faces to hear.

The voiceprint is worked out in a process of its own, as a meeting is, so the window stays
responsive and the model's memory is given back afterwards.
"""

import json
import os
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from string import Template

import numpy as np
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QObject,
    QPointF,
    QProcess,
    QProcessEnvironment,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractButton,
    QBoxLayout,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from app import library_sync
from app.capture import CaptureError
from app.capture.mic import MicSource, input_devices
from app.capture.mic_check import assess
from app.capture.sample import VoiceSample, louder, write_sample
from app.pipeline.voiceprints import MATCH_THRESHOLD, match_people
from app.store import voice_clips
from app.store.db import FROM_FILE, FROM_SAMPLE, MAX_VOICEPRINTS_PER_PERSON, Database, Meeting, Person, SavedVoice, normal_email
from app.store.paths import REPO_ROOT, TRANSCRIPT_JSON
from app.store.transcript import MeetingTranscript

from . import meeting_list, plain_tip, theme
from .badges import badge_height, badge_width, draw_badge, tint
from .processing import pipeline_python
from .record_view import MODE_LABELS
from .transcript_view import initials
from .widgets import BusyBar, FlowLayout, LevelTrace, note

# Read aloud for a voice sample: about twenty seconds at an ordinary pace, in the words of a meeting.
PASSAGE = (
    "Thanks, everyone, for joining today. Before we start, I would like to go over the agenda and check "
    "that we have the right people in the room. We will look at last month's figures first, then the plans "
    "for next quarter, and finish with any questions. If something is unclear, please stop me and ask."
)

# A sample shorter than this is not worth working out; one this long stops by itself.
SAMPLE_MIN_SECONDS = 8.0
SAMPLE_MAX_SECONDS = 45.0
# A sample is made louder before use, so only speech fainter than this is refused as too quiet. A Jabra
# headset at Windows' default level records clean speech near -45 dBFS, under the meeting check's -40.
SAMPLE_QUIET_DBFS = -60.0

# A microphone check verdict that makes a sample useless (app/capture/mic_check.py).
_UNUSABLE = {"silent", "too-quiet", "clipping"}

_METER_RANGE_DB = 60
# Below this width of the page, its cards are in one column, not two.
_ONE_COLUMN_BELOW = 800
# Below this width the page keeps a narrower margin round its cards.
_ROOMY_FROM = 600
_PROFILE_WIDTH = 280
_MEETINGS_SHOWN = 8  # the newest meetings the person was in; the rest are counted
_TILE_MIN = 190  # a voiceprint tile is never narrower; the grid has up to three a row
_TILE_GAP = 14
_FACES_SHOWN = 12  # faces in the row to hear; the rest are counted
_NO_LIMIT = 16_777_215  # Qt's "no maximum size"

_SOUND_FILES = "Sound files (*.wav *.flac *.mp3 *.ogg *.aiff *.aif);;All files (*)"
_HEARD_ON = {"mic": "heard on the microphone", "system": "heard in the computer sound"}
_TRACK_WORDS = {"mic": "Microphone", "system": "Computer sound"}
_FAILED = "The voiceprint could not be worked out."
_NO_CLIP = "No recording was kept with this voiceprint: it was saved before Afterword kept one."
# A question before deleting: No is the default, so pressing Enter by habit deletes nothing.
_YES_NO = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
_NO = QMessageBox.StandardButton.No

# The list of people's rows: what the delegate paints them from.
_NAME_ROLE = Qt.ItemDataRole.UserRole + 1
_OWNER_ROLE = Qt.ItemDataRole.UserRole + 2
_SEARCH_ROLE = Qt.ItemDataRole.UserRole + 3

# What the page draws that the app's stylesheet does not: its list of people, its cards, its tiles.
_QSS = Template("""
QListWidget#people_list { background: transparent; border: 0; outline: 0; }
QListWidget#people_list::item { background: transparent; border: 0; padding: 0; }
QFrame#pcard { background: $panel; border: 1px solid $line; border-radius: 12px; }
QFrame#pcard QPushButton { background: $raised; }
QFrame#pcard QPushButton[kind="primary"] { background: $accent; }
QFrame#pcard QPushButton[kind="primary"]:disabled { background: $line; }
QFrame#pcard QPushButton[kind="ghost"] { background: transparent; border-color: transparent; }
QFrame#pcard QPushButton[kind="ghost"]:hover { background: $raised; border-color: $line; }
QFrame#pcard QPushButton[kind="tileplay"] { background: $accent; border: 0; border-radius: 18px; padding: 0; }
QFrame#pcard QPushButton[kind="tileplay"]:disabled { background: $faint; }
QFrame#tile { background: $panel; border: 1px solid $line; border-radius: 10px; }
QLabel#passage {
    background: $raised; color: $ink_2; border: 0; border-left: 3px solid $accent; border-radius: 6px; padding: 10px 12px;
}
QLabel#tile_kind { color: $accent_ink; font-size: 8.25pt; font-weight: 600; }
""")


def read_result(output: str) -> tuple[np.ndarray | None, float, str]:
    """What `python -m app.pipeline.enroll` printed: (voiceprint, seconds of speech it came from, error message)."""
    for line in reversed(output.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("stage") == "done" and event.get("embedding"):
            return np.asarray(event["embedding"], dtype=np.float32), float(event.get("seconds") or 0.0), ""
        if event.get("stage") == "error":
            return None, 0.0, str(event.get("message") or _FAILED)
    return None, 0.0, ""


def _day(stamp: str | None) -> str:
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%d %b %Y")
    except (TypeError, ValueError):
        return ""


def voice_label(voice: SavedVoice) -> str:
    """One saved voiceprint in words, on one line: where it came from and when."""
    made = _day(voice.created_at)
    if voice.source == FROM_SAMPLE:
        return f"Voice sample recorded here, {made}"
    if voice.source == FROM_FILE:
        return f"Imported recording, {made}"
    try:
        when = datetime.fromisoformat(voice.meeting_started_at).strftime("%a %d %b %Y, %H:%M")
        text = f"Named in the meeting on {when}"
    except (TypeError, ValueError):  # the meeting has been deleted, with its voices kept
        text = f"Named in a meeting, {made}"
    heard = _HEARD_ON.get(voice.source)
    return f"{text} ({heard})" if heard else text


def tile_text(voice: SavedVoice, seconds: float | None) -> tuple[str, str, str]:
    """A voiceprint's tile in words: what kind it is, a title, and a line under it with how long its clip is."""
    length = f"{seconds:.0f} s" if seconds else "No clip kept"
    made = _day(voice.created_at)
    if voice.source == FROM_SAMPLE:
        return "VOICE SAMPLE", "Recorded here", f"{made} · {length}"
    if voice.source == FROM_FILE:
        return "IMPORTED RECORDING", "From a sound file", f"{made} · {length}"
    try:
        title = datetime.fromisoformat(voice.meeting_started_at).strftime("%a %d %b %Y, %H:%M")
    except (TypeError, ValueError):
        title = "A meeting since deleted"
    track = _TRACK_WORDS.get(voice.source)
    return "MEETING", title, f"{track} · {length}" if track else length


def person_label(person: Person, voices: int) -> str:
    return f"{person.name}{' (you)' if person.is_owner else ''}\n{_count(voices)}"


def _count(voices: int) -> str:
    return "No voiceprint yet" if not voices else f"{voices} voiceprint{'' if voices == 1 else 's'}"


def last_heard(voices: list[SavedVoice]) -> str:
    """When the person was last named in a meeting, as a date, or "" if never."""
    stamps = []
    for voice in voices:
        if voice.source in (FROM_SAMPLE, FROM_FILE):
            continue
        try:
            stamps.append(datetime.fromisoformat(voice.meeting_started_at or voice.created_at).astimezone())
        except (TypeError, ValueError):
            continue
    return max(stamps).strftime("%d %b %Y") if stamps else ""


def owner_renamed_text(renamed: str) -> str:
    """What the app says when the shared library made the owner "Alex (2)" for someone else's Alex."""
    first = renamed.rsplit(" (", 1)[0]
    return (
        f"Someone else in the shared library is also called {first}, so you are “{renamed}” here. "
        "Choose a name that tells you apart: Edit, above, or Settings, General, Your name."
    )


def owner_renamed(db: Database, person: Person) -> str:
    """The "(2)" name the shared library gave this person, if they are the owner and still have it, else ""."""
    renamed = db.get_setting(library_sync.OWNER_RENAMED_SETTING) or ""
    return renamed if person.is_owner and renamed and person.name == renamed else ""


def kept_caption(voices: list[SavedVoice]) -> str:
    """The line under the profile's strip of voiceprints: how many of the ten, and when last named in a meeting."""
    if not voices:
        return "None yet"
    heard = last_heard(voices)
    text = f"{len(voices)} of the {MAX_VOICEPRINTS_PER_PERSON} it keeps"
    return f"{text} · last named in a meeting {heard}" if heard else text


# The meetings a person was in

_spoken: dict[str, tuple[tuple[int, int], dict[int, float]]] = {}  # by folder: the transcript's stamp, and what it says


def time_spoken(folder: str) -> dict[int, float]:
    """Each person named in a meeting's transcript, by id, and how many seconds of its lines are theirs.

    A person named on a voice with no lines left is still in it, with 0. Read once for each version of
    the transcript: the People page asks again each time a person is picked."""
    path = Path(folder) / TRANSCRIPT_JSON
    try:
        status = path.stat()
    except OSError:
        return {}
    stamp = (status.st_mtime_ns, status.st_size)
    kept = _spoken.get(folder)
    if kept and kept[0] == stamp:
        return kept[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    speakers = data.get("speakers") if isinstance(data.get("speakers"), list) else []
    turns = data.get("turns") if isinstance(data.get("turns"), list) else []
    named = {s.get("id"): s.get("person_id") for s in speakers if isinstance(s, dict) and isinstance(s.get("person_id"), int)}
    spoken = dict.fromkeys(named.values(), 0.0)
    for turn in turns:
        who = named.get(turn.get("speaker")) if isinstance(turn, dict) else None
        if who is None:
            continue
        try:
            spoken[who] += max(0.0, float(turn["end"]) - float(turn["start"]))
        except (KeyError, TypeError, ValueError):
            pass
    _spoken[folder] = (stamp, spoken)
    return spoken


def meetings_with(db: Database, person_id: int) -> list[tuple[Meeting, float]]:
    """The meetings whose transcript names the person, newest first, each with their seconds of speech."""
    found = []
    for meeting in db.meetings():
        spoken = time_spoken(meeting.folder)
        if person_id in spoken:
            found.append((meeting, spoken[person_id]))
    return found


def meeting_row_text(meeting: Meeting, seconds: float, this_year: int) -> tuple[str, str]:
    """A meeting in the profile's list: its subject, or else when it was; then the rest, with how long they spoke.

    Unlike the meetings list, which has headings for the weeks and months, a meeting from another year says so."""
    info = meeting_list.meeting_info(meeting.folder)
    when = meeting_list.started(meeting)
    if when is None:
        stamp = Path(meeting.folder).name
    else:
        stamp = f"{when:%a %d %b, %H:%M}" if when.year == this_year else f"{when:%a %d %b %Y, %H:%M}"
    kind = MODE_LABELS.get(meeting.mode, "").split(" (")[0]
    length = meeting_list.short_length(info.duration)
    spoke = f"spoke {meeting_list.short_length(seconds)}" if seconds > 0 else ""
    if info.subject:
        return info.subject, " · ".join(part for part in (stamp, length, spoke) if part)
    return stamp, " · ".join(part for part in (kind, length, spoke) if part)


# Drawing


def _glyph(name: str, colour: QColor, size: int = 16) -> QPixmap:
    """A small line drawing for this page, on the same 16 by 16 grid as theme.icon's."""
    scale = 3
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 16, size / 16)
    pen = QPen(colour, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    def lines(*points: float) -> None:
        for i in range(0, len(points), 4):
            painter.drawLine(QPointF(points[i], points[i + 1]), QPointF(points[i + 2], points[i + 3]))

    def person(x: float, y: float, head: float, width: float) -> None:
        painter.drawEllipse(QPointF(x, y), head, head)
        shoulders = QPainterPath(QPointF(x - width, y + head + 6))
        shoulders.cubicTo(QPointF(x - width * 0.8, y + head + 1.6), QPointF(x + width * 0.8, y + head + 1.6), QPointF(x + width, y + head + 6))
        painter.drawPath(shoulders)

    if name == "play":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colour)
        triangle = QPainterPath(QPointF(5, 3))
        triangle.lineTo(13, 8)
        triangle.lineTo(5, 13)
        triangle.closeSubpath()
        painter.drawPath(triangle)
    elif name == "pause":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colour)
        painter.drawRoundedRect(QRectF(4, 3, 2.8, 10), 1, 1)
        painter.drawRoundedRect(QRectF(9.2, 3, 2.8, 10), 1, 1)
    elif name == "mic":
        painter.drawRoundedRect(QRectF(6, 1.8, 4, 8.4), 2, 2)
        holder = QPainterPath(QPointF(3.5, 7.5))
        holder.arcTo(QRectF(3.5, 3, 9, 9), 180, 180)
        painter.drawPath(holder)
        lines(8, 12, 8, 14.2, 5.6, 14.2, 10.4, 14.2)
    elif name == "file":
        page = QPainterPath(QPointF(4, 2))
        for point in ((9.5, 2), (12.5, 5), (12.5, 14), (4, 14)):
            page.lineTo(QPointF(*point))
        page.closeSubpath()
        painter.drawPath(page)
        lines(9.5, 2, 9.5, 5, 9.5, 5, 12.5, 5, 6.5, 9, 6.5, 11, 8.3, 8, 8.3, 12, 10, 9, 10, 11)
    elif name == "trash":
        lines(2.5, 4.5, 13.5, 4.5, 6.7, 7.2, 6.7, 11.4, 9.3, 7.2, 9.3, 11.4)
        handle = QPainterPath(QPointF(6, 4.5))
        handle.lineTo(6.3, 2.5)
        handle.lineTo(9.7, 2.5)
        handle.lineTo(10, 4.5)
        painter.drawPath(handle)
        bin_ = QPainterPath(QPointF(4, 4.5))
        bin_.lineTo(4.8, 13.5)
        bin_.lineTo(11.2, 13.5)
        bin_.lineTo(12, 4.5)
        painter.drawPath(bin_)
    elif name == "remove_person":
        person(6.5, 5, 2.4, 4.4)
        lines(11, 8, 15, 8)
    elif name == "chevron":
        lines(6, 3.5, 10.5, 8, 10.5, 8, 6, 12.5)
    elif name == "calendar":
        painter.drawRoundedRect(QRectF(2.5, 3.5, 11, 10), 2, 2)
        lines(2.5, 6.8, 13.5, 6.8, 5.5, 2, 5.5, 4.8, 10.5, 2, 10.5, 4.8)
    elif name == "search":
        painter.drawEllipse(QPointF(7, 7), 4.2, 4.2)
        lines(10.2, 10.2, 13.5, 13.5)
    elif name == "pencil":
        nib = QPainterPath(QPointF(3, 13))
        for point in ((3.8, 9.8), (10.6, 3), (13, 5.4), (6.2, 12.2)):
            nib.lineTo(QPointF(*point))
        nib.closeSubpath()
        painter.drawPath(nib)
        lines(9.4, 4.2, 11.8, 6.6)
    painter.end()
    return pixmap


def _icon(name: str, colour_name: str) -> QIcon:
    return QIcon(_glyph(name, theme.colour(colour_name)))


def _draw_avatar(painter: QPainter, box: QRectF, name: str, index: int) -> None:
    """A round badge with the person's initials in white, in one of the voices' colours."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(theme.avatar_colour(index))
    painter.drawEllipse(box)
    font = QFont(painter.font())
    font.setPixelSize(max(9, int(box.height() * 0.36)))
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, initials(name))
    painter.restore()


class Avatar(QWidget):
    """A person's round badge on their profile card."""

    def __init__(self, size: int, parent: QWidget | None = None):
        super().__init__(parent)
        self._name, self._index = "", 0
        self.setFixedSize(size, size)

    def show_person(self, name: str, index: int) -> None:
        self._name, self._index = name, index
        self.setAccessibleName(f"{name}'s badge")
        self.update()

    def paintEvent(self, event) -> None:
        _draw_avatar(QPainter(self), QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self._name, self._index)


class Chip(QWidget):
    """A badge on the profile: You, or whether the app recognises the person."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._text, self._ink, self._icon = "", "muted", None
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def text(self) -> str:
        return self._text

    def show_text(self, text: str, ink: str, icon: str | None = None) -> None:
        self._text, self._ink, self._icon = text, ink, icon
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(badge_width(self._text, self.font(), self._icon), badge_height(self.font()) + 4)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_badge(painter, 0, 0, self._text, self.font(), self._ink, self._icon, height=self.height())


class SlotStrip(QWidget):
    """Ten small blocks, one for each voiceprint a person can keep, the ones they have in their colour."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._filled, self._index = 0, 0
        self.setFixedHeight(22)
        self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def filled(self) -> int:
        return self._filled

    def show_count(self, filled: int, index: int) -> None:
        self._filled, self._index = filled, index
        self.setAccessibleName(f"{filled} of {MAX_VOICEPRINTS_PER_PERSON} voiceprints kept")
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        gap = 3
        width = (self.width() - gap * (MAX_VOICEPRINTS_PER_PERSON - 1)) / MAX_VOICEPRINTS_PER_PERSON
        for slot in range(MAX_VOICEPRINTS_PER_PERSON):
            painter.setBrush(theme.avatar_colour(self._index) if slot < self._filled else theme.colour("line_soft"))
            painter.drawRoundedRect(QRectF(slot * (width + gap), 0, width, self.height()), 3, 3)


class RailDelegate(QStyledItemDelegate):
    """A row of the list of people: a small badge and the name, as in Delve's list."""

    HEIGHT = 40
    AVATAR = 26

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), self.HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(option.rect).adjusted(2, 1, -2, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected or hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("accent_soft" if selected else "raised"))
            painter.drawRoundedRect(box, 6, 6)
        name = index.data(_NAME_ROLE) or ""
        person_id = index.data(Qt.ItemDataRole.UserRole) or 0
        avatar = QRectF(box.left() + 10, box.center().y() - self.AVATAR / 2, self.AVATAR, self.AVATAR)
        _draw_avatar(painter, avatar, name, person_id)
        left, right = avatar.right() + 10, box.right() - 8
        font = QFont(option.font)
        if selected:
            font.setWeight(QFont.Weight.DemiBold)
        badge_room = 0
        if index.data(_OWNER_ROLE):
            small = QFont(option.font)
            small.setPointSizeF(option.font.pointSizeF() * 0.85)
            badge_room = badge_width("You", small) + 6
            draw_badge(painter, right - badge_room + 6, box.center().y() - badge_height(small) / 2, "You", small, "accent_ink")
        metrics = QFontMetrics(font)
        painter.setFont(font)
        painter.setPen(theme.colour("ink"))
        room = int(right - left - badge_room)
        painter.drawText(QRectF(left, box.top(), room, box.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         metrics.elidedText(name, Qt.TextElideMode.ElideRight, room))
        painter.restore()


class TileWave(QWidget):
    """The top of a voiceprint's tile: its clip drawn as bars on a tint, the part played so far stronger."""

    BARS = 34

    def __init__(self, wash: QColor, ink: QColor, parent: QWidget | None = None):
        super().__init__(parent)
        self._wash, self._ink = wash, ink
        self._levels: list[float] = []
        self._played: float | None = None  # None while it is not playing
        self.setFixedHeight(104)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_levels(self, levels: list[float]) -> None:
        self._levels = levels
        self.update()

    def set_played(self, share: float | None) -> None:
        self._played = None if share is None else max(0.0, min(1.0, share))
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        top = QPainterPath()
        top.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, 8), 9, 9)
        painter.setClipRect(self.rect())
        painter.fillPath(top, self._wash)
        painter.setPen(Qt.PenStyle.NoPen)
        levels = self._levels or [0.0] * self.BARS
        step, width = 5.0, 3.0
        left = (self.width() - step * len(levels)) / 2
        for slot, level in enumerate(levels):
            height = 3 + 54 * level if self._levels else 3
            colour = QColor(self._ink if self._levels else theme.colour("line"))
            if self._played is not None and (slot + 0.5) / len(levels) > self._played:
                colour.setAlphaF(0.4)
            painter.setBrush(colour)
            painter.drawRoundedRect(QRectF(left + slot * step + 1, (self.height() - height) / 2, width, height), 1.5, 1.5)


class VoiceTile(QFrame):
    """One saved voiceprint as a tile: its clip drawn out with a play button, where it came from, and a delete button."""

    play = Signal(int)
    delete = Signal(int)

    def __init__(self, voice: SavedVoice, clip: bytes | None, person_index: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("tile")
        self.voice = voice
        self.playable = clip is not None
        self.playing = False
        self.setAccessibleName(voice_label(voice))
        self.setMinimumWidth(_TILE_MIN)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if voice.source in (FROM_SAMPLE, FROM_FILE):
            ink = theme.colour("accent")
        else:
            ink = theme.avatar_colour(person_index)
        wash = tint(theme.colour("panel"), ink, 0.14) if self.playable else theme.colour("raised")
        self.wave = TileWave(wash, ink, self)
        if clip is not None:
            self.wave.set_levels(voice_clips.levels(clip, TileWave.BARS))
        self.play_button = QPushButton(self.wave)
        self.play_button.setProperty("kind", "tileplay")
        self.play_button.setFixedSize(36, 36)
        self.play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_button.clicked.connect(lambda: self.play.emit(voice.id))

        kind, title, detail = tile_text(voice, voice_clips.duration(clip) if clip else None)
        self._kind = QLabel(kind)
        self._kind.setObjectName("tile_kind")
        self._title = QLabel(title)
        self._title.setProperty("role", "strong")
        self._title.setWordWrap(True)
        self._title.setToolTip(voice_label(voice))
        self._detail = QLabel(detail)
        self._detail.setProperty("role", "small")
        self._detail.setWordWrap(True)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(self._kind)
        words.addWidget(self._title)
        words.addWidget(self._detail)
        self.delete_button = QPushButton()
        self.delete_button.setProperty("kind", "ghost")
        self.delete_button.setFixedSize(30, 30)
        self.delete_button.setIcon(_icon("trash", "muted"))
        self.delete_button.setAccessibleName("Delete this voiceprint")
        self.delete_button.setToolTip("Delete this voiceprint")
        self.delete_button.clicked.connect(lambda: self.delete.emit(voice.id))
        foot = QHBoxLayout()
        foot.setContentsMargins(12, 10, 6, 10)
        foot.setSpacing(4)
        foot.addLayout(words, 1)
        foot.addWidget(self.delete_button, 0, Qt.AlignmentFlag.AlignTop)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.wave)
        layout.addLayout(foot)
        self.set_playing(False)

    def title(self) -> str:
        return self._title.text()

    def set_playing(self, playing: bool) -> None:
        self.playing = playing
        self.play_button.setIcon(_icon("pause" if playing else "play", "on_accent"))
        words = "Stop" if playing else "Play this voice"
        self.play_button.setAccessibleName(words)
        self.play_button.setToolTip(words if self.playable else _NO_CLIP)
        self.wave.set_played(0.0 if playing else None)

    def enable(self, free: bool, playing_allowed: bool) -> None:
        self.play_button.setEnabled(self.playable and playing_allowed)
        self.delete_button.setEnabled(free)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.play_button.move(self.wave.width() - 46, self.wave.height() - 46)


class FaceButton(QAbstractButton):
    """A person in the row to hear: their badge, name and how many voiceprints; pressing it plays their voice."""

    WIDTH, AVATAR = 92, 56

    def __init__(self, person: Person, voices: int, playable: bool, parent: QWidget | None = None):
        super().__init__(parent)
        self.person, self.voices, self.playable = person, voices, playable
        self.playing = False
        self.setCursor(Qt.CursorShape.PointingHandCursor if playable else Qt.CursorShape.ArrowCursor)
        self.setAccessibleName(f"Hear {person.name}" if playable else f"{person.name}: no voice to play yet")
        self.setToolTip(plain_tip(f"Play {person.name}'s voice") if playable else "No voice to play yet")
        self.setFixedSize(self.WIDTH, self.AVATAR + 44)

    def set_playing(self, playing: bool) -> None:
        self.playing = playing
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(self.WIDTH, self.AVATAR + 44)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.playable:
            painter.setOpacity(0.45)
        box = QRectF((self.width() - self.AVATAR) / 2, 2, self.AVATAR, self.AVATAR)
        _draw_avatar(painter, box, self.person.name, self.person.id)
        if self.playing or (self.hasFocus() and self.playable):
            painter.setPen(QPen(theme.colour("accent"), 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(box.adjusted(-1, -1, 1, 1))
        if self.playing:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 90))
            painter.drawEllipse(box)
            painter.drawPixmap(int(box.center().x() - 8), int(box.center().y() - 8), _glyph("pause", QColor("white")))
        name = QFont(self.font())
        name.setWeight(QFont.Weight.DemiBold)
        name.setPointSizeF(self.font().pointSizeF() * 0.92)
        small = QFont(self.font())
        small.setPointSizeF(self.font().pointSizeF() * 0.85)
        metrics = QFontMetrics(name)
        top = box.bottom() + 6
        painter.setFont(name)
        painter.setPen(theme.colour("ink"))
        painter.drawText(QRectF(0, top, self.width(), metrics.height()), Qt.AlignmentFlag.AlignHCenter,
                         metrics.elidedText(self.person.name, Qt.TextElideMode.ElideRight, self.width()))
        painter.setFont(small)
        painter.setPen(theme.colour("muted"))
        detail = _count(self.voices) if self.voices else "No voice yet"
        painter.drawText(QRectF(0, top + metrics.height() + 1, self.width(), QFontMetrics(small).height()),
                         Qt.AlignmentFlag.AlignHCenter, detail)


class ActionRow(QPushButton):
    """A line in the Manage card, as on a Microsoft account page: an icon, what it does, a line under, and an arrow."""

    def __init__(self, glyph: str, text: str, detail: str, danger: bool = False, parent: QWidget | None = None):
        super().__init__(text, parent)
        self._glyph, self._detail, self._danger = glyph, detail, danger
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def detail(self) -> str:
        return self._detail

    def set_detail(self, detail: str) -> None:
        self._detail = detail
        self.setAccessibleDescription(detail)
        self.updateGeometry()
        self.update()

    def _fonts(self) -> tuple[QFont, QFont]:
        title = QFont(self.font())
        title.setWeight(QFont.Weight.DemiBold)
        small = QFont(self.font())
        small.setPointSizeF(self.font().pointSizeF() * 0.92)
        return title, small

    def _heights(self, width: int) -> tuple[int, int]:
        """The title's and the detail's heights, each wrapped to the room beside the icon."""
        title, small = self._fonts()
        room = max(width - 44 - 6 - 22, 40)
        wrap = int(Qt.TextFlag.TextWordWrap)
        return (QFontMetrics(title).boundingRect(0, 0, room, 1000, wrap, self.text()).height(),
                QFontMetrics(small).boundingRect(0, 0, room, 1000, wrap, self._detail).height())

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        title, detail = self._heights(width)
        return max(52, title + 2 + detail + 18)

    def sizeHint(self) -> QSize:
        return QSize(240, self.heightForWidth(240))

    def minimumSizeHint(self) -> QSize:
        return QSize(160, 52)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        enabled = self.isEnabled()
        if enabled and (self.underMouse() or self.isDown()):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("line" if self.isDown() else "raised"))
            painter.drawRoundedRect(box, 8, 8)
        if self.hasFocus():
            painter.setPen(QPen(theme.colour("accent"), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box, 8, 8)
        ink = theme.colour("faint") if not enabled else theme.colour("doubt_ink" if self._danger else "ink")
        tile = QRectF(box.left() + 6, box.center().y() - 16, 32, 32)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint(theme.colour("panel"), ink, 0.14))
        painter.drawEllipse(tile)
        painter.drawPixmap(int(tile.center().x() - 8), int(tile.center().y() - 8), _glyph(self._glyph, ink))

        left, right = tile.right() + 12, box.right() - 22
        title_font, small = self._fonts()
        title_height, detail_height = self._heights(self.width())
        top = box.center().y() - (title_height + 2 + detail_height) / 2
        wrap = int(Qt.TextFlag.TextWordWrap)
        painter.setFont(title_font)
        painter.setPen(ink)
        painter.drawText(QRectF(left, top, right - left, title_height), wrap, self.text())
        painter.setFont(small)
        painter.setPen(theme.colour("faint" if not enabled else "muted"))
        painter.drawText(QRectF(left, top + title_height + 2, right - left, detail_height), wrap, self._detail)
        painter.drawPixmap(int(box.right() - 18), int(box.center().y() - 8), _glyph("chevron", theme.colour("faint")))


class Card(QFrame):
    """A panel with a title, an optional line under it, and its contents."""

    def __init__(self, title: str = "", subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("pcard")
        self.title = QLabel(title)
        font = QFont(self.title.font())
        font.setPointSizeF(theme.FONT_POINTS * 1.15)
        font.setWeight(QFont.Weight.DemiBold)
        self.title.setFont(font)
        self.title.setVisible(bool(title))
        self.subtitle = note(subtitle)
        self.subtitle.setVisible(bool(subtitle))
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(4)
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        if title or subtitle:
            layout.addSpacing(8)
        layout.addLayout(self.body)

    def add(self, *items) -> None:
        for item in items:
            if isinstance(item, QWidget):
                self.body.addWidget(item)
            else:
                self.body.addLayout(item)


def _field(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "field")
    return label


def _centred(*widgets: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(6)
    row.addStretch(1)
    for widget in widgets:
        row.addWidget(widget)
    row.addStretch(1)
    return row


class ProfileCard(Card):
    """Who the person is: their badge, name and email, whether the app knows their voice, and how many
    voiceprints it keeps. Its Edit button turns it into the form for the name and email."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent=parent)
        self.layout().setContentsMargins(20, 24, 20, 18)
        self.avatar = Avatar(96)
        self.name = QLabel()
        font = QFont(self.name.font())
        font.setPointSizeF(theme.FONT_POINTS * 1.5)
        font.setWeight(QFont.Weight.DemiBold)
        self.name.setFont(font)
        self.name.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.name.setWordWrap(True)
        self.name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.email = QLabel()
        self.email.setProperty("role", "small")
        self.email.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.email.setWordWrap(True)
        self.email.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.you = Chip()
        self.status = Chip()
        self.kept_heading = QLabel("Voiceprints kept")
        self.kept_heading.setProperty("role", "strong")
        self.strip = SlotStrip()
        self.kept = note("")
        # Shown while the shared library has made the owner "Alex (2)" for someone else's Alex.
        self.renamed = note("")
        self.renamed.setObjectName("owner_renamed")
        self._view = QWidget()
        view = QVBoxLayout(self._view)
        view.setContentsMargins(0, 0, 0, 0)
        view.setSpacing(6)
        view.addWidget(self.name)
        view.addWidget(self.email)
        view.addSpacing(4)
        view.addLayout(_centred(self.you, self.status))
        view.addWidget(self.renamed)
        view.addSpacing(10)
        view.addWidget(self.kept_heading)
        view.addWidget(self.strip)
        view.addWidget(self.kept)

        # The form the Edit button turns the card into.
        self.name_field = QLineEdit()
        self.name_field.setAccessibleName("Name")
        # Their work email is how a calendar invite names them, whatever the invite calls them.
        self.email_field = QLineEdit()
        self.email_field.setAccessibleName("Email")
        self.email_field.setPlaceholderText("name@organisation.org")
        self.form_note = note("")
        self.save = QPushButton("Save")
        self.save.setProperty("kind", "primary")
        self.cancel = QPushButton("Cancel")
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        buttons.addWidget(self.save)
        buttons.addWidget(self.cancel)
        buttons.addStretch(1)
        self._form = QWidget()
        form = QVBoxLayout(self._form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)
        form.addWidget(_field("Name in transcripts"))
        form.addWidget(self.name_field)
        form.addSpacing(4)
        form.addWidget(_field("Work email (optional)"))
        form.addWidget(self.email_field)
        form.addWidget(self.form_note)
        form.addSpacing(4)
        form.addLayout(buttons)

        self.edit = QPushButton("Edit", self)
        self.edit.setProperty("small", True)
        self.edit.setAccessibleName("Edit name and email")
        self.edit.setToolTip("Change the name used in transcripts, or the work email")

        self.add(_centred(self.avatar))
        self.body.addSpacing(6)
        self.add(self._view, self._form)
        self.set_editing(False)

    @property
    def editing(self) -> bool:
        return not self._form.isHidden()

    def set_editing(self, editing: bool) -> None:
        self._view.setVisible(not editing)
        self._form.setVisible(editing)
        self.edit.setVisible(not editing)

    def show_person(self, person: Person, voices: list[SavedVoice], renamed: str = "") -> None:
        """`renamed` is the "(2)" name the shared library gave the owner, while they still have it."""
        self.avatar.show_person(person.name, person.id)
        self.name.setText(person.name)
        self.email.setText(person.email or "No work email yet")
        self.renamed.setText(owner_renamed_text(renamed) if renamed else "")
        self.renamed.setVisible(bool(renamed))
        self.you.setVisible(person.is_owner)
        self.you.show_text("You", "accent_ink", "user")
        if voices:
            self.status.show_text("Recognised by voice", "ok_ink", "check")
        else:
            self.status.show_text("Not recognised yet", "cross_ink", "alert")
        self.strip.show_count(len(voices), person.id)
        self.kept.setText(kept_caption(voices))
        self.name_field.setText(person.name)
        self.email_field.setText(person.email or "")
        self.form_note.setText(
            "This is you. In an online meeting, everything on your microphone is labelled with this name."
            if person.is_owner
            else "Used in transcripts from now on; ones already made keep their names. With an email, a "
            "meeting's invite tells the app to expect them, so their voice is matched more surely."
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.edit.adjustSize()
        self.edit.move(self.width() - self.edit.width() - 10, 10)


# Playing voices


class VoicePlayer(QObject):
    """Plays one voiceprint's clip at a time, from memory: the clip never goes to a file."""

    progress = Signal(int, float)  # the voiceprint, and how much of its clip has played (0 to 1)
    stopped = Signal(int)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._output = QAudioOutput(self)
        self._player.setAudioOutput(self._output)
        self._player.positionChanged.connect(self._moved)
        self._player.mediaStatusChanged.connect(self._status)
        self._buffer: QBuffer | None = None
        self._playing: int | None = None
        self._length_ms = 1

    @property
    def playing(self) -> int | None:
        return self._playing

    def play(self, voice_id: int, clip: bytes) -> None:
        self.stop()
        self._buffer = QBuffer(self)
        self._buffer.setData(QByteArray(voice_clips.as_wav(clip)))
        self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self._length_ms = max(int(voice_clips.duration(clip) * 1000), 1)
        self._playing = voice_id
        self._player.setSourceDevice(self._buffer, QUrl("voice.wav"))
        self._player.play()

    def stop(self) -> None:
        playing, self._playing = self._playing, None
        self._player.stop()
        self._player.setSource(QUrl())
        if self._buffer is not None:
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None
        if playing is not None:
            self.stopped.emit(playing)

    def _moved(self, position: int) -> None:
        if self._playing is not None:
            self.progress.emit(self._playing, position / self._length_ms)

    def _status(self, status) -> None:
        if status in (QMediaPlayer.MediaStatus.EndOfMedia, QMediaPlayer.MediaStatus.InvalidMedia):
            self.stop()


# Working out a voiceprint


class VoiceprintJob(QObject):
    """Works out the voiceprint of a sound file, in a process of its own, and writes its clip to `clip`."""

    done = Signal(object, float, str)  # the voiceprint or None, seconds of speech it came from, error message

    def __init__(self, path: Path, parent: QObject | None = None, clip: Path | None = None):
        super().__init__(parent)
        self._path = Path(path)
        self._clip = clip
        self._process: QProcess | None = None

    def start(self) -> None:
        process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYTHONUTF8", "1")
        process.setProcessEnvironment(environment)
        process.setWorkingDirectory(str(REPO_ROOT))
        process.setProgram(pipeline_python())
        arguments = ["-m", "app.pipeline.enroll", str(self._path)]
        if self._clip is not None:
            arguments += ["--clip", str(self._clip)]
        process.setArguments(arguments)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._failed_to_start)
        self._process = process
        process.start()

    def _failed_to_start(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._report(None, 0.0, "The voiceprint program could not be started.")

    def _finished(self, *_) -> None:
        if self._process is None:
            return
        output = bytes(self._process.readAllStandardOutput()).decode("utf-8", errors="replace")
        stderr = bytes(self._process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        embedding, seconds, message = read_result(output)
        if embedding is None and not message:
            message = stderr.splitlines()[-1] if stderr else _FAILED
        self._report(embedding, seconds, message)

    def _report(self, embedding, seconds: float, message: str) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.deleteLater()
        self.done.emit(embedding, seconds, message)

    def cancel(self) -> None:
        """Stop now, because the app is quitting. Nothing is reported."""
        process, self._process = self._process, None
        if process is not None:
            process.kill()
            process.waitForFinished(3000)


class PeopleView(QWidget):
    open_meeting = Signal(str)  # a meeting's folder, picked from the meetings the person was in
    person_picked = Signal()  # the user picked someone in the list (not the page picking one itself)

    def __init__(
        self,
        db: Database,
        data_dir: Path,
        meeting_recording: Callable[[], bool] = lambda: False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._db = db
        self._data_dir = Path(data_dir)
        self._meeting_recording = meeting_recording
        self._sample: VoiceSample | None = None  # a voice sample being recorded now
        self._job: VoiceprintJob | None = None  # a voiceprint being worked out now
        # The job's person, source, the file to delete after it (None for the user's own), and the clip it writes.
        self._job_for: tuple[int, str, Path | None, Path | None] = (0, "", None, None)
        self._two_columns: bool | None = None
        self._tile_columns = 0
        self._voice_rows: list[VoiceTile] = []
        self._faces: list[FaceButton] = []
        self._face_voice: dict[int, int] = {}  # a voiceprint playing from the row of faces, and its person
        self._no_clip_found: set[int] = set()  # voiceprints whose meeting no longer has their speaker
        self._player = VoicePlayer(self)
        self._player.progress.connect(self._played)
        self._player.stopped.connect(lambda voice_id: self._mark_playing(voice_id, False))

        # Who the app knows: the heading and Add person, then a search box over a list of badges and
        # names. The main window shows it in the sidebar's column, where the meetings are on their page.
        title = QLabel("People")
        title.setProperty("role", "appname")
        self._add = QPushButton("Add person")
        self._add.setProperty("kind", "primary")
        self._add.clicked.connect(self.add_person)
        head = QHBoxLayout()
        head.addWidget(title)
        head.addStretch()
        head.addWidget(self._add)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search people")
        self._search.setAccessibleName("Search people")
        self._search.setClearButtonEnabled(True)
        self._search_icon = self._search.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition)
        self._search.textChanged.connect(self._filter)
        self._list = QListWidget()
        self._list.setObjectName("people_list")
        self._list.setAccessibleName("People")
        self._list.setItemDelegate(RailDelegate(self._list))
        self._list.setMouseTracking(True)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.currentItemChanged.connect(lambda *_: self._show_person())
        # A click or Enter, not the arrow keys: in a narrow window it brings the profile in front of the list.
        self._list.itemClicked.connect(lambda *_: self.person_picked.emit())
        self._list.itemActivated.connect(lambda *_: self.person_picked.emit())
        self._known = QLabel()
        self._known.setProperty("role", "caption")
        self._known.setFont(theme.spaced_capitals(self._known.font()))
        # The page's child until the main window takes it, and hidden so it never lies over the page.
        self.side_panel = QWidget(self)
        self.side_panel.hide()
        list_layout = QVBoxLayout(self.side_panel)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(12)
        list_layout.addLayout(head)
        list_layout.addWidget(self._search)
        list_layout.addWidget(self._known)
        list_layout.addWidget(self._list, 1)

        # The profile card, which is also where the name and email are changed
        self._profile = ProfileCard()
        self._name = self._profile.name_field
        self._email = self._profile.email_field
        self._save_name = self._profile.save
        self._name_note = self._profile.form_note
        self._edit = self._profile.edit
        self._name.returnPressed.connect(self.save_name)
        self._email.returnPressed.connect(self.save_name)
        self._save_name.clicked.connect(self.save_name)
        self._profile.cancel.clicked.connect(self.cancel_editing)
        self._edit.clicked.connect(self.start_editing)

        # Removing them, or their voice
        self._manage_card = Card("Manage")
        self._delete_voices = ActionRow(
            "trash", "Delete all their voiceprints", "The app will no longer recognise this voice.", danger=True
        )
        self._delete_voices.clicked.connect(self.delete_all_voices)
        self._delete_person = ActionRow("remove_person", "Delete this person", "", danger=True)
        self._delete_person.clicked.connect(self.delete_person)
        manage = QVBoxLayout()
        manage.setSpacing(2)
        manage.addWidget(self._delete_voices)
        manage.addWidget(self._delete_person)
        self._manage_card.add(manage)

        # The meetings they were in, newest first: one opens on the Meetings page
        self._meetings_card = Card("Meetings they were in", " ")
        self._meetings_note = self._meetings_card.subtitle
        self._meeting_rows: list[ActionRow] = []
        self._meetings_layout = QVBoxLayout()
        self._meetings_layout.setSpacing(2)
        self._meetings_more = note("")
        self._meetings_card.add(self._meetings_layout, self._meetings_more)

        # Their voiceprints, as tiles that play
        self._voices_card = Card("Voiceprints", " ")
        self._voice_status = self._voices_card.subtitle
        self._voices = QWidget()
        self._voices.installEventFilter(self)
        self._tiles = QGridLayout(self._voices)
        self._tiles.setContentsMargins(0, 0, 0, 0)
        self._tiles.setHorizontalSpacing(_TILE_GAP)
        self._tiles.setVerticalSpacing(_TILE_GAP)
        self._voices_card.add(
            self._voices,
            note(
                "A voiceprint is a set of numbers that identifies a voice; the few seconds kept with it are "
                "what you hear. Both stay on this laptop and are never uploaded. Deleting a voiceprint "
                "deletes its clip too, and does not change transcripts already made."
            ),
        )

        # A new voice sample
        self._sample_card = Card(
            "Teach Afterword their voice",
            "Ask them to read this aloud, on the microphone and at the distance they use in meetings. "
            "About twenty seconds is enough.",
        )
        passage = QLabel(f"“{PASSAGE}”")
        passage.setObjectName("passage")
        passage.setWordWrap(True)
        passage.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._mic = theme.DropDown()
        self._mic.setAccessibleName("Microphone for the voice sample")
        self._mic.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._mic.setMinimumContentsLength(20)
        self._record = QPushButton("Record a sample")
        self._record.setProperty("kind", "primary")
        self._record.clicked.connect(self.toggle_sample)
        self._import = QPushButton("Use a recording…")
        self._import.clicked.connect(lambda: self.import_recording())
        sample_row = FlowLayout()
        sample_row.addWidget(self._mic)
        sample_row.addWidget(self._record)
        sample_row.addWidget(self._import)
        self._trace = LevelTrace("wave_mic", _METER_RANGE_DB)
        self._trace.setAccessibleName("Microphone level")
        self._trace.hide()
        self._busy = BusyBar()
        self._busy.hide()
        self._sample_status = QLabel()
        self._sample_status.setWordWrap(True)
        self._sample_status.hide()
        self._sample_card.add(
            passage,
            _field("Microphone"),
            sample_row,
            self._trace,
            self._busy,
            self._sample_status,
            note(
                "The voiceprint and a few seconds of the recording are kept; the rest is deleted. Use a recording "
                "to pick a sound file of this person talking alone, such as the voice recording they can export "
                "from Teams (Settings, then Recognition). Record or use someone's voice only with their agreement."
            ),
        )

        # Everyone's faces, to hear any of them
        self._faces_card = Card("Click a person to hear them")
        self._faces_flow = FlowLayout(spacing=14)
        self._faces_more = note("")
        self._faces_card.add(self._faces_flow, self._faces_more)

        # Two columns side by side in a wide window, one under the other in a narrow one.
        self._side_column = QWidget()
        self._side_layout = QVBoxLayout(self._side_column)
        self._side_layout.setContentsMargins(0, 0, 0, 0)
        self._side_layout.setSpacing(16)
        self._side_layout.addWidget(self._profile)
        self._side_layout.addWidget(self._manage_card)
        self._side_layout.addStretch(1)
        self._main_layout = QVBoxLayout()
        self._main_layout.setSpacing(16)
        self._main_layout.addWidget(self._meetings_card)
        self._main_layout.addWidget(self._voices_card)
        self._main_layout.addWidget(self._sample_card)
        self._main_layout.addWidget(self._faces_card)
        self._main_layout.addStretch(1)
        self._columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._columns.setSpacing(16)
        self._columns.addWidget(self._side_column, 0, Qt.AlignmentFlag.AlignTop)
        self._columns.addLayout(self._main_layout, 1)

        self._details = QWidget()
        details_layout = QVBoxLayout(self._details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.addLayout(self._columns)
        self._empty = QLabel(
            "Nobody yet. Click Add person to set someone up before a meeting, "
            "or name a voice in a transcript and they appear in the list."
        )
        self._empty.setProperty("role", "muted")
        self._empty.setWordWrap(True)

        inside = QWidget()
        inside_layout = QVBoxLayout(inside)
        inside_layout.addWidget(self._empty)
        inside_layout.addWidget(self._details)
        inside_layout.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        # Sideways only as a last resort: in one column, with text too large for even that.
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setWidget(inside)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._scroll, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)

        self.restyle()
        self._arrange()
        self.refresh()

    def restyle(self) -> None:
        """Redraw what takes its colours from the look: called when the look is switched."""
        self.setStyleSheet(_QSS.substitute(theme.tokens()))
        self.side_panel.setStyleSheet(_QSS.substitute(theme.tokens()))  # in the sidebar, not under the page
        for row in self._meeting_rows:
            row.update()
        self._add.setIcon(theme.icon("plus", "on_accent"))
        self._search_icon.setIcon(_icon("search", "muted"))
        self._record.setIcon(_icon("mic", "on_accent"))
        self._import.setIcon(_icon("file", "ink"))
        self._edit.setIcon(_icon("pencil", "ink"))
        self._list.viewport().update()
        if self._list.count():
            self._show_person()

    # Fitting the window

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def eventFilter(self, watched, event) -> bool:
        if watched is self._voices and event.type() == QEvent.Type.Resize:
            self._lay_out_tiles()
        return super().eventFilter(watched, event)

    def _least_two_columns(self) -> int:
        """The narrowest the page can be with its cards in two columns and none cut off.

        Measured, not fixed: the cards' words and buttons grow with the font and the display scaling.
        The voiceprint tiles count at one a row, as they rearrange to fit whatever width they get.
        """
        margins = self._voices_card.layout().contentsMargins()
        voices = _TILE_MIN + margins.left() + margins.right()
        main = max(voices, *(card.minimumSizeHint().width() for card in (self._meetings_card, self._sample_card, self._faces_card)))
        edges = 2 * 24 + self._scroll.verticalScrollBar().sizeHint().width() + 2 * self._scroll.frameWidth()
        return _PROFILE_WIDTH + self._columns.spacing() + main + edges

    def _arrange(self) -> None:
        margin = 24 if self.width() >= _ROOMY_FROM else 16
        self._scroll.widget().layout().setContentsMargins(margin, 20, margin, 24)
        two = self.width() >= max(_ONE_COLUMN_BELOW, self._least_two_columns())
        if two == self._two_columns:
            return
        self._two_columns = two
        self._columns.setDirection(QBoxLayout.Direction.LeftToRight if two else QBoxLayout.Direction.TopToBottom)
        if two:
            self._side_column.setFixedWidth(_PROFILE_WIDTH)
        else:
            self._side_column.setMinimumWidth(0)
            self._side_column.setMaximumWidth(_NO_LIMIT)
        # In one column the Manage card goes last, after the voices, not between the profile and them.
        self._side_layout.removeWidget(self._manage_card)
        self._main_layout.removeWidget(self._manage_card)
        if two:
            self._side_layout.insertWidget(1, self._manage_card)
        else:
            self._main_layout.insertWidget(self._main_layout.count() - 1, self._manage_card)

    def _lay_out_tiles(self, force: bool = False) -> None:
        """Up to three tiles a row, as many as fit at their least width."""
        width = self._voices.width()
        columns = max(1, min(3, (width + _TILE_GAP) // (_TILE_MIN + _TILE_GAP)))
        if columns == self._tile_columns and not force:
            return
        self._tile_columns = columns
        for tile in self._voice_rows:
            self._tiles.removeWidget(tile)
        for place, tile in enumerate(self._voice_rows):
            self._tiles.addWidget(tile, place // columns, place % columns, Qt.AlignmentFlag.AlignTop)
        for column in range(3):
            self._tiles.setColumnStretch(column, 1 if column < columns else 0)

    # The list of people

    def refresh(self, select: int | None = None) -> None:
        """Read the people and their voices again, keeping the same person picked (or picking `select`)."""
        current = self.current_person()
        wanted = select if select is not None else (current.id if current else None)
        counts = self._db.voiceprint_counts()
        people = self._db.people()
        self._list.blockSignals(True)
        self._list.clear()
        for person in people:
            voices = counts.get(person.id, 0)
            item = QListWidgetItem(person_label(person, voices))
            item.setData(Qt.ItemDataRole.UserRole, person.id)
            item.setData(_NAME_ROLE, person.name)
            item.setData(_OWNER_ROLE, person.is_owner)
            item.setData(_SEARCH_ROLE, f"{person.name} {person.email or ''}".lower())
            item.setToolTip(plain_tip(f"{person.name}\n{_count(voices)}"))
            self._list.addItem(item)
        ids = [person.id for person in people]
        if people:
            self._list.setCurrentRow(ids.index(wanted) if wanted in ids else 0)
        self._list.blockSignals(False)
        self._known.setText(f"{len(people)} {'person' if len(people) == 1 else 'people'}".upper())
        self._filter()
        self._fill_microphones()
        self._fill_faces(people, counts)
        self._show_person()

    def _filter(self) -> None:
        """Show only the people whose name or email holds what is typed in the search box."""
        wanted = self._search.text().strip().lower()
        for row in range(self._list.count()):
            item = self._list.item(row)
            item.setHidden(bool(wanted) and wanted not in (item.data(_SEARCH_ROLE) or ""))

    def _fill_microphones(self) -> None:
        if self._sample is not None:
            return  # the one in use stays as it is
        try:
            devices = input_devices()
        except Exception:  # no sound system at all
            devices = []
        chosen = self._mic.currentData() or self._db.get_setting("sample_device")
        self._mic.clear()
        for device in devices:
            self._mic.addItem(f"{device.name} (default)" if device.is_default else device.name, device.name)
        names = [device.name for device in devices]
        if chosen not in names:
            chosen = next((device.name for device in devices if device.is_default), None)
        if chosen in names:
            self._mic.setCurrentIndex(names.index(chosen))
        if not devices:
            self._mic.addItem("No microphone found")

    def _fill_faces(self, people: list[Person], counts: dict[int, int]) -> None:
        """The row of faces: the people with a voice to play first, then the rest, faded."""
        while self._faces_flow.count():
            item = self._faces_flow.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._faces_flow.invalidate()
        # A voiceprint saved before clips were kept gets its clip from its meeting here, not only once its
        # person's profile has been opened, so everyone with a meeting still in the list can be heard.
        playable = {person.id: any(self._clip(voice) is not None for voice in self._db.person_voices(person.id)) for person in people}
        ordered = sorted(people, key=lambda person: not playable[person.id])
        self._faces = []
        for person in ordered[:_FACES_SHOWN]:
            face = FaceButton(person, counts.get(person.id, 0), playable[person.id])
            face.clicked.connect(lambda checked=False, who=person.id: self.play_person(who))
            self._faces_flow.addWidget(face)
            self._faces.append(face)
        hidden = len(ordered) - _FACES_SHOWN
        self._faces_more.setText(f"And {hidden} more: search the list for them." if hidden > 0 else "")
        self._faces_more.setVisible(hidden > 0)
        self._faces_card.setVisible(len(people) > 1)

    def current_person(self) -> Person | None:
        item = self._list.currentItem()
        return self._db.person(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None

    def select_person(self, person_id: int) -> None:
        for row in range(self._list.count()):
            if self._list.item(row).data(Qt.ItemDataRole.UserRole) == person_id:
                self._list.setCurrentRow(row)

    def _show_person(self) -> None:
        self._player.stop()
        person = self.current_person()
        self._empty.setVisible(person is None)
        self._details.setVisible(person is not None)
        self._profile.set_editing(False)
        if person is None:
            self._fill_voices([], 0)
            self._fill_meetings(None)
            self._update_controls()
            return
        voices = self._db.person_voices(person.id)
        self._profile.show_person(person, voices, owner_renamed(self._db, person))
        own = person.is_owner
        self._voices_card.title.setText("Your voiceprints" if own else f"{person.name}'s voiceprints")
        self._sample_card.title.setText("Teach Afterword your voice" if own else "Teach Afterword their voice")
        self._sample_card.subtitle.setText(
            ("Read this aloud" if own else "Ask them to read this aloud")
            + ", on the microphone and at the distance used in meetings. About twenty seconds is enough."
        )
        delete_voices = "Delete all your voiceprints" if own else "Delete all their voiceprints"
        self._delete_voices.setText(delete_voices)
        self._delete_voices.setAccessibleName(delete_voices)
        self._fill_voices(voices, person.id)
        if voices:
            self._voice_status.setText(
                f"{'You are' if own else f'{person.name} is'} named automatically when a voice in a meeting matches "
                f"{'this voiceprint' if len(voices) == 1 else 'one of these'}. Each time you name or confirm "
                f"{'yourself' if own else 'them'} in a transcript, another is added. Press play to hear one."
            )
        elif own:
            self._voice_status.setText(
                "No voiceprint yet, so the app cannot recognise your voice. Record a sample below, or name yourself "
                "once in a transcript: both save your voice for later meetings."
            )
        else:
            self._voice_status.setText(
                f"No voiceprint yet, so the app cannot recognise {person.name}. Teach it their voice below, "
                "or name them once in a transcript: both save their voice for later meetings."
            )
        self._delete_person.set_detail(
            "You cannot be deleted: your name labels your own microphone."
            if own
            else "Removes them and their voiceprints. Transcripts already made are not changed."
        )
        self._fill_meetings(person)
        self._update_controls()
        self._arrange()  # their cards may need more width than the last person's

    def _fill_voices(self, voices: list[SavedVoice], person_index: int) -> None:
        for tile in self._voice_rows:
            self._tiles.removeWidget(tile)
            tile.deleteLater()
        self._voice_rows = []
        for voice in voices:
            tile = VoiceTile(voice, self._clip(voice), person_index)
            tile.play.connect(self.play_voice)
            tile.delete.connect(self.delete_voice)
            self._voice_rows.append(tile)
        self._voices.setVisible(bool(voices))
        self._lay_out_tiles(force=True)

    def _fill_meetings(self, person: Person | None) -> None:
        """The meetings whose transcript names the person, newest first: a row each, which opens it."""
        for row in self._meeting_rows:
            self._meetings_layout.removeWidget(row)
            row.hide()  # until it is deleted it would still be drawn, over the new rows
            row.deleteLater()
        self._meeting_rows = []
        found = meetings_with(self._db, person.id) if person is not None else []
        own = person is not None and person.is_owner
        self._meetings_card.title.setText("Meetings you were in" if own else "Meetings they were in")
        if found:
            self._meetings_note.setText("Click one to open its summary on the Meetings page.")
        elif own:
            self._meetings_note.setText("None yet: the meetings whose transcripts name you are listed here.")
        else:
            self._meetings_note.setText(
                "None yet: once they are named in a transcript, the meeting is listed here."
            )
        this_year = datetime.now().year
        for meeting, seconds in found[:_MEETINGS_SHOWN]:
            title, detail = meeting_row_text(meeting, seconds, this_year)
            row = ActionRow("calendar", title, detail)
            row.setAccessibleDescription(detail)
            row.setToolTip("Open this meeting's summary")
            row.clicked.connect(lambda checked=False, folder=meeting.folder: self.open_meeting.emit(folder))
            self._meetings_layout.addWidget(row)
            self._meeting_rows.append(row)
        hidden = len(found) - _MEETINGS_SHOWN
        self._meetings_more.setText(
            f"And {hidden} earlier {'meeting' if hidden == 1 else 'meetings'}: search the Meetings page for them."
            if hidden > 0 else ""
        )
        self._meetings_more.setVisible(hidden > 0)

    def _clip(self, voice: SavedVoice) -> bytes | None:
        """The voiceprint's clip; for one learned from a meeting before clips were kept, cut now from the meeting."""
        if voice.has_clip:
            return self._db.voice_clip(voice.id)
        if voice.meeting_folder is None or voice.id in self._no_clip_found:
            return None
        clip = None
        embedding = self._db.voiceprint_embedding(voice.id)
        try:
            if embedding is not None:
                clip = MeetingTranscript(Path(voice.meeting_folder)).clip_for_voiceprint(embedding)
        except (OSError, ValueError, KeyError):  # the transcript is gone or unreadable
            clip = None
        if clip is None:
            self._no_clip_found.add(voice.id)
            return None
        self._db.set_voice_clip(voice.id, clip)
        return clip

    def _row(self, voice_id: int) -> VoiceTile | None:
        return next((tile for tile in self._voice_rows if tile.voice.id == voice_id), None)

    def _update_controls(self) -> None:
        person = self.current_person()
        recording, working = self._sample is not None, self._job is not None
        free = person is not None and not recording and not working
        self._list.setEnabled(not recording and not working)
        self._search.setEnabled(not recording and not working)
        self._add.setEnabled(not recording and not working)
        for widget in (self._name, self._email, self._save_name, self._edit, self._import):
            widget.setEnabled(free)
        self._mic.setEnabled(free and self._mic.currentData() is not None)
        self._record.setEnabled(person is not None and not working and self._mic.currentData() is not None)
        for tile in self._voice_rows:
            tile.enable(free, not recording)
        for face in self._faces:
            face.setEnabled(face.playable and not recording)
        for row in self._meeting_rows:  # opening one leaves the page, which a sample or voiceprint must not
            row.setEnabled(not recording and not working)
        self._delete_voices.setEnabled(free and bool(self._voice_rows))
        self._delete_person.setEnabled(free and not person.is_owner)

    # Playing a voice

    def stop_playback(self) -> None:
        """Stop a clip that is playing: the page is being left."""
        self._player.stop()

    def play_voice(self, voice_id: int) -> None:
        """Play the clip kept with a voiceprint, or stop it if it is playing."""
        if self._player.playing == voice_id:
            self._player.stop()
            return
        clip = self._db.voice_clip(voice_id)
        if clip is None:
            self._say(_NO_CLIP, "warn")
            return
        self._player.play(voice_id, clip)
        self._mark_playing(voice_id, True)

    def play_person(self, person_id: int) -> None:
        """Play the newest clip kept for someone, from the row of faces; pressed again, stop."""
        playing = self._player.playing
        if playing is not None and self._face_voice.get(playing) == person_id:
            self._player.stop()
            return
        voice = next((voice for voice in self._db.person_voices(person_id) if voice.has_clip), None)
        if voice is None:
            return
        self._player.stop()
        self._face_voice = {voice.id: person_id}
        self.play_voice(voice.id)

    def _mark_playing(self, voice_id: int, playing: bool) -> None:
        tile = self._row(voice_id)
        if tile is not None:
            tile.set_playing(playing)
        person_id = self._face_voice.get(voice_id)
        for face in self._faces:
            face.set_playing(playing and face.person.id == person_id)
        if not playing:
            self._face_voice.pop(voice_id, None)

    def _played(self, voice_id: int, share: float) -> None:
        tile = self._row(voice_id)
        if tile is not None:
            tile.wave.set_played(share)

    # Adding, renaming and removing

    def add_person(self) -> None:
        name, ok = QInputDialog.getText(self, "Add person", "Their name, as it should appear in transcripts:")
        if ok and name.strip():
            self._search.clear()
            self.refresh(select=self._db.get_or_add_person(name).id)  # someone already of that name is picked

    def start_editing(self) -> None:
        """Turn the profile card into the form for the name and email."""
        if self.current_person() is None:
            return
        self._profile.set_editing(True)
        self._name.setFocus()
        self._name.selectAll()

    def cancel_editing(self) -> None:
        self._show_person()

    def save_name(self) -> None:
        """Save the name and the email shown for the person picked."""
        person = self.current_person()
        name = self._name.text().strip()
        if person is None or not name:
            return
        email = normal_email(self._email.text())
        if email != person.email:
            if email and ("@" not in email or " " in email):
                QMessageBox.information(self, "Email", f"{email} does not look like an email address.")
                return
            if not self._db.set_email(person.id, email):
                other = self._db.person_with_email(email)
                QMessageBox.information(
                    self, "Email already used", f"{other.name} already has the email {email}. Two people cannot share one."
                )
                return
        if name != person.name and not self._db.rename_person(person.id, name):
            QMessageBox.information(
                self, "Name already used", f"Someone else is already called {name}. Pick another name, or delete one of the two."
            )
            return
        self.refresh()

    def delete_voice(self, voice_id: int) -> None:
        tile = self._row(voice_id)
        if tile is None:
            return
        answer = QMessageBox.question(
            self, "Delete voiceprint", f"Delete this voiceprint?{self._everywhere()}\n\n{voice_label(tile.voice)}", _YES_NO, _NO
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._player.stop()
            self._db.delete_voiceprint(voice_id)
            self.refresh()

    def delete_all_voices(self) -> None:
        person = self.current_person()
        if person is None:
            return
        answer = QMessageBox.question(
            self,
            "Delete voiceprints",
            f"Delete every saved voiceprint for {person.name}? The app will no longer recognise this voice. "
            "The voice is also removed from the files of past meetings; their transcripts keep the name and lines."
            + self._everywhere(),
            _YES_NO,
            _NO,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._player.stop()
            self._db.delete_voiceprints(person.id)
            self.refresh()

    def delete_person(self) -> None:
        person = self.current_person()
        if person is None or person.is_owner:
            return
        answer = QMessageBox.question(
            self,
            "Delete person",
            f"Delete {person.name} and their saved voiceprints? The app will no longer recognise this voice. "
            "The voice is also removed from the files of past meetings; their transcripts keep the name and lines."
            + self._everywhere(),
            _YES_NO,
            _NO,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._player.stop()
            self._db.delete_person(person.id)
            self.refresh()

    def _everywhere(self) -> str:
        """What a deletion's question adds while people and voices are shared (app/library_sync.py)."""
        if not library_sync.is_on(self._db):
            return ""
        return " This laptop shares people and voices through the processing server, so this happens on every computer that uses it."

    # A voice sample

    def _say(self, text: str, role: str = "small") -> None:
        self._sample_status.setText(text)
        self._sample_status.setVisible(bool(text))
        theme.restyle(self._sample_status, role=role)

    def toggle_sample(self) -> None:
        if self._sample is not None:
            self.stop_sample()
        else:
            self.start_sample()

    def start_sample(self) -> None:
        if self.current_person() is None or self._sample is not None or self._job is not None:
            return
        if self._meeting_recording():
            QMessageBox.information(
                self, "A meeting is being recorded", "Record the voice sample once the meeting's recording has stopped."
            )
            return
        try:
            sample = VoiceSample(MicSource(self._mic.currentData()))
            sample.start()
        except CaptureError as error:
            QMessageBox.critical(self, "Cannot record", str(error))
            return
        self._player.stop()
        self._sample = sample
        self._db.set_setting("sample_device", self._mic.currentData())
        self._record.setText("Stop")
        self._trace.clear()
        self._trace.show()
        self._say("Recording. Read the passage aloud, then click Stop.")
        self._update_controls()
        self._timer.start()

    def _tick(self) -> None:
        sample = self._sample
        if sample is None:
            return
        self._trace.setValue(int(max(0.0, min(_METER_RANGE_DB, _METER_RANGE_DB + sample.level_dbfs()))))
        seconds = sample.elapsed()
        self._say(f"Recording, {int(seconds)} seconds so far. Read the passage aloud, then click Stop.")
        if seconds >= SAMPLE_MAX_SECONDS:
            self.stop_sample()

    def stop_sample(self) -> None:
        sample, self._sample = self._sample, None
        if sample is None:
            return
        self._timer.stop()
        seconds = sample.elapsed()
        samples = sample.stop()
        self._record.setText("Record a sample")
        self._trace.hide()
        check = assess(samples, sample.sample_rate, quiet_dbfs=SAMPLE_QUIET_DBFS)
        if check.verdict in _UNUSABLE:
            self._say(f"{check.message} Nothing was saved.", "warn")
        elif seconds < SAMPLE_MIN_SECONDS:
            self._say(f"That was too short. Read for at least {SAMPLE_MIN_SECONDS:.0f} seconds. Nothing was saved.", "warn")
        else:
            path = self._temporary_file("voice-sample-")
            write_sample(path, louder(samples), sample.sample_rate)
            self._work_out(path, FROM_SAMPLE, temporary=True)
        self._update_controls()

    def _temporary_file(self, prefix: str) -> Path:
        self._data_dir.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix=prefix, suffix=".flac", dir=self._data_dir)
        os.close(handle)
        return Path(name)

    def import_recording(self, path: str | None = None) -> None:
        """Make a voiceprint from a sound file of this person talking alone. The file is only read."""
        if self.current_person() is None or self._sample is not None or self._job is not None:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Use a recording of this person", "", _SOUND_FILES)
        if path:
            self._work_out(Path(path), FROM_FILE, temporary=False)

    def _work_out(self, path: Path, source: str, temporary: bool) -> None:
        clip = self._temporary_file("voice-clip-")
        clip.unlink()  # the job writes it, if it finds speech to keep
        self._job_for = (self.current_person().id, source, path if temporary else None, clip)
        self._job = VoiceprintJob(path, self, clip=clip)
        self._job.done.connect(self._worked_out)
        self._busy.show()
        self._say("Working out the voiceprint. This can take a minute.")
        self._update_controls()
        self._job.start()

    def _worked_out(self, embedding, seconds: float, error: str) -> None:
        person_id, source, temporary, clip_file = self._job_for
        job, self._job = self._job, None
        if job is not None:
            job.deleteLater()
        self._busy.hide()
        if temporary is not None:
            temporary.unlink(missing_ok=True)  # only the voiceprint and its clip are kept
        clip = None
        if clip_file is not None:
            try:
                clip = clip_file.read_bytes() or None
            except OSError:
                clip = None
            clip_file.unlink(missing_ok=True)
        if embedding is None:
            self._say(f"{error or _FAILED} Nothing was saved.", "warn")
            self._update_controls()
            return
        # Does it sound like somebody else the app already knows? Then one of the two is probably a duplicate.
        others = [voice for voice in self._db.voiceprints() if voice.person_id != person_id]
        threshold = float(self._db.get_setting("match_threshold", MATCH_THRESHOLD))
        alike = match_people(embedding, others, threshold, margin=0.0)
        self._db.save_voiceprint(person_id, embedding, source, clip=clip)
        text, role = f"Saved a voiceprint from {seconds:.0f} seconds of speech.", "ok"
        if alike is not None:
            text += (
                f" It also sounds like {alike.name}. If they are the same person, delete one of the two: "
                "the app names a voice automatically only when one person is clearly the best match."
            )
            role = "warn"
        self.refresh(select=person_id)
        self._say(text, role)

    def shut_down(self) -> None:
        """Stop a sample, a voiceprint or a voice playing, because the app is closing. Nothing is saved."""
        self._timer.stop()
        self._player.stop()
        sample, self._sample = self._sample, None
        if sample is not None:
            sample.stop()
        job, self._job = self._job, None
        if job is not None:
            job.cancel()
            for leftover in self._job_for[2:]:
                if leftover is not None:
                    leftover.unlink(missing_ok=True)
