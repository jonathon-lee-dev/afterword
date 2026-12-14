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
from PySide6.QtGui import QFont, QGuiApplication, QPainter, QTextCharFormat
from PySide6.QtWidgets import QCalendarWidget, QFrame, QHBoxLayout, QPushButton, QToolButton, QVBoxLayout, QWidget

from app.store.db import Meeting
from app.store.paths import MEETING_JSON

from . import theme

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


class DatePopup(QFrame):
    """The calendar that opens under the sidebar's calendar button: pick a day, this week or the
    month on show, or clear the choice. `picked` carries the range chosen, or None to show all."""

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

        self.calendar = MeetingCalendar()
        self.calendar.setMinimumSize(250, 220)
        for signal in (self.calendar.clicked, self.calendar.activated):  # a click, or Enter on a day
            signal.connect(lambda qdate: self._pick((qdate.toPython(), qdate.toPython())))
        self.calendar.currentPageChanged.connect(lambda *_: self._name_month())
        self.week = QPushButton("This week")
        self.week.clicked.connect(lambda: self._pick(week_of(today())))
        self.month = QPushButton()
        self.month.clicked.connect(lambda: self._pick(month_of(self.calendar.yearShown(), self.calendar.monthShown())))
        self.clear = QPushButton("Show all")
        self.clear.clicked.connect(lambda: self._pick(None))
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        for button in (self.week, self.month, self.clear):
            button.setProperty("small", "true")
            buttons.addWidget(button)
        buttons.addStretch()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addWidget(self.calendar)
        layout.addLayout(buttons)
        self._name_month()

    def _name_month(self) -> None:
        self.month.setText(f"{date(self.calendar.yearShown(), self.calendar.monthShown(), 1):%B}")
        self.month.setToolTip("Show this whole month")

    def _pick(self, chosen: DateRange | None) -> None:
        self.hide()
        self.picked.emit(chosen)

    def open_under(self, button: QWidget, days: set[date], shown: DateRange | None) -> None:
        """Open below `button`, lined up with its right edge and kept on the screen."""
        self.calendar.restyle()
        self.calendar.set_days(days, shown)
        first = shown[0] if shown else today()
        self.calendar.setSelectedDate(QDate(first))
        self.calendar.setCurrentPage(first.year, first.month)
        self._name_month()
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
