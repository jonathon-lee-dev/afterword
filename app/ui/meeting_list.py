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

from PySide6.QtCore import QDate, QPoint, QRectF, Qt, Signal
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


def row_text(meeting: Meeting, info: MeetingInfo, kind: str, fallback: str) -> tuple[str, str, str]:
    """What a row says, as Outlook's mail list does: (the first line, what goes at its right, the second line).

    With a subject: the subject, the day, then the time and length. Without: the day, the time, then the
    kind and length. `kind` is the kind of meeting in words ("Board room"); `fallback` is what to show for
    a meeting with no date (its folder's name). The year is left out: the group heading says it."""
    when = started(meeting)
    length = short_length(info.duration)
    if when is None:
        return info.subject or fallback, "", " · ".join(part for part in (kind, length) if part)
    day, time = f"{when:%a %d %b}", f"{when:%H:%M}"
    if info.subject:
        return info.subject, day, " · ".join(part for part in (time, length) if part)
    return day, time, " · ".join(part for part in (kind, length) if part)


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
    """A month at a time, weeks starting on Monday, with each day that has a meeting in bold, as Outlook's
    small calendar has. Today is a filled circle; the days being shown in the list are washed in the
    accent's pale blue. The month's name is at the left and both arrows at the right.

    `surface` is the colour name of what it sits on: the calendar column's grey, or a pop-up's panel."""

    def __init__(self, parent: QWidget | None = None, surface: str = "panel"):
        super().__init__(parent)
        self.setObjectName("meeting_calendar")
        self.setProperty("surface", surface)
        self.surface = surface
        self.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.setGridVisible(False)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.setHorizontalHeaderFormat(QCalendarWidget.HorizontalHeaderFormat.SingleLetterDayNames)
        self.days: set[date] = set()  # days with at least one meeting
        self.shown: DateRange | None = None  # the days the list shows, if a range is chosen
        self._arrows_to_the_right()
        self.restyle()

    def _arrows_to_the_right(self) -> None:
        """Qt puts the arrows at either end with the month between them; Outlook has the month at the left
        and the two arrows together at the right."""
        bar = self.findChild(QWidget, "qt_calendar_navigationbar")
        layout = bar.layout() if bar is not None else None
        back = self.findChild(QToolButton, "qt_calendar_prevmonth")
        ahead = self.findChild(QToolButton, "qt_calendar_nextmonth")
        if layout is None or back is None or ahead is None:
            return
        layout.removeWidget(back)
        layout.removeWidget(ahead)
        if layout.count() and layout.itemAt(0).spacerItem() is not None:
            layout.takeAt(0)  # the stretch that centred the month
        layout.addWidget(back)
        layout.addWidget(ahead)

    def restyle(self) -> None:
        heading = QTextCharFormat()
        heading.setForeground(theme.colour("muted"))
        heading.setBackground(theme.colour(self.surface))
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
        painter.fillRect(rect, theme.colour(self.surface))
        cell = QRectF(rect).adjusted(2, 1, -2, -1)
        if chosen:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("accent_soft"))
            painter.drawRoundedRect(cell, 4, 4)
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
        elif has_meeting:
            ink = theme.colour("ink")
        else:
            ink = theme.colour("ink_2")  # a day with nothing: a shade quieter, so the bold days stand out
        font = QFont(self.font())
        font.setWeight(QFont.Weight.Bold if has_meeting or is_today else QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(ink)
        painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, str(qdate.day()))
        painter.restore()


class ViewRow(QPushButton):
    """A row of the calendar column, as in Outlook's list of folders: a name, how many meetings it holds at
    the right, and while it is what the list shows, a pale blue wash with a short bar at its left edge."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("navrow", "true")
        self.current = False
        self._name, self._count = QLabel(text), QLabel()
        self._count.setObjectName("count")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 10, 0)
        row.setSpacing(8)
        for label, stretch in ((self._name, 1), (self._count, 0)):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)  # the click is the row's
            row.addWidget(label, stretch)
        self._number: int | None = None
        self._name_it()

    def setText(self, text: str) -> None:  # noqa: N802: the name QPushButton gives it
        self._name.setText(text)
        self._name_it()

    def text(self) -> str:
        return self._name.text()

    def count(self) -> int | None:
        return self._number

    def set_count(self, number: int | None) -> None:
        self._number = number
        self._count.setText("" if number is None else str(number))
        self._name_it()

    def _name_it(self) -> None:
        number = self._number
        self.setAccessibleName(self.text() if number is None else f"{self.text()}, {number} meeting{'' if number == 1 else 's'}")

    def set_current(self, on: bool) -> None:
        if on == self.current:
            return
        self.current = on
        font = QFont(self._name.font())
        font.setWeight(QFont.Weight.DemiBold if on else QFont.Weight.Normal)
        self._name.setFont(font)
        theme.restyle(self, current="true" if on else "false")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.current:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("accent"))
            tall = round(self.height() * 0.45)
            painter.drawRoundedRect(QRectF(0, (self.height() - tall) / 2, 3, tall), 1.5, 1.5)
            painter.end()


class DatePicker(QWidget):
    """The month calendar with its choices under it: pick a day, this week or the month on show, or show
    all. `picked` carries the range chosen, or None to show every meeting.

    With `rows`, as in the calendar column, the choices are rows down the column with how many meetings
    each holds, and the one shown is marked; otherwise, in the pop-up, they are small buttons side by side."""

    picked = Signal(object)

    def __init__(self, parent: QWidget | None = None, rows: bool = False):
        super().__init__(parent)
        self.rows = rows
        self.calendar = MeetingCalendar(surface="pane" if rows else "panel")
        self.calendar.setMinimumSize(214, 196)
        self.calendar.clicked.connect(self._day)
        self.calendar.activated.connect(self._day)  # Enter on a day
        self.calendar.currentPageChanged.connect(self._name_month)
        self.from_row = False  # whether the last pick came from one of the choices, not a day on the calendar
        self.nothing_current = False  # set while something else is what the list shows (Needs attention)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.calendar)
        if rows:
            self.week, self.month, self.clear = ViewRow("This week"), ViewRow(), ViewRow("All meetings")
            rule = QFrame()
            rule.setObjectName("rule")
            rule.setFixedHeight(1)
            layout.addWidget(rule)
            self.rows_layout = QVBoxLayout()
            self.rows_layout.setSpacing(2)
            for button in (self.week, self.month, self.clear):
                self.rows_layout.addWidget(button)
            layout.addLayout(self.rows_layout)
        else:
            self.week, self.month, self.clear = QPushButton("This week"), QPushButton(), QPushButton("Show all")
            row = QWidget()
            buttons = FlowLayout(row, spacing=6)  # they wrap onto a second line where the pop-up is narrow
            for button in (self.week, self.month, self.clear):
                button.setProperty("small", "true")
                buttons.addWidget(button)
            layout.addWidget(row)
        self.week.clicked.connect(self._this_week)
        self.month.clicked.connect(self._month_shown)
        self.clear.clicked.connect(self._show_all)
        self.week.setToolTip("Show this week's meetings")
        self.clear.setToolTip("Show every meeting")
        self._name_month()

    def _emit(self, chosen: DateRange | None, from_row: bool) -> None:
        self.from_row = from_row
        self.picked.emit(chosen)

    def _day(self, qdate: QDate) -> None:
        self._emit((qdate.toPython(), qdate.toPython()), False)

    def _this_week(self) -> None:
        self._emit(week_of(today()), True)

    def _month_shown(self) -> None:
        self._emit(month_of(self.calendar.yearShown(), self.calendar.monthShown()), True)

    def _show_all(self) -> None:
        self._emit(None, True)

    def _name_month(self, *_) -> None:
        self.month.setText(f"{date(self.calendar.yearShown(), self.calendar.monthShown(), 1):%B}")
        self.month.setToolTip("Show this whole month")
        self.mark_current()

    def mark_current(self) -> None:
        """In the column, mark the row that is what the list shows: this week, the month on the calendar's
        page or every meeting. None is marked for a day or other dates picked on the calendar."""
        if not self.rows:
            return
        shown = self.calendar.shown
        quiet = self.nothing_current
        self.week.set_current(not quiet and shown == week_of(today()))
        self.month.set_current(not quiet and shown == month_of(self.calendar.yearShown(), self.calendar.monthShown()))
        self.clear.set_current(not quiet and shown is None)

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
        super().__init__(parent, Qt.WindowType.Popup)
        # A see-through window round a panel with rounded corners and a soft shadow, as the drop-downs' lists are.
        theme.shadowed(self, radius=8)  # the panel's corner, as QFrame#date_popup in the stylesheet
        self._button: QWidget | None = None  # the button it opened under
        self.setObjectName("date_popup_window")
        panel = QFrame()
        panel.setObjectName("date_popup")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(theme.SHADOW, theme.SHADOW, theme.SHADOW, theme.SHADOW)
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

    def mousePressEvent(self, event) -> None:
        # A click on the calendar button while open closes the picker, and only that: Qt would otherwise
        # pass the click on to the button, which would open it again at once.
        button = self._button
        if button is not None and button.rect().contains(button.mapFromGlobal(event.globalPosition().toPoint())):
            self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        super().mousePressEvent(event)

    def open_under(self, button: QWidget, days: set[date], shown: DateRange | None) -> None:
        """Open below `button`, lined up with its right edge and kept on the screen. The panel is placed;
        the window round it is SHADOW larger on every side, room for the shadow, which may run off the screen."""
        self._button = button
        self.calendar.restyle()
        self.picker.show_days(days, shown)
        self.adjustSize()
        width, height = self.width() - 2 * theme.SHADOW, self.height() - 2 * theme.SHADOW  # the panel's size
        corner = button.mapToGlobal(QPoint(button.width(), button.height() + 4))
        x, y = corner.x() - width, corner.y()
        screen = QGuiApplication.screenAt(corner) or QGuiApplication.primaryScreen()
        if screen is not None:
            room = screen.availableGeometry()
            x = max(room.left(), min(x, room.right() - width))
            if y + height > room.bottom():
                y = button.mapToGlobal(QPoint(0, 0)).y() - height - 4
        self.move(x - theme.SHADOW, y - theme.SHADOW)
        self.show()
        self.calendar.setFocus()


@dataclass(frozen=True)
class PaneEntry:
    """What the calendar column counts of one meeting."""

    day: date | None
    kind: str  # the meeting's mode, "board-room"
    needs_attention: bool


class CalendarPane(QFrame):
    """The column left of the meetings in a wide window, as Outlook's folder pane: the month calendar always
    in view; then rows for this week, the month on the calendar, every meeting and those still needing
    attention, each with how many meetings it holds; then the rooms to show, under a heading that folds.

    `picked` carries a date range (or None) as DatePicker's does; `filters_changed` says the rooms ticked
    or Needs attention changed. A row is one choice of what the list shows: picking a date row turns Needs
    attention off, and turning Needs attention on shows every date."""

    picked = Signal(object)
    filters_changed = Signal()

    WIDTH = 248

    def __init__(self, kinds: dict[str, str], parent: QWidget | None = None):
        """`kinds`: each kind of meeting's key and its name in words ("board-room": "Board room")."""
        super().__init__(parent)
        self.setObjectName("calendar_pane")
        self.setFixedWidth(self.WIDTH)
        self.entries: list[PaneEntry] = []
        self.picker = DatePicker(rows=True)
        self.picker.picked.connect(self._pick)
        self.picker.calendar.currentPageChanged.connect(self._count)
        self.attention = ViewRow("Needs attention")
        self.attention.setCheckable(True)
        self.attention.setToolTip("Only meetings not processed yet, waiting, being processed or that failed")
        self.attention.toggled.connect(self._changed)
        self.attention.clicked.connect(self._attention_clicked)
        self.picker.rows_layout.addWidget(self.attention)

        self.rooms_heading = QPushButton("Rooms")
        self.rooms_heading.setProperty("sectionhead", "true")
        self.rooms_heading.setCheckable(True)
        self.rooms_heading.setChecked(True)  # open
        self.rooms_heading.toggled.connect(self._fold_rooms)
        self._rooms = QWidget()
        rooms = QVBoxLayout(self._rooms)
        rooms.setContentsMargins(0, 0, 0, 0)
        rooms.setSpacing(0)
        self.kinds: dict[str, QCheckBox] = {}
        self._kind_counts: dict[str, QLabel] = {}
        for key, words in kinds.items():
            box = QCheckBox(words)
            box.setChecked(True)
            box.toggled.connect(self._changed)
            count = QLabel()
            count.setObjectName("count")
            line = QWidget()
            line.setObjectName("room")
            row = QHBoxLayout(line)
            row.setContentsMargins(12, 0, 10, 0)
            row.addWidget(box, 1)
            row.addWidget(count)
            line.setFixedHeight(32)
            self.kinds[key], self._kind_counts[key] = box, count
            rooms.addWidget(line)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 14)
        layout.setSpacing(10)
        layout.addWidget(self.picker)
        layout.addSpacing(6)
        layout.addWidget(self.rooms_heading)
        layout.addWidget(self._rooms)
        layout.addStretch(1)
        self.restyle()

    def restyle(self) -> None:
        """Draw the calendar and the heading's arrow again in the look's colours."""
        self.picker.calendar.restyle()
        self._fold_rooms(self.rooms_heading.isChecked())

    def _fold_rooms(self, is_open: bool) -> None:
        self._rooms.setVisible(is_open)
        self.rooms_heading.setIcon(theme.icon("down" if is_open else "next", "ink_2"))
        self.rooms_heading.setToolTip(f"{'Fold' if is_open else 'Show'} the rooms")
        self.rooms_heading.setAccessibleName(f"Rooms, {'open' if is_open else 'folded'}")

    def _pick(self, chosen: DateRange | None) -> None:
        if self.picker.from_row and self.attention.isChecked():
            # A row is one choice: this week, say, is every meeting this week, not only those needing attention.
            self.attention.blockSignals(True)
            self.attention.setChecked(False)
            self.attention.blockSignals(False)
        self.picked.emit(chosen)

    def _attention_clicked(self, on: bool) -> None:
        if on and self.picker.calendar.shown is not None:
            self.picked.emit(None)  # every meeting needing attention, whenever it was

    def _changed(self, *_) -> None:
        self.filters_changed.emit()

    def set_meetings(self, entries: list[PaneEntry], shown: DateRange | None) -> None:
        """What the rows count: every meeting, by day, kind and whether it needs attention; and the dates
        the list shows, for the row to mark."""
        self.entries = entries
        self.picker.calendar.shown = shown
        self._count()

    def _count(self, *_) -> None:
        hidden = self.hidden_kinds()
        counted = [entry for entry in self.entries if entry.kind not in hidden]
        calendar = self.picker.calendar
        for row, days in (
            (self.picker.week, week_of(today())),
            (self.picker.month, month_of(calendar.yearShown(), calendar.monthShown())),
        ):
            row.set_count(sum(1 for entry in counted if entry.day is not None and days[0] <= entry.day <= days[1]))
        self.picker.clear.set_count(len(counted))
        self.attention.set_count(sum(1 for entry in counted if entry.needs_attention))
        for key, label in self._kind_counts.items():
            label.setText(str(sum(1 for entry in self.entries if entry.kind == key)))
        self.picker.nothing_current = self.attention.isChecked()
        self.picker.mark_current()
        self.attention.set_current(self.attention.isChecked())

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
