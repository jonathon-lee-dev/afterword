import json
import os
from datetime import date
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog  # noqa: E402

from app.capture import Device  # noqa: E402
from app.store.transcript import MeetingTranscript  # noqa: E402
from app.ui import meeting_list  # noqa: E402
from app.ui import record_view as record_module  # noqa: E402
from app.ui.main_window import _DETAILS, _HEADING, MainWindow  # noqa: E402
from app.ui.meeting_preview import safe_html, speakers, split_sections  # noqa: E402

TODAY = date(2026, 12, 14)

SUMMARY = """## Overview
Went through the November figures and agreed to move the audit.

## Decisions
- The audit moves to February.

## Action items
- Send the budget template · Priya · Friday

## Open questions
None, see [the site](https://example.com) ![logo](file://server/share/logo.png)
"""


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
    qapp.processEvents()  # its first look for waiting summaries, while its database is open
    yield main
    main.db.close()


def _turn(speaker, start):
    return {"start": start, "end": start + 1, "speaker": speaker, "track": "mic", "text": "Hello.", "flags": [], "words": []}


def _speaker(sid, name=None):
    return {"id": sid, "track": "mic", "person_id": None, "name": name, "auto_named": False, "flags": []}


def _add(window, tmp_path, started, mode="board-room", status="done", transcript=True, summary_text=None, **meeting):
    folder = tmp_path / "data" / "meetings" / started.replace(":", "")[:17]
    folder.mkdir(parents=True)
    (folder / "meeting.json").write_text(json.dumps({"mode": mode, **meeting}), encoding="utf-8")
    if transcript:
        data = {"meta": {"mode": mode}, "speakers": [_speaker("S1", "Priya Shah"), _speaker("S2"), _speaker("S3", "Tom Marsh")],
                "turns": [_turn("S3", 0), _turn("S2", 1), _turn("S1", 2)]}
        (folder / "transcript.json").write_text(json.dumps(data), encoding="utf-8")
    if summary_text:
        saved = {"text": summary_text, "model": "claude-x", "made_at": "2026-12-11T15:40:00+11:00", "transcript_sha": "", "own_prompt": False}
        (folder / "summary.json").write_text(json.dumps(saved), encoding="utf-8")
    meeting_id = window.db.add_meeting(folder, started, mode, status)
    window.refresh_meetings()
    return meeting_id, str(folder)


def _item(window, meeting_id):
    return next(window._list.item(i) for i in range(window._list.count()) if window._list.item(i).data(Qt.ItemDataRole.UserRole) == meeting_id)


def _card_titles(window):
    return [card.title.text() for _, card in window.meeting_preview._cards]


# The summary, split and made safe


def test_the_summary_is_split_at_its_headings():
    assert [heading for heading, _ in split_sections(SUMMARY)] == ["Overview", "Decisions", "Action items", "Open questions"]
    assert split_sections(SUMMARY)[1] == ("Decisions", "- The audit moves to February.")
    assert split_sections("Just words.\n\n# **Next** #\nMore.") == [("", "Just words."), ("Next", "More.")]
    assert split_sections("") == []


def test_a_summary_shown_has_no_links_or_pictures():
    html = safe_html("See [the site](https://example.com) ![logo](file://server/share/logo.png) <img src='x'>")
    assert "the site" in html and "example.com" not in html and "server/share" not in html
    assert "<img" not in html.lower().replace("&lt;img", "")  # typed HTML stays as words


def test_speakers_are_the_named_voices_in_the_order_heard(tmp_path):
    (tmp_path / "transcript.json").write_text(json.dumps({
        "meta": {}, "speakers": [_speaker("S1", "Priya Shah"), _speaker("S2"), _speaker("S3", "Tom Marsh")],
        "turns": [_turn("S3", 0), _turn("S2", 1), _turn("S1", 2)],
    }), encoding="utf-8")
    assert speakers(MeetingTranscript(tmp_path)) == (["Tom Marsh", "Priya Shah"], 1)


# The preview in the window


def test_a_click_shows_the_summary_tab_and_a_double_click_opens_the_transcript(window, tmp_path):
    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY,
                              calendar={"subject": "Finance committee"}, duration=3120)
    window.resize(1300, 800)
    window._meeting_clicked(_item(window, meeting_id))
    preview, header = window.meeting_preview, window._meeting_header
    assert window._stack.currentWidget() is preview and preview.folder == folder
    assert header.title.text() == "Finance committee" and header.folder == folder
    assert header.details() == ["Fri 11 Dec 2026, 14:33", "Board room", "52 min"]  # each a chip
    assert header.tab() == "summary" and not header.isHidden()
    assert _card_titles(window) == ["Overview", "Decisions", "Action items", "Open questions"]
    assert window._list.currentItem().data(Qt.ItemDataRole.UserRole) == meeting_id

    window._meeting_double_clicked(_item(window, meeting_id))
    assert window._stack.currentWidget() is window.transcript_view and header.tab() == "transcript"
    assert header.title.text() == "Finance committee"  # the same heading over both tabs

    header.summary_tab.click()
    assert window._stack.currentWidget() is preview and header.tab() == "summary"
    header.transcript_tab.click()
    assert window._stack.currentWidget() is window.transcript_view

    window.show_record()  # no meeting in front: no heading
    assert header.isHidden()


def test_the_transcript_tab_says_how_many_lines_are_left_to_check(window, tmp_path):
    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    data = json.loads((Path(folder) / "transcript.json").read_text(encoding="utf-8"))
    data["turns"][0]["flags"] = ["overlap"]
    data["turns"][2]["flags"] = ["low_confidence"]
    (Path(folder) / "transcript.json").write_text(json.dumps(data), encoding="utf-8")
    window._meeting_clicked(_item(window, meeting_id))
    header = window._meeting_header
    assert header.transcript_tab.text() == "Transcript · 2 to check"

    header.transcript_tab.click()
    window.transcript_view._transcript.turns[0]["flags"] = []  # one checked off, then the transcript drawn again
    window.transcript_view.refresh()
    assert header.transcript_tab.text() == "Transcript · 1 to check"
    window.transcript_view._transcript.turns[2]["flags"] = []
    window.transcript_view.refresh()
    assert header.transcript_tab.text() == "Transcript"


def test_a_meeting_picked_next_opens_on_the_tab_shown_last(window, tmp_path):
    first, first_folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", calendar={"subject": "Finance committee"})
    second, second_folder = _add(window, tmp_path, "2026-12-10T10:00:00+11:00", calendar={"subject": "Staff meeting"})
    failed, _ = _add(window, tmp_path, "2026-12-09T10:00:00+11:00", status="failed", last_error="No recording found.")
    header = window._meeting_header
    window._meeting_clicked(_item(window, first))
    header.transcript_tab.click()

    window._meeting_clicked(_item(window, second))  # on the Transcript tab still
    assert window._stack.currentWidget() is window.transcript_view and window._showing(second_folder)
    assert header.title.text() == "Staff meeting" and header.tab() == "transcript"
    assert window._list.currentItem().data(Qt.ItemDataRole.UserRole) == second

    window._meeting_clicked(_item(window, failed))  # processing it again failed: the summary says why
    assert window._stack.currentWidget() is window.meeting_preview and not window.meeting_preview._failure_box.isHidden()

    window._meeting_clicked(_item(window, first))  # and from the Summary tab, the summary
    assert window._stack.currentWidget() is window.meeting_preview and window.meeting_preview.folder == first_folder


def test_going_back_to_the_transcript_tab_keeps_the_line_picked(window, tmp_path):
    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    window.open_transcript(folder)
    view = window.transcript_view
    view.select_row(2)
    window._meeting_header.summary_tab.click()
    window._meeting_header.transcript_tab.click()
    assert window._stack.currentWidget() is view and view.current_row() == 2  # not read again from its file


def test_a_transcript_drawn_again_keeps_its_columns_fitting_their_contents(window, tmp_path):
    from PySide6.QtWidgets import QHeaderView

    from app.ui.transcript_view import CHECK, SPEAKER, TIME

    first, first_folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    _, second_folder = _add(window, tmp_path, "2026-12-10T10:00:00+11:00")
    window.open_transcript(first_folder)
    window.open_transcript(second_folder)  # over a table that has lines
    table = window.transcript_view._table
    header = table.horizontalHeader()
    # Sized by the view itself (one line of each time, name and set of badges measured), as wide as Qt would make them.
    assert all(header.sectionResizeMode(column) == QHeaderView.ResizeMode.Fixed for column in (TIME, SPEAKER, CHECK))
    assert all(header.sectionSize(column) >= max(table.sizeHintForColumn(column), header.sectionSizeHint(column))
               for column in (TIME, SPEAKER, CHECK) if not table.isColumnHidden(column))


def test_in_the_window_the_transcript_has_no_heading_or_summary_button_of_its_own(window, tmp_path):
    from app import summary

    window.db.set_setting(summary.ENABLED_SETTING, "1")  # where a transcript on its own shows its Summary button
    _, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    window.open_transcript(folder)
    view = window.transcript_view
    assert view._heading.isHidden() and view._buttons["summary"].isHidden()
    assert view._title.text()  # still set, for the summary window's heading


def test_focus_hides_the_calendar_and_the_meetings_list_until_meetings_is_clicked(window, tmp_path, qapp):
    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    window.show()
    window.resize(1400, 800)
    window._meeting_clicked(_item(window, meeting_id))
    qapp.processEvents()
    header = window._meeting_header
    assert window._side.isVisible() and window._calendar_pane.isVisible()

    header.focus_button.click()
    qapp.processEvents()
    assert not window._side.isVisible() and not window._calendar_pane.isVisible()
    assert header.focus_button.isChecked() and header.focus_button.text() == "Show meetings"
    header.transcript_tab.click()  # still in Focus on the other tab
    qapp.processEvents()
    assert not window._side.isVisible() and window._stack.currentWidget() is window.transcript_view

    header.focus_button.click()  # Show meetings
    qapp.processEvents()
    assert window._side.isVisible() and not header.focus_button.isChecked() and header.focus_button.text() == "Focus"

    header.focus_button.click()
    window._rail.meetings.click()  # the rail's Meetings brings them back too
    qapp.processEvents()
    assert window._side.isVisible() and not window._focus and not header.focus_button.isChecked()

    header.focus_button.click()
    window._rail.people.click()  # and another page: Focus is for a meeting
    qapp.processEvents()
    assert window._side.isVisible() and not window._focus
    window.resize(600, 800)  # a narrow window shows one thing at a time: no Focus there
    qapp.processEvents()
    window.open_preview(folder)
    qapp.processEvents()
    assert header.focus_button.isHidden()
    window.hide()


def test_the_summary_tab_copies_the_summary(window, tmp_path):
    meeting_id, _ = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    window._meeting_clicked(_item(window, meeting_id))
    preview = window.meeting_preview
    assert not preview.copy_button.isHidden()
    preview.copy_button.click()
    copied = QApplication.clipboard().mimeData()
    assert "The audit moves to February." in copied.text() and "example.com" not in copied.html()
    assert preview.status.text() == "Copied the summary to the clipboard."
    # As in test_summary: Qt's offscreen platform crashes at exit while it still holds formatted text.
    QApplication.clipboard().clear()

    other, _ = _add(window, tmp_path, "2026-12-10T14:33:00+11:00")
    window._meeting_clicked(_item(window, other))
    assert preview.copy_button.isHidden()  # no summary to copy


def test_decisions_and_action_items_sit_side_by_side_when_there_is_room(window, tmp_path, qapp):
    meeting_id, _ = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    window.resize(1400, 800)
    window.show()
    window._meeting_clicked(_item(window, meeting_id))
    qapp.processEvents()
    grid = window.meeting_preview._grid
    position = {name: grid.getItemPosition(grid.indexOf(card)) for name, card in window.meeting_preview._cards}
    assert position["decisions"][:2] == (1, 0) and position["action items"][:2] == (1, 1)
    assert position["overview"] == (0, 0, 1, 2) and position["open questions"] == (2, 0, 1, 2)
    window.meeting_preview.grab()
    window.hide()


TWO_PEOPLE = """## Overview
A short test.

## What was discussed
- The app.

## Agreed
Nothing was agreed.

## Actions
- Abby: close the meeting.

## To follow up
None recorded.
"""


def test_agreed_and_to_follow_up_sit_side_by_side_though_actions_is_between(window, tmp_path, qapp):
    meeting_id, _ = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=TWO_PEOPLE)
    window.resize(1400, 800)
    window.show()
    window._meeting_clicked(_item(window, meeting_id))
    qapp.processEvents()
    grid = window.meeting_preview._grid
    position = {name: grid.getItemPosition(grid.indexOf(card)) for name, card in window.meeting_preview._cards}
    assert position["agreed"] == (2, 0, 1, 1) and position["to follow up"] == (2, 1, 1, 1)
    assert position["actions"] == (3, 0, 1, 2)
    window.hide()


def test_each_section_has_an_icon_from_its_heading():
    from app.ui.meeting_preview import section_icon

    assert [section_icon(h)[0] for h in ("Agreed", "Motions and decisions", "Action items", "To follow up",
                                         "Open questions", "Overview", "What was discussed")] == [
        "tick", "tick", "user", "flag", "flag", "sparkle", "said"]


def test_the_summary_tools_sit_in_the_heading_and_only_with_the_summary_tab(window, tmp_path, qapp):
    meeting_id, _ = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    window.resize(1400, 800)
    window.show()
    window._meeting_clicked(_item(window, meeting_id))
    qapp.processEvents()
    header, tools = window._meeting_header, window.meeting_preview.tools
    assert header.isAncestorOf(tools) and tools.isVisible()
    assert header._chips.count() >= 1  # when it was, as a chip
    header.transcript_tab.click()
    qapp.processEvents()
    assert not tools.isVisible()
    header.summary_tab.click()
    qapp.processEvents()
    assert tools.isVisible()
    window.hide()


def test_a_person_is_you_voice_known_or_not_recognised_as_on_the_people_page():
    from app.ui.meeting_header import KNOWN, UNKNOWN, YOU, person_label

    assert person_label(1, 1, {1: 2}) == YOU  # the owner is You, whatever voices are kept
    assert person_label(2, 1, {2: 1}) == KNOWN
    assert person_label(3, 1, {2: 1}) == UNKNOWN
    assert person_label(None, 1, {}) is None  # a name with no person behind it


def test_the_heading_says_who_is_you_and_whose_voice_is_known(window, tmp_path, qapp):
    import numpy as np

    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    owner = window.db.owner()
    priya, tom = window.db.get_or_add_person("Priya Shah"), window.db.get_or_add_person("Tom Marsh")
    window.db.save_voiceprint(priya.id, np.ones(4, dtype="float32"), "mic")
    data = json.loads(Path(folder, "transcript.json").read_text(encoding="utf-8"))
    for speaker, person in zip(data["speakers"], (priya, None, tom)):
        speaker["person_id"] = person.id if person else None
    data["speakers"].append(dict(_speaker("S4", owner.name), person_id=owner.id))
    data["turns"].append(_turn("S4", 3))
    Path(folder, "transcript.json").write_text(json.dumps(data), encoding="utf-8")
    window._meeting_clicked(_item(window, meeting_id))
    people = window._meeting_header._people
    shown = [people.itemAt(i).widget() for i in range(people.count())]
    labels = {w.findChildren(type(window._meeting_header.title))[1].text(): w.label.text() if w.label else None
              for w in shown if hasattr(w, "label")}
    assert labels == {"Tom Marsh": "Not recognised yet", "Priya Shah": "Voice known", "Alex": "You"}


def test_with_no_summary_the_preview_says_how_to_get_one(window, tmp_path):
    meeting_id, _ = _add(window, tmp_path, "2026-12-11T11:25:00+11:00")
    window._meeting_clicked(_item(window, meeting_id))
    preview = window.meeting_preview
    assert window._meeting_header.title.text() == "Board room meeting"
    assert _card_titles(window) == ["Summary"]
    assert "AI service" in preview.status.text() and not preview.summarise_button.isEnabled()
    people = window._meeting_header._people  # who spoke is in the heading, as a profile shows a person
    names = [people.itemAt(i).widget() for i in range(people.count())]
    assert len(names) == 3  # Tom, Priya, and a line for the voice not named yet


def test_moving_to_another_meeting_leaves_none_of_the_last_ones_cards_on_screen(window, tmp_path, qapp):
    from app.ui.people_view import Card

    first, _ = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    second, _ = _add(window, tmp_path, "2026-12-11T11:25:00+11:00")
    window.resize(1300, 800)
    window.show()
    window._meeting_clicked(_item(window, first))
    qapp.processEvents()
    window._meeting_clicked(_item(window, second))  # straight away, before Qt deletes anything
    # The last meeting's cards are off the page already, not only waiting to be deleted.
    assert [card.title.text() for card in window.meeting_preview.findChildren(Card)] == ["Summary"]
    window.hide()


def test_a_meeting_without_a_transcript_still_asks_to_be_processed(window, tmp_path, monkeypatch):
    from app.ui import main_window as main_module

    meeting_id, _ = _add(window, tmp_path, "2026-12-11T11:25:00+11:00", status="recorded", transcript=False)
    asked = []
    monkeypatch.setattr(main_module, "ask_to_process", lambda *a, **k: (asked.append(True), (False, ""))[1])
    window._meeting_clicked(_item(window, meeting_id))
    assert asked and window._stack.currentWidget() is not window.meeting_preview


def test_deleting_the_meeting_shown_closes_the_preview(window, tmp_path, monkeypatch):
    from app.ui import main_window as main_module

    meeting_id, _ = _add(window, tmp_path, "2026-12-11T11:25:00+11:00")
    monkeypatch.setattr(main_module, "confirm_delete", lambda *a: (True, False))
    monkeypatch.setattr(main_module.QFile, "moveToTrash", staticmethod(lambda path: True))
    window._meeting_clicked(_item(window, meeting_id))
    assert window.delete_meeting(meeting_id)
    assert window._stack.currentWidget() is window.record_view


# The calendar pane


def test_the_calendar_pane_shows_in_a_wide_window_and_the_button_in_a_narrower_one(window, qapp, tmp_path):
    window.show()
    window.resize(1300, 800)
    qapp.processEvents()
    assert window._calendar_pane.isVisible() and window._dates.isHidden()
    window.resize(1000, 800)
    qapp.processEvents()
    assert not window._calendar_pane.isVisible() and not window._dates.isHidden()

    # Beside a transcript, which needs the width, the button stands in for it however wide the window.
    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    window.resize(1400, 800)
    window.open_transcript(folder)
    qapp.processEvents()
    assert not window._calendar_pane.isVisible() and not window._dates.isHidden()
    window._meeting_header.summary_tab.click()
    qapp.processEvents()
    assert window._calendar_pane.isVisible()
    window.hide()


def test_the_calendar_slides_away_and_back_between_the_tabs(window, qapp, tmp_path, monkeypatch):
    from app.ui import slide

    monkeypatch.setattr(slide, "motion_on", lambda: True)
    meeting_id, _ = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    window.show()
    window.resize(1400, 800)
    window._meeting_clicked(_item(window, meeting_id))
    qapp.processEvents()
    side = window._side.x()
    header = window._meeting_header

    header.transcript_tab.click()
    qapp.processEvents()
    # The page has its new layout at once; a picture of the columns slides over it.
    assert not window._calendar_pane.isVisible() and window._side.x() < side
    moving = window._slide
    assert moving is not None and moving.isVisible() and moving.width() == side + window._side.width() + 1

    header.summary_tab.click()  # back before the slide ends: it ends, and the next one starts
    qapp.processEvents()
    assert window._calendar_pane.isVisible() and window._side.x() == side and window._slide is not moving
    QTest.qWait(slide.DURATION_MS + 150)
    assert window._slide is None  # it ended and went

    monkeypatch.setattr(slide, "motion_on", lambda: False)  # Windows' animation effects off: no slide
    header.transcript_tab.click()
    qapp.processEvents()
    assert window._slide is None and not window._calendar_pane.isVisible()
    window.hide()


def _long_meeting(window, tmp_path, lines=80):
    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    path = Path(folder, "transcript.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    words = "Went through the November figures and agreed to move the audit to February, after the board meets."
    data["turns"] = [dict(_turn(("S1", "S2", "S3")[i % 3], i), text=words * (1 + i % 4)) for i in range(lines)]
    path.write_text(json.dumps(data), encoding="utf-8")
    return meeting_id


def _settle(qapp, view):
    for _ in range(200):
        qapp.processEvents()
        if not view._rows_to_fit:
            return
        QTest.qWait(5)


def test_the_transcript_is_not_fitted_all_over_again_each_time_its_tab_comes_back(window, qapp, tmp_path, monkeypatch):
    """The Summary's page is narrower (the calendar is beside it), and the transcript passes through other widths on its
    way back: only the lines fitted on the way are fitted again, not the whole transcript a slice at a time."""
    from app.ui import slide
    from app.ui import transcript_view as transcript_module

    monkeypatch.setattr(slide, "motion_on", lambda: False)
    monkeypatch.setattr(transcript_module, "_FIT_AT_ONCE", 10)  # a long transcript, fitted in slices
    meeting_id = _long_meeting(window, tmp_path)
    window.show()
    window.resize(1400, 800)
    window._meeting_clicked(_item(window, meeting_id))
    header, view = window._meeting_header, window.transcript_view
    table = view._table
    header.transcript_tab.click()
    _settle(qapp, view)
    heights = [table.rowHeight(row) for row in range(table.rowCount())]
    assert view._rows_settled_for is not None

    fitted = []
    original = table.resizeRowToContents
    monkeypatch.setattr(table, "resizeRowToContents", lambda row: (fitted.append(row), original(row)))
    for _ in range(2):
        header.summary_tab.click()
        qapp.processEvents()
        header.transcript_tab.click()
        _settle(qapp, view)
    assert len(fitted) < table.rowCount() // 2  # the lines in sight on the way, not every line
    assert [table.rowHeight(row) for row in range(table.rowCount())] == heights

    # Through another width and straight back (as the page does while it settles): the lines fitted for the other
    # width are fitted again, and no others.
    fitted.clear()
    view.hold_fitting(True)  # the rest of the lines wait, as they do while the columns slide
    window.resize(1250, 800)
    qapp.processEvents()
    on_the_way = len(fitted)
    assert 0 < on_the_way < table.rowCount() // 2
    window.resize(1400, 800)
    qapp.processEvents()
    view.hold_fitting(False)
    _settle(qapp, view)
    assert len(fitted) <= 2 * on_the_way
    assert [table.rowHeight(row) for row in range(table.rowCount())] == heights

    # A narrower window is new: every line is fitted for it, and fitted back when the window is wide again.
    fitted.clear()
    window.resize(1100, 800)
    _settle(qapp, view)
    assert len(fitted) >= table.rowCount()
    window.resize(1400, 800)
    _settle(qapp, view)
    assert [table.rowHeight(row) for row in range(table.rowCount())] == heights
    window.hide()


def test_the_lines_out_of_sight_wait_while_the_columns_slide(window, qapp, tmp_path, monkeypatch):
    from app.ui import slide
    from app.ui import transcript_view as transcript_module

    monkeypatch.setattr(slide, "motion_on", lambda: True)
    monkeypatch.setattr(transcript_module, "_FIT_AT_ONCE", 10)
    meeting_id = _long_meeting(window, tmp_path)
    window.show()
    window.resize(1400, 800)
    window._meeting_clicked(_item(window, meeting_id))
    qapp.processEvents()
    view = window.transcript_view
    window._meeting_header.transcript_tab.click()  # a transcript not open yet: all its lines to fit
    assert window._slide is not None and view._fitting_held and view._rows_to_fit
    waiting = len(view._rows_to_fit)
    qapp.processEvents()
    assert len(view._rows_to_fit) == waiting  # none fitted while the picture moves
    window._slide.end()
    assert not view._fitting_held
    _settle(qapp, view)
    assert not view._rows_to_fit
    window.hide()


def test_a_slide_that_never_gets_drawn_still_ends(qapp):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QWidget

    from app.ui import slide

    page = QWidget()
    moving = slide.ColumnSlide(page, QRect(0, 0, 100, 100), QPixmap(100, 100), QPixmap(104, 100), 50, False)
    ended = []
    moving.ended.connect(lambda: ended.append(True))
    QTest.qWait(slide._LONGEST_MS + 200)  # its page was never shown, so it was never drawn
    assert ended


def test_a_meetings_transcript_is_got_ready_behind_its_summary(window, qapp, tmp_path):
    from app.ui import main_window as main_module

    first, first_folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    second, second_folder = _add(window, tmp_path, "2026-12-11T11:25:00+11:00", summary_text=SUMMARY)
    window.show()
    window.resize(1400, 800)
    view, header = window.transcript_view, window._meeting_header
    window._meeting_clicked(_item(window, first))
    window._meeting_clicked(_item(window, second))  # straight on down the list: the first is never built
    QTest.qWait(main_module.READY_AFTER_MS + 150)
    assert view.transcript is not None and view.transcript.folder == Path(second_folder)
    assert window._stack.currentWidget() is window.meeting_preview  # still the Summary, nothing else changed
    assert header.tab() == "summary" and not view.isVisible()

    opened = []
    original = view.open
    view.open = lambda *a, **k: (opened.append(a), original(*a, **k))
    header.transcript_tab.click()
    assert opened == []  # built already: only shown
    assert window._stack.currentWidget() is view

    # Written since by something else (the word check, say): read again, not shown as it was.
    header.summary_tab.click()
    path = Path(second_folder, "transcript.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["turns"][0]["text"] = "Changed on disk."
    path.write_text(json.dumps(data), encoding="utf-8")
    header.transcript_tab.click()
    assert len(opened) == 1 and view.transcript.turns[0]["text"] == "Changed on disk."
    window.hide()


def test_switching_tabs_leaves_the_people_in_the_heading_as_they_are(window, qapp, tmp_path):
    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    window._meeting_clicked(_item(window, meeting_id))
    header = window._meeting_header
    people = header._people

    def shown():
        return [people.itemAt(i).widget() for i in range(people.count())]

    before = shown()
    header.transcript_tab.click()
    header.summary_tab.click()
    assert shown() == before  # not rebuilt: the same badges, nothing shifting under the tabs

    # A voice named since (here, in the file) shows at the next switch.
    path = Path(folder, "transcript.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["speakers"][1]["name"] = "Sam Lee"
    path.write_text(json.dumps(data), encoding="utf-8")
    header.transcript_tab.click()
    names = [w.findChildren(type(header.title))[1].text() for w in shown() if hasattr(w, "label")]
    assert "Sam Lee" in names


def test_the_pane_filters_by_kind_and_by_what_needs_attention(window, tmp_path):
    _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    _add(window, tmp_path, "2026-12-11T11:25:00+11:00", mode="own-laptop")
    _add(window, tmp_path, "2026-12-11T10:00:00+11:00", status="recorded", transcript=False)
    pane = window._calendar_pane

    def shown():
        rows = [window._list.item(i).data(_DETAILS) for i in range(window._list.count()) if window._list.item(i).data(_HEADING) is None]
        return [f"{row[0]}, {row[4]}" for row in rows]  # the day, and the time at its right

    assert len(shown()) == 3
    pane.kinds["own-laptop"].setChecked(False)
    assert shown() == ["Fri 11 Dec, 14:33", "Fri 11 Dec, 10:00"]
    pane.attention.setChecked(True)
    assert shown() == ["Fri 11 Dec, 10:00"]
    pane.kinds["own-laptop"].setChecked(True)
    pane.attention.setChecked(False)
    assert len(shown()) == 3


def test_a_day_picked_on_the_pane_shows_that_day(window, tmp_path):
    _add(window, tmp_path, "2026-12-11T14:33:00+11:00")
    _add(window, tmp_path, "2026-12-09T15:09:00+11:00")
    pane = window._calendar_pane
    assert pane.picker.calendar.days == {date(2026, 12, 11), date(2026, 12, 9)}
    from PySide6.QtCore import QDate

    pane.picker.calendar.clicked.emit(QDate(2026, 12, 9))
    assert window._dates_shown == (date(2026, 12, 9), date(2026, 12, 9))
    assert pane.picker.calendar.shown == window._dates_shown
    pane.picker.clear.click()
    assert window._dates_shown is None


# The rail


def test_the_rail_lights_the_page_in_front_and_meetings_goes_back_to_the_meeting(window, tmp_path):
    rail = window._rail
    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    assert rail.meetings.isChecked() and not rail.people.isChecked()

    window._meeting_clicked(_item(window, meeting_id))
    rail.people.click()
    assert window._stack.currentWidget() is window.people_view
    assert rail.people.isChecked() and not rail.meetings.isChecked()
    assert window._list.currentRow() == -1

    rail.meetings.click()  # back to the meeting's preview, selected in the list again
    assert window._stack.currentWidget() is window.meeting_preview and window.meeting_preview.folder == folder
    assert rail.meetings.isChecked() and window._list.currentItem().data(Qt.ItemDataRole.UserRole) == meeting_id

    window.open_transcript(folder)
    rail.people.click()
    rail.meetings.click()  # and to the transcript, if that was open
    assert window._stack.currentWidget() is window.transcript_view and window._selected_id == meeting_id

    rail.meetings.click()  # already there: nothing changes
    assert window._stack.currentWidget() is window.transcript_view and rail.meetings.isChecked()


def test_meetings_goes_to_new_recording_when_the_meeting_has_gone(window, tmp_path, monkeypatch):
    from app.ui import main_window as main_module

    meeting_id, _ = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    window._meeting_clicked(_item(window, meeting_id))
    window._rail.people.click()
    monkeypatch.setattr(main_module, "confirm_delete", lambda *a: (True, False))
    monkeypatch.setattr(main_module.QFile, "moveToTrash", staticmethod(lambda path: True))
    assert window.delete_meeting(meeting_id)  # from its "⋯" menu, with People in front
    assert window._stack.currentWidget() is window.people_view
    window._rail.meetings.click()
    assert window._stack.currentWidget() is window.record_view


def test_settings_look_offers_light_dark_and_matching_windows(window, qapp, monkeypatch):
    from app.ui import theme
    from app.ui.settings_dialog import SettingsDialog

    window.set_theme(theme.DARK)
    offered = []

    def pick(words):
        def run(dialog):  # stands in for the user picking a look and clicking Save
            offered.append(([dialog._look.itemText(i) for i in range(dialog._look.count())], dialog._look.currentText()))
            dialog._look.setCurrentIndex(dialog._look.findText(words))
            dialog.accept()
            return 1
        return run

    monkeypatch.setattr(SettingsDialog, "exec", pick("Light"))
    window.open_settings()
    assert offered[-1] == (["Match Windows", "Light", "Dark"], "Dark")
    assert window.db.get_setting(theme.THEME_SETTING) == theme.LIGHT and theme.current() == theme.LIGHT

    # Matching Windows again: the look follows it, also when Windows is switched while the app runs.
    monkeypatch.setattr(theme, "system_theme", lambda: theme.DARK)
    monkeypatch.setattr(SettingsDialog, "exec", pick("Match Windows"))
    window.open_settings()
    assert window.db.get_setting(theme.THEME_SETTING) == theme.SYSTEM and theme.current() == theme.DARK
    monkeypatch.setattr(theme, "system_theme", lambda: theme.LIGHT)
    window._windows_look_changed()
    assert theme.current() == theme.LIGHT

    window.set_theme(theme.DARK)  # picked here: a change in Windows no longer moves it
    window._windows_look_changed()
    assert theme.current() == theme.DARK


def test_a_meeting_whose_processing_again_failed_says_why_with_try_again(window, tmp_path, monkeypatch):
    meeting_id, folder = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", status="failed", last_error="No recording found.")
    window._meeting_clicked(_item(window, meeting_id))
    preview = window.meeting_preview
    assert window._stack.currentWidget() is preview and not preview._failure_box.isHidden()
    assert preview.failure.text() == "Processing it again failed. No recording found."
    sent = []
    monkeypatch.setattr(window, "process", sent.append)
    preview.try_again_button.click()
    assert sent == [folder]

    done_id, _ = _add(window, tmp_path, "2026-12-10T14:33:00+11:00")
    window._meeting_clicked(_item(window, done_id))
    assert preview._failure_box.isHidden()


def test_the_preview_draws_in_both_looks(window, tmp_path, qapp):
    meeting_id, _ = _add(window, tmp_path, "2026-12-11T14:33:00+11:00", summary_text=SUMMARY)
    window.resize(1300, 800)
    window.show()
    window._meeting_clicked(_item(window, meeting_id))
    for look in ("light", "dark"):
        window.set_theme(look)
        qapp.processEvents()
        window.grab()
    assert Path(window.meeting_preview.folder).is_dir()
    window.hide()
