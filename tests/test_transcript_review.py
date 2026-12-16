"""Reviewing a transcript in its view: Undo, the keyboard, naming cards, and changes that cannot be saved."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QShortcut  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox, QPushButton  # noqa: E402

from app.store.db import Database  # noqa: E402
from app.ui import transcript_view as transcript_module  # noqa: E402
from app.ui.transcript_view import SPEAKER, TranscriptView  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _turn(start, speaker, text, track="system", suggested=None):
    words = [{"w": w, "start": start + i, "end": start + i + 1, "conf": 0.9} for i, w in enumerate(text.split())]
    turn = {"start": start, "end": start + len(words), "speaker": speaker, "track": track, "text": text, "flags": [], "words": words}
    if suggested:
        turn.update(suggested_speaker=suggested, flags=["speaker-doubt"])
    return turn


def _speaker(sid, track="system", seconds=20.0):
    return {"id": sid, "track": track, "person_id": None, "name": None, "auto_named": False,
            "clip": {"start": 0.0, "end": 8.0}, "voice_seconds": seconds, "flags": []}


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "app.db")
    database.set_owner("Alex")
    yield database
    database.close()


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "meeting"
    folder.mkdir()
    transcript = {
        "meta": {"mode": "board-room", "low_confidence_below": 0.7},
        "speakers": [_speaker("S1"), _speaker("S2"), _speaker("S3", seconds=4.0)],
        "turns": [
            _turn(0, "S1", "Morning everyone, shall we start?"),
            _turn(9, "S2", "Fine by me.", suggested="S3"),
            _turn(12, "S3", "Can you hear me?"),
            _turn(16, "S2", "Mm.", suggested="S1"),
        ],
    }
    (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
    (folder / "meeting.json").write_text(json.dumps({"mode": "board-room"}), encoding="utf-8")
    np.savez(folder / "embeddings.npz", S1=np.full(4, 1, "float32"), S2=np.full(4, 2, "float32"), S3=np.full(4, 3, "float32"))
    return folder


@pytest.fixture
def view(qapp, db, folder):
    page = TranscriptView(db)
    page.open(str(folder))
    yield page
    page.stop_playback()
    page.deleteLater()  # gone before the application, so nothing is left to crash at exit
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def _saved(folder):
    return json.loads((folder / "transcript.json").read_text(encoding="utf-8"))


def _answer(monkeypatch, reply, asked=None):
    def question(parent, title, text, buttons=None, default=None):
        if asked is not None:
            asked.append((title, text, default))
        return reply

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))


# Undo


def test_undo_takes_back_a_deleted_line_and_saves_it(view, folder):
    assert not view._buttons["undo"].isEnabled()  # nothing to undo yet
    view.select_row(2)
    view.delete_line()
    assert len(_saved(folder)["turns"]) == 3 and view._buttons["undo"].isEnabled()
    view.undo()
    assert [turn["text"] for turn in _saved(folder)["turns"]][2] == "Can you hear me?"
    assert view._table.rowCount() == 4 and not view._buttons["undo"].isEnabled()


def test_undo_takes_back_accept_all_a_split_and_a_merge_newest_first(view, folder, monkeypatch):
    original = _saved(folder)
    view.accept_all_suggestions()
    assert [turn["speaker"] for turn in _saved(folder)["turns"]] == ["S1", "S3", "S3", "S1"]
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda parent, title, label, items, current, editable: (items[0], True)))
    view.merge_speaker("S3")
    monkeypatch.setattr(transcript_module, "SplitDialog", lambda text, parent=None: type("D", (), {"exec": lambda self: 1, "at": 2})())
    view.select_row(0)
    view.split_line()
    assert len(_saved(folder)["turns"]) == 5
    view.undo()
    assert len(_saved(folder)["turns"]) == 4  # the split
    view.undo()
    assert len(_saved(folder)["speakers"]) == 3  # the merge
    view.undo()
    assert _saved(folder)["turns"] == original["turns"]  # accept all
    assert not view._buttons["undo"].isEnabled()


def test_ctrl_z_undoes_and_opening_another_transcript_forgets_what_can_be_undone(view, folder, qapp):
    view.show()
    view.select_row(0)
    view.delete_line()
    view._table.setFocus()
    shortcut = next(s for s in view.findChildren(QShortcut) if s.key().toString() == "Ctrl+Z")
    shortcut.activated.emit()
    assert len(_saved(folder)["turns"]) == 4
    view.select_row(0)
    view.delete_line()
    view.open(str(folder))  # read afresh: what came before is not this transcript's to undo
    assert not view._buttons["undo"].isEnabled()
    view.hide()


def test_only_the_last_ten_changes_can_be_undone(view, folder, monkeypatch):
    typed = iter(f"Line {number}" for number in range(12))
    monkeypatch.setattr(QInputDialog, "getMultiLineText", staticmethod(lambda *args: (next(typed), True)))
    view.select_row(0)
    for _ in range(12):
        view.edit_text()
    assert transcript_module.UNDO_STEPS == 10
    for _ in range(12):
        view.undo()  # the last two find nothing left to undo
    assert _saved(folder)["turns"][0]["text"] == "Line 1"


# Changes that cannot be saved


def test_a_change_that_cannot_be_saved_is_reported_and_the_transcript_shows_its_file(view, folder, monkeypatch):
    told = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: told.append(text)))

    def locked():
        raise PermissionError(13, "The file is in use by another program")

    monkeypatch.setattr(view.transcript, "save", locked)
    view.select_row(2)
    view.delete_line()
    assert told and told[0].startswith("Could not save the change:")
    assert view._table.rowCount() == 4 and len(view.transcript.turns) == 4  # as the file still has it
    assert not view._buttons["undo"].isEnabled()


# Editing words from the keyboard


def test_edit_words_f2_and_enter_edit_the_selected_line(view, folder, monkeypatch, qapp):
    asked = []

    def edit(parent, title, label, text):
        asked.append(text)
        return text + " Yes.", True

    monkeypatch.setattr(QInputDialog, "getMultiLineText", staticmethod(edit))
    view.select_row(2)
    view._buttons["edit"].click()
    assert asked == ["Can you hear me?"] and _saved(folder)["turns"][2]["text"] == "Can you hear me? Yes."
    keys = {s.key().toString(): s for s in view.findChildren(QShortcut) if s.parent() is view._table}
    assert {"F2", "Return", "Enter"} <= set(keys)
    view.window().show()
    QTest.qWaitForWindowExposed(view)
    view.select_row(0)
    view._table.setFocus()
    QTest.keyClick(view._table, Qt.Key.Key_F2)
    QTest.keyClick(view._table, Qt.Key.Key_Return)
    assert asked[1:] == ["Morning everyone, shall we start?", "Morning everyone, shall we start? Yes."]
    view.hide()


def test_clearing_a_lines_words_offers_to_delete_it(view, folder, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getMultiLineText", staticmethod(lambda *args: ("   ", True)))
    asked = []
    _answer(monkeypatch, QMessageBox.StandardButton.No, asked)
    view.select_row(3)
    view.edit_text()
    assert "cannot be left empty" in asked[0][1] and asked[0][2] == QMessageBox.StandardButton.No
    assert len(_saved(folder)["turns"]) == 4  # No: nothing changes
    _answer(monkeypatch, QMessageBox.StandardButton.Yes)
    view.edit_text()
    assert [turn["text"] for turn in _saved(folder)["turns"]] == ["Morning everyone, shall we start?", "Fine by me.", "Can you hear me?"]


# Changing a line's speaker


def test_the_speaker_list_numbers_every_voice_and_tells_two_of_one_name_apart(view, folder, monkeypatch):
    view.transcript.speaker("S1")["name"] = view.transcript.speaker("S3")["name"] = "Priya"
    view.transcript.save()
    view.refresh()
    shown = []

    def pick(parent, title, label, items, current, editable):
        shown.append(items)
        return items[2], True

    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(pick))
    view.select_row(1)
    view.change_speaker()
    assert shown[0] == ["Priya (voice 1)", "Speaker 2", "Priya (voice 2)", "New speaker…"]
    assert _saved(folder)["turns"][1]["speaker"] == "S3"  # found by its place, not its name
    view.select_row(2)
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *args: ("New speaker…", True)))
    view.change_speaker()
    # S4 is new; S2 keeps its number, though it now has one line, and a voice with no lines a label, not an id.
    assert view.transcript.names()["S4"] == "Speaker 4" and view.transcript.names()["S2"] == "Speaker 2"


# Naming cards


def _name_box(view, speaker_id):
    return next(box for box in view.findChildren(transcript_module.theme.DropDown) if box.property("speaker") == speaker_id)


def test_a_name_typed_but_not_saved_survives_the_cards_being_made_again(view):
    _name_box(view, "S2").setEditText("Pri")
    view.refresh()  # as after any other change
    assert _name_box(view, "S2").currentText() == "Pri"
    assert _name_box(view, "S3").currentText() == ""


def test_enter_in_a_name_box_saves_the_name(view, folder):
    box = _name_box(view, "S3")
    box.setEditText("Tom")
    box.lineEdit().returnPressed.emit()
    assert [s["name"] for s in _saved(folder)["speakers"]] == [None, None, "Tom"]
    assert view._table.item(2, SPEAKER).text() == "Tom"


def test_naming_a_voice_the_app_named_the_same_asks_first(view, folder, db, monkeypatch):
    priya = db.get_or_add_person("Priya")
    view.transcript.speaker("S3").update(person_id=priya.id, name="Priya", auto_named=True, match={"score": 0.8})
    view.transcript.save()
    view.refresh()
    asked = []
    _answer(monkeypatch, QMessageBox.StandardButton.Cancel, asked)
    view.name_speaker("S2", "Priya")
    assert asked[0][1].startswith("Priya's name is also on another voice that Afterword named by itself.")
    assert _saved(folder)["speakers"][1]["name"] is None  # Cancel: nothing changes

    _answer(monkeypatch, QMessageBox.StandardButton.No)
    view.name_speaker("S2", "Priya")
    speakers = {s["id"]: s for s in _saved(folder)["speakers"]}
    assert (speakers["S2"]["name"], speakers["S3"]["name"], speakers["S3"]["person_id"]) == ("Priya", None, None)
    assert view.notice() == ""

    view.undo()
    _answer(monkeypatch, QMessageBox.StandardButton.Yes)
    view.name_speaker("S2", "Priya")
    assert [s["id"] for s in _saved(folder)["speakers"]] == ["S1", "S3"]
    assert view.notice() == "Priya's two voices were combined (3 lines). Undo takes it back."


def test_a_voice_a_person_named_is_combined_at_once_and_said_so(view, folder, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *args: pytest.fail("nothing to ask")))
    view.name_speaker("S3", "Tom")
    view.name_speaker("S1", "tom")
    assert [s["id"] for s in _saved(folder)["speakers"]] == ["S2", "S3"]
    assert view.notice() == "Tom's two voices were combined (2 lines). Undo takes it back."


def test_save_name_and_confirm_name_say_how_they_differ(view):
    view.transcript.speaker("S3").update(name="Tom", auto_named=True)
    view.refresh()
    buttons = {button.text(): button for button in view.findChildren(QPushButton) if button.isVisibleTo(view)}
    assert buttons["Save name"].toolTip() == transcript_module.SAVE_TIP
    assert buttons["Confirm name"].toolTip() == transcript_module.CONFIRM_TIP


def test_a_naming_clip_button_plays_and_stops(view, monkeypatch):
    played = []
    monkeypatch.setattr(view._player, "play", lambda *args: played.append(args[1:3]))
    stops = []
    original_stop = view._player.stop
    monkeypatch.setattr(view._player, "stop", lambda: (stops.append(1), original_stop()))

    def clip_button(speaker_id):
        return view._clip_buttons[speaker_id]

    clip_button("S2").click()
    assert played == [(0.0, 8.0)] and clip_button("S2").text() == "Stop clip" and clip_button("S3").text() == "Play clip"
    view.refresh()  # the cards are made again while it plays
    assert clip_button("S2").text() == "Stop clip"
    clip_button("S2").click()
    assert stops and clip_button("S2").text() == "Play clip" and len(played) == 1


def test_leaving_the_transcript_stops_what_is_playing(view, monkeypatch):
    monkeypatch.setattr(view._player, "play", lambda *args: None)
    view.play_clip("S2")
    view.stop_playback()
    assert view._clip_buttons["S2"].text() == "Play clip"


# Dialogs


def test_copy_or_export_and_summary_windows_are_deleted_after_use(view, monkeypatch, qapp):
    monkeypatch.setattr(transcript_module.ExportDialog, "exec", lambda self: 0)
    view.export()
    monkeypatch.setattr(view, "summary_dialog", lambda: QDialog(view))
    monkeypatch.setattr(QDialog, "exec", lambda self: 0)
    view.show_summary()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert view.findChildren(QDialog) == []


# The To check card


def _flag_unsure(folder, row, word):
    """Make a line of the saved transcript one the speech engine was unsure of, at one word."""
    data = _saved(folder)
    turn = data["turns"][row]
    for item in turn["words"]:
        if item["w"].strip(",.?") == word:
            item["conf"] = 0.3
    turn["flags"] = [*turn["flags"], "low-confidence"]
    (folder / "transcript.json").write_text(json.dumps(data), encoding="utf-8")


def _check_items(view):
    return [view._checks.itemAt(i).widget() for i in range(view._checks.count())]


def test_the_to_check_card_lists_the_flagged_lines_and_a_click_goes_to_one(view, qapp):
    assert not view._check_card.isHidden()
    assert view.checks_shown() == [1, 3] and view._check_count.text() == "2"
    first = _check_items(view)[0]
    texts = [label.text() for label in first.findChildren(transcript_module.QLabel)]
    assert texts == ["00:00:09 · Speaker 2", "Fine by me.", "Sounds like Speaker 3?"]
    QTest.mouseClick(_check_items(view)[1], Qt.MouseButton.LeftButton)
    qapp.processEvents()
    assert view.current_row() == 3
    picked = [item for item in _check_items(view) if item.property("selected")]
    assert [item.row for item in picked] == [3]
    # The selected line's answers: Play and Edit, and no Looks right, for this is not about its words.
    assert [b.text() for b in picked[0].findChildren(QPushButton)] == ["Play", "Edit"]


def test_looks_right_takes_the_unsure_words_flag_off_and_undo_puts_it_back(qapp, db, folder):
    _flag_unsure(folder, 0, "Morning")
    page = TranscriptView(db)
    page.open(str(folder))
    try:
        page.select_row(0)
        item = _check_items(page)[0]
        assert item.row == 0
        assert "Unsure: Morning" in [label.text() for label in item.findChildren(transcript_module.QLabel)]
        looks_right = next(b for b in item.findChildren(QPushButton) if b.text() == "Looks right")
        looks_right.click()
        assert "low-confidence" not in _saved(folder)["turns"][0]["flags"]
        assert page.checks_shown() == [1, 3]
        page.undo()
        assert "low-confidence" in _saved(folder)["turns"][0]["flags"]
        assert page.checks_shown() == [0, 1, 3]
    finally:
        page.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def test_with_nothing_flagged_there_is_no_to_check_card(view):
    view.select_row(1)
    view.keep_speaker()
    view.select_row(3)
    view.keep_speaker()
    assert view._check_card.isHidden() and view.checks_shown() == []


def test_a_long_list_shows_a_cardful_from_the_selected_line_on(qapp, db, tmp_path):
    folder = tmp_path / "long"
    folder.mkdir()
    turns = [_turn(i * 2, "S1", f"Line {i}", suggested="S2") for i in range(30)]
    data = {"meta": {"mode": "board-room"}, "speakers": [_speaker("S1"), _speaker("S2")], "turns": turns}
    (folder / "transcript.json").write_text(json.dumps(data), encoding="utf-8")
    (folder / "meeting.json").write_text(json.dumps({"mode": "board-room"}), encoding="utf-8")
    page = TranscriptView(db)
    page.open(str(folder))
    try:
        shown = transcript_module.CHECKS_SHOWN
        assert page.checks_shown() == list(range(shown))
        assert page._checks_more.text() == f"{30 - shown} more flagged. Next flagged goes through them all."
        page.select_row(5)
        assert page.checks_shown()[0] == 5
        page.select_row(29)  # near the end, the card stays full
        assert page.checks_shown() == list(range(30 - shown, 30))
    finally:
        page.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def test_a_long_line_is_quoted_in_part_and_its_unsure_words_named():
    assert transcript_module.excerpt("short line") == "short line"
    quoted = transcript_module.excerpt("word " * 40, 30)
    assert quoted.endswith("…") and len(quoted) <= 31 and not quoted[:-1].endswith(" ")
    turn = {"text": "a b c", "flags": ["low-confidence"],
            "words": [{"w": w, "conf": c} for w, c in (("uh,", 0.2), ("fine", 0.9), ("uh", 0.1), ("SSH", 0.3))]}
    assert transcript_module.unsure_words(turn, 0.6) == ["uh", "SSH"]
    assert transcript_module.check_summary(turn, {}, 0.6) == "Unsure: uh, SSH"
