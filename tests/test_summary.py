"""Summaries by the AI service: the prompt, what is sent, saved summaries, the background service and their
place in Settings and on the transcript. The clients are stand-ins (ai_fakes.py): nothing goes online."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import anthropic
import openai
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from ai_fakes import CLAUDE, GROK, LOCAL, FakeClaude, FakeOpenAI, connection_error, make_meeting, status_error, switch_on
from app import ai, corrections, summary
from app.store.db import Database
from app.store.transcript import MeetingTranscript
from app.ui.ai_service import SUMMARY, WORDS, AIService
from app.ui.meeting_preview import MeetingPreview
from app.ui.settings_dialog import SettingsDialog
from app.ui.summary_dialog import PromptDialog, PromptEditor, SummaryDialog
from app.ui.transcript_view import TranscriptView

ANSWER = "## Overview\nThe budget was agreed.\n\n## Action items\n- Priya: send the figures, by Friday."


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def delete_windows(qapp):
    """Delete the windows a test made. Left to Python, a window held by a reference cycle can be destroyed
    after the application at the end of the run, which crashes Python (in the app they all have a parent)."""
    before = set(QApplication.topLevelWidgets())
    yield
    for widget in QApplication.topLevelWidgets():
        if widget not in before:
            widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    monkeypatch.setenv("AFTERWORD_DATA", str(folder))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))  # Settings reads the Startup folder from here
    return folder


@pytest.fixture
def db(data):
    database = Database(data / "app.db")
    database.set_owner("Alex")
    yield database
    database.close()


def service_for(db, data, client):
    """The service without the network watch, with the request made at once on this thread."""
    service = AIService(db, data, watch_network=False)
    service.client = client
    service.start_thread = lambda work: work()
    return service


# ---------------------------------------------------------------- the prompt


def test_the_default_prompt_is_used_until_the_user_writes_their_own(db):
    assert summary.prompt(db) == summary.DEFAULT_PROMPT and not summary.has_own_prompt(db)
    summary.set_prompt(db, "  List the action items only.  ")
    assert summary.prompt(db) == "List the action items only." and summary.has_own_prompt(db)
    summary.reset_prompt(db)
    assert summary.prompt(db) == summary.DEFAULT_PROMPT


def test_a_blank_prompt_or_the_default_itself_is_kept_as_use_the_default(db):
    summary.set_prompt(db, "   ")
    assert db.get_setting(summary.PROMPT_SETTING) == ""
    summary.set_prompt(db, summary.DEFAULT_PROMPT + "\n")
    assert db.get_setting(summary.PROMPT_SETTING) == ""  # so a better default in a later version reaches this user


def test_the_default_prompt_asks_for_the_usual_parts_of_a_summary():
    for heading in ("## Overview", "## Key points", "## Decisions", "## Action items", "## Open questions"):
        assert heading in summary.DEFAULT_PROMPT
    assert "Australian English" in summary.DEFAULT_PROMPT


# ---------------------------------------------------------------- what is sent


def test_the_transcript_goes_first_then_the_prompt_with_the_subject_and_attendees(tmp_path):
    text = summary.transcript_text(MeetingTranscript(make_meeting(tmp_path)))
    lines = text.splitlines()
    assert lines[0] == "Meeting transcript"
    assert "Subject: Budget review" in lines and "Attendees: Priya, Tom" in lines
    assert "[00:00:04] Speaker 1: Yes, Pria will send the figures by Friday." in lines
    content = summary.content(text, "Be brief.")
    assert content.startswith("<transcript>\nMeeting transcript") and content.endswith("</transcript>\n\nBe brief.")


def test_summarise_with_claude_or_an_openai_compatible_service():
    claude, grok = FakeClaude(answer=ANSWER), FakeOpenAI(answer=ANSWER)
    assert summary.summarise("[00:00:00] Alex: Hello.", "Summarise.", CLAUDE, claude) == ANSWER
    assert summary.summarise("[00:00:00] Alex: Hello.", "Summarise.", GROK, grok) == ANSWER
    assert claude.requests[0]["messages"][0]["content"].endswith("Summarise.")
    assert grok.requests[0]["model"] == "grok-4.3"


def test_a_summary_cut_off_at_its_length_limit_says_so():
    answer = summary.summarise("[00:00:00] Alex: Hello.", "Summarise.", CLAUDE, FakeClaude(answer=ANSWER, stop_reason="max_tokens"))
    assert answer.startswith(ANSWER) and "cut off" in answer


def test_an_empty_transcript_is_final():
    with pytest.raises(summary.SummaryError) as raised:
        summary.summarise("  ", "Summarise.", CLAUDE, FakeClaude())
    assert raised.value.final


# ---------------------------------------------------------------- saved summaries


def test_a_saved_summary_knows_when_the_transcript_has_changed_since(tmp_path):
    folder = make_meeting(tmp_path)
    transcript = MeetingTranscript(folder)
    text = summary.transcript_text(transcript)
    summary.mark_pending(folder)
    assert summary.save(folder, summary.new_summary(text, ANSWER, own_prompt=False, model="grok-4.3"))
    saved = summary.saved(folder)
    assert saved.text == ANSWER and saved.model == "grok-4.3" and not saved.own_prompt
    assert not summary.is_pending(folder)  # saving it ends the wait
    assert not summary.is_stale(saved, text)
    transcript.set_text(1, "Yes, Priya will send the figures on Monday.")
    assert summary.is_stale(saved, summary.transcript_text(MeetingTranscript(folder)))


def test_no_summary_is_saved_into_a_deleted_meeting(tmp_path):
    folder = tmp_path / "gone"
    assert not summary.save(folder, summary.new_summary("text", ANSWER, False, "m"))
    assert not folder.exists()


# ---------------------------------------------------------------- the service


def test_asking_for_a_summary_makes_and_saves_it_with_the_chosen_service(qapp, db, data, tmp_path):
    switch_on(db, data, service="xai")
    summary.set_prompt(db, "Action items only.")
    folder = make_meeting(tmp_path)
    client = FakeOpenAI(answer=ANSWER)
    service = service_for(db, data, client)
    results = []
    service.finished.connect(lambda *args: results.append(args))
    service.request(SUMMARY, str(folder))
    assert results == [(SUMMARY, str(folder), True, "")]
    saved = summary.saved(folder)
    assert saved.text == ANSWER and saved.own_prompt and saved.model == "grok-4.3"
    assert client.requests[0]["messages"][0]["content"].endswith("Action items only.")


def test_a_failure_is_kept_to_show_when_the_summary_is_opened(qapp, db, data, tmp_path):
    switch_on(db, data)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude(error=status_error(anthropic, "AuthenticationError", 401)))
    service.request(SUMMARY, str(folder))
    assert "did not accept the API key" in service.errors[(SUMMARY, str(folder))]
    assert summary.saved(folder) is None


def test_automatic_summaries_wait_while_offline_and_go_ahead_once_online(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True)
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, "2026-12-11T09:30:00+10:00", "own-laptop", "done")
    client = FakeClaude(answer=ANSWER)
    service = service_for(db, data, client)
    online = [False]
    service.online = lambda: online[0]

    service.transcript_ready(str(folder))
    assert summary.is_pending(folder) and not client.requests  # offline: it waits
    assert not (folder / corrections.PENDING_FILE).exists()  # corrections are not chosen

    online[0] = True
    service._connection_changed()  # what Windows' "the connection changed" notice calls
    assert summary.saved(folder).text == ANSWER and not summary.is_pending(folder)


def test_a_meeting_waiting_for_one_service_is_not_sent_to_another_chosen_since(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True)
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, None, "own-laptop", "done")
    client = FakeOpenAI(answer=ANSWER)
    service = service_for(db, data, client)
    service.online = lambda: False
    service.transcript_ready(str(folder))
    assert summary.marked_for(folder / summary.PENDING_FILE) == "anthropic"

    switch_on(db, data, automatic=True, service="openai")  # the user moves to another company meanwhile
    service.online = lambda: True
    service.run_pending()
    assert not client.requests and not summary.is_pending(folder)  # not sent; the Summary button still can
    service.request(SUMMARY, str(folder))
    assert summary.saved(folder).text == ANSWER


def test_a_meeting_marked_before_markers_named_a_service_still_goes(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True)
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, None, "own-laptop", "done")
    (folder / summary.PENDING_FILE).write_text("Waiting to be summarised when the computer is online.\n", encoding="utf-8")
    service = service_for(db, data, FakeClaude(answer=ANSWER))
    service.run_pending()
    assert summary.saved(folder).text == ANSWER


def test_a_connection_failure_keeps_the_meeting_waiting_and_tries_again_later(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True)
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, None, "own-laptop", "done")
    client = FakeClaude(answer=ANSWER, error=connection_error(anthropic))
    service = service_for(db, data, client)
    service.transcript_ready(str(folder))  # the system cannot tell whether it is online, so it tries
    assert summary.is_pending(folder) and service._retry.isActive()

    client.error = None
    service.run_pending()  # the retry timer, the next connection change, or the next start
    assert summary.saved(folder) is not None and not summary.is_pending(folder)


def test_an_answer_that_cannot_be_used_is_tried_three_times_then_stops_waiting(qapp, db, data, tmp_path):
    """Each try sends the whole transcript on the user's account, and would likely fail the same way."""
    switch_on(db, data, automatic=True)
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, None, "own-laptop", "done")
    client = FakeClaude(answer="")
    service = service_for(db, data, client)
    service.transcript_ready(str(folder))
    assert summary.is_pending(folder) and summary.tries(folder / summary.PENDING_FILE) == 1
    assert not service._retry.isActive()  # not tried again every few minutes
    assert summary.marked_for(folder / summary.PENDING_FILE) == "anthropic"  # the marker keeps its service
    service.run_pending()  # the next start, or the next connection change
    assert summary.is_pending(folder) and len(client.requests) == 2
    service.run_pending()
    assert not summary.is_pending(folder) and len(client.requests) == 3
    assert service.errors[(SUMMARY, str(folder))].startswith("The summary could not be made after 3 tries: The answer from Anthropic was empty.")
    service.run_pending()
    assert len(client.requests) == 3  # no fourth try


def test_a_summary_from_only_part_of_a_long_transcript_fails_with_what_to_do():
    text = "[00:00:00] Alex: " + "We went through the budget line by line. " * 600
    with pytest.raises(summary.SummaryError, match="OLLAMA_CONTEXT_LENGTH"):
        summary.summarise(text, "Summarise.", LOCAL, FakeOpenAI(answer=ANSWER, prompt_tokens=2048))


def test_a_refusal_stops_the_wait(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True, service="openai")
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, None, "own-laptop", "done")
    service = service_for(db, data, FakeOpenAI(refusal="No."))
    service.transcript_ready(str(folder))
    assert not summary.is_pending(folder) and "declined" in service.errors[(SUMMARY, str(folder))]


def test_nothing_is_marked_or_sent_unless_automatic(qapp, db, data, tmp_path):
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, None, "own-laptop", "done")
    client = FakeClaude()
    service = service_for(db, data, client)
    service.transcript_ready(str(folder))  # off
    switch_on(db, data, automatic=False)
    service.transcript_ready(str(folder))  # on, but only when asked
    assert not summary.is_pending(folder) and not client.requests


def test_once_the_service_is_on_new_meetings_are_checked_and_summarised_unless_the_user_said_not(db):
    db.set_setting(summary.ENABLED_SETTING, "1")  # never saved either choice
    assert summary.is_automatic(db) and corrections.is_automatic(db)
    db.set_setting(summary.AUTO_SETTING, "0")
    db.set_setting(corrections.ENABLED_SETTING, "0")
    assert not summary.is_automatic(db) and not corrections.is_on(db)


def test_one_request_at_a_time_with_the_one_asked_for_first(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True)
    first, second, asked = (make_meeting(tmp_path, name) for name in ("a", "b", "c"))
    for folder in (first, second):
        db.add_meeting(folder, None, "own-laptop", "done")
        summary.mark_pending(folder)
    started = []
    service = service_for(db, data, FakeClaude())
    service.start_thread = lambda work: started.append(work)  # held, as if the service were still answering
    service.run_pending()
    assert len(started) == 1 and service.running[1] in (str(first), str(second))
    service.request(SUMMARY, str(asked))
    assert service.waiting_behind(SUMMARY, str(asked)) and service._queue[0] == (SUMMARY, str(asked))
    started.pop(0)()
    assert service.running == (SUMMARY, str(asked))


def test_a_deleted_meeting_leaves_the_queue(qapp, db, data, tmp_path):
    switch_on(db, data)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude())
    service.start_thread = lambda work: None
    service.request(SUMMARY, str(make_meeting(tmp_path, "other")))
    service.request(SUMMARY, str(folder))
    service.forget(str(folder))
    assert not service.busy(SUMMARY, str(folder))


def test_the_system_says_whether_the_computer_is_online(qapp, db, data):
    service = AIService(db, data)  # Qt's network information, as the app uses it
    assert service.online() in (True, False, None)


# ---------------------------------------------------------------- Settings


def test_settings_choose_the_service_from_a_drop_down_with_its_model_and_key(qapp, db, data):
    dialog = SettingsDialog(db)
    assert not dialog._ai_on.isChecked() and dialog._service.currentText() == "Claude (Anthropic)"
    assert dialog._model.currentText() == "claude-sonnet-5-5" and "Anthropic" in dialog._privacy.text()
    assert dialog._service_form.isRowVisible(1) is False  # the web address is only for "Other"

    dialog._key.setText("sk-ant-1")  # typed for Claude, then the user looks at Grok
    dialog._service.setCurrentIndex(dialog._service.findData("xai"))
    assert dialog._model.currentText() == "grok-4.3" and dialog._key.text() == "" and "xAI" in dialog._privacy.text()
    dialog._key.setText(" xai-2 ")
    dialog._model.setCurrentText("grok-4.7")
    dialog._ai_on.setChecked(True)
    dialog._corrections.setChecked(True)
    dialog._auto_summary.setChecked(True)
    dialog._prompt.edit.setPlainText("Decisions and action items only.")
    dialog.accept()
    assert summary.is_automatic(db) and corrections.is_automatic(db)
    assert ai.choice(db, data) == ai.Choice("xai", "https://api.x.ai/v1", "grok-4.7", "xai-2")
    assert ai.load_key(data, "anthropic") == "sk-ant-1"  # both keys kept
    assert summary.prompt(db) == "Decisions and action items only."

    again = SettingsDialog(db)
    assert again._service.currentText() == "Grok (xAI)" and again._model.currentText() == "grok-4.7"
    assert again._remove_key.isEnabled() and again._key.text() == ""  # a saved key is never shown
    again._prompt.reset.click()
    again.accept()
    assert not summary.has_own_prompt(db)


def test_settings_offer_openais_fast_tier_with_what_it_costs(qapp, db, data):
    dialog = SettingsDialog(db)
    assert dialog._service_form.isRowVisible(3) is False  # Speed is for OpenAI alone
    dialog._service.setCurrentIndex(dialog._service.findData("openai"))
    assert dialog._service_form.isRowVisible(3)
    assert [dialog._speed.itemText(row) for row in range(dialog._speed.count())] == [
        "Standard: about 55 seconds and 3 US cents",
        "Fast: about 20 seconds and 6 US cents (3 times quicker, twice the price)",
    ]
    notes = " ".join(label.text() for label in dialog._speed.parentWidget().findChildren(QLabel))
    assert "30-minute meeting" in notes and "fast tier" in notes
    assert dialog._speed.currentData() == "" and dialog._current_choice().tier == ""  # Standard until the user chooses

    dialog._speed.setCurrentIndex(dialog._speed.findData(ai.OPENAI_FAST))
    assert dialog._current_choice().tier == "fast"
    dialog._key.setText("sk-1")
    dialog._ai_on.setChecked(True)
    dialog.accept()
    assert ai.choice(db, data) == ai.Choice("openai", "https://api.openai.com/v1", "gpt-6.1-terra", "sk-1", "fast")

    again = SettingsDialog(db)
    assert again._service_form.isRowVisible(3) and again._speed.currentData() == "fast"
    again._service.setCurrentIndex(again._service.findData("xai"))  # another service is never asked for it
    assert again._service_form.isRowVisible(3) is False and again._current_choice().tier == ""
    again._service.setCurrentIndex(again._service.findData("openai"))
    again._speed.setCurrentIndex(again._speed.findData(""))
    again.accept()
    assert ai.choice(db, data).tier == ""


def test_switching_the_service_on_ticks_the_word_check_and_automatic_work(qapp, db, data):
    assert SettingsDialog(db)._auto_summary.isChecked()  # ticked from the start
    db.set_setting(summary.AUTO_SETTING, "0")  # a Save while the service was off stored them unticked
    db.set_setting(corrections.ENABLED_SETTING, "0")
    dialog = SettingsDialog(db)
    assert not dialog._auto_summary.isChecked() and not dialog._corrections.isChecked()
    dialog._ai_on.setChecked(True)
    assert dialog._auto_summary.isChecked() and dialog._corrections.isChecked()

    switch_on(db, data)  # already on, with both unticked by the user: left as they are
    dialog = SettingsDialog(db)
    dialog._ai_on.setChecked(False)
    dialog._ai_on.setChecked(True)
    assert not dialog._auto_summary.isChecked() and not dialog._corrections.isChecked()


def test_settings_other_service_needs_a_web_address(qapp, db, data, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *args: warnings.append(args[2])))
    dialog = SettingsDialog(db)
    dialog._ai_on.setChecked(True)
    dialog._service.setCurrentIndex(dialog._service.findData("custom"))
    assert dialog._service_form.isRowVisible(1)
    dialog._model.setCurrentText("llama3")
    dialog.accept()
    assert "web address" in warnings[0] and not summary.is_on(db)
    dialog._address.setText("http://localhost:11434/v1")
    dialog.accept()  # Ollama on this computer needs no key
    assert summary.ready(db, data) and ai.choice(db, data).base_url == "http://localhost:11434/v1"


def test_settings_will_not_switch_on_without_a_key(qapp, db, data, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *args: warnings.append(args[1])))
    dialog = SettingsDialog(db)
    dialog._ai_on.setChecked(True)
    dialog.accept()
    assert warnings == ["AI service"] and not summary.is_on(db)


def test_settings_remove_the_key_of_the_service_shown_once_the_user_agrees(qapp, db, data, monkeypatch):
    switch_on(db, data)
    ai.save_key(data, "openai", "sk-o")
    dialog = SettingsDialog(db)
    asked = []

    def answer(parent, title, text, buttons, default):
        asked.append((text, default))
        return reply

    monkeypatch.setattr(QMessageBox, "question", staticmethod(answer))
    reply = QMessageBox.StandardButton.No
    dialog._remove_key.click()
    assert ai.load_key(data, "anthropic") is not None and dialog._remove_key.isEnabled()  # No keeps it
    assert asked[0] == (
        "Remove the saved key? Summaries and word checks stop until a key is added again.", QMessageBox.StandardButton.No
    )
    reply = QMessageBox.StandardButton.Yes
    dialog._remove_key.click()
    assert ai.load_key(data, "anthropic") is None and ai.load_key(data, "openai") == "sk-o"
    assert not dialog._remove_key.isEnabled()


def test_settings_test_the_key_and_load_models_in_the_background(qapp, db, data, monkeypatch):
    asked = []
    monkeypatch.setattr(ai, "check", lambda chosen, client=None: asked.append(("check", chosen.model, chosen.key)))
    monkeypatch.setattr(ai, "list_models", lambda chosen, client=None: ["gpt-6.1-terra", "gpt-6.2-sol"])
    dialog = SettingsDialog(db)
    dialog._service.setCurrentIndex(dialog._service.findData("openai"))
    dialog._key.setText("sk-try")
    dialog._start_key_check()
    dialog._ai_worker.wait(5000)
    QApplication.processEvents()
    assert asked == [("check", "gpt-6.1-terra", "sk-try")] and "works" in dialog._key_status.text()
    dialog._start_model_list()
    dialog._ai_worker.wait(5000)
    QApplication.processEvents()
    assert [dialog._model.itemText(i) for i in range(dialog._model.count())] == ["gpt-6.1-terra", "gpt-6.2-sol"]
    assert "2 models" in dialog._key_status.text()


def test_settings_section_is_present(qapp, db):
    dialog = SettingsDialog(db)
    assert any(label.text() == "AI SUMMARIES AND CORRECTIONS (OPTIONAL)" for label in dialog.findChildren(QLabel))


# ---------------------------------------------------------------- the prompt editor and the summary


def test_the_prompt_editor_resets_to_the_default(qapp):
    editor = PromptEditor("My own prompt")
    assert editor.reset.isEnabled() and not editor.is_default()
    editor.reset.click()
    assert editor.text() == summary.DEFAULT_PROMPT and editor.is_default() and not editor.reset.isEnabled()


def test_the_prompt_dialog_saves_the_prompt(qapp, db):
    dialog = PromptDialog(db)
    dialog.editor.edit.setPlainText("Three bullet points.")
    dialog.accept()
    assert summary.prompt(db) == "Three bullet points."


def test_the_summary_button_shows_only_when_the_service_is_on(qapp, db, data, tmp_path):
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude())
    view = TranscriptView(db, ai_service=service)
    view.open(str(folder))
    assert view._buttons["summary"].isHidden()
    switch_on(db, data)
    view.refresh()
    assert not view._buttons["summary"].isHidden()
    assert TranscriptView(db)._buttons["summary"].isHidden()  # no service, no button


def test_the_summary_dialog_summarises_shows_and_copies(qapp, db, data, tmp_path):
    switch_on(db, data)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude(answer=ANSWER))
    dialog = SummaryDialog(MeetingTranscript(folder), db, service, "Thu 11 Dec 2026, 09:30")
    assert dialog.buttons["summarise"].text() == "Summarise" and not dialog.buttons["copy"].isEnabled()
    assert "Anthropic" in dialog.status.text()
    dialog.buttons["summarise"].click()
    assert "The budget was agreed." in dialog.view.toPlainText()
    assert dialog.buttons["summarise"].text() == "Summarise again" and dialog.buttons["copy"].isEnabled()
    assert "Written by Claude Sonnet 5.5" in dialog.status.text()
    dialog.buttons["copy"].click()
    clipboard = QApplication.clipboard()
    assert "Priya: send the figures" in clipboard.text() and "<li" in clipboard.mimeData().html()
    # Qt's offscreen platform, used by the tests, crashes at exit while it still holds formatted text.
    # The app on Windows does not (checked); clearing it here keeps the test run's exit clean.
    clipboard.clear()

    transcript = MeetingTranscript(folder)
    transcript.set_word_suggestions({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    waiting = SummaryDialog(transcript, db, service)
    assert "Suggested word corrections are waiting" in waiting.status.text()
    waiting.done(0)

    transcript.accept_word_suggestion(1, 0)
    reopened = SummaryDialog(transcript, db, service)
    assert "changed since" in reopened.status.text()
    reopened.done(0)
    dialog.done(0)


def test_the_summary_is_shown_while_it_is_written(qapp, db, data, tmp_path):
    """The first words show after a few seconds, not once the whole summary has come (benchmarks/results.json)."""
    switch_on(db, data)
    folder = make_meeting(tmp_path)
    claude = FakeClaude(answer=ANSWER)
    service = service_for(db, data, claude)
    service.writing_every = 0  # every piece, so the test sees each
    dialog = SummaryDialog(MeetingTranscript(folder), db, service)
    preview = MeetingPreview(db, service)
    preview.show_meeting(str(folder))
    seen = []

    def during(written):
        seen.append(written)
        if written.startswith("## Overview\nThe budget") and "##" not in written[2:]:  # before the next heading
            assert service.draft(str(folder)) == written
            assert "The budget" in dialog.view.toPlainText() and "is writing the summary" in dialog.status.text()
            assert not dialog.buttons["copy"].isEnabled() and not dialog.buttons["summarise"].isEnabled()
            assert [name for name, _ in preview._cards] == ["overview"] and "is writing the summary" in preview.status.text()

    claude.during = during
    dialog.buttons["summarise"].click()
    assert len(seen) > 3
    assert service.draft(str(folder)) == ""  # dropped once the answer came
    assert "Written by Claude Sonnet 5.5" in dialog.status.text() and dialog.buttons["copy"].isEnabled()
    assert [name for name, _ in preview._cards] == ["overview", "action items"]
    dialog.done(0)


def test_only_the_summary_is_streamed(qapp, db, data, tmp_path):
    switch_on(db, data, service="openai", words=True)
    folder = make_meeting(tmp_path)
    client = FakeOpenAI(answer='{"corrections": []}')
    service = service_for(db, data, client)
    service.request(WORDS, str(folder))
    client.answer = ANSWER
    service.request(SUMMARY, str(folder))
    assert ["stream" in request for request in client.requests] == [False, True]
    assert summary.saved(folder).text == ANSWER


def test_the_summary_dialog_says_when_the_service_is_off(qapp, db, data, tmp_path):
    folder = make_meeting(tmp_path)
    dialog = SummaryDialog(MeetingTranscript(folder), db, service_for(db, data, FakeClaude()))
    assert "The AI service is off" in dialog.status.text() and not dialog.buttons["summarise"].isEnabled()
    dialog.done(0)


def test_openai_errors_reach_the_summary_too(qapp, db, data, tmp_path):
    switch_on(db, data, service="openai")
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeOpenAI(error=status_error(openai, "RateLimitError", 429)))
    service.request(SUMMARY, str(folder))
    assert "OpenAI is busy" in service.errors[(SUMMARY, str(folder))]
