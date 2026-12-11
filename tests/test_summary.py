"""Summaries by Claude: the prompt, the key, the request, saved summaries, the background service and
their place in Settings and on the transcript. The Anthropic client is a stand-in: nothing goes online."""

import json
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import anthropic
import httpx2
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from app import summary
from app.store.db import Database
from app.store.transcript import MeetingTranscript
from app.ui import settings_dialog as settings_module
from app.ui.settings_dialog import SettingsDialog
from app.ui.summaries import SummaryService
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


def make_meeting(root, name="2026-12-11_093000", turns=None, subject="Budget review"):
    folder = root / "meetings" / name
    folder.mkdir(parents=True)
    turns = turns if turns is not None else [
        {"start": 0, "end": 3, "speaker": "S1", "track": "mic", "text": "Shall we agree the budget?", "flags": [], "words": []},
        {"start": 4, "end": 7, "speaker": "S2", "track": "system", "text": "Yes, I will send the figures by Friday.", "flags": [], "words": []},
    ]
    transcript = {
        "meta": {"mode": "own-laptop"},
        "speakers": [
            {"id": "S1", "track": "mic", "name": "Alex", "person_id": 1},
            {"id": "S2", "track": "system", "name": "Priya", "person_id": 2},
        ],
        "turns": turns,
    }
    (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
    meeting = {"mode": "own-laptop", "started_at": "2026-12-11T09:30:00+10:00", "attendee_names": ["Priya", "Tom"]}
    if subject:
        meeting["calendar"] = {"subject": subject}
    (folder / "meeting.json").write_text(json.dumps(meeting), encoding="utf-8")
    return folder


class _Stream:
    """What client.beta.messages.stream(...) gives: a context manager whose stream has get_final_message()."""

    def __init__(self, client, request):
        self._client, self._request = client, request

    def __enter__(self):
        return self._client.answer_for(self._request)

    def __exit__(self, *args):
        return False


class FakeClient:
    """Stands in for anthropic.Anthropic: records each request and answers with `answer`, or raises `error`."""

    def __init__(self, answer=ANSWER, stop_reason="end_turn", error=None):
        self.requests = []
        self.answer, self.stop_reason, self.error = answer, stop_reason, error
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **request: _Stream(self, request)))
        self.models = SimpleNamespace(retrieve=self._retrieve)

    def answer_for(self, request):
        self.requests.append(request)
        if self.error:
            raise self.error
        content = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=self.answer)]
        message = SimpleNamespace(stop_reason=self.stop_reason, content=content)
        return SimpleNamespace(get_final_message=lambda: message)

    def _retrieve(self, model):
        self.requests.append({"retrieve": model})
        if self.error:
            raise self.error


def status_error(cls, code, message="error"):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(message, response=httpx2.Response(code, request=request), body=None)


def connection_error():
    return anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))


def service_for(db, data, client):
    """The service without the network watch, with the request made at once on this thread."""
    service = SummaryService(db, data, watch_network=False)
    service.client = client
    service.start_thread = lambda work: work()
    return service


def switch_on(db, data, automatic=False):
    db.set_setting(summary.ENABLED_SETTING, "1")
    db.set_setting(summary.AUTO_SETTING, "1" if automatic else "0")
    summary.save_key(data, "sk-ant-test")


# ---------------------------------------------------------------- the prompt and the key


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


def test_the_key_is_kept_encrypted_in_the_data_folder_not_the_database(db, data):
    assert summary.load_key(data) is None and not summary.ready(db, data)
    summary.save_key(data, "  sk-ant-secret-123  \n")
    assert summary.load_key(data) == "sk-ant-secret-123"
    assert b"sk-ant-secret-123" not in (data / summary.KEY_FILE).read_bytes() or os.name != "nt"
    assert not any("sk-ant" in str(value) for value in (db.get_setting(k) for k in ("summary_key", summary.PROMPT_SETTING)))
    db.set_setting(summary.ENABLED_SETTING, "1")
    assert summary.ready(db, data)
    summary.forget_key(data)
    assert summary.load_key(data) is None and not summary.ready(db, data)


def test_an_unreadable_key_file_counts_as_no_key(data):
    data.mkdir(parents=True, exist_ok=True)
    (data / summary.KEY_FILE).write_bytes(b"not encrypted for this user")
    if os.name == "nt":
        assert summary.load_key(data) is None


# ---------------------------------------------------------------- the request


def test_the_transcript_goes_first_then_the_prompt_with_the_subject_and_attendees(tmp_path):
    folder = make_meeting(tmp_path)
    text = summary.transcript_text(MeetingTranscript(folder))
    lines = text.splitlines()
    assert lines[0] == "Meeting transcript"
    assert "Subject: Budget review" in lines and "Attendees: Priya, Tom" in lines
    assert "[00:00:04] Priya: Yes, I will send the figures by Friday." in lines

    request = summary.request(text, "Be brief.")
    assert request["model"] == "claude-sonnet-5-5"
    assert request["fallbacks"] == "default" and request["betas"] == [summary.FALLBACK_BETA]
    assert request["output_config"] == {"effort": "medium"}
    assert "thinking" not in request and "temperature" not in request
    content = request["messages"][0]["content"]
    assert content.startswith("<transcript>\nMeeting transcript") and content.endswith("</transcript>\n\nBe brief.")


def test_summarise_returns_the_text_of_the_answer_only():
    client = FakeClient()
    assert summary.summarise("[00:00:00] Alex: Hello.", "Summarise.", "sk-ant-test", client) == ANSWER
    assert len(client.requests) == 1


def test_a_summary_cut_off_at_its_length_limit_says_so():
    answer = summary.summarise("[00:00:00] Alex: Hello.", "Summarise.", "key", FakeClient(stop_reason="max_tokens"))
    assert answer.startswith(ANSWER) and "cut off" in answer


@pytest.mark.parametrize(
    "error, words, try_later",
    [
        (lambda: status_error(anthropic.AuthenticationError, 401), "did not accept the API key", False),
        (lambda: status_error(anthropic.PermissionDeniedError, 403), "not allowed", False),
        (lambda: status_error(anthropic.RateLimitError, 429), "busy", True),
        (lambda: status_error(anthropic.BadRequestError, 400, "Your credit balance is too low"), "credit balance is too low", False),
        (lambda: status_error(anthropic.InternalServerError, 529), "error 529", True),
        (connection_error, "Could not reach Anthropic", True),
    ],
)
def test_errors_are_put_in_words_and_say_whether_to_try_later(error, words, try_later):
    with pytest.raises(summary.SummaryError) as raised:
        summary.summarise("[00:00:00] Alex: Hello.", "Summarise.", "key", FakeClient(error=error()))
    assert words in str(raised.value) and raised.value.try_later == try_later and not raised.value.final


def test_a_refusal_or_an_empty_transcript_is_final():
    with pytest.raises(summary.SummaryError) as raised:
        summary.summarise("[00:00:00] Alex: Hello.", "Summarise.", "key", FakeClient(stop_reason="refusal"))
    assert raised.value.final
    with pytest.raises(summary.SummaryError) as raised:
        summary.summarise("  ", "Summarise.", "key", FakeClient())
    assert raised.value.final


def test_checking_the_key_asks_for_the_model_and_spends_nothing():
    client = FakeClient()
    summary.check_key("key", client)
    assert client.requests == [{"retrieve": "claude-sonnet-5-5"}]
    with pytest.raises(summary.SummaryError, match="did not accept"):
        summary.check_key("key", FakeClient(error=status_error(anthropic.AuthenticationError, 401)))


# ---------------------------------------------------------------- saved summaries


def test_a_saved_summary_knows_when_the_transcript_has_changed_since(tmp_path):
    folder = make_meeting(tmp_path)
    transcript = MeetingTranscript(folder)
    text = summary.transcript_text(transcript)
    summary.mark_pending(folder)
    assert summary.save(folder, summary.new_summary(text, ANSWER, own_prompt=False))
    saved = summary.saved(folder)
    assert saved.text == ANSWER and saved.model == summary.MODEL and not saved.own_prompt
    assert not summary.is_pending(folder)  # saving it ends the wait
    assert not summary.is_stale(saved, text)
    transcript.set_text(1, "Yes, I will send the figures on Monday.")
    assert summary.is_stale(saved, summary.transcript_text(MeetingTranscript(folder)))


def test_no_summary_is_saved_into_a_deleted_meeting(tmp_path):
    folder = tmp_path / "gone"
    assert not summary.save(folder, summary.new_summary("text", ANSWER, False))
    assert not folder.exists()


# ---------------------------------------------------------------- the service


def test_asking_for_a_summary_makes_and_saves_it(qapp, db, data, tmp_path):
    switch_on(db, data)
    summary.set_prompt(db, "Action items only.")
    folder = make_meeting(tmp_path)
    client = FakeClient()
    service = service_for(db, data, client)
    results = []
    service.finished.connect(lambda *args: results.append(args))
    service.request(str(folder))
    assert results == [(str(folder), True, "")]
    assert summary.saved(folder).text == ANSWER and summary.saved(folder).own_prompt
    assert client.requests[0]["messages"][0]["content"].endswith("Action items only.")


def test_a_failure_is_kept_to_show_when_the_summary_is_opened(qapp, db, data, tmp_path):
    switch_on(db, data)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClient(error=status_error(anthropic.AuthenticationError, 401)))
    service.request(str(folder))
    assert "did not accept the API key" in service.errors[str(folder)]
    assert summary.saved(folder) is None


def test_automatic_summaries_wait_while_offline_and_go_ahead_once_online(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True)
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, "2026-12-11T09:30:00+10:00", "own-laptop", "done")
    client = FakeClient()
    service = service_for(db, data, client)
    online = [False]
    service.online = lambda: online[0]

    service.transcript_ready(str(folder))
    assert summary.is_pending(folder) and not client.requests  # offline: it waits

    online[0] = True
    service._connection_changed()  # what Windows' "the connection changed" notice calls
    assert summary.saved(folder).text == ANSWER and not summary.is_pending(folder)


def test_a_connection_failure_keeps_the_meeting_waiting_and_tries_again_later(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True)
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, None, "own-laptop", "done")
    client = FakeClient(error=connection_error())
    service = service_for(db, data, client)
    service.transcript_ready(str(folder))  # the system cannot tell whether it is online, so it tries
    assert summary.is_pending(folder) and service._retry.isActive()

    client.error = None
    service.run_pending()  # the retry timer, the next connection change, or the next start
    assert summary.saved(folder) is not None and not summary.is_pending(folder)


def test_a_refusal_stops_the_wait(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True)
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, None, "own-laptop", "done")
    service = service_for(db, data, FakeClient(stop_reason="refusal"))
    service.transcript_ready(str(folder))
    assert not summary.is_pending(folder) and "declined" in service.errors[str(folder)]


def test_nothing_is_marked_or_sent_unless_summaries_are_automatic(qapp, db, data, tmp_path):
    folder = make_meeting(tmp_path)
    db.add_meeting(folder, None, "own-laptop", "done")
    client = FakeClient()
    service = service_for(db, data, client)
    service.transcript_ready(str(folder))  # off
    switch_on(db, data, automatic=False)
    service.transcript_ready(str(folder))  # on, but only when asked
    assert not summary.is_pending(folder) and not client.requests


def test_one_summary_at_a_time_with_the_one_asked_for_first(qapp, db, data, tmp_path):
    switch_on(db, data, automatic=True)
    first, second, asked = (make_meeting(tmp_path, name) for name in ("a", "b", "c"))
    for folder in (first, second):
        db.add_meeting(folder, None, "own-laptop", "done")
        summary.mark_pending(folder)
    started = []
    service = service_for(db, data, FakeClient())
    service.start_thread = lambda work: started.append(work)  # held, as if Anthropic were still answering
    service.started.connect(lambda folder: None)
    service.run_pending()
    assert len(started) == 1 and service.running in (str(first), str(second))
    service.request(str(asked))
    assert service.waiting_behind(str(asked)) and service._queue[0] == str(asked)
    started.pop(0)()
    assert service.running == str(asked)


def test_a_deleted_meeting_leaves_the_queue(qapp, db, data, tmp_path):
    switch_on(db, data)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClient())
    service.start_thread = lambda work: None
    service.request(str(make_meeting(tmp_path, "other")))
    service.request(str(folder))
    service.forget(str(folder))
    assert not service.busy(str(folder))


def test_the_system_says_whether_the_computer_is_online(qapp, db, data):
    service = SummaryService(db, data)  # Qt's network information, as the app uses it
    assert service.online() in (True, False, None)


# ---------------------------------------------------------------- the screens


def test_settings_switch_summaries_on_with_a_key_automatic_and_a_prompt(qapp, db, data):
    dialog = SettingsDialog(db)
    assert not dialog._summaries.isChecked() and not dialog._remove_key.isEnabled()
    assert dialog._prompt.text() == summary.DEFAULT_PROMPT and not dialog._prompt.reset.isEnabled()
    dialog._summaries.setChecked(True)
    dialog._auto_summary.setChecked(True)
    dialog._key.setText(" sk-ant-new ")
    dialog._prompt.edit.setPlainText("Decisions and action items only.")
    assert dialog._prompt.reset.isEnabled()
    dialog.accept()
    assert summary.is_automatic(db) and summary.load_key(data) == "sk-ant-new"
    assert summary.prompt(db) == "Decisions and action items only."

    again = SettingsDialog(db)
    assert again._summaries.isChecked() and again._auto_summary.isChecked() and again._remove_key.isEnabled()
    assert again._key.text() == ""  # a saved key is never shown
    again._prompt.reset.click()
    assert again._prompt.text() == summary.DEFAULT_PROMPT
    again.accept()
    assert not summary.has_own_prompt(db)


def test_settings_will_not_switch_summaries_on_without_a_key(qapp, db, data, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *args: warnings.append(args[1])))
    dialog = SettingsDialog(db)
    dialog._summaries.setChecked(True)
    dialog.accept()
    assert warnings == ["Anthropic API key"] and not summary.is_on(db)


def test_settings_remove_the_key(qapp, db, data):
    switch_on(db, data)
    dialog = SettingsDialog(db)
    dialog._remove_key.click()
    assert summary.load_key(data) is None and not dialog._remove_key.isEnabled()


def test_settings_test_the_key_in_the_background(qapp, db, data, monkeypatch):
    checked = []
    monkeypatch.setattr(summary, "check_key", lambda key, client=None: checked.append(key))
    dialog = SettingsDialog(db)
    dialog._key.setText("sk-ant-try")
    dialog._start_key_check()
    dialog._key_worker.wait(5000)
    QApplication.processEvents()
    assert checked == ["sk-ant-try"] and "works" in dialog._key_status.text()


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


def test_the_summary_button_shows_only_when_summaries_are_on(qapp, db, data, tmp_path):
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClient())
    view = TranscriptView(db, summaries=service)
    view.open(str(folder))
    assert view._buttons["summary"].isHidden()
    switch_on(db, data)
    view.refresh()
    assert not view._buttons["summary"].isHidden()
    assert TranscriptView(db)._buttons["summary"].isHidden()  # no service, no button


def test_the_summary_dialog_summarises_shows_and_copies(qapp, db, data, tmp_path):
    switch_on(db, data)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClient())
    dialog = SummaryDialog(MeetingTranscript(folder), db, service, "Thu 11 Dec 2026, 09:30")
    assert dialog.buttons["summarise"].text() == "Summarise" and not dialog.buttons["copy"].isEnabled()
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

    MeetingTranscript(folder).set_text(0, "Shall we agree the whole budget?")
    reopened = SummaryDialog(MeetingTranscript(folder), db, service)
    assert "changed since" in reopened.status.text()
    reopened.done(0)
    dialog.done(0)


def test_the_summary_dialog_says_when_summaries_are_off(qapp, db, data, tmp_path):
    folder = make_meeting(tmp_path)
    dialog = SummaryDialog(MeetingTranscript(folder), db, service_for(db, data, FakeClient()))
    assert "Summaries are off" in dialog.status.text() and not dialog.buttons["summarise"].isEnabled()
    dialog.done(0)


def test_settings_section_is_present(qapp, db):
    dialog = SettingsDialog(db)
    assert any(label.text() == "MEETING SUMMARIES (OPTIONAL)" for label in dialog.findChildren(settings_module.QLabel))
