import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import QFile  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from app.capture import Device  # noqa: E402
from app.store.db import Database  # noqa: E402
from app.ui import main_window as main_module  # noqa: E402
from app.ui import record_view as record_module  # noqa: E402
from app.ui.main_window import MainWindow, is_meeting_folder  # noqa: E402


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
def trash(monkeypatch):
    """Stands in for the Recycle Bin: records what would go there, and moves nothing."""
    moved = []

    def move_to_trash(path):
        moved.append(path)
        return True

    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(move_to_trash))
    return moved


@pytest.fixture
def answers(monkeypatch):
    """What the confirmation is answered with, and what it was asked about."""
    state = {"delete": True, "forget": False, "asked": []}

    def confirm(parent, when, voices, about=None):
        state["asked"].append((when, voices))
        state["about"] = about
        return state["delete"], state["forget"]

    monkeypatch.setattr(main_module, "confirm_delete", confirm)
    return state


@pytest.fixture
def window(qapp, tmp_path, monkeypatch, trash, answers):
    monkeypatch.setenv("AFTERWORD_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(record_module, "input_devices", lambda: [Device("Laptop mic", True)])
    monkeypatch.setattr(record_module, "system_capture", _FakeSystem)
    monkeypatch.setattr(record_module, "MicSource", _FakeSource)
    monkeypatch.setattr(record_module, "rescan_microphones", lambda: True)
    monkeypatch.setattr(record_module, "live_standby", lambda db: None)  # no live worker started ahead
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("1", True)))
    monkeypatch.setattr(main_module.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(main_module.QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    main = MainWindow()
    main.db.set_owner("Alex")
    yield main
    main.db.close()


def _add(window, tmp_path, name, status="done"):
    folder = tmp_path / "data" / "meetings" / name
    folder.mkdir(parents=True)
    (folder / "meeting.json").write_text("{}", encoding="utf-8")
    meeting_id = window.db.add_meeting(folder, f"2026-12-01T{name[-6:-4]}:{name[-4:-2]}:00+11:00", "own-laptop", status)
    window.refresh_meetings()
    return meeting_id, str(folder)


def _row(window, meeting_id):
    """The list's row for a meeting: the list also holds the groups' headings."""
    return next(i for i in range(window._list.count()) if window._list.item(i).data(main_module.Qt.ItemDataRole.UserRole) == meeting_id)


def _meeting_rows(window):
    return [i for i in range(window._list.count()) if window._list.item(i).data(main_module.Qt.ItemDataRole.UserRole) is not None]


def _more_centre(window, row):
    item = window._list.item(row)
    area = window._delegate.more_rect(window._list.visualItemRect(item))
    return area.center().toPoint()


def test_each_meetings_menu_offers_delete(window, tmp_path, trash):
    meeting_id, folder = _add(window, tmp_path, "2026-12-01_100000")
    menu = window.meeting_menu(meeting_id)
    assert [action.text() for action in menu.actions()] == ["Show in folder", "", "Delete meeting…"]
    menu.actions()[-1].trigger()
    assert trash == [folder] and window.db.meetings() == []


def test_the_menu_offers_what_can_be_done_with_the_meeting_now(window, tmp_path, monkeypatch):
    meeting_id, folder = _add(window, tmp_path, "2026-12-01_100000")
    (tmp_path / "data" / "meetings" / "2026-12-01_100000" / "transcript.json").write_text('{"turns": [], "speakers": []}', encoding="utf-8")
    done = []
    monkeypatch.setattr(main_module, "open_folder", lambda path: done.append(("folder", path)))
    monkeypatch.setattr(window, "reprocess", lambda path: done.append(("again", path)))
    monkeypatch.setattr(window, "open_transcript", lambda path: done.append(("open", path)))

    def texts():
        return [action.text() for action in window.meeting_menu(meeting_id).actions()]

    def choose(words):
        next(action for action in window.meeting_menu(meeting_id).actions() if action.text() == words).trigger()

    assert texts() == ["Open transcript", "Process again…", "Show in folder", "", "Delete meeting…"]
    for words in ("Open transcript", "Process again…", "Show in folder"):
        choose(words)
    assert done == [("open", folder), ("again", folder), ("folder", folder)]

    # Waiting to be processed again: it can leave the queue, and is not offered for processing twice.
    window._queue.append(folder)
    assert texts() == ["Open transcript", "Remove from the queue", "Show in folder", "", "Delete meeting…"]
    choose("Remove from the queue")
    assert window._queue == []

    # Being processed: it can be stopped.
    window._processing_folder = folder
    monkeypatch.setattr(type(window.processing_view), "is_running", property(lambda view: True))
    monkeypatch.setattr(window, "stop_processing", lambda path: done.append(("stop", path)))
    assert texts()[:2] == ["Open transcript", "Stop processing…"]
    choose("Stop processing…")
    assert done[-1] == ("stop", folder)
    window._processing_folder = None


def test_the_menu_opens_from_the_keyboard_and_the_right_mouse_button(window, tmp_path, monkeypatch, qapp):
    from PySide6.QtGui import QContextMenuEvent
    from shiboken6 import isValid

    meeting_id, _ = _add(window, tmp_path, "2026-12-01_100000")
    row = _row(window, meeting_id)
    opened = []
    monkeypatch.setattr(main_module, "show_menu", lambda menu, position: opened.append((menu, position)))
    window.resize(1000, 700)
    window.show()
    qapp.processEvents()
    assert window._list.accessibleName() == "Meetings"

    window._list.setCurrentRow(row)  # the Menu key, or Shift+F10
    menu_key = QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, main_module.QPoint(0, 0), window._list.mapToGlobal(main_module.QPoint(0, 0)))
    QApplication.sendEvent(window._list, menu_key)
    assert len(opened) == 1 and opened[0][0].actions()[-1].text() == "Delete meeting…"

    centre = window._list.visualItemRect(window._list.item(row)).center()
    right_click = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, centre, window._list.viewport().mapToGlobal(centre))
    QApplication.sendEvent(window._list.viewport(), right_click)
    assert len(opened) == 2 and opened[1][1] == window._list.viewport().mapToGlobal(centre)

    QApplication.sendPostedEvents(None, main_module.QEvent.Type.DeferredDelete)
    assert not any(isValid(menu) for menu, _ in opened)  # each menu goes once it has closed
    window.hide()


def test_clicking_the_dots_opens_the_menu_and_not_the_meeting(window, tmp_path, monkeypatch, qapp):
    from PySide6.QtTest import QTest

    first, _ = _add(window, tmp_path, "2026-12-01_090000")
    _add(window, tmp_path, "2026-12-01_100000")
    row = _row(window, first)
    opened, clicked = [], []
    monkeypatch.setattr(main_module, "show_menu", lambda menu, position: opened.append([a.text() for a in menu.actions()]))
    # These meetings have no transcript, so opening one asks whether to process it: say no.
    monkeypatch.setattr(main_module, "ask_to_process", lambda *a, **k: (False, ""))
    window._list.itemClicked.connect(lambda item: clicked.append(item))
    window.resize(1000, 700)
    window.show()
    qapp.processEvents()

    QTest.mouseClick(window._list.viewport(), main_module.Qt.MouseButton.LeftButton, pos=_more_centre(window, row))
    assert opened == [["Show in folder", "", "Delete meeting…"]]
    assert clicked == [] and window._list.currentRow() == -1  # the meeting was not selected or opened
    assert window._delegate.menu_row == -1  # the button is not left lit once the menu closes

    # Anywhere else on the row still opens the meeting as before.
    area = window._list.visualItemRect(window._list.item(row))
    QTest.mouseClick(window._list.viewport(), main_module.Qt.MouseButton.LeftButton, pos=area.center() - main_module.QPoint(60, 0))
    assert len(clicked) == 1

    # A group's heading has no "⋯" button.
    assert window._more_at(window._list.visualItemRect(window._list.item(0)).center()) == -1
    window.hide()


def test_the_dots_light_up_under_the_pointer(window, tmp_path, qapp):
    from PySide6.QtTest import QTest

    meeting_id, _ = _add(window, tmp_path, "2026-12-01_100000")
    row = _row(window, meeting_id)
    window.resize(1000, 700)
    window.show()
    qapp.processEvents()
    QTest.mouseMove(window._list.viewport(), _more_centre(window, row))
    qapp.processEvents()
    assert window._delegate.hover_more == row
    QTest.mouseMove(window._list.viewport(), main_module.QPoint(5, 5))
    qapp.processEvents()
    assert window._delegate.hover_more == -1
    window.hide()


def test_deleting_moves_the_folder_to_the_recycle_bin_and_takes_it_off_the_list(window, tmp_path, trash, answers):
    keep, _ = _add(window, tmp_path, "2026-12-01_090000")
    gone, folder = _add(window, tmp_path, "2026-12-01_100000")

    assert window.delete_meeting(gone)

    assert trash == [folder]
    assert [m.id for m in window.db.meetings()] == [keep]
    assert len(_meeting_rows(window)) == 1
    assert answers["asked"] == [("Tue 01 Dec 2026, 10:00", [])]
    assert answers["about"] == ("Own device meeting", "Tue 01 Dec 2026, 10:00")  # named as on its own page


def test_the_question_names_the_meeting_by_its_subject_and_length(window, tmp_path, trash, answers):
    meeting_id, folder = _add(window, tmp_path, "2026-12-01_100000")
    Path(folder, "meeting.json").write_text(json.dumps({"calendar": {"subject": "Budget review"}, "duration": 2520}), encoding="utf-8")
    assert window.delete_meeting(meeting_id)
    title, details = answers["about"]
    assert title == "Budget review" and details.startswith("Tue 01 Dec 2026, 10:00") and "42" in details


def test_nothing_happens_when_the_confirmation_is_cancelled(window, tmp_path, trash, answers):
    meeting_id, _ = _add(window, tmp_path, "2026-12-01_100000")
    answers["delete"] = False
    assert not window.delete_meeting(meeting_id)
    assert trash == [] and len(window.db.meetings()) == 1


def test_a_meeting_kept_when_the_recycle_bin_refuses(window, tmp_path, monkeypatch):
    meeting_id, _ = _add(window, tmp_path, "2026-12-01_100000")
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda path: False))  # a file is open elsewhere
    assert not window.delete_meeting(meeting_id)
    assert len(window.db.meetings()) == 1


def test_show_folder_opens_the_meeting_the_recycle_bin_refused(window, tmp_path, monkeypatch):
    meeting_id, folder = _add(window, tmp_path, "2026-12-01_100000")
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda path: False))
    offered, opened = [], []

    def warning(parent, title, text, buttons=QMessageBox.StandardButton.Ok, *_):
        offered.append(bool(buttons & QMessageBox.StandardButton.Open))
        return QMessageBox.StandardButton.Open

    monkeypatch.setattr(main_module.QMessageBox, "warning", staticmethod(warning))
    monkeypatch.setattr(main_module, "open_folder", opened.append)
    assert not window.delete_meeting(meeting_id)
    assert offered == [True] and opened == [folder]


def test_a_meeting_being_recorded_or_processed_cannot_be_deleted(window, tmp_path, trash, answers):
    recording, recording_folder = _add(window, tmp_path, "2026-12-01_100000", "recording")
    processing, processing_folder = _add(window, tmp_path, "2026-12-01_110000", "processing")
    window._recording_folder, window._processing_folder = recording_folder, processing_folder
    assert not window.delete_meeting(recording)
    assert not window.delete_meeting(processing)
    assert answers["asked"] == [] and trash == [] and len(window.db.meetings()) == 2


def test_a_waiting_meeting_leaves_the_queue(window, tmp_path):
    meeting_id, folder = _add(window, tmp_path, "2026-12-01_100000", "recorded")
    window._queue.append(folder)
    assert window.delete_meeting(meeting_id)
    assert window._queue == []


def test_the_open_transcript_closes_when_its_meeting_is_deleted(window, tmp_path):
    meeting_id, _ = _add(window, tmp_path, "2026-12-01_100000")
    window._selected_id = meeting_id
    window._stack.setCurrentWidget(window.transcript_view)
    assert window.delete_meeting(meeting_id)
    assert window._stack.currentWidget() is window.record_view and window._selected_id is None


def test_a_missing_folder_only_leaves_the_list(window, tmp_path, trash):
    meeting_id, folder = _add(window, tmp_path, "2026-12-01_100000")
    for path in (tmp_path / "data" / "meetings" / "2026-12-01_100000").iterdir():
        path.unlink()
    (tmp_path / "data" / "meetings" / "2026-12-01_100000").rmdir()
    assert window.delete_meeting(meeting_id)
    assert trash == [] and window.db.meetings() == []


def test_a_folder_that_is_not_a_meeting_is_never_sent_to_the_recycle_bin(tmp_path):
    (tmp_path / "notes.txt").write_text("not a meeting", encoding="utf-8")
    assert not is_meeting_folder(tmp_path)
    (tmp_path / "mic.flac").write_bytes(b"")
    assert is_meeting_folder(tmp_path)


def test_the_voices_from_a_meeting_are_offered_and_kept_unless_ticked(window, tmp_path, answers):
    meeting_id, _ = _add(window, tmp_path, "2026-12-01_100000")
    priya = window.db.get_or_add_person("Priya")
    window.db.save_voiceprint(priya.id, np.ones(4, dtype="float32"), "system", meeting_id)
    window.db.save_voiceprint(window.db.owner().id, np.full(4, 2, dtype="float32"), "mic", meeting_id)

    assert window.delete_meeting(meeting_id)
    assert answers["asked"][-1][1] == ["Alex", "Priya"]
    assert len(window.db.voiceprints()) == 2  # kept


def test_a_meeting_restored_from_the_recycle_bin_comes_back_to_the_list(tmp_path):
    from app.ui.main_window import restore_returned_meetings

    meetings = tmp_path / "meetings"
    processed = meetings / "2026-12-01_093000"
    recorded = meetings / "2026-12-02_141500"
    known = meetings / "2026-12-03_100000"
    other = meetings / "not-a-meeting"
    for folder in (processed, recorded, known, other):
        folder.mkdir(parents=True)
    uid = "m_" + "5c" * 16  # its permanent id, written when it was recorded
    (processed / "meeting.json").write_text(
        json.dumps({"uid": uid, "mode": "board-room", "started_at": "2026-12-01T09:30:00+11:00"}), encoding="utf-8"
    )
    (processed / "transcript.json").write_text("{}", encoding="utf-8")
    (recorded / "meeting.json").write_text("{}", encoding="utf-8")  # nothing in it: the folder's name says when
    (known / "meeting.json").write_text("{}", encoding="utf-8")
    db = Database(tmp_path / "app.db")
    db.add_meeting(known, "2026-12-03T10:00:00+11:00", "own-laptop", "done")

    assert sorted(restore_returned_meetings(db, meetings)) == [str(processed), str(recorded)]
    found = {Path(m.folder).name: m for m in db.meetings()}
    assert set(found) == {processed.name, recorded.name, known.name}
    assert (found[processed.name].status, found[processed.name].mode) == ("done", "board-room")
    assert found[processed.name].started_at == "2026-12-01T09:30:00+11:00"
    assert found[processed.name].uid == uid  # the same meeting as before it was deleted
    assert found[recorded.name].uid not in (None, uid)  # recorded before permanent ids: given one now
    assert found[recorded.name].status == "recorded" and found[recorded.name].started_at.startswith("2026-12-02T14:15:00")
    assert restore_returned_meetings(db, meetings) == []  # once back, it is in the list like any other
    assert restore_returned_meetings(db, tmp_path / "nowhere") == []
    db.close()


def test_ticking_the_box_forgets_only_that_meetings_voices(tmp_path):
    db = Database(tmp_path / "app.db")
    first = db.add_meeting(tmp_path / "a", "2026-12-01T09:00:00+11:00", "own-laptop", "done")
    second = db.add_meeting(tmp_path / "b", "2026-12-01T10:00:00+11:00", "own-laptop", "done")
    priya = db.get_or_add_person("Priya")
    db.save_voiceprint(priya.id, np.ones(4, dtype="float32"), "system", first)
    db.save_voiceprint(priya.id, np.full(4, 3, dtype="float32"), "system", second)

    assert db.delete_meeting(second, forget_voices=True) == 1
    assert [v.embedding[0] for v in db.voiceprints()] == [1.0]
    assert [m.id for m in db.meetings()] == [first]
    db.close()


def test_kept_voices_are_no_longer_tied_to_the_deleted_meeting(tmp_path):
    db = Database(tmp_path / "app.db")
    meeting_id = db.add_meeting(tmp_path / "a", "2026-12-01T09:00:00+11:00", "own-laptop", "done")
    priya = db.get_or_add_person("Priya")
    db.save_voiceprint(priya.id, np.ones(4, dtype="float32"), "system", meeting_id)
    db.delete_meeting(meeting_id)
    # A new meeting can be given the same id; it must not appear to have Priya's voice.
    again = db.add_meeting(tmp_path / "b", "2026-12-02T09:00:00+11:00", "own-laptop", "done")
    assert db.meeting_voices(again) == []
    assert len(db.voiceprints()) == 1
    db.close()


def test_voices_forgotten_with_a_meeting_are_not_left_in_the_recycle_bin(window, tmp_path, trash, answers):
    meeting_id, folder = _add(window, tmp_path, "2026-12-01_100000")
    (tmp_path / "data" / "meetings" / "2026-12-01_100000" / "live").mkdir()
    np.savez(f"{folder}/embeddings.npz", S1=np.ones(4, dtype="float32"))
    np.savez(f"{folder}/live/system.prints.npz", P0=np.ones(4, dtype="float32"))
    answers["forget"] = True

    assert window.delete_meeting(meeting_id)

    assert trash == [folder]  # the folder still goes to the Recycle Bin, but without the voices in it
    with np.load(f"{folder}/embeddings.npz") as kept:
        assert kept.files == []
    assert not os.path.exists(f"{folder}/live/system.prints.npz")


def test_voices_kept_with_a_meeting_go_to_the_recycle_bin_with_it(window, tmp_path, trash, answers):
    meeting_id, folder = _add(window, tmp_path, "2026-12-01_100000")
    np.savez(f"{folder}/embeddings.npz", S1=np.ones(4, dtype="float32"))

    assert window.delete_meeting(meeting_id)

    with np.load(f"{folder}/embeddings.npz") as kept:
        assert kept.files == ["S1"]  # to be got back from the bin with the meeting