"""The transcript, its review tools and the naming panel (plan.md sections 3.3, 8 and 9)."""

import math
from datetime import datetime
from html import escape
from pathlib import Path

import numpy as np
import soundfile as sf

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAbstractTextDocumentLayout,
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QFontMetricsF,
    QPainter,
    QPalette,
    QPen,
    QTextDocument,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.export.txt import hhmmss
from app.pipeline.flags import CROSSTALK, LOW_CONFIDENCE, SPEAKER_DOUBT
from app.store.db import Database
from app.store.transcript import MeetingTranscript

from . import theme
from .record_view import MODE_LABELS
from .widgets import FlowLayout, LevelTrace

TIME, SPEAKER, TEXT, CHECK = range(4)
NEW_SPEAKER = "New speaker…"

_PAD_X, _PAD_Y = 10, 10  # space around the words in every cell
_EDGE = 16  # the left and right edge everything in the view keeps to: the toolbars, the table's outer cells, the footer
_STRIPE = 3  # the width of the stripe down a flagged line's left edge
_DOT, _DOT_GAP = 8, 7  # the dot before a speaker's name, and the space between it and the name
# A badge in the check column: the space either side of its words, between two badges, and how far
# it reaches above and below the line of words it sits on.
_BADGE_X, _BADGE_GAP, _BADGE_RISE = 8, 5, 2
_BADGE_EDGE = 0.4  # how strong a badge's thin edge is, against the flag's own colour
_BADGE_WASH = 0.08  # how much of the flag's colour tints a badge's background
STRIPE_ROLE = Qt.ItemDataRole.UserRole + 1  # the colour of the stripe down a flagged line's left edge
DOT_ROLE = Qt.ItemDataRole.UserRole + 2  # the colour of the dot before a name; None for a voice still to be named
BADGES_ROLE = Qt.ItemDataRole.UserRole + 3  # what to check in a line, as (words, colour name) pairs
# Below this width the naming panel moves under the transcript, and the words keep at least this much room.
_STACK_BELOW = 820
_TEXT_MIN_WIDTH = 240
_NAMING_WIDTH = 280
# A naming clip's trace matches the record view's: one bar a tenth of a second, 60 decibels tall, the track's colour.
_TRACE_STEP = 0.1
_TRACE_RANGE_DB = 60
_TRACE_COLOURS = {"mic": "wave_mic", "system": "wave_sys"}
# Half the record view's bars, so in the narrow card each is as thick as the record view's are.
TRACE_BARS = 28


def _tint(base: QColor, accent: QColor, share: float) -> QColor:
    """Mix a little of `accent` into the window's own background, so it works in light and dark themes."""
    mix = lambda a, b: round(a + (b - a) * share)  # noqa: E731
    return QColor(mix(base.red(), accent.red()), mix(base.green(), accent.green()), mix(base.blue(), accent.blue()))


def turn_html(turn: dict, low_confidence_below: float, highlight: str) -> str:
    """A line's words, with the ones the speech engine was unsure of highlighted."""
    if LOW_CONFIDENCE not in turn.get("flags", []):
        return escape(turn["text"])
    parts = []
    for word in turn["words"]:
        text = escape(word["w"])
        doubtful = word.get("conf") is not None and word["conf"] < low_confidence_below
        parts.append(f'<span style="background-color:{highlight}">{text}</span>' if doubtful else text)
    return " ".join(parts)


def check_badges(turn: dict, names: dict[str, str]) -> list[tuple[str, str]]:
    """What the reviewer should look at in a line, most pressing first: each in words (colour alone
    is not enough) and with the name of its colour."""
    badges = []
    flags = turn.get("flags", [])
    if SPEAKER_DOUBT in flags:
        suggested = names.get(turn.get("suggested_speaker"))
        badges.append((f"Sounds like {suggested}?" if suggested else "Speaker unsure", "doubt_ink"))
    if CROSSTALK in flags:
        badges.append(("Talked over", "cross_ink"))
    if LOW_CONFIDENCE in flags:
        badges.append(("Unsure words", "unsure_ink"))
    return badges


def check_text(turn: dict, names: dict[str, str]) -> str:
    """The same, as plain words, one per line: for screen readers and the tests."""
    return "\n".join(text for text, _ in check_badges(turn, names))


def meeting_title(meeting: dict, folder: Path) -> tuple[str, str]:
    """The heading over a transcript: when the meeting started, and what kind it was."""
    started = None
    try:
        started = datetime.fromisoformat(meeting.get("started_at"))
    except (TypeError, ValueError):
        try:
            started = datetime.strptime(folder.name, "%Y-%m-%d_%H%M%S")  # a meeting's folder is named for its start
        except ValueError:
            pass
    when = started.strftime("%a %d %b %Y, %H:%M") if started else folder.name
    return when, MODE_LABELS.get(meeting.get("mode"), "").split(" (")[0]


def words_before(text: str, position: int) -> int:
    """How many whole words come before the word the cursor is in or in front of."""
    position = max(0, min(position, len(text)))
    while position > 0 and not text[position - 1].isspace():
        position -= 1
    return len(text[:position].split())


class _SplitDialog(QDialog):
    """Asks where a line shared by two people should be cut."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Split line")
        self.resize(560, 220)
        self._text = QPlainTextEdit(text)
        # Not editable, but the cursor can still be placed.
        self._text.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Split here")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        prompt = QLabel("Click on the first word the second person says, then choose Split here.")
        prompt.setWordWrap(True)
        layout.addWidget(prompt)
        layout.addWidget(self._text)
        layout.addWidget(buttons)

    def word_count(self) -> int:
        return words_before(self._text.toPlainText(), self._text.textCursor().position())


class _CellDelegate(QStyledItemDelegate):
    """Draws a cell: its words, a stripe down a flagged line's left edge, a line under the row, and an
    outline around the selected row.

    A flagged line is marked by the stripe and its badges, not by tinting the whole row: the badge
    says what is wrong, and a row of colour behind it would only say the same thing louder.
    """

    def _option(self, option, index) -> QStyleOptionViewItem:
        options = QStyleOptionViewItem(option)
        self.initStyleOption(options, index)
        return options

    def paint(self, painter, option, index) -> None:
        options = self._option(option, index)
        painter.save()
        # Every cell paints its own ground, so the view's selection colour, drawn underneath, never shows.
        background = index.data(Qt.ItemDataRole.BackgroundRole)
        painter.fillRect(option.rect, background if background is not None else theme.colour("bg"))
        stripe = index.data(STRIPE_ROLE)
        if stripe is not None:
            painter.fillRect(QRect(option.rect.left(), option.rect.top(), _STRIPE, option.rect.height()), stripe)
        self._draw_words(painter, options, index)
        rect = option.rect
        painter.setPen(QPen(theme.colour("line_soft"), 1))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(QPen(theme.colour("accent"), 2))
            painter.drawLine(rect.left(), rect.top() + 1, rect.right(), rect.top() + 1)
            painter.drawLine(rect.left(), rect.bottom() - 1, rect.right(), rect.bottom() - 1)
            if index.column() == 0:
                painter.drawLine(rect.left() + 1, rect.top(), rect.left() + 1, rect.bottom())
            if index.column() == index.model().columnCount() - 1:
                painter.drawLine(rect.right() - 1, rect.top(), rect.right() - 1, rect.bottom())
        painter.restore()

    @staticmethod
    def _sides(index) -> tuple[int, int]:
        """The space left and right of a cell's words: the table's outer cells keep to the view's edge."""
        last = index.model().columnCount() - 1
        return (_EDGE if index.column() == 0 else _PAD_X), (_EDGE if index.column() == last else _PAD_X)

    def _first_line(self, options) -> tuple[float, float]:
        """Where a cell's first line of words sits, for every column alike: (the top of the line, its height).

        The line is as tall as a line of the transcript's own words, whatever font the cell uses, so a
        time, a name and the words beside them stand on one baseline and a one-line row is evenly padded.
        """
        return options.rect.top() + _PAD_Y, QFontMetricsF(self.parent().font()).height()

    def _baseline(self, options) -> float:
        top, _ = self._first_line(options)
        return top + QFontMetricsF(self.parent().font()).ascent()

    def _draw_words(self, painter, options, index) -> None:
        left, right = self._sides(index)
        painter.setFont(options.font)
        painter.setPen(options.palette.color(QPalette.ColorRole.Text))
        # Lowered by the difference in ascent, so a bolder or smaller font still stands on the shared baseline.
        top = self._baseline(options) - QFontMetricsF(options.font).ascent()
        inside = QRectF(options.rect).adjusted(left, 0, -right, -_PAD_Y)
        inside.setTop(top)
        painter.drawText(inside, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, options.text)

    def sizeHint(self, option, index) -> QSize:
        options = self._option(option, index)
        left, right = self._sides(index)
        words = QFontMetrics(options.font).boundingRect(QRect(0, 0, 4000, 4000), Qt.AlignmentFlag.AlignLeft, options.text)
        line = round(QFontMetricsF(self.parent().font()).height())
        return QSize(words.width() + left + right + 2, max(words.height(), line) + 2 * _PAD_Y)


class _NameDelegate(_CellDelegate):
    """Draws a speaker's name after a dot in the voice's colour, so a voice is easy to follow down the page.

    A voice still to be named has an empty ring instead. The name stands on the same baseline as the
    words of the line beside it, and the dot is centred on that line.
    """

    def _draw_words(self, painter, options, index) -> None:
        left, _ = self._sides(index)
        top, height = self._first_line(options)
        x = options.rect.left() + left
        dot = QRectF(x, top + (height - _DOT) / 2, _DOT, _DOT)
        colour = index.data(DOT_ROLE)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if colour is None:
            painter.setPen(QPen(theme.colour("faint"), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            dot = dot.adjusted(0.75, 0.75, -0.75, -0.75)  # the ring's line stays inside the dot's size
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colour))
        painter.drawEllipse(dot)
        painter.setFont(options.font)
        painter.setPen(options.palette.color(QPalette.ColorRole.Text))
        painter.drawText(QPointF(x + _DOT + _DOT_GAP, self._baseline(options)), options.text)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        return super().sizeHint(option, index) + QSize(_DOT + _DOT_GAP, 0)


class _BadgeDelegate(_CellDelegate):
    """Draws each thing to check in a line as a small badge: a light wash of the flag's colour, a thin
    edge in the same colour, and its words in it.

    A badge reaches a little above and below the line of words it sits on, no further than the cell's
    padding, so a line with one flag is no taller than a line with none. Two or more stack downwards.
    """

    @staticmethod
    def _font(options) -> QFont:
        font = QFont(options.font)
        font.setPointSizeF(max(options.font.pointSizeF() - 0.75, 7))  # 12 pixels beside the transcript's 13
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _height(self, options) -> int:
        _, line = self._first_line(options)
        return round(line) + 2 * _BADGE_RISE

    def _draw_words(self, painter, options, index) -> None:
        badges = index.data(BADGES_ROLE) or []
        if not badges:
            return
        left, _ = self._sides(index)
        top, _ = self._first_line(options)
        font = self._font(options)
        metrics = QFontMetricsF(font)
        height = self._height(options)
        surface = theme.colour("panel")
        x, y = options.rect.left() + left, round(top) - _BADGE_RISE
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(font)
        for text, colour_name in badges:
            ink = theme.colour(colour_name)
            edge = QColor(ink)
            edge.setAlphaF(_BADGE_EDGE)
            # On the half pixel, so the 1 pixel edge falls on whole pixels and stays sharp.
            box = QRectF(x + 0.5, y + 0.5, round(metrics.horizontalAdvance(text)) + 2 * _BADGE_X - 1, height - 1)
            painter.setPen(QPen(edge, 1))
            painter.setBrush(_tint(surface, ink, _BADGE_WASH))
            painter.drawRoundedRect(box, 5, 5)
            painter.setPen(ink)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            y += height + _BADGE_GAP
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        options = self._option(option, index)
        badges = index.data(BADGES_ROLE) or []
        left, right = self._sides(index)
        metrics = QFontMetricsF(self._font(options))
        widest = max((round(metrics.horizontalAdvance(text)) for text, _ in badges), default=0)
        height = self._height(options)
        stack = len(badges) * height + max(len(badges) - 1, 0) * _BADGE_GAP + 2 * (_PAD_Y - _BADGE_RISE)
        one_line = round(QFontMetricsF(self.parent().font()).height()) + 2 * _PAD_Y
        return QSize(widest + 2 * _BADGE_X + left + right + 2, max(stack, one_line))


class _HtmlDelegate(_CellDelegate):
    """Draws the text column as wrapped rich text."""

    def _document(self, options: QStyleOptionViewItem, index, width: int) -> QTextDocument:
        document = QTextDocument()
        document.setDefaultFont(options.font)
        document.setDocumentMargin(0)
        document.setHtml(index.data(Qt.ItemDataRole.UserRole) or "")
        document.setTextWidth(max(width - 2 * _PAD_X, 50))
        return document

    def _draw_words(self, painter, options, index) -> None:
        document = self._document(options, index, options.rect.width())
        # Take the text colour from the theme, so the words stay readable in dark mode.
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette.setColor(QPalette.ColorRole.Text, options.palette.color(QPalette.ColorRole.Text))
        painter.translate(options.rect.left() + _PAD_X, options.rect.top() + _PAD_Y)
        painter.setClipRect(0, 0, options.rect.width() - 2 * _PAD_X, options.rect.height() - _PAD_Y)
        document.documentLayout().draw(painter, context)
        painter.setClipping(False)
        painter.translate(-options.rect.left() - _PAD_X, -options.rect.top() - _PAD_Y)

    def sizeHint(self, option, index) -> QSize:
        width = self.parent().columnWidth(index.column())
        document = self._document(self._option(option, index), index, width)
        height = int(document.size().height()) + 2 * _PAD_Y
        answers = self.parent().indexWidget(index)
        if isinstance(answers, _LineAnswers):
            height += answers.height_at(width)  # room under the words for the line's own buttons
        return QSize(width, height)


class _LineAnswers(QWidget):
    """Accept suggestion and Speaker is right, at the foot of a line whose speaker is in doubt.

    It lies over the whole cell and is see-through: the words are drawn behind it, and a click
    or double-click anywhere but on a button passes through to the line.
    """

    GAP = 8  # between the words and the buttons

    def __init__(self, buttons: list[QPushButton], parent: QWidget | None = None):
        super().__init__(parent)
        self._flow = FlowLayout()
        for button in buttons:
            self._flow.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(_PAD_X, 0, _PAD_X, _PAD_Y)
        layout.addStretch(1)
        layout.addLayout(self._flow)

    def height_at(self, cell_width: int) -> int:
        """How much taller the line must be to hold the buttons, which wrap when the cell is narrow."""
        for button in self.findChildren(QPushButton):
            button.ensurePolished()  # a button is only its true size once the stylesheet has dressed it
        self._flow.invalidate()
        return self._flow.heightForWidth(max(cell_width - 2 * _PAD_X, 50)) + self.GAP


def clip_levels(path: Path, start: float, end: float) -> list[int]:
    """The loudest moment in each tenth of a second of a stretch of a track, on the record view's scale.

    Empty if the track cannot be read: the clip still plays, only without its trace.
    """
    try:
        with sf.SoundFile(str(path)) as audio:
            rate = audio.samplerate
            audio.seek(min(max(int(start * rate), 0), audio.frames))
            samples = audio.read(max(int((end - start) * rate), 0), dtype="float32", always_2d=True)
    except (OSError, RuntimeError):
        return []
    peaks = np.abs(samples).max(axis=1) if samples.size else np.zeros(0, "float32")
    window = max(int(_TRACE_STEP * rate), 1)
    levels = []
    for first in range(0, len(peaks), window):
        peak = float(peaks[first:first + window].max())
        decibels = 20 * math.log10(peak) if peak > 0 else -_TRACE_RANGE_DB
        levels.append(int(max(0.0, min(_TRACE_RANGE_DB, _TRACE_RANGE_DB + decibels))))
    return levels


class ClipPlayer:
    """Plays one stretch of a track: a line, or a speaker's naming clip.

    Given a level trace, it draws the clip's sound into it as it plays, as the record view does while recording.
    """

    def __init__(self, parent: QWidget):
        self._player = QMediaPlayer(parent)
        self._output = QAudioOutput(parent)
        self._player.setAudioOutput(self._output)
        self._player.mediaStatusChanged.connect(self._status_changed)
        self._pending: tuple[int, int] | None = None
        self._stop_at: int | None = None
        self._timer = QTimer(parent)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._watch)
        self._trace: LevelTrace | None = None
        self._levels: list[int] = []
        self._from = 0  # where the clip starts, in milliseconds
        self._drawn = 0  # how many of the levels are in the trace so far

    def play(self, path: Path, start: float, end: float, trace: LevelTrace | None = None) -> None:
        self._trace, self._drawn, self._from = trace, 0, int(start * 1000)
        self._levels = clip_levels(path, start, end) if trace is not None else []
        if trace is not None:
            trace.clear()
        span = (int(start * 1000), int(end * 1000))
        url = QUrl.fromLocalFile(str(path))
        if self._player.source() != url:
            self._pending = span  # seek once the file has loaded
            self._player.setSource(url)
        else:
            self._begin(span)

    def stop(self) -> None:
        self._timer.stop()
        self._stop_at = self._pending = None
        self._trace = None  # what it has drawn stays in view
        self._player.pause()

    def detach_trace(self) -> None:
        """Stop drawing into the trace, which is about to go; the sound plays on."""
        self._trace = None

    def _status_changed(self, status) -> None:
        loaded = (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia)
        if self._pending and status in loaded:
            span, self._pending = self._pending, None
            self._begin(span)

    def _begin(self, span: tuple[int, int]) -> None:
        self._player.setPosition(span[0])
        self._stop_at = span[1]
        self._player.play()
        self._timer.start()

    def _watch(self) -> None:
        if self._stop_at is None:
            return
        position = self._player.position()
        finished = position >= self._stop_at
        if self._trace is not None:
            # One bar for each tenth of a second reached, every one of them on the last call.
            heard = len(self._levels) if finished else int((position - self._from) / (_TRACE_STEP * 1000)) + 1
            while self._drawn < min(heard, len(self._levels)):
                self._trace.setValue(self._levels[self._drawn])
                self._drawn += 1
        if finished:
            self.stop()


class TranscriptView(QWidget):
    reprocess_requested = Signal(str)  # meeting folder

    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self._db = db
        self._transcript: MeetingTranscript | None = None
        self._meeting_id: int | None = None
        self._player = ClipPlayer(self)
        self._clip_traces: dict[str, LevelTrace] = {}  # each naming card's trace, by speaker

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["TIME", "SPEAKER", "WHAT WAS SAID", "CHECK"])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._table.setShowGrid(False)
        self._table.setWordWrap(True)
        self._table.setObjectName("transcript")
        self._table.verticalHeader().setVisible(False)
        # A row is exactly as tall as its words and their padding. The hidden header at the side must not
        # set a taller minimum, or every one-line row gains spare room under its words and looks top-heavy.
        self._table.verticalHeader().setMinimumSectionSize(1)
        header = self._table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setHighlightSections(False)
        header.setSectionResizeMode(TIME, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(SPEAKER, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(TEXT, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(CHECK, QHeaderView.ResizeMode.ResizeToContents)
        # Row heights follow the column widths, once the columns have all settled: several change in one go,
        # and a height worked out between two of those changes would be for a width that no longer holds.
        self._row_fit = QTimer(self)
        self._row_fit.setSingleShot(True)
        self._row_fit.setInterval(0)
        self._row_fit.timeout.connect(self._table.resizeRowsToContents)
        header.sectionResized.connect(lambda *_: self._row_fit.start())
        self._table.setItemDelegate(_CellDelegate(self._table))
        self._table.setItemDelegateForColumn(TEXT, _HtmlDelegate(self._table))
        self._table.setItemDelegateForColumn(SPEAKER, _NameDelegate(self._table))
        self._table.setItemDelegateForColumn(CHECK, _BadgeDelegate(self._table))
        self._table.cellDoubleClicked.connect(self._double_clicked)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        self._fitting = False
        self._table.viewport().installEventFilter(self)

        # Three bars, each of which wraps in a narrow window. The first says which meeting is open and
        # holds what acts on all of it; the second holds the tools for the selected line; the third, the flags.
        # Kept apart, each fits on one row at the window's usual size, with nothing left over on a row of its own.
        # None is a thin dividing line; "push" sends what follows to the right-hand edge.
        self._buttons: dict[str, QPushButton] = {}
        self._title = QLabel()
        self._title.setProperty("role", "title")
        self._kind = QLabel()
        self._kind.setProperty("role", "muted")
        heading = QWidget()
        heading_row = QHBoxLayout(heading)
        heading_row.setContentsMargins(0, 0, 0, 0)
        heading_row.setSpacing(10)
        heading_row.addWidget(self._title)
        heading_row.addWidget(self._kind)
        meeting_tools = (
            "push",
            ("again", "Process again", self.process_again, None),
            ("export", "Export Word and text", self.export, "primary"),
        )
        line_tools = (
            ("play", "Play line", self.play_line, None),
            ("stop", "Stop", self._player.stop, None),
            None,
            ("edit", "Edit text", self.edit_text, None),
            ("speaker", "Change speaker", self.change_speaker, None),
            ("split", "Split line", self.split_line, None),
            ("delete", "Delete line", self.delete_line, "danger"),
        )
        flag_tools = (
            ("next", "Next flagged", self.next_flagged, "accent"),
            ("accept_all", "Accept all suggestions", self.accept_all_suggestions, None),
        )
        self._flag_count = QLabel()
        self._flag_count.setProperty("role", "strong")
        bars = []
        for name, first, tools in (("bar", heading, meeting_tools), ("bar", None, line_tools), ("flagbar", self._flag_count, flag_tools)):
            bar = QFrame()
            bar.setObjectName(name)
            flow = FlowLayout(bar)
            flow.setContentsMargins(_EDGE, 10, _EDGE, 10)
            if first is not None:
                flow.addWidget(first)
            for tool in tools:
                if tool is None:
                    rule = QFrame()
                    rule.setObjectName("rule")
                    rule.setFixedSize(1, 20)
                    flow.addWidget(rule)
                elif tool == "push":
                    flow.addStretch()
                else:
                    key, label, action, kind = tool
                    button = QPushButton(label)
                    if kind:
                        button.setProperty("kind", kind)
                    button.clicked.connect(lambda _=False, run=action: run())
                    self._buttons[key] = button
                    flow.addWidget(button)
            bars.append(bar)
        header.setFont(theme.spaced_capitals(header.font()))

        self._summary = QLabel()
        self._summary.setObjectName("summary")
        self._summary.setWordWrap(True)
        self._summary.setIndent(0)  # a label with a border indents its words a little; these start on the view's edge

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(0)
        for bar in bars:
            left_layout.addWidget(bar)
        left_layout.addWidget(self._table, 1)
        left_layout.addWidget(self._summary)

        caption = QLabel("WHO IS WHO")
        caption.setProperty("role", "caption")
        caption.setFont(theme.spaced_capitals(caption.font()))
        self._naming = QVBoxLayout()
        self._naming.setSpacing(10)
        naming_box = QWidget()
        naming_layout = QVBoxLayout(naming_box)
        naming_layout.setContentsMargins(14, 14, 14, 14)
        naming_layout.setSpacing(10)
        naming_layout.addWidget(caption)
        naming_layout.addLayout(self._naming)
        naming_layout.addStretch()
        scroll = QScrollArea()
        scroll.setObjectName("naming")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(naming_box)
        scroll.setMinimumWidth(260)

        # Side by side in a wide window; in a narrow one the naming panel sits under the transcript.
        self._splitter = QSplitter()
        self._splitter.setHandleWidth(1)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.addWidget(left)
        self._splitter.addWidget(scroll)
        self._splitter.setStretchFactor(0, 1)  # the transcript takes the spare width; the naming panel keeps its own
        self._splitter.setStretchFactor(1, 0)
        self._splitter.setSizes([10_000, _NAMING_WIDTH])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._splitter)
        self.restyle()

    def restyle(self) -> None:
        """Redraw what takes its colours from the look: called when the look is switched."""
        self._buttons["play"].setIcon(theme.icon("play"))
        if self._transcript is not None:
            self.refresh()

    # Fitting the window

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        stacked = self.width() < _STACK_BELOW
        orientation = Qt.Orientation.Vertical if stacked else Qt.Orientation.Horizontal
        if self._splitter.orientation() != orientation:
            self._splitter.setOrientation(orientation)
            if stacked:
                self._splitter.setSizes([self.height() * 7 // 10, self.height() * 3 // 10])
            else:
                self._splitter.setSizes([self.width() - _NAMING_WIDTH, _NAMING_WIDTH])

    def eventFilter(self, watched, event) -> bool:
        # The table's own width is what matters, and it changes after this view's: with the splitter, or a scroll bar.
        if watched is self._table.viewport() and event.type() == QEvent.Type.Resize:
            self._fit_columns()
        return super().eventFilter(watched, event)

    def _fit_columns(self) -> None:
        """Give the words the room that is left, but never so little that they cannot be read: then the table scrolls sideways."""
        if self._fitting:
            QTimer.singleShot(0, self._fit_columns)  # the fit itself changed the table's width: fit once more, afterwards
            return
        self._fitting = True
        try:
            header = self._table.horizontalHeader()
            others = sum(header.sectionSize(column) for column in (TIME, SPEAKER, CHECK))
            room = self._table.viewport().width() - others
            if room >= _TEXT_MIN_WIDTH:
                header.setSectionResizeMode(TEXT, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(TEXT, QHeaderView.ResizeMode.Fixed)
                self._table.setColumnWidth(TEXT, _TEXT_MIN_WIDTH)
            self._table.resizeRowsToContents()
            self._row_fit.start()
        finally:
            self._fitting = False

    # Loading and drawing

    @property
    def transcript(self) -> MeetingTranscript | None:
        return self._transcript

    def open(self, folder: str, meeting_id: int | None = None) -> None:
        self._player.stop()
        self._transcript = MeetingTranscript(Path(folder))
        self._meeting_id = meeting_id
        when, kind = meeting_title(self._transcript.meeting, Path(folder))
        self._title.setText(when)
        self._kind.setText(kind)
        self.refresh()

    def _speaker_colours(self) -> dict[str, QColor]:
        """A colour for each voice that has a name; a voice still to be named stays in the plain text colour."""
        named = [speaker for speaker in self._transcript.speakers if speaker.get("name")]
        colours = {speaker["id"]: theme.speaker_colour(i) for i, speaker in enumerate(named)}
        return {speaker["id"]: colours.get(speaker["id"], theme.colour("ink")) for speaker in self._transcript.speakers}

    def refresh(self) -> None:
        transcript = self._transcript
        row = self.current_row()
        names = transcript.names()
        colours = self._speaker_colours()
        highlight = _tint(theme.colour("field"), theme.colour("word"), 0.55).name()
        threshold = transcript.low_confidence_below()
        strong = QFont(self._table.font())
        strong.setWeight(QFont.Weight.DemiBold)
        fixed = theme.mono(9)  # every digit the same width, so the times line up

        named = {speaker["id"] for speaker in transcript.speakers if speaker.get("name")}

        self._table.setRowCount(len(transcript.turns))
        for i, turn in enumerate(transcript.turns):
            flags = turn.get("flags", [])
            badges = check_badges(turn, names)
            cells = [hhmmss(turn["start"]), names[turn["speaker"]], "", "\n".join(text for text, _ in badges)]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                if column == TIME:
                    item.setFont(fixed)
                    item.setForeground(theme.colour("muted"))
                    item.setToolTip("Double-click to hear this line")
                    if badges:  # the stripe takes the colour of the most pressing flag
                        item.setData(STRIPE_ROLE, theme.colour(badges[0][1]))
                elif column == SPEAKER:
                    item.setFont(strong)
                    speaker_colour = colours.get(turn["speaker"], theme.colour("ink"))
                    item.setForeground(speaker_colour)
                    item.setData(DOT_ROLE, speaker_colour if turn["speaker"] in named else None)
                    item.setToolTip("Double-click to change the speaker")
                elif column == TEXT:
                    item.setData(Qt.ItemDataRole.UserRole, turn_html(turn, threshold, highlight))
                    item.setToolTip("Double-click to edit")
                else:
                    item.setData(BADGES_ROLE, badges)
                self._table.setItem(i, column, item)
            # A line whose speaker is in doubt carries its own two answers, so nobody hunts through a toolbar.
            old = self._table.cellWidget(i, TEXT)
            if old is not None:
                old.hide()  # Qt deletes it a moment later; until then it must not show through
            if SPEAKER_DOUBT in flags:
                self._table.setCellWidget(i, TEXT, self._line_answers(i, bool(turn.get("suggested_speaker"))))
            else:
                self._table.removeCellWidget(i, TEXT)
        self._fit_columns()
        if 0 <= row < self._table.rowCount():
            self._table.selectRow(row)

        flagged = len(transcript.flagged())
        self._flag_count.setText(f"{flagged} flagged for checking")
        self._summary.setText(
            f"{len(transcript.turns)} lines, {flagged} flagged for checking. "
            "Double-click a line's time to hear it, its speaker to change it, or its text to edit it."
        )
        self._draw_naming(names, colours)
        self._update_buttons()

    def _line_answers(self, row: int, suggested: bool) -> QWidget:
        """Accept suggestion (when there is one) and Speaker is right, to sit under the words of a doubted line."""
        answers = [("Speaker is right", self.keep_speaker, "plain")]
        if suggested:
            answers.insert(0, ("Accept suggestion", self.accept_suggestion, "primary"))
        buttons = []
        for text, action, kind in answers:
            button = QPushButton(text)
            button.setProperty("small", "true")
            button.setProperty("kind", kind)
            button.clicked.connect(lambda _=False, run=action: self._answer(row, run))
            buttons.append(button)
        return _LineAnswers(buttons)

    def _answer(self, row: int, action) -> None:
        self.select_row(row)
        action()

    def _draw_naming(self, names: dict[str, str], colours: dict[str, QColor]) -> None:
        self._player.detach_trace()  # the cards, traces and all, are made afresh
        self._clip_traces = {}
        while self._naming.count():
            item = self._naming.takeAt(0)
            widget = item.widget()
            if widget:
                widget.setParent(None)  # gone from the panel now, not at the next idle moment
                widget.deleteLater()
        transcript = self._transcript
        choices = list(dict.fromkeys([*transcript.meeting.get("attendee_names", []), *(p.name for p in self._db.people())]))
        spoken = {turn["speaker"] for turn in transcript.turns}
        for speaker in transcript.speakers:
            if speaker["id"] not in spoken:
                continue
            card = QFrame()
            card.setObjectName("card")
            layout = QVBoxLayout(card)
            layout.setContentsMargins(10, 10, 10, 10)
            layout.setSpacing(6)
            confirmed_by_app = bool(speaker.get("name") and speaker.get("auto_named"))
            title = QLabel(names[speaker["id"]])
            title.setStyleSheet(f"font-weight: 700; color: {colours[speaker['id']].name()}")
            heading = FlowLayout()
            heading.addWidget(title)
            if confirmed_by_app:
                automatic = QLabel("(named automatically)")
                automatic.setProperty("role", "small")
                heading.addWidget(automatic)
            layout.addLayout(heading)
            if "same-person" in speaker.get("flags", []):
                warning = QLabel("Another voice in this meeting matched the same person. Check both.")
                warning.setProperty("role", "warn")
                warning.setWordWrap(True)
                layout.addWidget(warning)

            name_box = QComboBox()
            name_box.setEditable(True)
            name_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            name_box.setMinimumContentsLength(10)
            name_box.addItems(choices)
            name_box.setCurrentText(speaker.get("name") or "")
            name_box.lineEdit().setPlaceholderText("Type a name or pick one")
            play = QPushButton("Play clip")
            play.clicked.connect(lambda _=False, s=speaker: self.play_clip(s["id"]))
            save = QPushButton("Confirm" if confirmed_by_app else "Save name")
            if confirmed_by_app:
                save.setProperty("kind", "primary")
            save.clicked.connect(lambda _=False, s=speaker, box=name_box: self.name_speaker(s["id"], box.currentText()))
            layout.addWidget(name_box)
            controls = FlowLayout()
            controls.addWidget(play)
            controls.addWidget(save)
            layout.addLayout(controls)
            # The clip's sound as it plays, under the buttons so they stay put when it appears.
            trace = LevelTrace(_TRACE_COLOURS.get(speaker["track"], "wave_sys"), _TRACE_RANGE_DB, bars=TRACE_BARS)
            trace.setAccessibleName("Clip sound level")
            trace.hide()
            layout.addWidget(trace)
            self._clip_traces[speaker["id"]] = trace
            self._naming.addWidget(card)

    def _update_buttons(self) -> None:
        transcript, row = self._transcript, self.current_row()
        has_row = transcript is not None and 0 <= row < len(transcript.turns)
        for key in ("play", "edit", "speaker", "delete"):
            self._buttons[key].setEnabled(has_row)
        for key in ("again", "export"):
            self._buttons[key].setEnabled(transcript is not None)
        self._buttons["split"].setEnabled(has_row and len(transcript.turns[row]["words"]) > 1)
        any_suggestion = transcript is not None and any(t.get("suggested_speaker") for t in transcript.turns)
        self._buttons["accept_all"].setEnabled(any_suggestion)
        self._buttons["next"].setEnabled(transcript is not None and bool(transcript.flagged()))

    def current_row(self) -> int:
        return self._table.currentRow()

    def select_row(self, row: int) -> None:
        self._table.selectRow(row)
        self._table.scrollToItem(self._table.item(row, TEXT))

    def _double_clicked(self, row: int, column: int) -> None:
        self._table.selectRow(row)
        if column == TIME:
            self.play_line()
        elif column == SPEAKER:
            self.change_speaker()
        elif column == TEXT:
            self.edit_text()

    # Review tools

    def play_line(self) -> None:
        turn = self._transcript.turns[self.current_row()]
        self._player.play(self._transcript.track_file(turn["track"]), turn["start"], turn["end"])

    def play_clip(self, speaker_id: str) -> None:
        speaker = self._transcript.speaker(speaker_id)
        clip = speaker["clip"]
        trace = self._clip_traces.get(speaker_id)
        for other in self._clip_traces.values():
            other.setVisible(other is trace)  # only the clip playing now shows its sound
        self._player.play(self._transcript.track_file(speaker["track"]), clip["start"], clip["end"], trace)

    def edit_text(self) -> None:
        row = self.current_row()
        turn = self._transcript.turns[row]
        text, ok = QInputDialog.getMultiLineText(self, "Edit line", "What was said:", turn["text"])
        if ok:
            self._transcript.set_text(row, text)
            self.refresh()

    def change_speaker(self) -> None:
        row = self.current_row()
        turn = self._transcript.turns[row]
        names = self._transcript.names()
        # Only voices from the same track: a remote voice cannot be on the room microphone.
        ids = [s["id"] for s in self._transcript.speakers if s["track"] == turn["track"]]
        labels = [names[i] for i in ids] + [NEW_SPEAKER]
        current = ids.index(turn["speaker"]) if turn["speaker"] in ids else 0
        choice, ok = QInputDialog.getItem(self, "Change speaker", "Who said this line?", labels, current, False)
        if not ok:
            return
        if choice == NEW_SPEAKER:
            self._transcript.add_speaker(row)
        else:
            self._transcript.set_speaker(row, ids[labels.index(choice)])
        self.refresh()

    def split_line(self) -> None:
        row = self.current_row()
        dialog = _SplitDialog(self._transcript.turns[row]["text"], self)
        if dialog.exec() and self._transcript.split(row, dialog.word_count()):
            self.refresh()
            self.select_row(row + 1)  # the second half: usually the one whose speaker needs changing

    def delete_line(self) -> None:
        row = self.current_row()
        self._player.stop()
        self._transcript.delete(row)
        self.refresh()
        if self._transcript.turns:
            self.select_row(min(row, len(self._transcript.turns) - 1))

    def process_again(self) -> None:
        self._player.stop()
        self.reprocess_requested.emit(str(self._transcript.folder))

    def next_flagged(self) -> None:
        flagged = self._transcript.flagged()
        if not flagged:
            return
        row = self.current_row()
        self.select_row(next((i for i in flagged if i > row), flagged[0]))

    def accept_suggestion(self) -> None:
        if self._transcript.accept_suggestion(self.current_row()):
            self.refresh()

    def keep_speaker(self) -> None:
        self._transcript.keep_speaker(self.current_row())
        self.refresh()

    def accept_all_suggestions(self) -> None:
        if self._transcript.accept_all_suggestions():
            self.refresh()

    def name_speaker(self, speaker_id: str, name: str) -> None:
        self._transcript.name_speaker(speaker_id, name, self._db, self._meeting_id)
        self.refresh()

    def export(self, reveal: bool = True) -> None:
        text, _ = self._transcript.export()
        self._summary.setText(f"Exported to {text.parent}")
        if reveal:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(text.parent)))
