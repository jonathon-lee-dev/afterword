"""The summary prompt chosen to suit the meeting (app/summary.py, meeting_kind): draft minutes for a formal
meeting, a two-person layout for a one-to-one, the general prompt otherwise, and the user's own for every
meeting once they have written one. The AI client is a stand-in: nothing goes online."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from ai_fakes import FakeClaude, make_meeting, switch_on
from app import summary
from app.store.db import Database
from app.store.transcript import MeetingTranscript
from app.ui.ai_service import SUMMARY, AIService
from app.ui.summary_dialog import SummaryDialog

CHAT = "I think the roster works well and we should keep the Tuesday shift as it is for now."
FORMAL_LINES = [
    ("S1", "I declare the meeting open. Are there any apologies?"),
    ("S2", "Apologies from Helen. I move that the minutes of the previous meeting be confirmed."),
    ("S3", "Seconded."),
    ("S1", "All those in favour? Carried unanimously. Next is the treasurer's report."),
    ("S2", CHAT),
]


def turns(lines):
    made = []
    for number, (speaker, text) in enumerate(lines):
        words = [{"w": w, "start": number * 10 + i, "end": number * 10 + i + 1, "conf": 0.95} for i, w in enumerate(text.split())]
        made.append({"start": number * 10, "end": number * 10 + 9, "speaker": speaker, "track": "mic", "text": text, "flags": [], "words": words})
    return made


def meeting(tmp_path, lines, name="m", subject="Catch-up"):
    """A meeting with these lines. make_meeting names two voices (S1, S2); a third gets its entry here."""
    folder = make_meeting(tmp_path, name, turns=turns(lines), subject=subject)
    path = folder / "transcript.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    known = {speaker["id"] for speaker in data["speakers"]}
    for speaker in sorted({speaker for speaker, _ in lines} - known):
        data["speakers"].append({"id": speaker, "track": "mic", "name": None, "person_id": None})
    path.write_text(json.dumps(data), encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def delete_windows(qapp):
    """Delete the windows a test made, so none is destroyed after the application at the end of the run."""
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


# ---------------------------------------------------------------- telling the kind of meeting


def test_two_voices_holding_nearly_all_the_words_are_a_one_to_one(tmp_path):
    two = [("S1", CHAT), ("S2", CHAT), ("S1", CHAT), ("S2", CHAT)]
    assert summary.meeting_kind(MeetingTranscript(meeting(tmp_path, two, "a"))) == summary.ONE_TO_ONE
    # A third voice with a word or two (a stray sound given a speaker of its own) does not change that...
    stray = [*two, ("S3", "Mm.")]
    assert summary.meeting_kind(MeetingTranscript(meeting(tmp_path, stray, "b"))) == summary.ONE_TO_ONE
    # ...but a third person who talks does, and so does one person talking while another says "yes" now and then.
    three = [*two, ("S3", CHAT)]
    assert summary.meeting_kind(MeetingTranscript(meeting(tmp_path, three, "c"))) == summary.GENERAL
    talk = [("S1", CHAT), ("S1", CHAT), ("S1", CHAT), ("S1", CHAT), ("S2", "Yes. Go on.")]
    assert summary.meeting_kind(MeetingTranscript(meeting(tmp_path, talk, "d"))) == summary.GENERAL


def test_a_short_meeting_is_not_guessed_at(tmp_path):
    assert summary.meeting_kind(MeetingTranscript(make_meeting(tmp_path))) == summary.GENERAL  # two voices, 21 words


def test_a_meeting_run_with_motions_and_apologies_is_formal(tmp_path):
    assert summary.meeting_kind(MeetingTranscript(meeting(tmp_path, FORMAL_LINES, "a"))) == summary.FORMAL
    # One such word in passing is not enough: people say "apologies" and "motion" in any meeting.
    passing = [("S1", CHAT + " Any apologies for last week?"), ("S2", CHAT), ("S3", CHAT + " The motion sensor is broken.")]
    assert summary.meeting_kind(MeetingTranscript(meeting(tmp_path, passing, "b"))) == summary.GENERAL


def test_a_subject_that_names_a_board_or_committee_makes_it_formal(tmp_path):
    two = [("S1", CHAT), ("S2", CHAT), ("S1", CHAT), ("S2", CHAT)]
    for number, subject in enumerate(("Board meeting", "Finance Committee, March", "AGM 2026", "Annual general meeting")):
        folder = meeting(tmp_path, two, f"f{number}", subject=subject)
        assert summary.meeting_kind(MeetingTranscript(folder)) == summary.FORMAL
    for number, subject in enumerate(("Onboarding", "Aboard the new system", "Weekly catch-up")):
        folder = meeting(tmp_path, two, f"g{number}", subject=subject)
        assert summary.meeting_kind(MeetingTranscript(folder)) == summary.ONE_TO_ONE


# ---------------------------------------------------------------- the prompt for each


def test_each_kind_has_its_own_prompt_until_the_user_writes_one(db, tmp_path):
    formal = MeetingTranscript(meeting(tmp_path, FORMAL_LINES, "a"))
    pair = MeetingTranscript(meeting(tmp_path, [("S1", CHAT), ("S2", CHAT), ("S1", CHAT), ("S2", CHAT)], "b"))
    short = MeetingTranscript(make_meeting(tmp_path, "c"))
    assert summary.prompt_for(db, formal) == (summary.FORMAL_PROMPT, summary.FORMAL)
    assert summary.prompt_for(db, pair) == (summary.ONE_TO_ONE_PROMPT, summary.ONE_TO_ONE)
    assert summary.prompt_for(db, short) == (summary.DEFAULT_PROMPT, summary.GENERAL)
    summary.set_prompt(db, "List the action items only.")
    for transcript in (formal, pair, short):
        assert summary.prompt_for(db, transcript) == ("List the action items only.", "")


class Lines:
    """A stand-in transcript: these lines, the last ending `minutes` into the meeting."""

    def __init__(self, lines, minutes):
        self.meeting = {}
        self.turns = [{"speaker": speaker, "text": text, "end": 60.0 * minutes * (n + 1) / len(lines)} for n, (speaker, text) in enumerate(lines)]


def test_a_long_meeting_is_asked_for_every_decision_and_task_under_its_own_headings(db):
    pair = [("S1", CHAT), ("S2", CHAT), ("S1", CHAT), ("S2", CHAT)]
    general = [("S1", CHAT), ("S2", CHAT), ("S3", CHAT)]
    for lines, prompt, headings in (
        (general, summary.DEFAULT_PROMPT, ('"Decisions"', '"Action items"')),
        (FORMAL_LINES, summary.FORMAL_PROMPT, ('"Motions and decisions"', '"Action items"')),
        (pair, summary.ONE_TO_ONE_PROMPT, ('"Agreed"', '"Actions"')),
    ):
        short, _ = summary.prompt_for(db, Lines(lines, summary.LONG_MEETING_MINUTES - 1))
        long, kind = summary.prompt_for(db, Lines(lines, summary.LONG_MEETING_MINUTES))
        assert short == prompt  # a shorter meeting's summary is not made longer
        assert long.startswith(prompt) and "leave none out" in long and kind != ""
        assert all(heading in long for heading in headings) and "{" not in long
        assert all(f"## {heading.strip(chr(34))}" in prompt for heading in headings)  # the headings it names are the layout's own
    summary.set_prompt(db, "List the action items only.")
    assert summary.prompt_for(db, Lines(general, 90)) == ("List the action items only.", "")  # the user's own, word for word


def test_how_long_a_meeting_ran_is_told_from_its_last_line():
    assert summary.minutes_long(Lines([("S1", CHAT), ("S2", CHAT)], 42)) == pytest.approx(42)
    assert summary.minutes_long(Lines([], 0)) == 0


def test_the_apps_prompts_share_their_cautions():
    for prompt in (summary.DEFAULT_PROMPT, summary.ONE_TO_ONE_PROMPT, summary.FORMAL_PROMPT):
        assert "say so rather than guessing" in prompt and "Australian English" in prompt
        assert "Use only what is in the transcript" in prompt and "{" not in prompt
    assert "## Motions and decisions" in summary.FORMAL_PROMPT and "who seconded" in summary.FORMAL_PROMPT
    assert "## Actions" in summary.ONE_TO_ONE_PROMPT and "under the name of the person" in summary.ONE_TO_ONE_PROMPT


# ---------------------------------------------------------------- the service and the screen


def test_a_formal_meeting_is_summarised_as_draft_minutes_and_says_so(qapp, db, data, tmp_path):
    switch_on(db, data)
    folder = meeting(tmp_path, FORMAL_LINES)
    client = FakeClaude(answer="## Meeting\nThe board met.")
    service = service_for(db, data, client)
    service.request(SUMMARY, str(folder))
    sent = client.requests[0]["messages"][0]["content"]
    assert sent.endswith(summary.FORMAL_PROMPT)
    saved = summary.saved(folder)
    assert saved.kind == summary.FORMAL and not saved.own_prompt
    assert summary.how_made(saved) == ", laid out as draft minutes."
    dialog = SummaryDialog(MeetingTranscript(folder), db, service)
    assert "laid out as draft minutes. Check it against the transcript" in dialog.status.text()


def test_the_users_own_prompt_is_used_whatever_the_meeting(qapp, db, data, tmp_path):
    switch_on(db, data)
    summary.set_prompt(db, "List the action items only.")
    folder = meeting(tmp_path, FORMAL_LINES)
    client = FakeClaude(answer="- None.")
    service_for(db, data, client).request(SUMMARY, str(folder))
    assert client.requests[0]["messages"][0]["content"].endswith("List the action items only.")
    saved = summary.saved(folder)
    assert saved.own_prompt and saved.kind == "" and summary.how_made(saved) == ", with your own prompt."


def test_a_summary_saved_before_there_were_kinds_still_opens(tmp_path):
    folder = make_meeting(tmp_path)
    old = {"text": "## Overview\nFine.", "model": "claude-sonnet-5-5", "made_at": "2026-12-11T10:00:00+10:00",
           "transcript_sha": "abc", "own_prompt": False}
    (folder / summary.SUMMARY_JSON).write_text(json.dumps(old), encoding="utf-8")
    saved = summary.saved(folder)
    assert saved.text == "## Overview\nFine." and saved.kind == "" and summary.how_made(saved) == "."
    general = summary.new_summary("words", "An answer.", False, "m", summary.GENERAL)
    assert summary.how_made(general) == "."
    assert summary.how_made(summary.new_summary("words", "An answer.", False, "m", summary.ONE_TO_ONE)) == (
        ", laid out for a conversation between two people."
    )
