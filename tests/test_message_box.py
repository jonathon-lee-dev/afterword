"""The app's own message and input boxes (app/ui/message_box.py), which QMessageBox's and QInputDialog's
static functions show: what they say, what their buttons say, and what they answer."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QInputDialog, QLineEdit, QListWidget, QMessageBox

import app.ui  # noqa: F401  (points the static functions at the app's boxes)
from app.ui.main_window import confirm_delete
from app.ui.message_box import MessageBox, split_message

B = QMessageBox.StandardButton


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _then(act):
    """Run `act` on the box once it is showing."""
    QTimer.singleShot(0, lambda: act(QApplication.activeModalWidget()))


def _buttons(box: MessageBox) -> list[tuple[str, str]]:
    footer = box.findChild(type(box._footer), "message_footer")
    row = footer.layout()
    found = [row.itemAt(i).widget() for i in range(row.count())]
    return [(button.text(), button.property("kind")) for button in found if button is not None]


def test_a_question_is_headed_by_the_sentence_that_asks_it():
    heading, body, note = split_message(
        "Processing in progress",
        "A meeting is still being processed. Quit anyway? The recording is kept.",
    )
    assert heading == "Quit anyway?"
    assert body == "A meeting is still being processed. The recording is kept."
    assert note == ""


def test_a_short_first_sentence_is_the_heading_and_later_paragraphs_the_note():
    assert split_message("Still recording", "This meeting is being recorded. Stop the recording first, then delete it.") == (
        "This meeting is being recorded", "Stop the recording first, then delete it.", "",
    )
    assert split_message("Afterword updated", "Afterword is updated to 0.2.48.") == ("Afterword is updated to 0.2.48", "", "")
    assert split_message("Delete voiceprint", "Delete this voiceprint?\n\nFrom 16 Dec") == ("Delete this voiceprint?", "", "From 16 Dec")


def test_long_or_odd_words_stay_under_the_title():
    error = "Could not save the change: " + "x" * 120
    assert split_message("Not saved", error) == ("Not saved", error, "")
    folder = "The folder could not be moved to the Recycle Bin:\nC:\\meetings\\one\n\nClose the file and try again."
    assert split_message("Could not delete the meeting", folder) == (
        "Could not delete the meeting", "The folder could not be moved to the Recycle Bin:\nC:\\meetings\\one", "Close the file and try again.",
    )


def test_a_delete_question_names_its_buttons_and_answers_yes_for_the_red_one(qapp):
    seen = []

    def press(box):
        seen.append((box.windowTitle(), box.heading.text(), _buttons(box)))
        box.button(B.Yes).click()

    _then(press)
    answer = QMessageBox.question(None, "Delete person", "Delete Priya Shah and their saved voiceprints? Their lines stay.", B.Yes | B.No, B.No)
    assert answer == B.Yes
    assert seen == [("Delete person", "Delete Priya Shah and their saved voiceprints?", [("Delete person", "destructive"), ("Cancel", "plain")])]


def test_escape_answers_no_and_the_default_is_the_one_asked_for(qapp):
    defaults = []

    def escape(box):
        defaults.append(box.button(B.No).isDefault())
        QTest.keyClick(box, Qt.Key.Key_Escape)

    _then(escape)
    assert QMessageBox.question(None, "Stop processing", "Stop processing this meeting?", B.Yes | B.No, B.No) == B.No
    assert defaults == [True]


def test_three_answers_keep_cancel_apart_on_the_left(qapp):
    seen = []

    def look(box):
        seen.append(_buttons(box))
        box.button(B.No).click()

    _then(look)
    assert QMessageBox.question(None, "Same person?", "Are they the same person?", B.Yes | B.No | B.Cancel, B.Cancel) == B.No
    assert seen == [[("Cancel", "plain"), ("Same person", "primary"), ("Not the same", "plain")]]


def test_a_question_with_no_names_for_its_buttons_still_says_yes_and_no(qapp):
    seen = []
    _then(lambda box: (seen.append(_buttons(box)), box.reject()))
    assert QMessageBox.question(None, "Something new", "Go ahead?") == B.No
    assert seen == [[("Yes", "primary"), ("No", "plain")]]


def test_a_note_has_one_ok_and_answers_ok_even_when_closed(qapp):
    seen = []
    _then(lambda box: (seen.append(_buttons(box)), box.reject()))
    assert QMessageBox.information(None, "Afterword updated", "Afterword is updated to 0.2.48.") == B.Ok
    _then(lambda box: box.button(B.Ok).click())
    assert QMessageBox.warning(None, "Not saved", "Could not save the change: disk full") == B.Ok
    assert seen == [[("OK", "primary")]]


def test_a_name_from_outside_is_shown_as_it_is(qapp):
    subject = 'Budget <img src="file://attacker.example/x.png"> review'
    seen = []
    _then(lambda box: (seen.append([label.textFormat() for label in box.findChildren(type(box.heading))]), box.reject()))
    QMessageBox.information(None, "Email", f"{subject} does not look like an email address.")
    assert seen and set(seen[0]) == {Qt.TextFormat.PlainText}


def test_get_text_answers_what_was_typed_and_whether_it_was_kept(qapp):
    def type_and_continue(box):
        field = box.findChild(QLineEdit)
        assert field.text() == "Alex" and box.button(B.Ok).text() == "Continue"
        field.setText("Alex Morgan")
        box.button(B.Ok).click()

    _then(type_and_continue)
    assert QInputDialog.getText(None, "Welcome to Afterword", "Your name:", text="Alex") == ("Alex Morgan", True)
    _then(lambda box: box.button(B.Cancel).click())
    assert QInputDialog.getText(None, "Add person", "Their name:")[1] is False


def test_get_multiline_text_keeps_the_lines(qapp):
    _then(lambda box: box.button(B.Ok).click())
    assert QInputDialog.getMultiLineText(None, "Edit line", "What was said:", "one\ntwo") == ("one\ntwo", True)


def test_get_item_answers_the_picked_name(qapp):
    def pick(box):
        assert box.heading.text() == "Who said this line?"
        choices = box.findChild(QListWidget, "message_choices")
        assert choices.currentRow() == 1
        choices.setCurrentRow(2)
        box.button(B.Ok).click()

    _then(pick)
    assert QInputDialog.getItem(None, "Change speaker", "Who said this line?", ["Priya", "Tom", "New speaker…"], 1, False) == ("New speaker…", True)
    _then(lambda box: box.reject())
    assert QInputDialog.getItem(None, "Change speaker", "Who said this line?", ["Priya"], 0, False) == ("", False)


def test_delete_meeting_starts_on_cancel_and_can_forget_the_voices(qapp):
    seen = []

    def tick_and_delete(box):
        seen.append(box.button(B.Cancel).isDefault())
        box.findChild(QCheckBox).setChecked(True)
        box.button(B.Yes).click()

    _then(tick_and_delete)
    assert confirm_delete(None, "Wed 16 Dec 2026, 17:08", ["Priya Shah", "Tom"]) == (True, True)
    assert seen == [True]
    _then(lambda box: QTest.keyClick(box, Qt.Key.Key_Escape))
    assert confirm_delete(None, "Wed 16 Dec 2026, 17:08", []) == (False, False)


def test_a_note_can_offer_a_way_to_act_on_it_named_by_its_title(qapp):
    seen = []

    def act(box):
        seen.append(_buttons(box))
        box.button(B.Open).click()

    _then(act)
    answer = QMessageBox.warning(None, "Could not delete the meeting", "The folder could not be moved.", B.Ok | B.Open)
    assert answer == B.Open
    assert seen == [[("Show folder", "plain"), ("OK", "primary")]]
    _then(lambda box: box.reject())  # closing it is OK, not the action
    assert QMessageBox.critical(None, "Afterword", "Something went wrong: x", B.Ok | B.Open) == B.Ok


def test_open_settings_from_check_words_opens_the_ai_page(qapp, monkeypatch):
    from app.ui import main_window as main_module

    pages = []
    window = type("W", (), {})()  # only what open_settings reads
    window.db, window._library_sync, window.update_blocker = None, None, lambda: None
    window.preview_look = lambda choice: None
    window._closing_dialogs, window._delete_closed_dialogs = [], lambda: None
    monkeypatch.setattr(main_module, "SettingsDialog", lambda *a, **k: type("D", (), {
        "show_ai_page": lambda self: pages.append("ai"), "exec": lambda self: 0, "update_to_install": None})())
    main_module.MainWindow.open_settings(window, ai_page=True)
    assert pages == ["ai"]
