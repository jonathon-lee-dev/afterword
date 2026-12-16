import json
import os
from datetime import date

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QDate, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QFrame, QInputDialog  # noqa: E402

from app.capture import Device  # noqa: E402
from app.store.db import Meeting  # noqa: E402
from app.ui import main_window as main_module  # noqa: E402
from app.ui import meeting_list  # noqa: E402
from app.ui import record_view as record_module  # noqa: E402
from app.ui.main_window import _DETAILS, _HEADING, MainWindow  # noqa: E402

TODAY = date(2026, 12, 14)  # a Monday


class _FakeSource:
    def __init__(self, device_name=None):
        self.device_name, self.sample_rate = device_name or "Default device", 48_000

    def start(self, on_audio):
        pass

    def stop(self):
        pass


class _FakeSystem:
    SystemSource = _FakeSource

    @staticmethod
    def output_devices():
        return [Device("Speakers", True)]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("AFTERWORD_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(record_module, "input_devices", lambda: [Device("Laptop mic", True)])
    monkeypatch.setattr(record_module, "system_capture", _FakeSystem)
    monkeypatch.setattr(record_module, "MicSource", _FakeSource)
    monkeypatch.setattr(record_module, "rescan_microphones", lambda: True)
    monkeypatch.setattr(record_module, "live_standby", lambda db: None)  # no live worker started ahead
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("1", True)))
    monkeypatch.setattr(meeting_list, "today", lambda: TODAY)
    main = MainWindow()
    main.db.set_owner("Alex")
    yield main
    main.db.close()


def _meeting(started="2026-12-11T14:33:00+11:00", mode="board-room", status="done", folder="C:/nowhere"):
    return Meeting(1, folder, started, mode, status)


def _add(window, tmp_path, started, status="done", **meeting):
    folder = tmp_path / "data" / "meetings" / started.replace(":", "")[:17]
    folder.mkdir(parents=True)
    (folder / "meeting.json").write_text(json.dumps({"mode": "board-room", **meeting}), encoding="utf-8")
    return window.db.add_meeting(folder, started, "board-room", status)


def _rows(window):
    """The list as words: a heading as "# NAME (count)" with "+" when folded, a meeting as its first line,
    what is at its right, and its second line."""
    rows = []
    for i in range(window._list.count()):
        item = window._list.item(i)
        heading = item.data(_HEADING)
        if heading is not None:
            name, count, is_open, _ = heading
            rows.append(f"# {name} ({count}){'' if is_open else ' +'}")
        else:
            title, detail, _, _, aside = item.data(_DETAILS)
            rows.append(" | ".join((title, aside, detail)))
    return rows


# What a row says


def test_meeting_json_gives_the_subject_length_and_attendees_and_is_read_again_when_it_changes(tmp_path):
    path = tmp_path / "meeting.json"
    path.write_text(json.dumps({"duration": 3120.4, "attendee_names": ["Priya", " ", 3], "calendar": {"subject": "Finance\n  committee"}}), encoding="utf-8")
    assert meeting_list.meeting_info(str(tmp_path)) == meeting_list.MeetingInfo("Finance committee", 3120.4, ("Priya",))
    path.write_text(json.dumps({"duration": 60}), encoding="utf-8")
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1_000_000))
    assert meeting_list.meeting_info(str(tmp_path)) == meeting_list.MeetingInfo("", 60.0, ())


@pytest.mark.parametrize("content", [None, "not json", "[1, 2]", '{"calendar": "x", "duration": "long"}'])
def test_a_missing_or_odd_meeting_json_shows_nothing_extra(tmp_path, content):
    if content is not None:
        (tmp_path / "meeting.json").write_text(content, encoding="utf-8")
    assert meeting_list.meeting_info(str(tmp_path)) == meeting_list.MeetingInfo()


def test_lengths_are_short():
    assert [meeting_list.short_length(s) for s in (None, 0, 20, 90, 3120, 3600, 4200)] == [
        "", "", "under 1 min", "2 min", "52 min", "1 h", "1 h 10 min",
    ]


def test_a_row_leads_with_the_subject_when_there_is_one_and_with_the_day_when_not():
    meeting = _meeting()
    subject = meeting_list.MeetingInfo("Finance committee", 3120)
    # (first line, at its right, second line), as Outlook's mail list: the day at the right of a subject,
    # the time at the right of a day.
    assert meeting_list.row_text(meeting, subject, "Board room", "x") == ("Finance committee", "Fri 11 Dec", "14:33 · 52 min")
    assert meeting_list.row_text(meeting, meeting_list.MeetingInfo(), "Board room", "x") == ("Fri 11 Dec", "14:33", "Board room")
    assert meeting_list.row_text(_meeting(started=None), meeting_list.MeetingInfo(), "", "2026-12-11_143300") == ("2026-12-11_143300", "", "")


# Groups


@pytest.mark.parametrize("started, heading", [
    ("2026-12-14T09:30:00+11:00", "This week"),
    ("2026-12-20T09:30:00+11:00", "This week"),  # Sunday, and later days should the clock be wrong
    ("2026-12-13T23:00:00+11:00", "Last week"),
    ("2026-12-07T08:00:00+11:00", "Last week"),
    ("2026-12-06T08:00:00+11:00", "Earlier in December"),
    ("2026-11-30T08:00:00+11:00", "November 2026"),
    ("2025-12-14T08:00:00+11:00", "December 2025"),
    (None, meeting_list.UNDATED),
])
def test_meetings_are_grouped_like_mail_in_outlook(started, heading):
    assert meeting_list.group_of(_meeting(started=started), TODAY) == heading


def test_early_in_a_month_last_week_reaches_back_into_the_month_before():
    assert meeting_list.group_of(_meeting(started="2026-11-26T10:00:00+11:00"), date(2026, 12, 2)) == "Last week"
    assert meeting_list.group_of(_meeting(started="2026-11-20T10:00:00+11:00"), date(2026, 12, 2)) == "November 2026"


# Search and dates


def test_a_search_needs_every_word_and_looks_at_subject_attendees_kind_and_date():
    info = meeting_list.MeetingInfo("Finance committee", 600, ("Priya Shah",))
    text = meeting_list.search_text(_meeting(started="2026-12-01T10:00:00+11:00"), info, "Board room", "processed")
    for query in ("finance", "PRIYA", "board", "1 dec", "01 dec", "december", "tuesday", "finance priya"):
        assert meeting_list.matches(query, text), query
    assert not meeting_list.matches("finance tom", text)


def test_date_ranges_and_their_words():
    assert meeting_list.week_of(date(2026, 12, 11)) == (date(2026, 12, 7), date(2026, 12, 13))
    assert meeting_list.month_of(2026, 12) == (date(2026, 12, 1), date(2026, 12, 31))
    assert meeting_list.month_of(2027, 2) == (date(2027, 2, 1), date(2027, 2, 28))
    assert meeting_list.range_words((date(2026, 12, 11),) * 2) == "Fri 11 Dec 2026"
    assert meeting_list.range_words(meeting_list.week_of(date(2026, 12, 11))) == "Week of 7 Dec 2026"
    assert meeting_list.range_words(meeting_list.month_of(2026, 12)) == "December 2026"
    assert meeting_list.in_range(_meeting(), (date(2026, 12, 11),) * 2)
    assert not meeting_list.in_range(_meeting(started=None), (date(2026, 12, 11),) * 2)


def test_the_bar_over_the_list_names_the_dates_briefly():
    day, week, month = (date(2026, 12, 11),) * 2, meeting_list.week_of(date(2026, 12, 11)), meeting_list.month_of(2026, 12)
    assert meeting_list.short_range(day, TODAY) == "Fri 11 Dec"
    assert meeting_list.short_range(week, TODAY) == "7 – 13 Dec"
    assert meeting_list.short_range(month, TODAY) == "December"
    assert meeting_list.short_range(meeting_list.week_of(date(2026, 12, 1)), TODAY) == "30 Nov – 6 Dec"
    # Another year is named: in the dates, and when the days shown run over New Year.
    assert meeting_list.short_range((date(2025, 12, 11),) * 2, TODAY) == "Thu 11 Dec 2025"
    assert meeting_list.short_range(meeting_list.month_of(2025, 12), TODAY) == "December 2025"
    assert meeting_list.short_range((date(2026, 12, 28), date(2027, 1, 3)), TODAY) == "28 Dec – 3 Jan 2027"
    assert [meeting_list.span_of(shown) for shown in (None, day, week, month, (date(2026, 12, 1), date(2026, 12, 3)))] == [
        "week", "day", "week", "month", "days",
    ]


def test_stepping_moves_by_the_day_week_or_month_shown():
    day, week, month = (date(2026, 12, 11),) * 2, meeting_list.week_of(date(2026, 12, 11)), meeting_list.month_of(2026, 12)
    assert meeting_list.stepped(day, -1, TODAY) == (date(2026, 12, 10),) * 2
    assert meeting_list.stepped(week, -1, TODAY) == (date(2026, 11, 30), date(2026, 12, 6))
    assert meeting_list.stepped(week, 1, TODAY) == meeting_list.week_of(TODAY)
    assert meeting_list.stepped(month, -1, TODAY) == meeting_list.month_of(2026, 11)
    assert meeting_list.stepped(month, 1, TODAY) == meeting_list.month_of(2027, 1)  # over New Year
    assert meeting_list.stepped(meeting_list.month_of(2027, 1), -1, TODAY) == month
    assert meeting_list.stepped((date(2026, 12, 1), date(2026, 12, 3)), 1, TODAY) == (date(2026, 12, 4), date(2026, 12, 6))
    # With no dates picked, either way starts at this week.
    assert meeting_list.stepped(None, -1, TODAY) == meeting_list.stepped(None, 1, TODAY) == meeting_list.week_of(TODAY)
    # Today keeps the span shown.
    assert meeting_list.around_today(None, TODAY) == meeting_list.around_today(week, TODAY) == meeting_list.week_of(TODAY)
    assert meeting_list.around_today(day, TODAY) == (TODAY, TODAY)
    assert meeting_list.around_today(meeting_list.month_of(2026, 3), TODAY) == month


# The sidebar


def test_the_list_is_grouped_and_older_groups_start_folded(window, tmp_path):
    _add(window, tmp_path, "2026-12-14T09:30:00+11:00", status="processing", calendar={"subject": "Weekly team meeting"}, duration=2460)
    for at in ("11T14:00", "11T11:25", "09T15:09"):
        _add(window, tmp_path, f"2026-12-{at}:00+11:00")
    for hour in range(10, 17):
        _add(window, tmp_path, f"2026-12-01T{hour}:00:00+11:00")
    _add(window, tmp_path, "2026-11-20T10:00:00+11:00")
    window.refresh_meetings()

    rows = _rows(window)
    assert [row for row in rows if row.startswith("#")] == [
        "# This week (1)", "# Last week (3)", "# Earlier in December (7)", "# November 2026 (1) +",
    ]
    assert rows[1] == "Weekly team meeting | Mon 14 Dec | 09:30 · 41 min"
    assert rows[3] == "Fri 11 Dec | 14:00 | Board room"

    # Clicking a heading folds the group, and again opens it.
    november = window._list.item(len(rows) - 1)
    window._meeting_clicked(november)
    assert _rows(window)[-2:] == ["# November 2026 (1)", "Fri 20 Nov | 10:00 | Board room"]
    window._meeting_clicked(window._list.item(0))
    assert _rows(window)[:2] == ["# This week (1) +", "# Last week (3)"]


def test_searching_and_picking_dates_cut_the_list_down(window, tmp_path):
    _add(window, tmp_path, "2026-12-11T14:33:00+11:00", calendar={"subject": "Finance committee"}, attendee_names=["Priya"])
    _add(window, tmp_path, "2026-12-11T11:25:00+11:00")
    _add(window, tmp_path, "2026-11-20T10:00:00+11:00")
    window.refresh_meetings()
    assert _rows(window)[-2:] == ["# November 2026 (1)", "Fri 20 Nov | 10:00 | Board room"]  # few meetings: all open

    window._search.setText("priya")
    assert _rows(window) == ["# Last week (1)", "Finance committee | Fri 11 Dec | 14:33"]
    assert window._list.item(0).data(_HEADING)[3] is False  # nothing to fold while searching
    window._search.setText("nobody")
    assert _rows(window) == [] and not window._no_match.isHidden()
    window._search.clear()

    window.show_dates((date(2026, 11, 20), date(2026, 11, 20)))
    assert _rows(window) == ["# November 2026 (1)", "Fri 20 Nov | 10:00 | Board room"]
    assert not window._shown_dates.isHidden() and window._shown_dates.text() == "Fri 20 Nov · 1 ×"
    assert window._shown_dates.accessibleName() == "Showing Fri 20 Nov 2026, 1 meeting. Show every meeting"
    assert window._count.isHidden()
    window._shown_dates.click()
    assert window._dates_shown is None and window._shown_dates.isHidden() and len(_rows(window)) == 5
    assert not window._count.isHidden() and window._count.text() == "3 meetings"


def test_today_and_the_arrows_step_through_the_weeks(window, tmp_path):
    _add(window, tmp_path, "2026-12-14T09:30:00+11:00")
    for at in ("11T14:33", "11T11:25", "09T15:09"):
        _add(window, tmp_path, f"2026-12-{at}:00+11:00")
    _add(window, tmp_path, "2026-11-20T10:00:00+11:00")
    window.refresh_meetings()
    assert window._count.text() == "5 meetings" and window._today.toolTip() == "Show this week"
    assert window._earlier.toolTip() == window._later.toolTip() == "This week"

    window._earlier.click()  # no dates picked yet: this week first
    assert window._dates_shown == meeting_list.week_of(TODAY) and window._shown_dates.text() == "14 – 20 Dec · 1 ×"
    assert not window._later.isEnabled()  # nothing is recorded after today
    assert window._earlier.accessibleName() == "The week before"
    window._earlier.click()
    assert window._shown_dates.text() == "7 – 13 Dec · 3 ×" and window._later.isEnabled()
    assert _rows(window)[0] == "# Last week (3)"
    window._earlier.click()
    assert window._shown_dates.text() == "30 Nov – 6 Dec · 0 ×" and not window._no_match.isHidden()
    window._later.click()
    window._later.click()
    assert window._dates_shown == meeting_list.week_of(TODAY)

    # Today keeps the span: a day stays a day, a month a month.
    window.show_dates((date(2026, 11, 20),) * 2)
    assert window._today.toolTip() == "Show today" and window._earlier.toolTip() == "The day before"
    window._today.click()
    assert window._dates_shown == (TODAY, TODAY) and window._shown_dates.text() == "Mon 14 Dec · 1 ×"
    window.show_dates(meeting_list.month_of(2026, 11))
    assert window._shown_dates.text() == "November · 1 ×" and window._later.toolTip() == "The month after"
    window._today.click()
    assert window._dates_shown == meeting_list.month_of(2026, 12) and window._shown_dates.text() == "December · 4 ×"
    # A search counts too.
    window._show_all_dates()
    window._search.setText("nobody")
    assert window._count.text() == "0 meetings"


def test_the_calendar_marks_meeting_days_and_a_click_on_one_shows_that_day(window, tmp_path, qapp):
    _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    _add(window, tmp_path, "2026-12-09T15:09:00+11:00")
    window.refresh_meetings()
    window.resize(1000, 700)
    window.show()
    window._open_dates()
    popup = window._date_popup
    assert popup.isVisible() and popup.calendar.days == {date(2026, 12, 11), date(2026, 12, 9)}
    assert popup.month.text() == "December"
    popup.calendar.grab()  # draws every day without trouble
    # Its panel, not its window, lines up under the button's right edge: the window has room round the
    # panel for the same soft shadow as the menus and drop-down lists, see-through at its corners.
    panel = popup.findChild(QFrame, "date_popup")
    button_right = window._dates.mapToGlobal(window._dates.rect().topRight()).x()
    assert panel.mapToGlobal(panel.rect().topRight()).x() in (button_right, button_right + 1)
    assert panel.geometry().topLeft().toTuple() == (main_module.theme.SHADOW, main_module.theme.SHADOW)
    assert popup.windowFlags() & Qt.WindowType.FramelessWindowHint
    shot = popup.grab().toImage()
    assert shot.pixelColor(0, 0).alpha() == 0
    assert 0 < shot.pixelColor(shot.width() // 2, shot.height() - main_module.theme.SHADOW + 2).alpha() < 255

    popup.calendar.clicked.emit(QDate(2026, 12, 9))
    assert not popup.isVisible() and window._dates_shown == (date(2026, 12, 9), date(2026, 12, 9))
    assert _rows(window) == ["# Last week (1)", "Wed 09 Dec | 15:09 | Board room"]

    window._open_dates()
    popup.month.click()
    assert window._dates_shown == (date(2026, 12, 1), date(2026, 12, 31)) and len(_rows(window)) == 3
    window._open_dates()
    popup.clear.click()
    assert window._dates_shown is None
    window.hide()


def test_a_processed_meeting_has_no_badge_and_the_list_draws_in_both_looks(window, tmp_path, qapp):
    assert "done" in main_module.QUIET_STATUSES and "processing" not in main_module.QUIET_STATUSES
    _add(window, tmp_path, "2026-12-14T09:30:00+11:00", status="recorded", calendar={"subject": "A very long subject " * 5})
    _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    window.refresh_meetings()
    window.resize(900, 600)
    window.show()
    for look in ("light", "dark"):
        window.set_theme(look)
        window._list.viewport().grab()
    window.hide()


def test_the_kind_filters_say_so_even_with_the_calendar_hidden_and_clear_with_a_click(window, tmp_path, qapp):
    _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    window.refresh_meetings()
    window.resize(900, 600)  # too narrow for the calendar's column, which holds the boxes
    window.show()
    qapp.processEvents()
    assert window._calendar_pane.isHidden() and window._filtered.isHidden()
    window._calendar_pane.kinds["board-room"].setChecked(False)
    assert _rows(window) == [] and not window._no_match.isHidden()
    assert not window._filtered.isHidden()  # something on screen says why, and clears it
    window._filtered.click()
    assert not window._calendar_pane.filtering() and window._filtered.isHidden()
    assert len(_rows(window)) == 2
    window._calendar_pane.attention.setChecked(True)
    assert not window._filtered.isHidden()
    window._filtered.click()
    assert not window._calendar_pane.attention.isChecked()
    window.hide()


def _current_rows(pane):
    rows = (pane.picker.week, pane.picker.month, pane.picker.clear, pane.attention)
    return [row.text() for row in rows if row.current]


def test_the_calendar_column_counts_each_view_and_marks_the_one_shown(window, tmp_path):
    _add(window, tmp_path, "2026-12-14T09:30:00+11:00", status="recorded")  # this week, needs attention
    for at in ("11T14:33", "09T15:09"):
        _add(window, tmp_path, f"2026-12-{at}:00+11:00")
    _add(window, tmp_path, "2026-11-20T10:00:00+11:00")
    window.refresh_meetings()
    pane = window._calendar_pane
    counts = [(row.text(), row.count()) for row in (pane.picker.week, pane.picker.month, pane.picker.clear, pane.attention)]
    assert counts == [("This week", 1), ("December", 3), ("All meetings", 4), ("Needs attention", 1)]
    assert pane.picker.clear.accessibleName() == "All meetings, 4 meetings"
    assert _current_rows(pane) == ["All meetings"]
    assert pane._kind_counts["board-room"].text() == "4" and pane._kind_counts["own-laptop"].text() == "0"

    pane.picker.week.click()
    assert window._dates_shown == meeting_list.week_of(TODAY) and _current_rows(pane) == ["This week"]
    pane.picker.month.click()
    assert window._dates_shown == meeting_list.month_of(2026, 12) and _current_rows(pane) == ["December"]
    # The month row follows the calendar's page, and counts that month.
    pane.picker.calendar.setCurrentPage(2026, 11)
    assert pane.picker.month.text() == "November" and pane.picker.month.count() == 1 and _current_rows(pane) == []
    # A day picked on the calendar is none of the rows.
    pane.picker.calendar.clicked.emit(QDate(2026, 12, 11))
    assert _current_rows(pane) == []

    # Needs attention shows every date's, and a date row afterwards shows every meeting again.
    pane.attention.click()
    assert pane.attention_only() and window._dates_shown is None and _current_rows(pane) == ["Needs attention"]
    assert _rows(window) == ["# This week (1)", "Mon 14 Dec | 09:30 | Board room"]
    pane.picker.week.click()
    assert not pane.attention_only() and _current_rows(pane) == ["This week"]
    pane.attention.click()
    pane.attention.click()  # and off again
    assert not pane.attention_only() and _current_rows(pane) == ["All meetings"]

    # Unticking a room leaves its meetings out of the counts, but not out of the room's own count.
    pane.kinds["board-room"].setChecked(False)
    assert pane.picker.clear.count() == 0 and pane._kind_counts["board-room"].text() == "4"


def test_the_rooms_fold_and_the_month_is_at_the_left_of_both_arrows(window, tmp_path, qapp):
    pane = window._calendar_pane
    window.resize(1400, 800)
    window.show()
    qapp.processEvents()
    assert pane.isVisible() and window._steps.isHidden()  # the column's calendar does what Today and the arrows do
    pane.attention.click()
    assert window._filtered.isHidden()  # the row marked says so; the list needs no "Filtered" too
    window.resize(900, 600)
    qapp.processEvents()
    assert not window._filtered.isHidden()  # the column hidden: now it does
    pane.attention.click()
    window.resize(1400, 800)
    qapp.processEvents()
    assert pane.kinds["board-room"].isVisible()
    pane.rooms_heading.click()
    assert not pane.kinds["board-room"].isVisible() and pane.rooms_heading.accessibleName() == "Rooms, folded"
    pane.rooms_heading.click()
    assert pane.kinds["board-room"].isVisible()

    from PySide6.QtWidgets import QToolButton

    calendar = pane.picker.calendar
    back = calendar.findChild(QToolButton, "qt_calendar_prevmonth")
    ahead = calendar.findChild(QToolButton, "qt_calendar_nextmonth")
    month = calendar.findChild(QToolButton, "qt_calendar_monthbutton")
    assert month.x() < back.x() < ahead.x()
    for look in ("light", "dark"):
        window.set_theme(look)
        pane.grab()  # draws without trouble in both looks
    window.resize(900, 600)
    qapp.processEvents()
    assert not window._steps.isHidden()  # no column: Today and the arrows are back
    window.hide()


def test_the_list_keeps_its_place_when_it_is_built_again_and_a_month_opened(window, tmp_path, qapp):
    for month in range(1, 12):
        for day in (3, 10, 17):
            _add(window, tmp_path, f"2026-{month:02d}-{day:02d}T10:00:00+11:00")
    window.refresh_meetings()
    window.resize(900, 500)
    window.show()
    qapp.processEvents()
    bar = window._list.verticalScrollBar()
    bar.setValue(bar.maximum())
    place = bar.value()
    assert place > 0
    window.refresh_meetings()  # as a background refresh does
    assert bar.value() == place

    # Opening a folded month low in the list leaves the list where it was, with the month in view.
    heading = next(i for i in range(window._list.count()) if (window._list.item(i).data(_HEADING) or ("",))[0] == "January 2026")
    window._meeting_clicked(window._list.item(heading))
    opened = next(i for i in range(window._list.count()) if (window._list.item(i).data(_HEADING) or ("",))[0] == "January 2026")
    assert window._list.item(opened).data(_HEADING)[2]  # open now
    assert bar.value() >= place  # not back at the top
    assert window._list.viewport().rect().intersects(window._list.visualItemRect(window._list.item(opened)))
    window.hide()


def test_the_arrow_keys_show_a_meeting_and_enter_opens_it(window, tmp_path, qapp, monkeypatch):
    from PySide6.QtTest import QTest

    first = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", status="recorded")
    second = _add(window, tmp_path, "2026-12-10T14:33:00+11:00")
    (tmp_path / "data" / "meetings" / "2026-12-10T143300" / "transcript.json").write_text(
        json.dumps({"turns": [], "speakers": []}), encoding="utf-8")
    window.refresh_meetings()
    monkeypatch.setattr(main_module, "ask_to_process", lambda *a, **k: pytest.fail("the arrow keys ask nothing"))
    window.resize(900, 600)
    window.show()
    window._list.setFocus()
    qapp.processEvents()

    window._list.setCurrentRow(0)  # the group's heading
    QTest.keyClick(window._list, Qt.Key.Key_Down)  # the meeting not processed yet: its own page
    assert window._stack.currentWidget() is window.pending_view and window._selected_id == first
    assert window.pending_view.heading.text() == "Not processed yet" and window.pending_view.button.text() == "Process…"
    QTest.keyClick(window._list, Qt.Key.Key_Down)  # a processed one: its preview
    assert window._stack.currentWidget() is window.meeting_preview and window._selected_id == second

    window._open_current()  # Enter (a shortcut on the list)
    assert window._stack.currentWidget() is window.transcript_view

    asked = []
    monkeypatch.setattr(main_module, "ask_to_process", lambda *a, **k: (asked.append(k), (False, ""))[1])
    window.show_record()
    window._list.setCurrentItem(next(window._list.item(i) for i in range(window._list.count())
                                     if window._list.item(i).data(Qt.ItemDataRole.UserRole) == first))
    window._open_current()  # Enter, as a click: asks whether to process it
    assert len(asked) == 1
    window.hide()


def test_a_heading_cannot_be_deleted_or_given_a_menu(window, tmp_path, monkeypatch):
    _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    window.refresh_meetings()
    monkeypatch.setattr(main_module, "show_menu", lambda *a: pytest.fail("a heading has no menu"))
    monkeypatch.setattr(window, "delete_meeting", lambda *a: pytest.fail("a heading is not a meeting"))
    window._list.setCurrentRow(0)
    window._delete_current()
    window._open_meeting_menu(0)
    assert window._list.item(0).flags() & Qt.ItemFlag.ItemIsSelectable == Qt.ItemFlag.NoItemFlags
