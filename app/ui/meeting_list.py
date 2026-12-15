"""The sidebar's list of meetings: what each row says, the groups it falls into, the search, and the
calendar that picks a day, a week or a month to show.

A row is the meeting's subject when the calendar invite gave one, otherwise its date and time;
under it, the rest (when, what kind of meeting, how long). The meetings are grouped as Outlook
groups mail: this week, last week, earlier this month, then one group a month. The newest groups
start open and the older ones folded, so a long list stays short until it is searched.

What a row shows comes from the meeting's meeting.json, read once and kept until the file changes.
"""

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QContextMenuEvent, QFont, QGuiApplication, QPainter, QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.store.db import Meeting
from app.store.paths import MEETING_JSON

from . import theme
from .widgets import FlowLayout

UNDATED = "Undated"
# Groups open from the newest until this many meetings are showing; the older ones start folded.
OPEN_UP_TO = 10

DateRange = tuple[date, date]  # the first and the last day, both included


def today() -> date:
    """A function of its own, so tests can say what day it is."""
    return date.today()


@dataclass(frozen=True)
class MeetingInfo:
    """What the row shows beyond the database's row: from meeting.json."""

    subject: str = ""
    duration: float | None = None  # seconds
    attendees: tuple[str, ...] = ()


_cache: dict[str, tuple[int, MeetingInfo]] = {}


def meeting_info(folder: str) -> MeetingInfo:
    """The meeting's subject, length and attendees, read from its meeting.json; empty when it has none."""
    path = Path(folder) / MEETING_JSON
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return MeetingInfo()
    kept = _cache.get(folder)
    if kept and kept[0] == stamp:
        return kept[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    calendar = data.get("calendar") if isinstance(data.get("calendar"), dict) else {}
    subject = calendar.get("subject") if isinstance(calendar.get("subject"), str) else ""
    duration = data.get("duration")
    names = data.get("attendee_names") if isinstance(data.get("attendee_names"), list) else []
    info = MeetingInfo(
        " ".join(subject.split()),  # an invite's subject can hold line breaks and runs of spaces
        float(duration) if isinstance(duration, (int, float)) and duration > 0 else None,
        tuple(name.strip() for name in names if isinstance(name, str) and name.strip()),
    )
    _cache[folder] = (stamp, info)
    return info


def started(meeting: Meeting) -> datetime | None:
    """When the meeting began, at the clock time it was recorded at, or None."""
    try:
        return datetime.fromisoformat(meeting.started_at)
    except (TypeError, ValueError):
        return None


def short_length(seconds: float | None) -> str:
    """A recording's length for the list: "52 min", "1 h 5 min"; "" when not known."""
    if not seconds:
        return ""
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under 1 min"
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def row_text(meeting: Meeting, info: MeetingInfo, kind: str, fallback: str) -> tuple[str, str]:
    """The row's two lines: (the subject, or the date and time; then the rest).

    `kind` is the kind of meeting in words ("Board room"); `fallback` is what to show for a meeting
    with no date (its folder's name). The year is left out: the group heading says it."""
    when = started(meeting)
    time = f"{when:%a %d %b, %H:%M}" if when else fallback
    length = short_length(info.duration)
    if info.subject:
        return info.subject, " · ".join(part for part in (time, length) if part)
    return time, " · ".join(part for part in (kind, length) if part)


def week_start(day: date) -> date:
    """The Monday of the week the day is in."""
    return day - timedelta(days=day.weekday())


def group_of(meeting: Meeting, now: date) -> str:
    """The heading of the group the meeting falls into, as of the day `now`."""
    when = started(meeting)
    if when is None:
        return UNDATED
    day = when.date()
    this_week = week_start(now)
    if day >= this_week:
        return "This week"  # later days too, should the clock have been wrong
    if day >= this_week - timedelta(days=7):
        return "Last week"
    if (day.year, day.month) == (now.year, now.month):
        return f"Earlier in {now:%B}"
    return f"{day:%B %Y}"


def search_text(meeting: Meeting, info: MeetingInfo, kind: str, status_text: str) -> str:
    """Everything a search looks through for one meeting, in lower case."""
    when = started(meeting)
    parts = [info.subject, kind, status_text, *info.attendees]
    if when:
        parts.append(f"{when:%A %a %d %B %b %Y %H:%M}")
        parts.append(str(when.day))  # "1 Dec" as well as "01 Dec"
    return " ".join(parts).lower()


def matches(query: str, text: str) -> bool:
    """Whether every word of the search is in the meeting's text."""
    return all(word in text for word in query.lower().split())


def in_range(meeting: Meeting, chosen: DateRange | None) -> bool:
    if chosen is None:
        return True
    when = started(meeting)
    return when is not None and chosen[0] <= when.date() <= chosen[1]


def week_of(day: date) -> DateRange:
    start = week_start(day)
    return start, start + timedelta(days=6)


def month_of(year: int, month: int) -> DateRange:
    first = date(year, month, 1)
    following = date(year + month // 12, month % 12 + 1, 1)
    return first, following - timedelta(days=1)


def range_words(chosen: DateRange) -> str:
    """The dates shown, in words, for the button that clears them."""
    first, last = chosen
    if first == last:
        return f"{first:%a %d %b %Y}"
    if (first, last) == month_of(first.year, first.month):
        return f"{first:%B %Y}"
    if (first, last) == week_of(first):
        return f"Week of {first.day} {first:%b %Y}"
    return f"{first:%d %b} to {last:%d %b %Y}"


def short_range(chosen: DateRange, now: date) -> str:
    """The dates shown, briefly, for the bar over the list: "Fri 11 Dec", "7 – 13 Dec", "30 Nov – 6 Dec",
    "December". The year is given only when it is not this one."""
    first, last = chosen
    year = "" if first.year == last.year == now.year else f" {last.year}"
    if first == last:
        return f"{first:%a} {first.day} {first:%b}{year}"
    if (first, last) == month_of(first.year, first.month):
        return f"{first:%B}{year}"
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day} – {last.day} {last:%b}{year}"
    return f"{first.day} {first:%b} – {last.day} {last:%b}{year}"


def span_of(chosen: DateRange | None) -> str:
    """What the dates shown amount to: "day", "week", "month", or "days" for anything else. With none
    picked the list moves by the week."""
    if chosen is None:
        return "week"
    first, last = chosen
    if first == last:
        return "day"
    if chosen == month_of(first.year, first.month):
        return "month"
    return "week" if chosen == week_of(first) else "days"


def stepped(chosen: DateRange | None, direction: int, now: date) -> DateRange:
    """The dates one step earlier (direction -1) or later (+1): the day, week or month before or after,
    or as many days again. With none picked, either way starts at this week."""
    if chosen is None:
        return week_of(now)
    first, last = chosen
    if span_of(chosen) == "month":
        months = first.year * 12 + first.month - 1 + direction
        return month_of(months // 12, months % 12 + 1)
    by = timedelta(days=direction * ((last - first).days + 1))
    return first + by, last + by


def around_today(chosen: DateRange | None, now: date) -> DateRange:
    """Today, keeping the span shown: today for a day, this month for a month, otherwise this week."""
    span = span_of(chosen)
    if span == "day":
        return now, now
    return month_of(now.year, now.month) if span == "month" else week_of(now)


class MeetingCalendar(QCalendarWidget):
    """A month at a time, weeks starting on Monday, with a dot under each day that has a meeting.
    Today is a filled circle; the days being shown in the list are washed in the accent's pale blue."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("meeting_calendar")
        self.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.setGridVisible(False)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.setHorizontalHeaderFormat(QCalendarWidget.HorizontalHeaderFormat.SingleLetterDayNames)
        self.days: set[date] = set()  # days with at least one meeting
        self.shown: DateRange | None = None  # the days the list shows, if a range is chosen
        self.restyle()

    def restyle(self) -> None:
        heading = QTextCharFormat()
        heading.setForeground(theme.colour("muted"))
        heading.setBackground(theme.colour("panel"))
        heading.setFontWeight(QFont.Weight.DemiBold)
        self.setHeaderTextFormat(heading)
        for weekday in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):  # not red: the app's flags are red
            plain = QTextCharFormat()
            plain.setForeground(theme.colour("ink"))
            self.setWeekdayTextFormat(weekday, plain)
        for name, glyph in (("qt_calendar_prevmonth", "back"), ("qt_calendar_nextmonth", "next")):
            button = self.findChild(QToolButton, name)
            if button is not None:
                button.setIcon(theme.icon(glyph, "ink_2"))
                button.setToolTip("Previous month" if glyph == "back" else "Next month")
        self.updateCells()

    def set_days(self, days: set[date], shown: DateRange | None) -> None:
        self.days, self.shown = days, shown
        self.updateCells()

    def paintCell(self, painter: QPainter, rect, qdate: QDate) -> None:
        day = qdate.toPython()
        is_today = day == today()
        has_meeting = day in self.days
        in_month = qdate.month() == self.monthShown()
        chosen = self.shown is not None and self.shown[0] <= day <= self.shown[1]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(rect, theme.colour("panel"))
        cell = QRectF(rect).adjusted(2, 1, -2, -1)
        if chosen:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("accent_soft"))
            painter.drawRoundedRect(cell, 6, 6)
        if is_today:
            size = min(cell.width(), cell.height()) - 2
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("accent"))
            painter.drawEllipse(QRectF(cell.center().x() - size / 2, cell.center().y() - size / 2, size, size))
        if is_today:
            ink = theme.colour("on_accent")
        elif not in_month:
            ink = theme.colour("faint")
        elif chosen:
            ink = theme.colour("accent_ink")
        else:
            ink = theme.colour("ink")
        font = QFont(self.font())
        if has_meeting or is_today:
            font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(ink)
        text_box = QRectF(cell.left(), cell.top(), cell.width(), cell.height() - 4)
        painter.drawText(text_box, Qt.AlignmentFlag.AlignCenter, str(qdate.day()))
        if has_meeting:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink if is_today else theme.colour("accent" if in_month else "faint"))
            painter.drawEllipse(QPointF(cell.center().x(), cell.bottom() - 4), 2, 2)
        painter.restore()


class DatePicker(QWidget):
    """The month calendar with its buttons under it: pick a day, this week or the month on show, or
    show all. `picked` carries the range chosen, or None to show every meeting."""

    picked = Signal(object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.calendar = MeetingCalendar()
        self.calendar.setMinimumSize(230, 210)
        self.calendar.clicked.connect(self._day)
        self.calendar.activated.connect(self._day)  # Enter on a day
        self.calendar.currentPageChanged.connect(self._name_month)
        self.week = QPushButton("This week")
        self.week.clicked.connect(self._this_week)
        self.month = QPushButton()
        self.month.clicked.connect(self._month_shown)
        self.clear = QPushButton("Show all")
        self.clear.clicked.connect(self._show_all)
        row = QWidget()
        buttons = FlowLayout(row, spacing=6)  # they wrap onto a second line where the column is narrow
        for button in (self.week, self.month, self.clear):
            button.setProperty("small", "true")
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.calendar)
        layout.addWidget(row)
        self._name_month()

    def _day(self, qdate: QDate) -> None:
        self.picked.emit((qdate.toPython(), qdate.toPython()))

    def _this_week(self) -> None:
        self.picked.emit(week_of(today()))

    def _month_shown(self) -> None:
        self.picked.emit(month_of(self.calendar.yearShown(), self.calendar.monthShown()))

    def _show_all(self) -> None:
        self.picked.emit(None)

    def _name_month(self, *_) -> None:
        self.month.setText(f"{date(self.calendar.yearShown(), self.calendar.monthShown(), 1):%B}")
        self.month.setToolTip("Show this whole month")

    def show_days(self, days: set[date], shown: DateRange | None, turn_page: bool = True) -> None:
        """Mark the days with meetings and the days shown; with `turn_page`, go to the month they start in."""
        self.calendar.set_days(days, shown)
        if turn_page:
            first = shown[0] if shown else today()
            self.calendar.setSelectedDate(QDate(first))
            self.calendar.setCurrentPage(first.year, first.month)
        self._name_month()


class DatePopup(QFrame):
    """The date picker in a window of its own, opened under the calendar button when the window is
    too narrow for the calendar pane. It closes once something is picked."""

    picked = Signal(object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        # A see-through window round a panel with rounded corners, as the drop-downs' lists are.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setObjectName("date_popup_window")
        panel = QFrame()
        panel.setObjectName("date_popup")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(panel)
        self.picker = DatePicker()
        self.picker.picked.connect(self._pick)
        self.calendar, self.week, self.month, self.clear = self.picker.calendar, self.picker.week, self.picker.month, self.picker.clear
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(self.picker)

    def _pick(self, chosen: DateRange | None) -> None:
        self.hide()
        self.picked.emit(chosen)

    def open_under(self, button: QWidget, days: set[date], shown: DateRange | None) -> None:
        """Open below `button`, lined up with its right edge and kept on the screen."""
        self.calendar.restyle()
        self.picker.show_days(days, shown)
        self.adjustSize()
        corner = button.mapToGlobal(QPoint(button.width(), button.height() + 4))
        x, y = corner.x() - self.width(), corner.y()
        screen = QGuiApplication.screenAt(corner) or QGuiApplication.primaryScreen()
        if screen is not None:
            room = screen.availableGeometry()
            x = max(room.left(), min(x, room.right() - self.width()))
            if y + self.height() > room.bottom():
                y = button.mapToGlobal(QPoint(0, 0)).y() - self.height() - 4
        self.move(x, y)
        self.show()
        self.calendar.setFocus()


class CalendarPane(QFrame):
    """The column left of the meetings in a wide window, as Outlook has: the month calendar always in
    view, then which meetings to show by kind, and a switch for only those still needing something.

    `picked` carries a date range (or None) as DatePicker's does; `filters_changed` says the boxes changed."""

    picked = Signal(object)
    filters_changed = Signal()

    WIDTH = 264

    def __init__(self, kinds: dict[str, str], parent: QWidget | None = None):
        """`kinds`: each kind of meeting's key and its name in words ("board-room": "Board room")."""
        super().__init__(parent)
        self.setObjectName("calendar_pane")
        self.setFixedWidth(self.WIDTH)
        self.picker = DatePicker()
        self.picker.picked.connect(self.picked)
        self.kinds: dict[str, QCheckBox] = {}
        show = QLabel("SHOW")
        show.setProperty("role", "caption")
        show.setFont(theme.spaced_capitals(show.font()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(self.picker)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        layout.addSpacing(4)
        layout.addWidget(rule)
        layout.addSpacing(4)
        layout.addWidget(show)
        for key, words in kinds.items():
            box = QCheckBox(words)
            box.setChecked(True)
            box.toggled.connect(self._changed)
            self.kinds[key] = box
            layout.addWidget(box)
        self.attention = QCheckBox("Only those needing attention")
        self.attention.setToolTip("Meetings not processed yet, waiting, being processed or that failed")
        self.attention.toggled.connect(self._changed)
        layout.addWidget(self.attention)
        layout.addStretch(1)

    def _changed(self, *_) -> None:
        self.filters_changed.emit()

    def hidden_kinds(self) -> set[str]:
        return {key for key, box in self.kinds.items() if not box.isChecked()}

    def attention_only(self) -> bool:
        return self.attention.isChecked()

    def filtering(self) -> bool:
        return bool(self.hidden_kinds()) or self.attention_only()

    def clear_filters(self) -> None:
        """Show every kind of meeting again, not only those needing attention: one filters_changed for it all."""
        for box in (*self.kinds.values(), self.attention):
            box.blockSignals(True)
        try:
            for box in self.kinds.values():
                box.setChecked(True)
            self.attention.setChecked(False)
        finally:
            for box in (*self.kinds.values(), self.attention):
                box.blockSignals(False)
        self.filters_changed.emit()


class MeetingList(QListWidget):
    """The list itself. As QListWidget, and it says when the keyboard moved to another row
    (`moved_by_keys`), so the window can show that meeting as a click would, and asks for a meeting's
    menu with the right mouse button, the Menu key or Shift+F10 (`menu_asked`: the row, and where to open
    it on the screen; no position when asked from the keyboard, so it opens by the row's "⋯" button)."""

    moved_by_keys = Signal()
    menu_asked = Signal(int, object)

    def keyPressEvent(self, event) -> None:
        before = self.currentRow()
        super().keyPressEvent(event)
        if self.currentRow() not in (before, -1):
            self.moved_by_keys.emit()

    def contextMenuEvent(self, event) -> None:
        if event.reason() == QContextMenuEvent.Reason.Mouse:
            item = self.itemAt(event.pos())
            where = event.globalPos()
        else:
            item, where = self.currentItem(), None
        if item is not None:
            self.menu_asked.emit(self.row(item), where)
        event.accept()
