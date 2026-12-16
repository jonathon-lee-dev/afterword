"""The tokens each request to the AI service used: read from either kind of service, kept with the summary,
recorded in the usage file and added up for Settings. The clients are stand-ins (ai_fakes.py): nothing goes online."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
from datetime import datetime

import openai
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel

from ai_fakes import CLAUDE, GROK, LOCAL, OPENAI, FakeClaude, FakeOpenAI, connection_error, make_meeting, switch_on
from app import ai, ai_usage, summary
from app.store.db import Database
from app.store.transcript import MeetingTranscript
from app.ui.ai_service import SUMMARY, WORDS, AIService
from app.ui.settings_dialog import SettingsDialog
from app.ui.summary_dialog import SummaryDialog


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def delete_windows(qapp):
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
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    return folder


@pytest.fixture
def db(data):
    database = Database(data / "app.db")
    database.set_owner("Alex")
    yield database
    database.close()


def service_for(db, data, client):
    service = AIService(db, data, watch_network=False)
    service.client = client
    service.start_thread = lambda work: work()
    return service


# ---------------------------------------------------------------- reading the count from each kind of service


def test_each_kind_of_service_reports_the_tokens_it_used():
    spent = []
    ai.complete(CLAUDE, "Hello", client=FakeClaude(usage=(1000, 250, 0, 0)), spent=spent.append)
    ai.complete(OPENAI, "Hello", client=FakeOpenAI(usage=(1500, 400)), spent=spent.append)
    assert spent == [ai.Usage(1000, 250), ai.Usage(1500, 400)]


def test_what_claude_read_from_its_cache_still_counts_as_read():
    spent = []
    ai.complete(CLAUDE, "Hello", client=FakeClaude(usage=(10, 250, 600, 400)), spent=spent.append)
    assert spent == [ai.Usage(1010, 250)]


def test_an_answer_that_is_refused_or_unreadable_was_still_paid_for():
    spent = []
    with pytest.raises(ai.AIError):
        ai.complete(CLAUDE, "Hello", client=FakeClaude(stop_reason="refusal"), spent=spent.append)
    with pytest.raises(ai.AIError):
        ai.complete_json(GROK, "Hello", {"type": "object"}, client=FakeOpenAI(answer="not json"), spent=spent.append)
    assert spent == [ai.Usage(1200, 300), ai.Usage(1500, 400)]


def test_nothing_is_reported_when_the_service_gives_no_count_or_no_answer():
    spent = []
    ai.complete(LOCAL, "Hello", client=FakeOpenAI(usage=None), spent=spent.append)
    with pytest.raises(ai.AIError):
        ai.complete(OPENAI, "Hello", client=FakeOpenAI(error=connection_error(openai)), spent=spent.append)
    assert spent == []
    assert ai.complete(OPENAI, "Hello", client=FakeOpenAI())[0] == "An answer."  # asking without `spent` still works


# ---------------------------------------------------------------- the record


def test_each_request_is_recorded_and_added_up_by_job(tmp_path):
    for job, usage, when in (
        ("summary", ai.Usage(8000, 900), datetime(2026, 11, 28, 10, 0)),
        ("summary", ai.Usage(6000, 700), datetime(2026, 12, 2, 9, 0)),
        ("words", ai.Usage(7000, 300), datetime(2026, 12, 3, 14, 0)),
    ):
        ai_usage.record(tmp_path, job, str(tmp_path / "meetings" / "2026-12-02_090000"), CLAUDE, usage, now=when)
    lines = (tmp_path / ai_usage.USAGE_FILE).read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    assert first["job"] == "summary" and first["model"] == "claude-sonnet-5-5" and first["meeting"] == "2026-12-02_090000"
    assert first["input_tokens"] == 8000 and first["output_tokens"] == 900

    assert ai_usage.totals(tmp_path) == {"summary": ai_usage.Total(2, 14000, 1600), "words": ai_usage.Total(1, 7000, 300)}
    december = ai_usage.totals(tmp_path, datetime(2026, 12, 1))
    assert december == {"summary": ai_usage.Total(1, 6000, 700), "words": ai_usage.Total(1, 7000, 300)}


def test_how_long_the_service_took_is_recorded_when_known(tmp_path):
    ai_usage.record(tmp_path, "summary", "m", CLAUDE, ai.Usage(8000, 900), seconds=12.345)
    ai_usage.record(tmp_path, "words", "m", CLAUDE, ai.Usage(7000, 300))
    timed, untimed = ai_usage.entries(tmp_path)
    assert timed["seconds"] == 12.3
    assert "seconds" not in untimed


def test_the_tier_the_service_answered_on_is_recorded_when_it_says(tmp_path):
    spent = []
    ai.complete(OPENAI, "Hello", client=FakeOpenAI(tier="fast"), spent=spent.append)
    ai.complete(OPENAI, "Hello", client=FakeOpenAI(tier="default"), spent=spent.append, on_text=lambda text: None)  # streamed
    ai.complete(GROK, "Hello", client=FakeOpenAI(), spent=spent.append)
    assert spent == [ai.Usage(1500, 400, "fast"), ai.Usage(1500, 400, "default"), ai.Usage(1500, 400)]
    for usage in spent:
        ai_usage.record(tmp_path, "summary", "m", OPENAI, usage)
    assert [entry.get("tier") for entry in ai_usage.entries(tmp_path)] == ["fast", "default", None]
    assert ai_usage.totals(tmp_path)["summary"] == ai_usage.Total(3, 4500, 1200)


def test_a_damaged_line_is_passed_over(tmp_path):
    assert ai_usage.entries(tmp_path) == []
    ai_usage.record(tmp_path, "words", "m", GROK, ai.Usage(10, 2))
    with open(tmp_path / ai_usage.USAGE_FILE, "a", encoding="utf-8") as file:
        file.write('{"at": "2026-12-15T10:00:00+10:00", "job": "summ')  # cut short
    assert len(ai_usage.entries(tmp_path)) == 1


# ---------------------------------------------------------------- the service records both jobs, and shows neither


def test_summaries_and_word_checks_are_recorded_in_the_background_only(qapp, db, data, tmp_path):
    switch_on(db, data)
    folder = make_meeting(tmp_path)
    claude = FakeClaude(answer=json.dumps({"corrections": []}), usage=(7000, 300, 0, 0))
    service = service_for(db, data, claude)
    service.request(WORDS, str(folder))
    claude.answer, claude.usage = "## Overview\nAgreed.", (8000, 900, 0, 0)
    service.request(SUMMARY, str(folder))

    assert [(entry["job"], entry["input_tokens"], entry["output_tokens"]) for entry in ai_usage.entries(data)] == [
        ("words", 7000, 300), ("summary", 8000, 900),
    ]
    assert all(isinstance(entry["seconds"], float) and entry["seconds"] >= 0 for entry in ai_usage.entries(data))
    assert "token" not in (folder / summary.SUMMARY_JSON).read_text(encoding="utf-8")
    assert "token" not in (folder / "transcript.json").read_text(encoding="utf-8")
    dialog = SummaryDialog(MeetingTranscript(folder), db, service)
    assert "Agreed." in dialog.view.toPlainText() and "token" not in dialog.status.text().lower()
    dialog.done(0)


def test_settings_do_not_show_the_tokens_used(qapp, db, data):
    ai_usage.record(data, "summary", "m", CLAUDE, ai.Usage(8000, 900))
    dialog = SettingsDialog(db)
    assert not any("8,900" in label.text() or "8,000" in label.text() for label in dialog.findChildren(QLabel))
