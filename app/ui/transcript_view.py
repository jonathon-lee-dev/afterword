"""The transcript, its review tools and the naming panel (plan.md sections 3.3, 8 and 9)."""

import json
import math
import re
import time
import weakref
from collections.abc import Callable
from datetime import datetime
from difflib import SequenceMatcher
from html import escape
from pathlib import Path

import numpy as np
import soundfile as sf

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAbstractTextDocumentLayout,
    QColor,
    QFont,
    QFontMetrics,
    QFontMetricsF,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QShortcut,
    QTextDocument,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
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

from app import corrections, learned_words, summary
from app.export.txt import hhmmss
from app.pipeline.flags import CORRECTED_WORDS, CROSSTALK, LOW_CONFIDENCE, SPEAKER_DOUBT, SUGGESTED_WORDS
from app.store.db import Database
from app.store.paths import meeting_folder_time
from app.store.transcript import TYPED_OVER, MeetingTranscript

from . import plain_tip, teams_naming, theme
from .badges import badge_width, draw_badge
from .export_dialog import ExportDialog
from .split_dialog import SplitDialog
from .record_view import MODE_LABELS
from .ai_service import WORDS, AIService
from .summary_dialog import SummaryDialog
from .widgets import FlowLayout, LevelTrace

TIME, SPEAKER, TEXT, CHECK = range(4)
_FITTED = (TIME, SPEAKER, CHECK)  # the columns as wide as their contents; the words take the rest
NEW_SPEAKER = "New speaker…"
UNDO_STEPS = 10  # how many changes Undo can take back, newest first
_YES_NO = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
_YES, _NO, _CANCEL = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No, QMessageBox.StandardButton.Cancel
# The naming card's two ways to keep a name, which differ only in who chose the name.
SAVE_TIP = "Give this voice the name typed above. Every line of it follows, and the voice is saved under the name for later meetings."
CONFIRM_TIP = (
    "Afterword named this voice by itself. Confirm the name if it is right: the voice is then saved under it for later "
    "meetings. If it is wrong, type or pick the right name first."
)


def how_named(speaker: dict) -> str:
    """Beside a name the app gave by itself: where the name came from, so the user knows how far to trust it."""
    if speaker.get("named_from") == "teams":
        return "(named from the Teams transcript)"
    if (speaker.get("match") or {}).get("invited") is False:
        return "(named automatically; not on the invite)"
    return "(named automatically)"

# Every cell is in the app's one typeface at one size; the time only has its digits set to one width.
_PAD_X, _PAD_Y = 10, 12  # space around the words in every cell; above and below, room for the avatar
_EDGE = 16  # the left and right edge everything in the view keeps to: the toolbars, the table's outer cells, the footer
_STRIPE = 3  # the width of the stripe down a flagged line's left edge
_SELECT_BAR = 4  # the width of the bar down the selected line's left edge; wider, so it covers a stripe
_AVATAR, _AVATAR_GAP = 24, 8  # the round badge with a voice's initials before its name, and the space after it
_PLAY, _PLAY_GAP = 8, 6  # the play mark before the time of the selected or hovered line, and the space after it
# A badge in the check column: the space between two badges, and how far a badge reaches above and
# below the line of words it sits on. Its look is the app's one badge look, from badges.py.
_BADGE_GAP, _BADGE_RISE = 5, 2
# Each flag's badge: its colour (from check_badges), the soft colour behind its words, and its icon.
_FLAG_LOOKS = {
    "doubt_ink": ("doubt_bg", "user"), "cross_ink": ("cross_bg", "people"), "unsure_ink": ("unsure_bg", "help"),
    "info_ink": ("info_bg", "pencil"),  # a suggested correction to words (app/corrections.py)
    "ok_ink": (None, "check"),  # a correction the word check made: done, nothing to look at
}
_FOR_INFORMATION = {"ok_ink"}  # badges that put no stripe on their line: they say what was done, not what to check
# The column headings and their icons, drawn in theme.py.
_HEADINGS = (("Time", "clock"), ("Speaker", "user"), ("What was said", "said"), ("Check", "flag"))
STRIPE_ROLE = Qt.ItemDataRole.UserRole + 1  # the colour of the stripe down a flagged line's left edge
AVATAR_ROLE = Qt.ItemDataRole.UserRole + 2  # the colour behind a voice's initials; None for a voice still to be named
BADGES_ROLE = Qt.ItemDataRole.UserRole + 3  # what to check in a line, as (words, colour name) pairs
# Below this width the naming panel moves under the transcript, and the words keep at least this much room.
_STACK_BELOW = 820
_TEXT_MIN_WIDTH = 240
_TEXT_MIN_INLINE = 160  # with the check column gone, a narrower column of words still reads, as on a phone
_NAMING_WIDTH = 280
_CHECK_RETURN = 24  # how much more than enough room the check column needs before it comes back
# A transcript longer than this many lines fits the lines in sight first and the rest a slice at a time (_fit_rows),
# each slice short enough that the window never stops answering; the lines just below the view are fitted with those in it.
_FIT_AT_ONCE = 150
_FIT_SLICE_S = 0.010
_FIT_AHEAD = 400
_SIZES_KEPT = 50_000  # line heights remembered (_HtmlDelegate.sizeHint), at most
_DIGITS = re.compile(r"\d")
# A narrow window stacks the naming panel under the transcript. The table keeps room for its heading and a few lines,
# and the naming panel for its caption and the top of a card, before the page scrolls instead.
_TABLE_MIN_HEIGHT, _NAMING_MIN_HEIGHT, _NAMING_MAX_HEIGHT = 200, 140, 360
# A naming clip's trace matches the record view's: one bar a tenth of a second, 60 decibels tall, the track's colour.
_TRACE_STEP = 0.1
_TRACE_RANGE_DB = 60
_TRACE_COLOURS = {"mic": "wave_mic", "system": "wave_sys"}
# Half the record view's bars, so in the narrow card each is as thick as the record view's are.
TRACE_BARS = 28
# The page is laid out like the People page: cards on the page's own colour, this far from its edges and apart.
_PAGE_MARGIN = 12
_CARD_BORDER = 1
# The To check card lists this many flagged lines, from the selected one on; Next flagged goes through them all.
CHECKS_SHOWN = 6
_EXCERPT_CHARS = 110  # how much of a flagged line the To check card quotes
_UNSURE_SHOWN = 4  # and how many of its unsure words it names
_LINE_TOOL_ICONS = {"play": "play", "stop": "stop", "edit": "pencil", "speaker": "user", "split": "split", "delete": "trash"}


def _corrections_at(turn: dict) -> dict[int, dict]:
    """Each correction the word check made, by the place in the line of the first word it put in: where its
    old words started, while that word still carries no confidence (a person has not rewritten it)."""
    words = turn.get("words") or []
    found: dict[int, dict] = {}
    for item in turn.get("corrected_words") or []:
        start = (item.get("was") or [{}])[0].get("start")
        for i, word in enumerate(words):
            if word.get("start") == start and word.get("conf") is None:
                found.setdefault(i, item)
                break
    return found


def corrected_positions(turn: dict) -> set[int]:
    """Which of a line's words the word check put in: those starting where a correction's old words did,
    as many as it put in, while they still carry no confidence (a person has not rewritten them)."""
    words = turn.get("words") or []
    found: set[int] = set()
    for item in turn.get("corrected_words") or []:
        start = (item.get("was") or [{}])[0].get("start")
        length = len(item.get("right", "").split())
        for i, word in enumerate(words):
            if word.get("start") == start and word.get("conf") is None:
                found.update(j for j in range(i, min(i + length, len(words))) if words[j].get("conf") is None)
                break
    return found


def _struck(text: str, colour: str) -> str:
    return f'<span style="color:{colour}; text-decoration: line-through">{escape(text)}</span>'


def _typed_changes_html(turn: dict, colour: str) -> str:
    """A line a person typed over, word by word against what it said before: the words taken out struck
    through, in `colour`, and the words put in underlined."""
    old, new = turn[TYPED_OVER].split(), turn["text"].split()
    parts = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if tag == "equal":
            parts.extend(escape(word) for word in new[j1:j2])
            continue
        if i2 > i1:
            parts.append(_struck(" ".join(old[i1:i2]), colour))
        if j2 > j1:
            parts.append(f'<span style="text-decoration: underline">{escape(" ".join(new[j1:j2]))}</span>')
    return " ".join(parts)


def has_changes(turn: dict) -> bool:
    """Whether Show changes has anything to show on a line: words the word check corrected, or the line typed over."""
    return TYPED_OVER in turn or bool(_corrections_at(turn))


def turn_html(turn: dict, low_confidence_below: float, highlight: str, suggested: str | None = None,
              changes: str | None = None) -> str:
    """A line's words, with the ones the speech engine was unsure of highlighted, the ones a suggested
    correction would change underlined (on `suggested`, the colour of their badge), and the ones the word
    check corrected underlined.

    With `changes` (a colour: Show changes is on), what was changed shows as well, struck through in that colour:
    the words the word check replaced, before the words it put in, and on a line a person typed over, the words
    taken out, with the words typed in underlined."""
    if changes and TYPED_OVER in turn:
        return _typed_changes_html(turn, changes)
    flags = turn.get("flags", [])
    marked: set[int] = set()
    if suggested and SUGGESTED_WORDS in flags:
        for item in turn.get("suggested_words") or []:
            span = corrections.find(turn["words"], item["wrong"])
            if span:
                marked.update(range(*span))
    corrected = corrected_positions(turn) if CORRECTED_WORDS in flags else set()
    replaced = {i: item.get("was") or [] for i, item in _corrections_at(turn).items()} if changes and corrected else {}
    if LOW_CONFIDENCE not in flags and not marked and not corrected:
        return escape(turn["text"])
    parts = []
    for i, word in enumerate(turn["words"]):
        if i in replaced:
            parts.append(_struck(" ".join(old["w"] for old in replaced[i]), changes))
        text = escape(word["w"])
        if i in corrected:
            text = f'<span style="text-decoration: underline">{text}</span>'
        elif i in marked:
            text = f'<span style="background-color:{suggested}; text-decoration: underline">{text}</span>'
        elif word.get("conf") is not None and word["conf"] < low_confidence_below:
            text = f'<span style="background-color:{highlight}">{text}</span>'
        parts.append(text)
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
    if SUGGESTED_WORDS in flags:
        for item in turn.get("suggested_words") or []:
            badges.append((f"{item['wrong']} → {item['right']}?", "info_ink"))
    if LOW_CONFIDENCE in flags:
        badges.append(("Unsure words", "unsure_ink"))
    if CORRECTED_WORDS in flags:  # done already: last, and no stripe
        for item in turn.get("corrected_words") or []:
            badges.append((f"{item['wrong']} → {item['right']}", "ok_ink"))
    return badges


def initials(name: str) -> str:
    """What a voice's avatar says: the first letters of its first and last names, or of its one name."""
    words = [word for word in name.split() if word[:1].isalpha()]
    if not words:
        return "?"
    return (words[0][0] + (words[-1][0] if len(words) > 1 else "")).upper()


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
            started = meeting_folder_time(folder.name)  # a meeting's folder is named for its start
        except ValueError:
            pass
    when = started.strftime("%a %d %b %Y, %H:%M") if started else folder.name
    return when, MODE_LABELS.get(meeting.get("mode"), "").split(" (")[0]


class _CellDelegate(QStyledItemDelegate):
    """Draws a cell: its words, a stripe down a flagged line's left edge, a line under the row, and
    a light wash with a bar down the left edge on the selected row.

    A flagged line is marked by the stripe and its badges, not by tinting the whole row: the badge
    says what is wrong, and a row of colour behind it would only say the same thing louder.

    The selected row is washed, not filled, so its words keep their full contrast. Its bar stands in
    for a flag's stripe while it is selected; the badges still say what is wrong.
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
        painter.fillRect(option.rect, background if background is not None else theme.colour("panel"))  # the card's white
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            painter.fillRect(option.rect, theme.colour("select_wash"))  # see-through, under the words
        edge, width = index.data(STRIPE_ROLE), _STRIPE
        if selected and index.column() == 0:
            edge, width = theme.colour("select_bar"), _SELECT_BAR
        if edge is not None:
            painter.fillRect(QRect(option.rect.left(), option.rect.top(), width, option.rect.height()), edge)
        self._draw_words(painter, options, index)
        rect = option.rect
        painter.setPen(QPen(theme.colour("line_soft"), 1))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        painter.restore()

    last_column = CHECK  # the last column showing: the view sets it while the check column is hidden

    def _sides(self, index) -> tuple[int, int]:
        """The space left and right of a cell's words: the table's outer cells keep to the view's edge."""
        column = index.column()
        return (_EDGE if column == 0 else _PAD_X), (_EDGE if column == self.last_column else _PAD_X)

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
        # Asked about ten times a line as a transcript opens (each row fit, each column that fits its contents),
        # always with the same answer for the same words in the same column: so it is worked out once, and
        # looked up cheaply, as a long transcript asks thousands of times. A column's font follows the table's,
        # and the sizes are forgotten when that changes (forget_sizes).
        key = (index.column(), self.last_column, index.data(Qt.ItemDataRole.DisplayRole))
        known = self._sizes.get(key)
        if known is None:
            options = self._option(option, index)
            left, right = self._sides(index)
            words = QFontMetrics(options.font).boundingRect(QRect(0, 0, 4000, 4000), Qt.AlignmentFlag.AlignLeft, options.text)
            line = round(QFontMetricsF(self.parent().font()).height())
            known = self._sizes[key] = (words.width() + left + right + 2, max(words.height(), line) + 2 * _PAD_Y)
        return QSize(*known)

    def forget_sizes(self) -> None:
        """The table's font changed, and with it every size worked out so far."""
        self._sizes.clear()

    @property
    def _sizes(self) -> dict:
        """The sizes worked out so far (sizeHint), for this delegate."""
        sizes = self.__dict__.get("_size_memo")
        if sizes is None:
            sizes = self.__dict__["_size_memo"] = {}
        return sizes


class _TimeDelegate(_CellDelegate):
    """Draws a line's time, with a play mark before it on the selected line and the line under the mouse:
    double-clicking the time plays the line, and the mark says so. Its room is kept on every line, so the
    times stay in one column."""

    hover_row = -1  # the line under the mouse, kept up to date by the view

    def _draw_words(self, painter, options, index) -> None:
        selected = bool(options.state & QStyle.StateFlag.State_Selected)
        if selected or index.row() == self.hover_row:
            left, _ = self._sides(index)
            top, height = self._first_line(options)
            x, middle = options.rect.left() + left, top + height / 2
            mark = QPainterPath(QPointF(x, middle - _PLAY * 0.56))
            mark.lineTo(x + _PLAY, middle)
            mark.lineTo(x, middle + _PLAY * 0.56)
            mark.closeSubpath()
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("accent"))
            painter.drawPath(mark)
            painter.restore()
        options.rect = options.rect.adjusted(_PLAY + _PLAY_GAP, 0, 0, 0)
        super()._draw_words(painter, options, index)

    def sizeHint(self, option, index) -> QSize:
        return super().sizeHint(option, index) + QSize(_PLAY + _PLAY_GAP, 0)


class _NameDelegate(_CellDelegate):
    """Draws a speaker's name after a round badge with the voice's initials, in the voice's colour, so a
    voice is easy to follow down the page.

    A voice still to be named has a dashed ring with a question mark instead. The name stands on the same
    baseline as the words of the line beside it, and the badge is centred on that line.
    """

    def _draw_words(self, painter, options, index) -> None:
        left, _ = self._sides(index)
        top, height = self._first_line(options)
        x = options.rect.left() + left
        circle = QRectF(x, top + (height - _AVATAR) / 2, _AVATAR, _AVATAR)
        colour = index.data(AVATAR_ROLE)
        letters = QFont(options.font)
        letters.setPixelSize(10)
        letters.setWeight(QFont.Weight.DemiBold)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if colour is None:
            ring = QPen(theme.colour("faint"), 1.5)
            ring.setDashPattern([2, 1.6])
            painter.setPen(ring)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(circle.adjusted(0.75, 0.75, -0.75, -0.75))  # the ring's line stays inside the circle
            painter.setPen(theme.colour("muted"))
            text = "?"
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colour))
            painter.drawEllipse(circle)
            painter.setPen(QColor("#FFFFFF"))  # white reads on every avatar colour, in both looks
            text = initials(options.text)
        painter.setFont(letters)
        painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, text)
        painter.setFont(options.font)
        painter.setPen(options.palette.color(QPalette.ColorRole.Text))
        painter.drawText(QPointF(x + _AVATAR + _AVATAR_GAP, self._baseline(options)), options.text)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        return super().sizeHint(option, index) + QSize(_AVATAR + _AVATAR_GAP, 0)


class _BadgeDelegate(_CellDelegate):
    """Draws each thing to check in a line as a badge in the flag's colour, with the flag's own icon, so
    flags differ in shape as well as colour: the same badge as the meeting list's, from badges.py.

    A badge reaches a little above and below the line of words it sits on, no further than the cell's
    padding, so a line with one flag is no taller than a line with none. Two or more stack downwards.
    """

    @staticmethod
    def _font(options) -> QFont:
        font = QFont(options.font)
        font.setPointSizeF(max(options.font.pointSizeF() - 0.75, 7))  # 12 pixels beside the transcript's 13
        font.setWeight(QFont.Weight.Medium)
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
        height = self._height(options)
        x, y = options.rect.left() + left, round(top) - _BADGE_RISE
        for text, colour_name in badges:
            wash, icon = _FLAG_LOOKS.get(colour_name, (None, None))
            draw_badge(painter, x, y, text, font, colour_name, icon, height=height, wash=wash)
            y += height + _BADGE_GAP

    def sizeHint(self, option, index) -> QSize:
        badges = index.data(BADGES_ROLE) or []
        key = (tuple(map(tuple, badges)), self.last_column)  # see _CellDelegate.sizeHint
        known = self._sizes.get(key)
        if known is None:
            options = self._option(option, index)
            left, right = self._sides(index)
            font = self._font(options)
            widest = max((badge_width(text, font, _FLAG_LOOKS.get(colour, (None, None))[1]) for text, colour in badges), default=0)
            height = self._height(options)
            stack = len(badges) * height + max(len(badges) - 1, 0) * _BADGE_GAP + 2 * (_PAD_Y - _BADGE_RISE)
            one_line = round(QFontMetricsF(self.parent().font()).height()) + 2 * _PAD_Y
            known = self._sizes[key] = (widest + left + right + 2, max(stack, one_line))
        return QSize(*known)


class _HtmlDelegate(_CellDelegate):
    """Draws the text column as wrapped rich text.

    In a table too narrow for the check column, the view hides that column and the line's badges
    follow its words here instead, wrapping like the words do, above the line's own buttons.
    """

    badges_inline = False  # set by the view while the check column is hidden
    BADGE_GAP = 6  # between the words and the badges under them

    def _badges(self, options: QStyleOptionViewItem, index, width: int) -> tuple[list[tuple[int, int, str, str]], int]:
        """Where each badge goes under the words, as (x, y, words, colour name) from the words' top left,
        and how tall they are together. Nothing while the check column shows them."""
        badges = (index.siblingAtColumn(CHECK).data(BADGES_ROLE) or []) if self.badges_inline else []
        if not badges:
            return [], 0
        font = _BadgeDelegate._font(options)
        height = round(QFontMetricsF(self.parent().font()).height()) + 2 * _BADGE_RISE
        room = max(width - 2 * _PAD_X, 50)
        places, x, y = [], 0, 0
        for text, colour_name in badges:
            wide = badge_width(text, font, _FLAG_LOOKS.get(colour_name, (None, None))[1])
            if x and x + wide > room:
                x, y = 0, y + height + _BADGE_GAP
            places.append((x, y, text, colour_name))
            x += wide + _BADGE_GAP
        return places, y + height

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
        places, _ = self._badges(options, index, options.rect.width())
        if places:
            font = _BadgeDelegate._font(options)
            height = round(QFontMetricsF(self.parent().font()).height()) + 2 * _BADGE_RISE
            left = options.rect.left() + _PAD_X
            top = options.rect.top() + _PAD_Y + int(document.size().height()) + self.BADGE_GAP
            for x, y, text, colour_name in places:
                wash, icon = _FLAG_LOOKS.get(colour_name, (None, None))
                draw_badge(painter, left + x, top + y, text, font, colour_name, icon, height=height, wash=wash)

    def sizeHint(self, option, index) -> QSize:
        width = self.parent().columnWidth(index.column())
        # Laying out a line's words is the slowest part of fitting a long transcript, and the answer depends
        # only on the words, the width and the badges that follow the words (and the font: forget_sizes).
        inline = (index.siblingAtColumn(CHECK).data(BADGES_ROLE) or []) if self.badges_inline else []
        key = (index.data(Qt.ItemDataRole.UserRole) or "", width, tuple(map(tuple, inline)))
        height = self._sizes.get(key)
        if height is None:
            options = self._option(option, index)
            document = self._document(options, index, width)
            height = int(document.size().height()) + 2 * _PAD_Y
            _, badges = self._badges(options, index, width)
            if badges:
                height += badges + self.BADGE_GAP
            if len(self._sizes) > _SIZES_KEPT:  # each width a window is dragged through adds a size for every line
                self._sizes.clear()
            self._sizes[key] = height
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


class _CheckItem(QFrame):
    """One flagged line in the To check card. A click anywhere on it, but on its buttons, selects the line in the
    transcript; the keyboard has Next flagged for the same."""

    def __init__(self, row: int, on_pick: Callable[[int], None], parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("check_item")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.row = row
        self._on_pick = on_pick

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            # After the click, not during it: picking a line draws the card afresh, this item included.
            QTimer.singleShot(0, lambda row=self.row, pick=self._on_pick: pick(row))
        super().mousePressEvent(event)


def excerpt(text: str, limit: int = _EXCERPT_CHARS) -> str:
    """The start of a line's words, cut at a word and marked as cut when it is longer than `limit` characters."""
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0] or text[:limit]
    return cut.rstrip(",.;:") + "…"


def unsure_words(turn: dict, below: float) -> list[str]:
    """The words of a line the speech engine was unsure of, in order, each once: what "Unsure words" means here."""
    if LOW_CONFIDENCE not in turn.get("flags", []):
        return []
    found = [word["w"] for word in turn.get("words") or [] if word.get("conf") is not None and word["conf"] < below]
    return list(dict.fromkeys(word.strip(",.;:?!") for word in found if word.strip(",.;:?!")))


def check_summary(turn: dict, names: dict[str, str], below: float) -> str:
    """What to look at in a flagged line, in words, for the To check card: its badges, with the unsure words named."""
    parts = []
    for text, colour_name in check_badges(turn, names):
        if colour_name in _FOR_INFORMATION:
            continue
        if text == "Unsure words":
            words = unsure_words(turn, below)
            if words:
                more = len(words) - _UNSURE_SHOWN
                text = "Unsure: " + ", ".join(words[:_UNSURE_SHOWN]) + (f" and {more} more" if more > 0 else "")
        parts.append(text)
    return " · ".join(parts)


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
    `on_stop` is called whenever it stops, at the clip's end or when told to.
    """

    def __init__(self, parent: QWidget, on_stop: Callable[[], None] | None = None):
        # Held weakly: a view's own method, which must not keep the view alive through its player.
        self._on_stop = weakref.WeakMethod(on_stop) if on_stop is not None else None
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
        told = self._on_stop() if self._on_stop is not None else None
        if told is not None:
            told()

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
    settings_requested = Signal()  # Open Settings, at the AI service, from the note that it is off
    teams_names_requested = Signal(str)  # meeting folder: ask Teams' transcript who the remote voices are
    flags_changed = Signal(int)  # how many lines are flagged for checking, each time the transcript is drawn

    def __init__(self, db: Database, parent: QWidget | None = None, ai_service: AIService | None = None):
        super().__init__(parent)
        self._db = db
        # Asks the AI service for summaries and word corrections; without it there is no Summary or Check words button.
        self._ai = ai_service
        self._asked_words: str | None = None  # the meeting whose word check the user started, to report on
        if ai_service is not None:
            ai_service.started.connect(self._ai_changed)
            ai_service.finished.connect(self._ai_finished)
        self._transcript: MeetingTranscript | None = None
        self._meeting_id: int | None = None
        # Set by the main window as a meeting opens: whether a recording missing here is on its way from the
        # processing server (True) or was deleted after the time chosen in Settings (app/keep_recordings.py).
        self.sound_on_server = True
        self._player = ClipPlayer(self, on_stop=self._clip_stopped)
        self._clip_traces: dict[str, LevelTrace] = {}  # each naming card's trace, by speaker
        self._clip_buttons: dict[str, QPushButton] = {}  # each naming card's Play clip button, by speaker
        self._clip_playing: str | None = None  # the speaker whose naming clip is playing
        # What the transcript was before each of the last few changes, newest last, for Undo. Kept for the
        # transcript shown (_shown); another one, or the same one read again from its file, starts afresh.
        self._undo: list[dict] = []
        self._shown: MeetingTranscript | None = None
        self._typed_names: dict[str, str] = {}  # names typed in a naming card and not saved yet, by speaker

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels([heading for heading, _ in _HEADINGS])  # their icons are set in restyle()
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
        for column in _FITTED:
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)  # as wide as their contents: _fit_fixed_columns
        self._check_needs = 0  # how wide the check column is when it shows (_fit_fixed_columns)
        header.setSectionResizeMode(TEXT, QHeaderView.ResizeMode.Stretch)
        # Row heights follow the column widths, once the columns have all settled: several change in one go,
        # and a height worked out between two of those changes would be for a width that no longer holds.
        self._row_fit = QTimer(self)
        self._row_fit.setSingleShot(True)
        self._row_fit.setInterval(0)
        self._row_fit.timeout.connect(self._fit_rows)
        header.sectionResized.connect(lambda *_: self._row_fit.start())
        self._table.setItemDelegate(_CellDelegate(self._table))
        self._time_delegate = _TimeDelegate(self._table)
        self._table.setItemDelegateForColumn(TIME, self._time_delegate)
        self._table.setMouseTracking(True)  # so the line under the mouse shows its play mark
        self._text_delegate = _HtmlDelegate(self._table)
        self._table.setItemDelegateForColumn(TEXT, self._text_delegate)
        self._delegates = [self._table.itemDelegate(), self._time_delegate, self._text_delegate,
                           _NameDelegate(self._table), _BadgeDelegate(self._table)]
        self._table.setItemDelegateForColumn(SPEAKER, self._delegates[3])
        self._table.setItemDelegateForColumn(CHECK, self._delegates[4])
        self._table.installEventFilter(self)  # its font changing changes every size the delegates have worked out
        self._table.cellDoubleClicked.connect(self._double_clicked)
        self._table.itemSelectionChanged.connect(self._selection_changed)
        self._fitting = False
        self._rows_fitted_for = None  # what the row heights were last fitted for (_fit_rows)
        self._rows_to_fit: list[int] = []  # a long transcript's lines not fitted yet, the next last (_fit_more)
        # What every line was last fitted for, all of them, and the lines fitted since for something else: the page
        # passes through other widths on its way back to the same one, and only those lines need fitting again.
        self._rows_settled_for = None
        self._rows_off: set[int] = set()
        self._fitting_held = False  # the lines not in sight wait while the columns slide (hold_fitting)
        self._fit_more_timer = QTimer(self)
        self._fit_more_timer.setSingleShot(True)
        self._fit_more_timer.setInterval(0)
        self._fit_more_timer.timeout.connect(self._fit_more)
        model = self._table.model()
        for changed in (model.dataChanged, model.rowsInserted, model.rowsRemoved, model.modelReset, model.layoutChanged):
            changed.connect(self._forget_row_fit)
        self._table.viewport().installEventFilter(self)

        # Three bars, each of which wraps in a narrow window. The first says which meeting is open and
        # holds what acts on all of it; the second holds the tools for the selected line; the third, the flags.
        # Kept apart, each fits on one row at the window's usual size, with nothing left over on a row of its own.
        # None is a thin dividing line; "push" sends what follows to the right-hand edge.
        self._buttons: dict[str, QPushButton] = {}
        self._window_heading = False  # set by use_window_heading()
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
        self._heading = heading
        meeting_tools = (
            "push",
            ("undo", "Undo", self.undo, None),
            ("again", "Process again", self.process_again, None),
            # These two only once the AI service is switched on (Settings), Check words only with corrections chosen.
            ("words", "Check words", self.check_words, None),
            ("summary", "Summary", self.show_summary, None),
            ("export", "Copy or export…", self.export, "primary"),
        )
        line_tools = (  # flat, with an icon each, until pointed at (theme.py)
            ("play", "Play line", self.play_line, "tool"),
            ("stop", "Stop", self._player.stop, "tool"),
            None,
            ("edit", "Edit words", self.edit_text, "tool"),
            ("speaker", "Change speaker", self.change_speaker, "tool"),
            ("split", "Split line", self.split_line, "tool"),
            ("delete", "Delete line", self.delete_line, "tool"),
        )
        flag_tools = (
            ("next", "Next flagged", self.next_flagged, "accent"),
            ("accept_all", "Accept all suggestions", self.accept_all_suggestions, None),
            ("accept_words", "Accept all corrections", self.accept_all_word_suggestions, None),
            "push",
            ("changes", "Show changes", self._changes_toggled, None),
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
        self._buttons["delete"].setProperty("danger", True)  # red words, like a danger button, on a flat tool
        # Stop is its square alone, beside Play line, so the line's tools keep to one row at the window's usual size.
        stop = self._buttons["stop"]
        stop.setText("")
        stop.setToolTip("Stop playing")
        stop.setAccessibleName("Stop")
        bars[1].layout().setSpacing(4)
        # The flags' bar is a soft yellow strip inside the transcript's card, clear of its edges (theme.py).
        self._flagbar = bars[2]
        self._flagbar.layout().setContentsMargins(14, 6, 8, 6)
        strip = QWidget()
        strip_layout = QVBoxLayout(strip)
        strip_layout.setContentsMargins(_EDGE, 0, _EDGE, 8)
        strip_layout.addWidget(self._flagbar)
        bars[2] = strip
        for key in ("words", "summary"):
            self._buttons[key].hide()  # until a transcript opens with the AI service switched on (_update_buttons)
        self._buttons["words"].setToolTip("Ask the AI service to correct misheard names and words; each correction is marked and can be put back")
        self._buttons["accept_words"].hide()  # only while there are suggested corrections
        changes = self._buttons["changes"]
        changes.setCheckable(True)
        changes.setProperty("toggle", True)
        changes.setToolTip("Show the words the word check replaced, and what was typed over, struck through beside the new words")
        changes.hide()  # only while there are changes to show (_update_buttons)
        self._buttons["split"].setToolTip("Cut the selected line in two, where another voice starts in it")
        self._buttons["edit"].setToolTip("Change the words of the selected line (F2 or Enter)")
        self._buttons["undo"].setToolTip("Take back the last change to this transcript (Ctrl+Z)")
        # The keyboard: Ctrl+Z anywhere in the view (a name box's own typing is undone by the box itself),
        # and F2 or Enter on the selected line to edit its words.
        undo = QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), self)
        undo.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo.activated.connect(self.undo)
        for key in (Qt.Key.Key_F2, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            edit = QShortcut(QKeySequence(key), self._table)
            edit.setContext(Qt.ShortcutContext.WidgetShortcut)
            edit.activated.connect(self.edit_text)

        self._summary = QLabel()
        self._summary.setObjectName("summary")
        self._summary.setWordWrap(True)
        self._summary.setIndent(0)  # a label with a border indents its words a little; these start on the view's edge

        # The transcript is one white card with round corners, as the People page's are. Only see-through bars
        # and the summary touch its corners, so nothing square paints over the rounding.
        left = QFrame()
        left.setObjectName("transcript_card")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)  # the stylesheet's border is the card's frame (_CARD_BORDER)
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
        naming_layout.setContentsMargins(0, 0, 0, 0)  # its cards line up with the transcript's
        naming_layout.setSpacing(10)
        naming_layout.addWidget(self._make_check_card())
        naming_layout.addSpacing(4)
        naming_layout.addWidget(caption)
        # Only for an online meeting found in the calendar, when the user chose it under Settings (teams_naming.py).
        self._teams_button = QPushButton("Get names from Teams")
        self._teams_button.setToolTip("Name the people on the call from the transcript Teams made of this meeting")
        self._teams_button.clicked.connect(lambda: self.teams_names_requested.emit(str(self._transcript.folder)))
        self._teams_button.hide()
        self._teams_note = QLabel()
        self._teams_note.setProperty("role", "small")
        self._teams_note.setWordWrap(True)
        self._teams_note.hide()
        # What naming or merging just did to the voices: two of them combined into one, say.
        self._notice = QLabel()
        self._notice.setProperty("role", "small")
        self._notice.setWordWrap(True)
        self._notice.hide()
        naming_layout.addWidget(self._teams_button)
        naming_layout.addWidget(self._teams_note)
        naming_layout.addWidget(self._notice)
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
        self._splitter.setObjectName("transcript_split")
        self._splitter.setHandleWidth(_PAGE_MARGIN)  # see-through: the gap between the cards
        self._splitter.setChildrenCollapsible(False)
        self._splitter.addWidget(left)
        self._splitter.addWidget(scroll)
        self._splitter.setStretchFactor(0, 1)  # the transcript takes the spare width; the naming panel keeps its own
        self._splitter.setStretchFactor(1, 0)
        self._splitter.setSizes([10_000, _NAMING_WIDTH])
        self._splitter.installEventFilter(self)
        self._bars = bars
        # The page scrolls only when the window is too short to hold the stacked transcript and naming panel at their smallest.
        self._page = QScrollArea()
        self._page.setObjectName("page")
        self._page.setWidgetResizable(True)
        self._page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._page.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._page.setWidget(self._splitter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(_PAGE_MARGIN, _PAGE_MARGIN, _PAGE_MARGIN, _PAGE_MARGIN)
        layout.addWidget(self._page)
        self.restyle()

    def _make_check_card(self) -> QFrame:
        """The To check card: the flagged lines as a list to work down, each a click from its place in the
        transcript. Hidden while nothing is flagged."""
        card = QFrame()
        card.setObjectName("check_card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        title = QLabel("To check")
        title.setProperty("role", "strong")
        self._check_count = QLabel()
        self._check_count.setProperty("role", "count")
        heading.addWidget(title)
        heading.addWidget(self._check_count)
        heading.addStretch()
        layout.addLayout(heading)
        self._checks = QVBoxLayout()
        self._checks.setSpacing(6)
        layout.addLayout(self._checks)
        self._checks_more = QLabel()
        self._checks_more.setProperty("role", "small")
        self._checks_more.setWordWrap(True)
        layout.addWidget(self._checks_more)
        self._check_card = card
        card.hide()
        return card

    def restyle(self) -> None:
        """Redraw what takes its colours from the look: called when the look is switched."""
        for key, name in _LINE_TOOL_ICONS.items():
            self._buttons[key].setIcon(theme.icon(name, "doubt_ink" if key == "delete" else "ink"))
        for column, (_, name) in enumerate(_HEADINGS):
            self._table.horizontalHeaderItem(column).setIcon(theme.icon(name, "faint"))
        # The lines are drawn again in the new look's colours: now if they are in view, else once they next are,
        # as on a long transcript that is a fifth of a second the look switch need not wait for.
        self._old_look = self._transcript is not None and not self.isVisible()
        if self._transcript is not None and not self._old_look:
            self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._old_look:
            self._old_look = False
            if self._transcript is not None:
                self.refresh()

    # Fitting the window

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _side_by_side_width(self) -> int:
        """The narrowest the view can be with the naming panel beside the transcript and no words scrolled out of sight:
        the time, the speaker and the narrowest column of words that still reads, with the check column gone.

        Measured, not fixed: the time and speaker columns fit their contents, which grow with the font and the scaling.
        """
        header = self._table.horizontalHeader()
        table = (
            header.sectionSize(TIME)
            + header.sectionSize(SPEAKER)
            + _TEXT_MIN_INLINE
            + self._table.verticalScrollBar().sizeHint().width()
            + 2 * self._table.frameWidth()
            + 2 * _CARD_BORDER
        )
        left = max(table, self._splitter.widget(0).minimumSizeHint().width())
        return left + self._splitter.handleWidth() + _NAMING_WIDTH + 2 * _PAGE_MARGIN

    def _arrange(self) -> None:
        stacked = self.width() < max(_STACK_BELOW, self._side_by_side_width())
        orientation = Qt.Orientation.Vertical if stacked else Qt.Orientation.Horizontal
        if self._splitter.orientation() != orientation:
            self._splitter.setOrientation(orientation)
            if not stacked:
                self._splitter.setMinimumHeight(0)
                self._splitter.setSizes([self.width() - _NAMING_WIDTH, _NAMING_WIDTH])
        self._fit_stack()

    def _fit_stack(self) -> None:
        """Share the height of a narrow window: the transcript keeps its bars whole, however they wrap, and room
        for a few lines; the naming panel under it takes the rest, within limits. When even that is more than
        the window holds, the page scrolls rather than squeezing either."""
        splitter = self._splitter
        if splitter.orientation() != Qt.Orientation.Vertical:
            return
        width = splitter.width() - 2 * _CARD_BORDER  # what is inside the transcript's card
        transcript = _TABLE_MIN_HEIGHT + 2 * _CARD_BORDER + sum(bar.heightForWidth(width) for bar in self._bars)
        if not self._summary.isHidden():
            transcript += self._summary.heightForWidth(width)
        handle = splitter.handleWidth()
        need = transcript + handle + _NAMING_MIN_HEIGHT
        if splitter.minimumHeight() != need:
            splitter.setMinimumHeight(need)
        height = max(splitter.height(), need)
        naming = min(max(height * 3 // 10, _NAMING_MIN_HEIGHT), _NAMING_MAX_HEIGHT, height - handle - transcript)
        if splitter.sizes() != [height - handle - naming, naming]:
            splitter.setSizes([height - handle - naming, naming])

    def eventFilter(self, watched, event) -> bool:
        if watched is getattr(self, "_splitter", None):  # its filter is set once it is made, but the table's comes first
            if event.type() == QEvent.Type.Resize:
                self._fit_stack()  # its width, and so how its bars wrap, is only known once the page has laid it out
            return super().eventFilter(watched, event)
        if watched is self._table:
            if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
                for delegate in self._delegates:
                    delegate.forget_sizes()
                self._forget_row_fit()
                self._fit_fixed_columns()
            return super().eventFilter(watched, event)
        # The table's own width is what matters, and it changes after this view's: with the splitter, or a scroll bar.
        if watched is self._table.viewport():
            if event.type() == QEvent.Type.Resize:
                self._fit_columns()
            elif event.type() in (QEvent.Type.MouseMove, QEvent.Type.Leave):
                row = self._table.rowAt(int(event.position().y())) if event.type() == QEvent.Type.MouseMove else -1
                if row != self._time_delegate.hover_row:
                    self._time_delegate.hover_row = row
                    self._table.viewport().update()
        return super().eventFilter(watched, event)

    def _check_width(self) -> int:
        """How wide the check column is when it shows, hidden or not."""
        return self._check_needs

    def _fit_fixed_columns(self) -> None:
        """Make the time, speaker and check columns as wide as their widest cell and their heading. Only one
        line of each time, name and set of badges is measured: a long transcript has hundreds of lines but
        a few names, and Qt fitting them itself measured every line on every change to the table's layout."""
        table = self._table
        header = table.horizontalHeader()
        for column in _FITTED:
            role = BADGES_ROLE if column == CHECK else Qt.ItemDataRole.DisplayRole
            seen, widest = set(), header.sectionSizeHint(column)
            for row in range(table.rowCount()):
                index = table.model().index(row, column)
                value = index.data(role)
                if column == CHECK:
                    value = tuple(map(tuple, value or ()))
                elif column == TIME:  # every time differs, but its digits are all one width (theme.tabular)
                    value = _DIGITS.sub("0", value or "")
                if value not in seen:
                    seen.add(value)
                    widest = max(widest, table.sizeHintForIndex(index).width())
            if column == CHECK:
                self._check_needs = widest
            if header.sectionSize(column) != widest and not (column == CHECK and table.isColumnHidden(CHECK)):
                header.resizeSection(column, widest)

    def _fit_columns(self) -> None:
        """Give the words the room that is left. Where that is too little to read them, the check column goes and
        its badges follow each line's words instead; where it is still too little, the table scrolls sideways."""
        if self._fitting:
            QTimer.singleShot(0, self._fit_columns)  # the fit itself changed the table's width: fit once more, afterwards
            return
        self._fitting = True
        try:
            header = self._table.horizontalHeader()
            width = self._table.viewport().width() - sum(header.sectionSize(column) for column in (TIME, SPEAKER))
            # A little to spare before the column comes back, so a scroll bar coming and going cannot flip it to and fro.
            inline = self._table.isColumnHidden(CHECK)
            spare = _CHECK_RETURN if inline else 0
            inline = width - self._check_width() < _TEXT_MIN_WIDTH + spare
            if inline != self._table.isColumnHidden(CHECK):
                self._text_delegate.badges_inline = inline
                for delegate in self._delegates:
                    delegate.last_column = TEXT if inline else CHECK
                self._table.setColumnHidden(CHECK, inline)
                if not inline and header.sectionSize(CHECK) != self._check_needs:
                    header.resizeSection(CHECK, self._check_needs)  # it may have been measured again while hidden
                self._table.viewport().update()
            room = width - (0 if inline else header.sectionSize(CHECK) or self._check_width())
            least = _TEXT_MIN_INLINE if inline else _TEXT_MIN_WIDTH
            if room >= least:
                header.setSectionResizeMode(TEXT, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(TEXT, QHeaderView.ResizeMode.Fixed)
                self._table.setColumnWidth(TEXT, least)
            self._fit_rows()
            self._row_fit.start()
        finally:
            self._fitting = False

    def _fit_rows(self) -> None:
        """Fit every row's height to its contents, unless nothing a height depends on has changed since the last
        time: the columns' widths and which show, the table's font, and the rows themselves (any change to a cell
        forgets the last fit). Opening a long transcript asks several times as the page settles, often for the
        same widths, and each time measures every line: on an hour's transcript a fifth of a second or more."""
        header = self._table.horizontalHeader()
        state = (
            self._table.rowCount(),
            tuple(header.sectionSize(column) for column in range(self._table.columnCount())),
            tuple(self._table.isColumnHidden(column) for column in range(self._table.columnCount())),
            self._text_delegate.badges_inline,
            self._table.font().key(),
        )
        if state == self._rows_fitted_for:
            return
        self._rows_fitted_for = state
        table = self._table
        if table.rowCount() <= _FIT_AT_ONCE:
            self._rows_to_fit = []
            table.resizeRowsToContents()
            self._settled(state)
            return
        first = max(table.rowAt(0), 0)
        if state == self._rows_settled_for:
            # Back to what every line was fitted for (the Transcript tab again, after the Summary's narrower page):
            # only the lines fitted since, on the way, change. Those in sight now, the rest a slice at a time.
            off = sorted(self._rows_off)
            self._rows_off = set()
            self._rows_to_fit = []
            bottom = table.rowAt(table.viewport().height() + _FIT_AHEAD)
            bottom = table.rowCount() - 1 if bottom < 0 else bottom
            for row in off:
                if first <= row <= bottom:
                    table.resizeRowToContents(row)
                else:
                    self._rows_to_fit.append(row)
            self._rows_off = set(self._rows_to_fit)
            self._rows_to_fit.reverse()  # popped from the end: the top one first
            if self._rows_to_fit:
                self._fit_more_timer.start()
            return
        # A long transcript: the lines in sight now, so nothing waits on the rest, which follow a slice at a
        # time between whatever else the window has to do (_fit_more). Downwards first, then the lines above.
        row, filled, room = first, 0, table.viewport().height() + _FIT_AHEAD
        while row < table.rowCount() and filled < room:
            table.resizeRowToContents(row)
            self._rows_off.add(row)
            filled += table.rowHeight(row)
            row += 1
        self._rows_to_fit = list(range(first)) + list(range(table.rowCount() - 1, row - 1, -1))  # popped from the end
        if self._rows_to_fit:
            self._fit_more_timer.start()
        else:
            self._settled(state)

    def _settled(self, state) -> None:
        """Every line is fitted for `state`."""
        self._rows_settled_for = state
        self._rows_off = set()

    def hold_fitting(self, held: bool) -> None:
        """Keep the lines out of sight waiting, or let them go on being fitted. While the columns beside the page slide
        (main_window._sliding), a slice of fitting between two frames would hold one back and make the slide jump."""
        self._fitting_held = held
        if not held and self._rows_to_fit:
            self._fit_more_timer.start()

    def _fit_more(self) -> None:
        """Fit the next slice of a long transcript's lines (_fit_rows), keeping the line at the top of the view where it is."""
        table, rows = self._table, self._rows_to_fit
        if not rows or self._fitting_held:
            return
        anchor = table.rowAt(0)
        before = table.rowViewportPosition(anchor) if anchor >= 0 else 0
        deadline = time.perf_counter() + _FIT_SLICE_S
        count = table.rowCount()
        # Each line fitted now is either back as every line was fitted, or off it until the rest catch up.
        mark = self._rows_off.discard if self._rows_fitted_for == self._rows_settled_for else self._rows_off.add
        while rows and time.perf_counter() < deadline:
            row = rows.pop()
            if row < count:
                table.resizeRowToContents(row)
                mark(row)
        if anchor >= 0:
            moved = table.rowViewportPosition(anchor) - before  # lines above it grew or shrank
            if moved:
                bar = table.verticalScrollBar()
                bar.setMaximum(max(bar.maximum(), bar.value() + moved))  # its range catches up a moment later
                bar.setValue(bar.value() + moved)
        if rows:
            self._fit_more_timer.start()
        else:
            self._settled(self._rows_fitted_for)

    def _forget_row_fit(self, *_) -> None:
        self._rows_fitted_for = None
        if self._rows_settled_for is not None or self._rows_off:  # once, not for every cell of a table being filled
            self._settled(None)  # a line changed: what it was fitted for no longer holds

    # Loading and drawing

    def use_window_heading(self) -> QWidget:
        """In the main window the meeting's name and its Summary tab are in the heading over the view
        (meeting_header.py): drop this view's own name and its Summary button, which would repeat them.
        Returns the bar of what acts on the whole meeting (Undo, Process again, Check words, Copy or
        export), for the heading's row of tabs, where it saves the transcript a bar's height."""
        self._window_heading = True
        self._heading.hide()
        self._buttons["summary"].hide()
        bar = self._bars[0]
        self._bars = self._bars[1:]  # no longer this view's to fit (_fit_stack)
        bar.setObjectName("meeting_tools")
        bar.layout().setContentsMargins(0, 0, 0, 6)
        return bar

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
        self._teams_button.setVisible(teams_naming.available(self._db, self._transcript.meeting))
        self._teams_button.setEnabled(True)
        self.set_teams_note("")
        self.refresh()

    def set_teams_note(self, text: str, busy: bool = False) -> None:
        """What asking Teams for names found, under the button; `busy` while the answer is awaited."""
        self._teams_note.setText(text)
        self._teams_note.setVisible(bool(text))
        self._teams_button.setEnabled(not busy)

    def notice(self) -> str:
        """What the naming panel last said about the voices ("Priya's two voices were combined (14 lines).")."""
        return self._notice.text()

    def _say(self, text: str) -> None:
        self._notice.setText(text)
        self._notice.setVisible(bool(text))

    def stop_playback(self) -> None:
        """Stop a line or naming clip that is playing: the transcript is being left."""
        self._player.stop()

    def _clip_stopped(self) -> None:
        """The player stopped: the naming card that was playing offers Play clip again."""
        self._clip_playing = None
        self._show_clip_buttons()

    def _show_clip_buttons(self) -> None:
        for speaker_id, button in self._clip_buttons.items():
            button.setText("Stop clip" if speaker_id == self._clip_playing else "Play clip")

    def _named_order(self) -> dict[str, int]:
        """Each voice that has a name, by its place among them: the voice's colour, in the naming panel and its avatar."""
        named = [speaker for speaker in self._transcript.speakers if speaker.get("name")]
        return {speaker["id"]: i for i, speaker in enumerate(named)}

    def _speaker_colours(self) -> dict[str, QColor]:
        """A colour for each voice that has a name; a voice still to be named stays in the plain text colour."""
        order = self._named_order()
        return {
            speaker["id"]: theme.speaker_colour(order[speaker["id"]]) if speaker["id"] in order else theme.colour("ink")
            for speaker in self._transcript.speakers
        }

    def refresh(self) -> None:
        self._old_look = False  # drawn now in the look in use
        transcript = self._transcript
        if transcript is not self._shown:  # another transcript, or this one read again: nothing to undo in it yet
            self._shown = transcript
            self._undo.clear()
            self._typed_names.clear()
            self._say("")
        row = self.current_row()
        names = transcript.names()
        colours = self._speaker_colours()
        order = self._named_order()
        highlight = theme.colour("unsure_bg").name()  # the same yellow as the "Unsure words" badge
        suggested = theme.colour("info_bg").name()  # and the blue of a suggested correction's badge
        changes = theme.colour("muted").name() if self._buttons["changes"].isChecked() else None  # Show changes
        threshold = transcript.low_confidence_below()
        # One typeface at one size in every cell: names a little heavier, times with digits of one width.
        name_font = QFont(self._table.font())
        name_font.setWeight(QFont.Weight.Medium)
        time_font = theme.tabular(self._table.font())

        # The columns that fit their contents are sized once the cells are written (_fit_fixed_columns), not by Qt,
        # which would measure every line again each time a cell is written over.
        self._table.setRowCount(len(transcript.turns))
        for i, turn in enumerate(transcript.turns):
            flags = turn.get("flags", [])
            badges = check_badges(turn, names)
            cells = [hhmmss(turn["start"]), names[turn["speaker"]], "", "\n".join(text for text, _ in badges)]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                if column == TIME:
                    item.setFont(time_font)
                    item.setForeground(theme.colour("muted"))
                    item.setToolTip("Double-click to hear this line")
                    pressing = [colour for _, colour in badges if colour not in _FOR_INFORMATION]
                    if pressing:  # the stripe takes the colour of the most pressing flag
                        item.setData(STRIPE_ROLE, theme.colour(pressing[0]))
                elif column == SPEAKER:
                    # The name in the text colour: the voice's colour is in its avatar, not on its words.
                    item.setFont(name_font)
                    item.setForeground(theme.colour("ink"))
                    place = order.get(turn["speaker"])
                    item.setData(AVATAR_ROLE, theme.avatar_colour(place) if place is not None else None)
                    item.setToolTip("Double-click to change the speaker")
                elif column == TEXT:
                    item.setData(Qt.ItemDataRole.UserRole, turn_html(turn, threshold, highlight, suggested, changes))
                    item.setToolTip("Double-click to edit")
                else:
                    item.setData(BADGES_ROLE, badges)
                self._table.setItem(i, column, item)
            # A line whose speaker is in doubt, or with a suggested correction, carries its own answers,
            # so nobody hunts through a toolbar.
            old = self._table.cellWidget(i, TEXT)
            if old is not None:
                old.hide()  # Qt deletes it a moment later; until then it must not show through
            if SPEAKER_DOUBT in flags or turn.get("suggested_words") or turn.get("corrected_words"):
                self._table.setCellWidget(
                    i, TEXT, self._line_answers(
                        i, SPEAKER_DOUBT in flags, bool(turn.get("suggested_speaker")), turn.get("suggested_words") or [],
                        turn.get("corrected_words") or [],
                    )
                )
            else:
                self._table.removeCellWidget(i, TEXT)
        self._fit_fixed_columns()
        self._fit_columns()
        if 0 <= row < self._table.rowCount():
            self._table.selectRow(row)

        flagged = len(transcript.flagged())
        self._flag_count.setText(f"{flagged} flagged for checking")
        if self._flagbar.property("flagged") != bool(flagged):
            theme.restyle(self._flagbar, flagged=bool(flagged))  # yellow only while there is something to check
        self._summary.setText(
            f"{len(transcript.turns)} lines, {flagged} flagged for checking. "
            "Double-click a line's time to hear it, its speaker to change it, or its text to edit it (or press F2)."
        )
        self._draw_naming(names, colours)
        self._update_buttons()
        self._draw_checks()
        self.flags_changed.emit(flagged)
        # Longer names or times may need more width beside the naming panel, and the bars may wrap differently
        # with their buttons shown or hidden.
        self._arrange()

    def _line_answers(self, row: int, doubted: bool, suggested: bool, word_suggestions: list[dict],
                      corrected: list[dict] = ()) -> QWidget:
        """The answers to sit under a line's words: for a doubted speaker, Accept suggestion (when there is one)
        and Speaker is right; for each suggested correction, Use the new words or Keep the old ones; for each
        correction the word check made, Put back the old words."""
        answers = []
        if doubted:
            if suggested:
                answers.append(("Accept suggestion", self.accept_suggestion, "primary", ""))
            answers.append(("Speaker is right", self.keep_speaker, "plain", ""))
        for number, item in enumerate(word_suggestions):
            reason = item.get("reason") or ""
            answers.append((f"Use “{item['right']}”", lambda n=number: self.accept_word_suggestion(n), "primary", reason))
            answers.append((f"Keep “{item['wrong']}”", lambda n=number: self.keep_words(n), "plain", reason))
        for number, item in enumerate(corrected):
            reason = item.get("reason") or ""
            tip = f"Corrected from “{item['wrong']}”" + (f": {reason}" if reason else "")
            answers.append((f"Put back “{item['wrong']}”", lambda n=number: self.put_back_words(n), "plain", tip))
        buttons = []
        for text, action, kind, tip in answers:
            button = QPushButton(text)
            button.setProperty("small", "true")
            button.setProperty("kind", kind)
            if tip:
                button.setToolTip(plain_tip(tip))  # the AI service's words: never read as HTML
            button.clicked.connect(lambda _=False, run=action: self._answer(row, run))
            buttons.append(button)
        return _LineAnswers(buttons)

    def _answer(self, row: int, action) -> None:
        self.select_row(row)
        action()

    def _draw_naming(self, names: dict[str, str], colours: dict[str, QColor]) -> None:
        self._player.detach_trace()  # the cards, traces and all, are made afresh
        self._clip_traces = {}
        self._clip_buttons = {}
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
                automatic = QLabel(how_named(speaker))
                automatic.setProperty("role", "small")
                heading.addWidget(automatic)
            layout.addLayout(heading)
            if "same-person" in speaker.get("flags", []):
                warning = QLabel("Another voice in this meeting matched the same person. Check both.")
                warning.setProperty("role", "warn")
                warning.setWordWrap(True)
                layout.addWidget(warning)

            name_box = theme.DropDown()
            name_box.setEditable(True)
            name_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            name_box.setMinimumContentsLength(10)
            name_box.addItems(choices)
            name_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)  # Enter saves the name; it adds nothing to the list
            # A name typed and not saved yet stays in its box when the cards are made afresh.
            name_box.setCurrentText(self._typed_names.get(speaker["id"], speaker.get("name") or ""))
            name_box.lineEdit().setPlaceholderText("Type a name or pick one")
            name_box.setProperty("speaker", speaker["id"])
            name_box.lineEdit().setProperty("speaker", speaker["id"])
            name_box.editTextChanged.connect(self._name_typed)
            name_box.lineEdit().returnPressed.connect(self._name_entered)
            play = QPushButton("Stop clip" if speaker["id"] == self._clip_playing else "Play clip")
            play.setToolTip("Hear a few seconds of this voice; click again to stop")
            play.clicked.connect(lambda _=False, s=speaker: self.play_clip(s["id"]))
            self._clip_buttons[speaker["id"]] = play
            save = QPushButton("Confirm name" if confirmed_by_app else "Save name")
            save.setToolTip(CONFIRM_TIP if confirmed_by_app else SAVE_TIP)
            if confirmed_by_app:
                save.setProperty("kind", "primary")
            save.clicked.connect(lambda _=False, s=speaker, box=name_box: self.name_speaker(s["id"], box.currentText()))
            layout.addWidget(name_box)
            same = QPushButton("Same person as…")
            same.setToolTip("This voice and another one here are the same person: put all their lines under one speaker")
            same.setEnabled(bool(self._same_track_voices(speaker)))
            same.clicked.connect(lambda _=False, s=speaker: self.merge_speaker(s["id"]))
            controls = FlowLayout()
            controls.addWidget(play)
            controls.addWidget(save)
            controls.addWidget(same)
            layout.addLayout(controls)
            # The clip's sound as it plays, under the buttons so they stay put when it appears.
            trace = LevelTrace(_TRACE_COLOURS.get(speaker["track"], "wave_sys"), _TRACE_RANGE_DB, bars=TRACE_BARS)
            trace.setAccessibleName("Clip sound level")
            trace.hide()
            layout.addWidget(trace)
            self._clip_traces[speaker["id"]] = trace
            self._naming.addWidget(card)

    def _draw_checks(self) -> None:
        """Fill the To check card: the flagged lines from the selected one on, the selected one with its answers."""
        while self._checks.count():
            item = self._checks.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()  # a click on it may be what is drawing the card afresh: deleted afterwards
                widget.deleteLater()
        transcript = self._transcript
        flagged = transcript.flagged() if transcript is not None else []
        self._check_card.setVisible(bool(flagged))
        if not flagged:
            return
        self._check_count.setText(str(len(flagged)))
        row = self.current_row()
        start = next((place for place, i in enumerate(flagged) if i >= row), 0) if row >= 0 else 0
        start = max(min(start, len(flagged) - CHECKS_SHOWN), 0)  # a full card, even near the end
        shown = flagged[start:start + CHECKS_SHOWN]
        names = transcript.names()
        below = transcript.low_confidence_below()
        for i in shown:
            turn = transcript.turns[i]
            item = _CheckItem(i, self.select_row)
            item.setProperty("selected", i == row)
            layout = QVBoxLayout(item)
            layout.setContentsMargins(10, 8, 10, 8)
            layout.setSpacing(4)
            when = QLabel(f"{hhmmss(turn['start'])} · {names[turn['speaker']]}")
            when.setTextFormat(Qt.TextFormat.PlainText)  # a name may come from Teams: never read as rich text
            when.setProperty("role", "small")
            words = QLabel(excerpt(turn["text"]))
            words.setTextFormat(Qt.TextFormat.PlainText)
            words.setWordWrap(True)
            what = QLabel(check_summary(turn, names, below))
            what.setTextFormat(Qt.TextFormat.PlainText)
            what.setProperty("role", "warn")
            what.setWordWrap(True)
            for label in (when, words, what):
                label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)  # the click is the item's
                layout.addWidget(label)
            if i == row:
                answers = FlowLayout()
                for text, action, kind in (
                    ("Play", self.play_line, "plain"),
                    ("Edit", self.edit_text, "plain"),
                    *((("Looks right", self.words_look_right, "primary"),) if LOW_CONFIDENCE in turn.get("flags", []) else ()),
                ):
                    button = QPushButton(text)
                    button.setProperty("small", "true")
                    button.setProperty("kind", kind)
                    button.clicked.connect(lambda _=False, run=action: run())
                    answers.addWidget(button)
                layout.addLayout(answers)
            self._checks.addWidget(item)
        more = len(flagged) - len(shown)
        self._checks_more.setText(f"{more} more flagged. Next flagged goes through them all." if more else "")
        self._checks_more.setVisible(bool(more))

    def checks_shown(self) -> list[int]:
        """The lines the To check card lists now, in order: for the tests."""
        return [self._checks.itemAt(i).widget().row for i in range(self._checks.count())]

    def _selection_changed(self) -> None:
        self._update_buttons()
        self._draw_checks()

    def words_look_right(self) -> None:
        """The selected line's unsure words were heard and are right: its flag goes; Undo puts it back."""
        row = self.current_row()
        if self._transcript is None or not 0 <= row < len(self._transcript.turns):
            return
        if self._change(self._transcript.words_checked, row):
            self.refresh()

    def _name_typed(self, text: str) -> None:
        """Keep what is typed in a naming card until it is saved, so making the cards afresh does not lose it."""
        speaker_id = self.sender().property("speaker")
        speaker = next((s for s in self._transcript.speakers if s["id"] == speaker_id), None) if self._transcript else None
        if speaker is not None and text != (speaker.get("name") or ""):
            self._typed_names[speaker_id] = text
        else:
            self._typed_names.pop(speaker_id, None)

    def _name_entered(self) -> None:
        """Enter in a naming card's box saves its name, as Save name does."""
        box = self.sender()
        self.name_speaker(box.property("speaker"), box.text())

    def _update_buttons(self) -> None:
        transcript, row = self._transcript, self.current_row()
        has_row = transcript is not None and 0 <= row < len(transcript.turns)
        for key in ("play", "edit", "speaker", "delete"):
            self._buttons[key].setEnabled(has_row)
        self._buttons["undo"].setEnabled(transcript is not None and bool(self._undo))
        self._buttons["split"].setEnabled(has_row and len(transcript.turns[row]["text"].split()) > 1)
        for key in ("again", "summary", "export"):
            self._buttons[key].setEnabled(transcript is not None)
        self._buttons["summary"].setVisible(self._ai is not None and summary.is_on(self._db) and not self._window_heading)
        words = self._buttons["words"]
        words.setVisible(self._ai is not None and corrections.is_on(self._db))
        checking = transcript is not None and self._ai is not None and self._ai.busy(WORDS, str(transcript.folder))
        words.setText("Checking words…" if checking else "Check words")
        words.setEnabled(transcript is not None and not checking)
        any_suggestion = transcript is not None and any(t.get("suggested_speaker") for t in transcript.turns)
        self._buttons["accept_all"].setEnabled(any_suggestion)
        self._buttons["accept_words"].setVisible(transcript is not None and transcript.has_word_suggestions())
        self._buttons["next"].setEnabled(transcript is not None and bool(transcript.flagged()))
        changes = self._buttons["changes"]
        changes.setVisible(changes.isChecked() or (transcript is not None and any(map(has_changes, transcript.turns))))

    def _changes_toggled(self) -> None:
        """Show changes, pressed: draw the lines again with what was changed in them, or without."""
        if self._transcript is not None:
            self.refresh()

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
        row = self.current_row()
        if not 0 <= row < len(self._transcript.turns):
            return
        turn = self._transcript.turns[row]
        self._say_if_no_sound(turn["track"])
        self._player.play(self._transcript.track_file(turn["track"]), turn["start"], turn["end"])
        self._clip_stopped()  # a naming clip that was playing has given way to the line

    def _say_if_no_sound(self, track: str) -> None:
        """A meeting from the shared library has its sound fetched from the processing server once it is opened
        (app/library_meetings.py). Until it is here, nothing plays: say why. Nor does one whose recording was
        deleted after the time chosen in Settings."""
        if not self._transcript.track_file(track).is_file():
            if not self.sound_on_server:
                self._say("This meeting's recording is no longer kept, so it cannot be played. Its transcript is kept.")
                return
            self._say(
                "This meeting's recording is not on this computer yet. It is fetched from the processing server "
                "when the server can be reached; try again in a moment."
            )

    def play_clip(self, speaker_id: str) -> None:
        """Play a voice's naming clip; while it plays, its button stops it."""
        if self._clip_playing == speaker_id:
            self._player.stop()
            return
        speaker = self._transcript.speaker(speaker_id)
        self._say_if_no_sound(speaker["track"])
        clip = speaker["clip"]
        trace = self._clip_traces.get(speaker_id)
        for other in self._clip_traces.values():
            other.setVisible(other is trace)  # only the clip playing now shows its sound
        self._player.play(self._transcript.track_file(speaker["track"]), clip["start"], clip["end"], trace)
        self._clip_playing = speaker_id
        self._show_clip_buttons()

    # Changing the transcript, and Undo

    def _change(self, change, *args):
        """Make one change to the transcript (each saves the file), so that Undo can take it back.

        If the file cannot be saved (another program has it open, say), the user is told and the transcript
        is shown as the file still has it. Returns what the change returns, or None when it was not saved.
        Undo takes back the transcript only: a voice saved under a name stays saved.
        """
        transcript = self._transcript
        before = json.loads(json.dumps(transcript.data))  # a copy all the way down
        try:
            result = change(*args)
        except OSError as error:
            self._not_saved(error, before)
            return None
        if transcript.data != before:
            self._undo.append(before)
            del self._undo[:-UNDO_STEPS]
        return result

    def _not_saved(self, error: OSError, before: dict) -> None:
        """A change could not be saved: say so, and show the transcript as its file has it."""
        QMessageBox.warning(self, "Not saved", f"Could not save the change: {error}")
        try:
            self._transcript.data = MeetingTranscript(self._transcript.folder).data
        except (OSError, ValueError):
            self._transcript.data = before  # the file cannot be read either: as it was before the change
        self.refresh()

    def undo(self) -> None:
        """Take back the last change to the transcript, and save it as it was."""
        if self._transcript is None or not self._undo:
            return
        self._player.stop()
        row = self.current_row()
        now, self._transcript.data = self._transcript.data, self._undo.pop()
        try:
            self._transcript.save()
        except OSError as error:
            self._undo.append(self._transcript.data)
            self._transcript.data = now
            QMessageBox.warning(self, "Not saved", f"Could not undo the change: {error}")
            return
        self._say("")
        self.refresh()
        if self._transcript.turns:
            self.select_row(min(max(row, 0), len(self._transcript.turns) - 1))

    # Review tools

    def edit_text(self) -> None:
        """Change the selected line's words. Leaving it empty offers to delete the line instead."""
        row = self.current_row()
        if self._transcript is None or not 0 <= row < len(self._transcript.turns):
            return
        turn = self._transcript.turns[row]
        text, ok = QInputDialog.getMultiLineText(self, "Edit line", "What was said:", turn["text"])
        if not ok:
            return
        if not text.split():
            answer = QMessageBox.question(
                self, "Edit line", "A line cannot be left empty, so its words were not changed. Delete the line instead?", _YES_NO, _NO
            )
            if answer == _YES:
                self.delete_line()
            return
        before = [dict(word) for word in turn.get("words") or []]
        self._change(self._transcript.set_text, row, text)
        made = []
        turns = self._transcript.turns
        if row < len(turns) and turns[row]["text"] == " ".join(text.split()):  # saved, not put back as the file has it
            # A word changed for another is remembered (app/learned_words.py); changed the same way often
            # enough, it becomes a vocabulary rule, and the person is told.
            made = learned_words.note_edit(self._db, self._transcript.folder.name, before, text, turns)
        self.refresh()
        if made:
            self._say(learned_words.rules_text(made))

    def change_speaker(self) -> None:
        row = self.current_row()
        turn = self._transcript.turns[row]
        # Only voices from the same track: a remote voice cannot be on the room microphone. Two voices of one
        # name are told apart in the list, and the one picked is found by its place, never by its name.
        ids = [s["id"] for s in self._transcript.speakers if s["track"] == turn["track"]]
        labels = self._transcript.labels(ids) + [NEW_SPEAKER]
        current = ids.index(turn["speaker"]) if turn["speaker"] in ids else 0
        choice, ok = QInputDialog.getItem(self, "Change speaker", "Who said this line?", labels, current, False)
        if not ok or choice not in labels:
            return
        if labels.index(choice) == len(ids):
            self._change(self._transcript.add_speaker, row)
        else:
            self._change(self._transcript.set_speaker, row, ids[labels.index(choice)])
        self.refresh()

    def split_line(self) -> None:
        """Cut the selected line in two at the word picked, then select the second part."""
        row = self.current_row()
        dialog = SplitDialog(self._transcript.turns[row]["text"], self)
        if not dialog.exec():
            return
        self._player.stop()
        lines = len(self._transcript.turns)
        self._change(self._transcript.split, row, dialog.at)
        self.refresh()
        if len(self._transcript.turns) > lines:  # not when it could not be saved
            self.select_row(row + 1)

    def merge_speaker(self, speaker_id: str) -> None:
        """This voice and another are the same person: put every line of it under the one picked."""
        transcript = self._transcript
        names = transcript.names()
        speaker = transcript.speaker(speaker_id)
        ids = self._same_track_voices(speaker)
        if not ids:
            return
        labels = transcript.labels(ids)
        # The label stays fixed words: a name can come from Teams, and a dialog's label may read it as rich text.
        choice, ok = QInputDialog.getItem(
            self, f"Same person as {names[speaker_id]}",
            "Pick the voice that is the same person as this one. All their lines go under one speaker.",
            labels, 0, False,
        )
        if not ok or choice not in labels:
            return
        self._player.stop()
        kept = self._change(transcript.merge_speakers, speaker_id, ids[labels.index(choice)], self._db, self._meeting_id)
        self.refresh()
        self._say_combined(kept)

    def _say_combined(self, kept: str | None) -> None:
        """Say that two voices are now one, and how many lines it has."""
        if not kept:
            return
        lines = sum(turn["speaker"] == kept for turn in self._transcript.turns)
        name = self._transcript.names().get(kept, "")
        self._say(f"{name}'s two voices were combined ({lines} line{'' if lines == 1 else 's'}). Undo takes it back.")

    def _same_track_voices(self, speaker: dict) -> list[str]:
        """The other voices with lines on the same track: those this one can be merged with."""
        spoken = {turn["speaker"] for turn in self._transcript.turns}
        return [s["id"] for s in self._transcript.speakers
                if s["id"] != speaker["id"] and s["track"] == speaker["track"] and s["id"] in spoken]

    def delete_line(self) -> None:
        row = self.current_row()
        if not 0 <= row < len(self._transcript.turns):
            return
        self._player.stop()
        self._change(self._transcript.delete, row)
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
        if self._change(self._transcript.accept_suggestion, self.current_row()):
            self.refresh()

    def keep_speaker(self) -> None:
        self._change(self._transcript.keep_speaker, self.current_row())
        self.refresh()

    def accept_all_suggestions(self) -> None:
        if self._change(self._transcript.accept_all_suggestions):
            self.refresh()

    def name_speaker(self, speaker_id: str, name: str) -> None:
        """Give a voice a name. When the app had put the same name on another voice by itself, the user is asked
        whether the two are one person: Yes makes them one voice; No takes the app's name off the other."""
        name = name.strip()
        if not name:
            return
        transcript = self._transcript
        guess = transcript.same_name_guess(speaker_id, name, self._db)
        same = False
        if guess is not None:
            answer = QMessageBox.question(
                self,
                "Same person?",
                f"{guess.get('name') or name}'s name is also on another voice that Afterword named by itself. "
                "Are they the same person?\n\nSame person puts all their lines under one voice. Not the same gives the name to this "
                "voice only, and takes it off the other one.",
                _YES_NO | _CANCEL,
                _CANCEL,
            )
            if answer not in (_YES, _NO):
                return
            same = answer == _YES
        merged = self._change(transcript.name_speaker, speaker_id, name, self._db, self._meeting_id, same)
        self._typed_names.pop(speaker_id, None)
        if merged:
            self._player.stop()
        self.refresh()
        self._say_combined(merged)

    def export_dialog(self) -> ExportDialog:
        """The transcript as it is now, with its corrections, ready to copy or save."""
        return ExportDialog(self._transcript, self._db, self._title.text(), self)

    def export(self) -> None:
        dialog = self.export_dialog()
        dialog.exec()
        dialog.deleteLater()  # it holds the transcript's text; each Copy or export makes a new one

    def summary_dialog(self) -> SummaryDialog:
        """The AI service's summary of the transcript, with Summarise again and Edit prompt."""
        return SummaryDialog(self._transcript, self._db, self._ai, self._title.text(), self)

    def show_summary(self) -> None:
        dialog = self.summary_dialog()
        dialog.exec()
        dialog.deleteLater()  # its rich text must not wait for the app to close to go

    # Suggested corrections to words (app/corrections.py)

    def check_words(self) -> None:
        """Ask the AI service for corrections; they are made, and marked on their lines, when the answer comes."""
        if not self._ai.ready():
            answer = QMessageBox.information(
                self, "Check words", "The AI service is off or not set up. Switch it on, and choose a service and add its key, under Settings.",
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Open,
            )
            if answer == QMessageBox.StandardButton.Open:
                self.settings_requested.emit()
            return
        folder = str(self._transcript.folder)
        self._asked_words = folder
        self._ai.request(WORDS, folder)
        self._update_buttons()

    def accept_word_suggestion(self, number: int) -> None:
        if self._change(self._transcript.accept_word_suggestion, self.current_row(), number) is False:
            QMessageBox.information(self, "Correction", "The words this correction was for are no longer in the line, so it was dropped.")
        self.refresh()

    def keep_words(self, number: int) -> None:
        self._change(self._transcript.keep_words, self.current_row(), number)
        self.refresh()

    def accept_all_word_suggestions(self) -> None:
        self._change(self._transcript.accept_all_word_suggestions)
        self.refresh()

    def put_back_words(self, number: int) -> None:
        """Undo a correction the word check made on the selected line."""
        made = self._transcript.word_corrections(self.current_row())
        correction = dict(made[number]) if 0 <= number < len(made) else None
        done = self._change(self._transcript.put_back_words, self.current_row(), number)
        if done is True and correction is not None:
            # Wrong here, so it no longer counts towards a vocabulary rule (app/learned_words.py).
            learned_words.note_put_back(self._db, self._transcript.folder.name, correction)
        if done is False:
            QMessageBox.information(self, "Correction", "These words have been changed since, so there was nothing to put back. The mark is gone.")
        self.refresh()

    def _showing(self, folder: str) -> bool:
        return self._transcript is not None and str(self._transcript.folder) == folder

    def _ai_changed(self, kind: str, folder: str, *_) -> None:
        if kind == WORDS and self._showing(folder):
            self._update_buttons()

    def _ai_finished(self, kind: str, folder: str, ok: bool, message: str) -> None:
        if kind != WORDS:
            return
        asked = self._asked_words == folder  # the user is waiting to hear how it went
        if asked:
            self._asked_words = None
        if self._showing(folder):
            if ok:
                # The suggestions were written to the file; read it again, keeping the line in view.
                row = self.current_row()
                self._transcript = MeetingTranscript(Path(folder))
                self.refresh()
                if 0 <= row < self._table.rowCount():
                    self.select_row(row)
            else:
                self._update_buttons()
        if asked:
            if ok:
                found = not message.startswith("0 ")
                text = (
                    f"{message} The corrected words are underlined, with a green mark beside the line. "
                    "Put back undoes one." if found else "No words needed correcting."
                )
                QMessageBox.information(self, "Check words", text)
            else:
                QMessageBox.warning(self, "Check words", message)
