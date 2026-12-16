"""The record page's own widgets, in the People page's look (record_view.py).

Small level meters for the device chips and for each person, the pill-shaped Record and Stop button,
the mic badge and Recording pill that pulse while recording, the LIVE badge, the Speaking now list,
and the live notes, where new words fade in and a cursor blinks after the last one.

Everything that moves does so only while recording and only while it is on screen, and each repaint
is of a small widget, so the animations cost next to nothing during a call.
"""

import math
import time
from collections import deque
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import theme

# How often a pulsing badge or dot is redrawn, in milliseconds, and how long one pulse takes, in seconds.
_PULSE_EVERY_MS = 50
_PULSE_SECONDS = 1.6


def mix(first: QColor, second: QColor, share: float) -> QColor:
    """`share` of the way from `first` to `second`."""
    share = max(0.0, min(1.0, share))
    return QColor.fromRgbF(
        first.redF() + (second.redF() - first.redF()) * share,
        first.greenF() + (second.greenF() - first.greenF()) * share,
        first.blueF() + (second.blueF() - first.blueF()) * share,
    )


def button_red() -> QColor:
    """The Record button's fill: the look's recording red, deep enough for white words to read on it."""
    return theme.colour("rec").darker(122)


def clock_font(points: float = 28) -> QFont:
    """The timer's typeface: the system's display face with digits of one width, so the time does not jitter."""
    font = QFont()
    font.setFamilies(["Segoe UI Variable Display", "Segoe UI", "SF Pro Display", theme.FONT_FAMILY])
    font.setPointSizeF(points)
    font.setWeight(QFont.Weight.DemiBold)
    return theme.tabular(font)


def draw_speaker(painter: QPainter, box: QRectF, ink: QColor) -> None:
    """A small loudspeaker with one sound wave, on the 16 by 16 grid theme.icon uses."""
    painter.save()
    painter.translate(box.topLeft())
    painter.scale(box.width() / 16, box.height() / 16)
    painter.setPen(QPen(ink, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    body = QPainterPath(QPointF(2.5, 6.2))
    for point in ((5.2, 6.2), (8.6, 3.2), (8.6, 12.8), (5.2, 9.8), (2.5, 9.8)):
        body.lineTo(QPointF(*point))
    body.closeSubpath()
    painter.drawPath(body)
    painter.drawArc(QRectF(8.2, 4.6, 5.6, 6.8), -60 * 16, 120 * 16)
    painter.restore()


class _Pulse:
    """A clock for a widget that pulses: it ticks only while switched on and on screen."""

    def __init__(self, widget: QWidget):
        self._widget = widget
        self._on = False
        self._timer = QTimer(widget)
        self._timer.setInterval(_PULSE_EVERY_MS)
        self._timer.timeout.connect(widget.update)

    @property
    def on(self) -> bool:
        return self._on

    def set_on(self, on: bool) -> None:
        self._on = on
        self.follow()
        self._widget.update()

    def follow(self) -> None:
        """Start or stop the clock as the widget is shown or hidden."""
        if self._on and self._widget.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    @staticmethod
    def phase() -> float:
        """How far through the current pulse, from 0 to 1."""
        return (time.monotonic() % _PULSE_SECONDS) / _PULSE_SECONDS


class LevelBars(QWidget):
    """A track's sound level over the last second or so, as a few bars, newest on the right.

    The same calls as the older full-width trace (setValue, clear, value), so it is fed the same
    way, ten times a second while recording. At rest the bars lie flat in the idle colour.
    """

    def __init__(self, colour_name: str, maximum: int, bars: int = 10, bar_height: int = 16, parent: QWidget | None = None):
        super().__init__(parent)
        self._colour_name, self._maximum, self._bars, self._height = colour_name, maximum, bars, bar_height
        self._values: deque[int] = deque(maxlen=bars)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(self.sizeHint())

    def sizeHint(self) -> QSize:
        return QSize(self._bars * 5 - 2, self._height)

    def set_colour(self, colour_name: str) -> None:
        self._colour_name = colour_name
        self.update()

    def value(self) -> int:
        return self._values[-1] if self._values else 0

    def setValue(self, value: int) -> None:
        self._values.append(max(0, min(self._maximum, int(value))))
        self.update()

    def clear(self) -> None:
        if self._values:
            self._values.clear()
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        empty = self._bars - len(self._values)
        middle = self.height() / 2
        for slot in range(self._bars):
            heard = slot >= empty
            level = self._values[slot - empty] if heard else 0
            # Quiet sound is most of what a meeting is: a square root shows it, where a straight line hides it.
            height = 2.5 + (self.height() - 2.5) * math.sqrt(level / self._maximum)
            painter.setBrush(theme.colour(self._colour_name if heard and level > 0 else "wave_idle"))
            painter.drawRoundedRect(QRectF(slot * 5, middle - height / 2, 3, height), 1.5, 1.5)


class PillButton(QPushButton):
    """Record and Stop, as one wide rounded button: red with a white dot to record, outlined in red
    with a red square to stop. Its text is "Record" or "Stop"."""

    HEIGHT = 44

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        font.setPointSizeF(font.pointSizeF() * 1.08)
        self.setFont(font)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(text)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def _stopping(self) -> bool:
        return self.text() == "Stop"

    def sizeHint(self) -> QSize:
        words = max(QFontMetrics(self.font()).horizontalAdvance(word) for word in ("Record", "Stop"))
        return QSize(20 + 12 + 9 + words + 22, self.HEIGHT)  # one width for both, so nothing shifts on Record

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.5)
        red = button_red()
        box = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        radius = box.height() / 2
        if self._stopping():
            fill = theme.colour("doubt_bg") if self.underMouse() or self.isDown() else theme.colour("panel")
            painter.setPen(QPen(red, 1.6))
            painter.setBrush(fill)
            ink = theme.colour("doubt_ink")
        else:
            fill = red.darker(115) if self.isDown() else (red.lighter(108) if self.underMouse() else red)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            ink = QColor("white")
        painter.drawRoundedRect(box, radius, radius)
        if self.hasFocus():
            painter.setPen(QPen(theme.colour("accent"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius + 1, radius + 1)
        mark = QRectF(20, self.height() / 2 - 6, 12, 12)
        painter.setPen(Qt.PenStyle.NoPen)
        if self._stopping():
            painter.setBrush(red)
            painter.drawRoundedRect(mark, 2.5, 2.5)
        else:
            painter.setBrush(ink)
            painter.drawEllipse(mark)
        painter.setPen(ink)
        painter.setFont(self.font())
        painter.drawText(QRectF(mark.right() + 9, 0, self.width(), self.height()), Qt.AlignmentFlag.AlignVCenter, self.text())

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.update()


class MicBadge(QWidget):
    """The page's badge, as a meeting's heading has one: a microphone on pale blue, or on red with a
    ring pulsing out of it while recording."""

    SIZE = 56
    _HALO = 8

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._pulse = _Pulse(self)
        self.setFixedSize(self.SIZE + 2 * self._HALO, self.SIZE + 2 * self._HALO)

    def set_recording(self, recording: bool) -> None:
        self._pulse.set_on(recording)

    def showEvent(self, event) -> None:
        self._pulse.follow()

    def hideEvent(self, event) -> None:
        self._pulse.follow()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self._HALO, self._HALO, self.SIZE, self.SIZE)
        recording = self._pulse.on
        if recording:
            phase = _Pulse.phase()
            halo = QColor(theme.colour("rec"))
            halo.setAlphaF(0.45 * (1 - phase))
            grow = self._HALO * phase
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawRoundedRect(box.adjusted(-grow, -grow, grow, grow), 14 + grow, 14 + grow)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(button_red() if recording else theme.colour("accent_soft"))
        painter.drawRoundedRect(box, 14, 14)
        pixmap = theme.icon("mic", "accent_ink", size=26).pixmap(26, 26)
        if recording:
            pixmap = _white(pixmap)  # white on red in every look
        painter.drawPixmap(QPointF(box.center().x() - 13, box.center().y() - 13), pixmap)


def _white(pixmap):
    """The same drawing in white, whatever colour it was drawn in."""
    painter = QPainter(pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor("white"))
    painter.end()
    return pixmap


class StatePill(QWidget):
    """Ready in green, or Recording in red with its dot pulsing, on a pale pill at the top right."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._text = "Ready"
        self._pulse = _Pulse(self)
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        self.setFont(font)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(self._text)

    def text(self) -> str:
        return self._text

    def show_state(self, recording: bool) -> None:
        self._text = "Recording" if recording else "Ready"
        self.setAccessibleName(self._text)
        self._pulse.set_on(recording)
        self.updateGeometry()

    def showEvent(self, event) -> None:
        self._pulse.follow()

    def hideEvent(self, event) -> None:
        self._pulse.follow()

    def sizeHint(self) -> QSize:
        metrics = QFontMetrics(self.font())
        return QSize(14 + 8 + 8 + metrics.horizontalAdvance(self._text) + 14, max(30, metrics.height() + 12))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        recording = self._pulse.on
        ink = theme.colour("doubt_ink" if recording else "ok_ink")
        back = theme.colour("doubt_bg") if recording else mix(theme.colour("panel"), ink, 0.12)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(back)
        painter.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        centre = QPointF(18, self.height() / 2)
        if recording:
            phase = _Pulse.phase()
            ring = QColor(ink)
            ring.setAlphaF(0.5 * (1 - phase))
            painter.setBrush(ring)
            painter.drawEllipse(centre, 4 + 5 * phase, 4 + 5 * phase)
        painter.setBrush(ink)
        painter.drawEllipse(centre, 4, 4)
        painter.setPen(ink)
        painter.drawText(QRectF(30, 0, self.width() - 30, self.height()), Qt.AlignmentFlag.AlignVCenter, self._text)


class LiveBadge(QWidget):
    """LIVE in small red capitals beside the live notes' heading, its dot pulsing."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._pulse = _Pulse(self)
        font = QFont(self.font())
        font.setWeight(QFont.Weight.Bold)
        font.setPointSizeF(font.pointSizeF() * 0.8)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        self.setFont(font)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Live")

    def set_live(self, live: bool) -> None:
        self._pulse.set_on(live)

    def showEvent(self, event) -> None:
        self._pulse.follow()

    def hideEvent(self, event) -> None:
        self._pulse.follow()

    def sizeHint(self) -> QSize:
        return QSize(10 + 6 + 6 + QFontMetrics(self.font()).horizontalAdvance("LIVE") + 10, 22)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.colour("doubt_bg"))
        painter.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        ink = theme.colour("doubt_ink")
        centre = QPointF(13, self.height() / 2)
        painter.setBrush(ink)
        painter.setOpacity(0.35 + 0.65 * abs(math.cos(math.pi * _Pulse.phase())) if self._pulse.on else 1.0)
        painter.drawEllipse(centre, 3, 3)
        painter.setOpacity(1.0)
        painter.setPen(ink)
        painter.drawText(QRectF(22, 0, self.width() - 22, self.height()), Qt.AlignmentFlag.AlignVCenter, "LIVE")


class DeviceChip(QFrame):
    """A chip in the page's heading naming a device, with the device's level meter in it."""

    def __init__(self, icon: str, meter: LevelBars | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("rec_chip")
        self._icon_name = icon
        self.icon = QLabel()
        self.icon.setFixedSize(14, 14)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 4, 11, 4)
        layout.setSpacing(6)
        layout.addWidget(self.icon)
        layout.addWidget(self.label)
        if meter is not None:
            layout.addSpacing(2)
            layout.addWidget(meter)
        self.restyle()

    def set_text(self, text: str, longest: int = 220) -> None:
        """Show `text`, cut short with an ellipsis past `longest` pixels; the whole of it is the tooltip."""
        metrics = QFontMetrics(self.label.font())
        self.label.setText(metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, longest))
        self.setToolTip(text if self.label.text() != text else "")
        self.setAccessibleName(text)

    def text(self) -> str:
        return self.accessibleName()

    def set_icon(self, name: str) -> None:
        self._icon_name = name
        self.restyle()

    def restyle(self) -> None:
        from PySide6.QtGui import QPixmap

        if self._icon_name == "speaker":
            pixmap = QPixmap(42, 42)
            pixmap.setDevicePixelRatio(3)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            draw_speaker(painter, QRectF(0, 0, 14, 14), theme.colour("muted"))
            painter.end()
            self.icon.setPixmap(pixmap)
        else:
            self.icon.setPixmap(theme.icon(self._icon_name, "muted").pixmap(14, 14))


@dataclass
class Person:
    """Someone in the Speaking now list: `key` tells the people apart, `index` picks their colour,
    `track` is the recording track their voice is on ("mic" or "system"), if known."""

    key: str
    name: str
    index: int
    note: str
    track: str | None = None


class PersonRow(QFrame):
    """A person's badge, name and a word about them, with a level meter that moves while they speak."""

    def __init__(self, person: Person, maximum: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("rec_person")
        self.person = person
        self._speaking = False
        self.badge = QLabel()
        self.badge.setFixedSize(32, 32)
        self.name = QLabel(person.name)
        self.name.setProperty("role", "strong")
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.note = QLabel(person.note)
        self.note.setObjectName("rec_person_note")
        self.note.setVisible(bool(person.note))
        self.meter = LevelBars("wave_mic" if person.track != "system" else "wave_sys", maximum, bars=12, bar_height=20)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(self.name)
        words.addWidget(self.note)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 10, 6)
        layout.setSpacing(10)
        layout.addWidget(self.badge)
        layout.addLayout(words, 1)
        layout.addWidget(self.meter)
        self.restyle()

    @property
    def speaking(self) -> bool:
        return self._speaking

    def set_speaking(self, speaking: bool) -> None:
        if speaking == self._speaking:
            return
        self._speaking = speaking
        self.note.setText("Speaking" if speaking else self.person.note)
        self.note.setVisible(bool(self.note.text()))
        theme.restyle(self, speaking="true" if speaking else "false")
        theme.restyle(self.note, speaking="true" if speaking else "false")
        if not speaking:
            self.meter.clear()

    def restyle(self) -> None:
        from .meeting_preview import avatar  # the summary page draws the same badges

        name = self.person.name
        if self.person.key == "?":
            self.badge.setPixmap(_text_badge(32, theme.colour("faint"), "?"))
        elif name.startswith("Speaker ") and name[8:].isdigit():
            self.badge.setPixmap(_text_badge(32, theme.avatar_colour(self.person.index), name[8:]))  # 1, not S
        else:
            self.badge.setPixmap(avatar(self.person.name, self.person.index, 32))


def _text_badge(size: int, fill: QColor, text: str):
    """A round badge with a short text in white: a speaker's number, or a question mark for a voice the
    speaker pass has not told apart yet."""
    from PySide6.QtGui import QPixmap

    pixmap = QPixmap(size * 3, size * 3)
    pixmap.setDevicePixelRatio(3)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(fill)
    painter.drawEllipse(QRectF(0, 0, size, size))
    font = QFont(painter.font())
    font.setPixelSize(round(size * 0.44))
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, text)
    painter.end()
    return pixmap


class PeopleList(QWidget):
    """The sidebar's list: before recording, you and the attendees typed in; while recording, the voices
    heard so far, the one speaking now marked and its meter moving."""

    def __init__(self, maximum: int, parent: QWidget | None = None):
        super().__init__(parent)
        self._maximum = maximum
        self.rows: list[PersonRow] = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(4)

    def show_people(self, people: list[Person]) -> None:
        """List `people`, keeping the rows of those already listed, so a meter in motion is not redrawn."""
        if [(row.person.key, row.person.name, row.person.note) for row in self.rows] == [(p.key, p.name, p.note) for p in people]:
            return
        speaking = {row.person.key for row in self.rows if row.speaking}
        for row in self.rows:
            self._layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows = [PersonRow(person, self._maximum, self) for person in people]
        for row in self.rows:
            self._layout.addWidget(row)
            row.set_speaking(row.person.key in speaking)

    def set_speaking(self, key: str | None, level: int | None = None) -> None:
        """Mark who is speaking now (None: nobody), and feed their meter the level of their track."""
        for row in self.rows:
            row.set_speaking(row.person.key == key)
            if row.person.key == key and level is not None:
                row.meter.setValue(level)

    def speaking(self) -> str | None:
        return next((row.person.key for row in self.rows if row.speaking), None)

    def restyle(self) -> None:
        for row in self.rows:
            row.restyle()


class LiveNotes(QTextBrowser):
    """The live notes: one paragraph per turn, its time quiet, its speaker in their colour, and its words.

    `show_text` writes the notes again only from the first character that differs, as the worker adds
    words several times a second; the words it adds fade in, and a cursor blinks after the last word
    while the notes are live. The reader's own place (the text cursor) is never moved.
    """

    FADE_STEPS = 6
    FADE_EVERY_MS = 60
    BLINK_MS = 530

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setOpenLinks(False)
        self.document().setUndoRedoEnabled(False)  # a whole meeting's edits need not be kept to undo
        self.document().setDocumentMargin(2)
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * 1.08)
        self.setFont(font)
        self.owner = "You"  # the name the notes give the owner, whose lines take the owner's colour
        self._live = False
        self._caret_on = True
        self._fade_from: int | None = None  # where the words still fading in start
        self._fade_step = 0
        self._fade = QTimer(self)
        self._fade.setInterval(self.FADE_EVERY_MS)
        self._fade.timeout.connect(self._fade_on)
        self._blink = QTimer(self)
        self._blink.setInterval(self.BLINK_MS)
        self._blink.timeout.connect(self._blink_on)

    def set_live(self, live: bool) -> None:
        """Show the blinking cursor after the last word, or not."""
        self._live, self._caret_on = live, True
        if live:
            self._blink.start()
        else:
            self._blink.stop()
            self._fade.stop()
            self._fade_from = None
        self.viewport().update()

    def clear(self) -> None:
        super().clear()
        self._fade.stop()
        self._fade_from = None

    def show_text(self, text: str, same: int) -> None:
        """Make the notes read `text`, whose first `same` characters are already shown."""
        cursor = QTextCursor(self.document())  # not the reader's own: their place stays
        cursor.setPosition(_utf16(text[:same]))  # Qt counts in UTF-16
        cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        start = cursor.selectionStart()
        cursor.insertText(text[same:])
        if self._fade_from is None or start < self._fade_from:
            self._fade_from = start
        self._fade_step = 0
        self._paint_from(start)
        self._fade.start()

    def _fade_on(self) -> None:
        self._fade_step += 1
        if self._fade_from is None:
            self._fade.stop()
            return
        self._paint_from(self.document().findBlock(self._fade_from).position())
        if self._fade_step >= self.FADE_STEPS:
            self._fade.stop()
            self._fade_from = None

    def _paint_from(self, position: int) -> None:
        """Colour each paragraph from the one holding `position` to the end: its time, speaker and words."""
        document = self.document()
        block = document.findBlock(position)
        muted, ink = theme.colour("muted"), theme.colour("ink")
        fading = mix(theme.colour("panel"), ink, (self._fade_step + 1) / (self.FADE_STEPS + 1))
        small = QTextCharFormat()
        small.setForeground(muted)
        small.setFontWeight(QFont.Weight.Normal)
        small.setFontPointSize(self.font().pointSizeF() * 0.85)
        words = QTextCharFormat()
        words.setForeground(ink)
        words.setFontWeight(QFont.Weight.Normal)
        words.setFontPointSize(self.font().pointSizeF())
        new = QTextCharFormat(words)
        new.setForeground(fading)
        cursor = QTextCursor(document)
        while block.isValid():
            text, start = block.text(), block.position()
            time_end = text.find("  ")
            name_end = text.find(": ", time_end + 2) if time_end > 0 else -1
            parts = []
            if time_end > 0 and name_end > 0:
                name = text[time_end + 2 : name_end]
                speaker = QTextCharFormat(words)
                speaker.setFontWeight(QFont.Weight.DemiBold)
                speaker.setForeground(_speaker_ink(name, self.owner))
                parts += [(0, time_end + 2, small), (time_end + 2, name_end + 1, speaker)]
                body = name_end + 1
            else:
                body = 0
            if self._fade_from is not None and self._fade_step < self.FADE_STEPS and start + len(text) > self._fade_from:
                split = max(body, self._fade_from - start)
                parts += [(body, split, words), (split, len(text), new)]
            else:
                parts.append((body, len(text), words))
            for begin, end, form in parts:
                if end > begin:
                    cursor.setPosition(start + _utf16(text[:begin]))
                    cursor.setPosition(start + _utf16(text[:end]), QTextCursor.MoveMode.KeepAnchor)
                    cursor.setCharFormat(form)
            block = block.next()

    def restyle(self) -> None:
        """Colour the notes again in the look just chosen."""
        if not self.document().isEmpty():
            self._paint_from(0)
        self.viewport().update()

    def _blink_on(self) -> None:
        self._caret_on = not self._caret_on
        self.viewport().update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not (self._live and self._caret_on) or self.document().isEmpty():
            return
        end = QTextCursor(self.document())
        end.movePosition(QTextCursor.MoveOperation.End)
        place = self.cursorRect(end)
        painter = QPainter(self.viewport())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.colour("accent"))
        painter.drawRoundedRect(QRectF(place.left() + 2, place.top() + 2, 2, place.height() - 4), 1, 1)


def _utf16(text: str) -> int:
    """How many places Qt counts in `text`: one per UTF-16 unit, two for an emoji."""
    return len(text.encode("utf-16-le")) // 2


def speaker_index(name: str, owner: str) -> int | None:
    """The colour of a speaker in the live notes: the owner first, then Speaker 1, 2 and on; None for Speaker ?."""
    if name == owner:
        return 0
    if name.startswith("Speaker ") and name[8:].isdigit():
        return int(name[8:])
    return None


def _speaker_ink(name: str, owner: str) -> QColor:
    index = speaker_index(name, owner)
    return theme.colour("muted") if index is None else theme.speaker_colour(index)
