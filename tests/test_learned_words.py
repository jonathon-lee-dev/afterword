"""Spellings learned from corrections (app/learned_words.py): what counts as a correction, what the word
check is told, when a pair becomes a vocabulary rule and when it never does. The AI client is a stand-in:
nothing goes online."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QInputDialog

from ai_fakes import FakeClaude, make_meeting, switch_on
from app import corrections, learned_words
from app.learned_words import Found
from app.store.db import Database
from app.store.transcript import MeetingTranscript
from app.ui.ai_service import WORDS, AIService
from app.ui.settings_dialog import SettingsDialog
from app.ui.transcript_view import TranscriptView


def words(text, conf=0.95, unsure=()):
    return [{"w": w, "start": i, "end": i + 1, "conf": 0.3 if w in unsure else conf} for i, w in enumerate(text.split())]


def turn(text, unsure=()):
    return {"start": 0, "end": len(text.split()), "speaker": "S1", "track": "mic", "text": text, "flags": [],
            "words": words(text, unsure=unsure)}


def edited(text, new):
    """The transcript's turns after a line saying `text` was changed to `new`, as set_text leaves it."""
    return [{**turn(new), "words": [{"w": w, "start": i, "end": i + 1, "conf": None} for i, w in enumerate(new.split())]}]


def proposals(*items):
    return json.dumps({"corrections": [dict(zip(("line", "wrong", "right", "reason"), item)) for item in items]})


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
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))  # Settings reads the Startup folder from here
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


def hand(db, meeting, text, new):
    """A person changes a line saying `text` to `new`, the only line of the meeting."""
    return learned_words.note_edit(db, meeting, words(text), new, edited(text, new))


# ---------------------------------------------------------------- what counts as a correction


def test_a_word_changed_for_another_in_an_edit_is_a_correction():
    old = words("We met the kaleido team on site.")
    assert learned_words.from_edit(old, "We met the Caledo team on site.") == [Found("kaleido", "Caledo", True)]
    # Several words for one, and the punctuation around them is not part of the spelling.
    old = words("Ask (harbour line) about it.")
    assert learned_words.from_edit(old, "Ask (Harbourline) about it.") == [Found("harbour line", "Harbourline", True)]


def test_a_capital_at_the_start_of_a_sentence_does_not_make_a_term():
    assert learned_words.from_edit(words("Their going home."), "They're going home.") == [Found("Their", "They're", False)]
    assert learned_words.from_edit(words("Fine. kaleido is late."), "Fine. Caledo is late.") == [Found("kaleido", "Caledo", False)]
    assert learned_words.from_edit(words("So kaleido is late."), "So Caledo is late.") == [Found("kaleido", "Caledo", True)]


def test_a_capital_letter_alone_is_learned_only_for_a_name():
    assert learned_words.from_edit(words("We use afterword here."), "We use Afterword here.") == [Found("afterword", "Afterword", True)]
    assert learned_words.from_edit(words("The Budget is set."), "The budget is set.") == []  # would undo sentence starts
    assert learned_words.from_edit(words("budget is set."), "Budget is set.") == []  # only the sentence's capital


def test_numbers_dates_and_not_are_never_learned():
    assert learned_words.from_edit(words("It costs fifteen dollars."), "It costs fifty dollars.") == []
    assert learned_words.from_edit(words("Due in March then."), "Due in May then.") == []
    assert learned_words.from_edit(words("We will go."), "We won't go.") == []
    assert learned_words.from_edit(words("Call 40 people."), "Call forty people.") == []


def test_words_added_removed_or_a_line_rewritten_teach_nothing():
    old = words("We met the team on site.")
    assert learned_words.from_edit(old, "We met the whole team on site.") == []
    assert learned_words.from_edit(old, "We met the team.") == []
    rewritten = "They saw a group at one place."
    assert learned_words.from_edit(old, rewritten) == []  # too many places changed
    assert learned_words.from_edit(words("a b c d e f g"), "a x y z w v g") == []  # five words replaced: more than a correction


def test_only_the_speech_engines_words_are_learned_from():
    old = words("We met the kaleido team.")
    old[3]["conf"] = None  # written by a person, the vocabulary list or the word check
    assert learned_words.from_edit(old, "We met the Caledo team.") == []


def test_the_word_checks_corrections_are_read_from_the_line(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    assert learned_words.from_check(transcript.turns[1]) == [Found("Pria", "Priya", True)]
    assert learned_words.from_check(transcript.turns[0]) == []


def test_a_stutter_taken_out_teaches_nothing(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))  # line 2: "Yes, Pria will send the figures by Friday."
    transcript.correct_words({1: [{"wrong": "Yes, Pria", "right": "Pria", "reason": ""}]}, "m")
    assert learned_words.from_check(transcript.turns[1]) == []


# ---------------------------------------------------------------- when a pair becomes a rule


def test_a_spelling_corrected_by_hand_in_two_meetings_becomes_a_rule(db):
    assert hand(db, "monday", "We met the kaleido team.", "We met the Caledo team.") == []
    assert db.vocabulary() == []
    assert hand(db, "tuesday", "Is kaleido coming?", "Is Caledo coming?") == [("kaleido", "Caledo")]
    assert db.vocabulary() == [("kaleido", "Caledo")]
    assert "“kaleido” as “Caledo”" in learned_words.rules_text([("kaleido", "Caledo")])
    # Made once: the same correction again, or the rule removed in Settings, does not make it again.
    db.replace_vocabulary([])
    assert hand(db, "wednesday", "Ring kaleido now.", "Ring Caledo now.") == []
    assert db.vocabulary() == []


def test_the_same_meeting_twice_is_one_meeting(db):
    hand(db, "monday", "We met the kaleido team.", "We met the Caledo team.")
    assert hand(db, "monday", "Is kaleido coming?", "Is Caledo coming?") == []
    assert db.vocabulary() == []


def test_a_word_that_is_also_just_a_word_never_becomes_a_rule(db):
    """ "will" to "Will" (a name): "will" stays elsewhere in every meeting, so no meeting is clean."""
    for meeting in ("monday", "tuesday", "wednesday", "thursday"):
        before = [turn("Ask will about it."), turn("We will see him then.")]
        after = edited("", "Ask Will about it.") + [turn("We will see him then.")]
        assert learned_words.note_edit(db, meeting, before[0]["words"], "Ask Will about it.", after) == []
    assert db.vocabulary() == []
    assert learned_words.told(db) == [("will", "Will", True)]  # the word check still hears of it, and decides by the sentence


def test_the_word_checks_corrections_need_three_clean_meetings_and_a_name(db, tmp_path):
    for number, name in enumerate(("a", "b", "c")):
        transcript = MeetingTranscript(make_meeting(tmp_path, name))
        transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
        made = learned_words.note_check(db, name, transcript.turns)
        assert made == ([("Pria", "Priya")] if number == 2 else [])
    assert db.vocabulary() == [("Pria", "Priya")]


def test_a_correction_by_the_word_check_that_is_not_a_name_stays_out_of_the_list(db, tmp_path):
    for name in ("a", "b", "c", "d"):
        turns = [turn("We sat on the mad today.", unsure=("mad",))]
        transcript = MeetingTranscript(make_meeting(tmp_path, name, turns=turns))
        transcript.correct_words({0: [{"wrong": "mad", "right": "mat", "reason": ""}]}, "m")
        assert learned_words.note_check(db, name, transcript.turns) == []
    assert db.vocabulary() == [] and learned_words.told(db) == [("mad", "mat", False)]


def test_one_hand_correction_and_one_by_the_word_check_make_a_rule(db, tmp_path):
    hand(db, "monday", "Yes, Pria will send them.", "Yes, Priya will send them.")
    transcript = MeetingTranscript(make_meeting(tmp_path, "tuesday"))
    transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    assert learned_words.note_check(db, "tuesday", transcript.turns) == [("Pria", "Priya")]


def test_words_the_check_left_alone_in_a_later_meeting_stop_the_rule(db, tmp_path):
    """ "prayer" to "Priya" once; then a meeting where "prayer" was said and the check, told the pair, left it."""
    first = [turn("Ask prayer about it.", unsure=("prayer",))]
    transcript = MeetingTranscript(make_meeting(tmp_path, "a", turns=first))
    transcript.correct_words({0: [{"wrong": "prayer", "right": "Priya", "reason": ""}]}, "m")
    learned_words.note_check(db, "a", transcript.turns)
    said = MeetingTranscript(make_meeting(tmp_path, "b", turns=[turn("We opened with a prayer today.")]))
    learned_words.note_check(db, "b", said.turns)
    for name in ("c", "d", "e"):
        transcript = MeetingTranscript(make_meeting(tmp_path, name, turns=[turn("Ask prayer about it.", unsure=("prayer",))]))
        transcript.correct_words({0: [{"wrong": "prayer", "right": "Priya", "reason": ""}]}, "m")
        assert learned_words.note_check(db, name, transcript.turns) == []
    assert db.vocabulary() == []
    pair = learned_words.load(db)[0]
    assert learned_words.left_alone(pair) == ["b"] and learned_words.score(pair) == 4


def test_a_correction_put_back_never_becomes_a_rule_and_stops_being_told_when_it_is_put_back_as_often(db, tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path, "a"))
    transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    learned_words.note_check(db, "a", transcript.turns)
    assert learned_words.told(db) == [("Pria", "Priya", True)]
    learned_words.note_put_back(db, "a", transcript.word_corrections(1)[0])
    assert learned_words.told(db) == []
    for name in ("b", "c", "d"):
        transcript = MeetingTranscript(make_meeting(tmp_path, name))
        transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
        assert learned_words.note_check(db, name, transcript.turns) == []
    assert db.vocabulary() == []
    assert learned_words.told(db) == [("Pria", "Priya", True)]  # corrected three times, put back once: told again


def test_the_users_own_rule_for_the_same_words_wins(db):
    db.replace_vocabulary([("Kaleido", "Kaleido Ltd")])
    hand(db, "monday", "We met the kaleido team.", "We met the Caledo team.")
    assert hand(db, "tuesday", "Is kaleido coming?", "Is Caledo coming?") == []
    assert db.vocabulary() == [("Kaleido", "Kaleido Ltd")]


def test_switched_off_nothing_is_remembered_or_told(db):
    db.set_setting(learned_words.ENABLED_SETTING, "0")
    hand(db, "monday", "We met the kaleido team.", "We met the Caledo team.")
    hand(db, "tuesday", "Is kaleido coming?", "Is Caledo coming?")
    assert learned_words.load(db) == [] and learned_words.told(db) == [] and db.vocabulary() == []


def test_a_memory_that_cannot_be_read_is_an_empty_one(db):
    db.set_setting(learned_words.SETTING, "not json")
    assert learned_words.load(db) == []
    db.set_setting(learned_words.SETTING, json.dumps({"pairs": [{"wrong": 3}, "x", {"wrong": "a", "right": "B", "hand": "x"}]}))
    assert learned_words.load(db) == [{"wrong": "a", "right": "B", "hand": [], "ai": [], "put_back": [], "left": []}]
    assert hand(db, "monday", "We met the kaleido team.", "We met the Caledo team.") == []


def test_only_so_many_pairs_are_remembered(db, monkeypatch):
    monkeypatch.setattr(learned_words, "MAX_PAIRS", 3)
    monkeypatch.setattr(learned_words, "MAX_TOLD", 2)
    for number, name in enumerate(("Aldo", "Bela", "Cato", "Dara")):
        hand(db, f"m{number}", f"We met the x{name.lower()} team.", f"We met the {name} team.")
    assert len(learned_words.load(db)) == 3
    assert len(learned_words.told(db)) == 2


# ---------------------------------------------------------------- what the word check is told


def test_the_request_lists_the_earlier_corrections(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    text = corrections.request_text(transcript, [], "Alex", [("kaleido", "Caledo", True), ("mad", "mat", False)])
    assert "Corrected in earlier meetings (as heard → as it should be written): kaleido → Caledo; mad → mat" in text
    assert "Corrected in earlier meetings" not in corrections.request_text(transcript, [], "Alex")


def test_a_sure_word_may_be_corrected_to_a_learned_name_but_not_to_a_learned_word(tmp_path):
    turns = [turn("We met the collider team and sat on the rug.")]
    transcript = MeetingTranscript(make_meeting(tmp_path, turns=turns))
    asked = [
        {"line": 1, "wrong": "collider", "right": "Caledo", "reason": ""},  # not a close spelling: only a known term
        {"line": 1, "wrong": "rug", "right": "mat", "reason": ""},
    ]
    learned = [("kaleido", "Caledo", True), ("mad", "mat", False)]
    assert corrections.valid(transcript, asked, corrections.known(transcript, [], "Alex")) == {}
    kept = corrections.valid(transcript, asked, corrections.known(transcript, [], "Alex", learned=learned))
    assert kept == {0: [{"wrong": "collider", "right": "Caledo", "reason": ""}]}


# ---------------------------------------------------------------- the service and the screen


def test_the_word_check_is_told_and_what_it_corrects_is_remembered(qapp, db, data, tmp_path):
    switch_on(db, data, words=True)
    hand(db, "monday", "We met the kaleido team.", "We met the Caledo team.")
    client = FakeClaude(answer=proposals((2, "Pria", "Priya", "An attendee.")))
    service = service_for(db, data, client)
    results = []
    service.finished.connect(lambda *args: results.append(args))
    for name in ("a", "b"):
        service.request(WORDS, str(make_meeting(tmp_path, name)))
    sent = client.requests[0]["messages"][0]["content"]
    assert "Corrected in earlier meetings (as heard → as it should be written): kaleido → Caledo" in sent
    assert [message for *_, message in results] == ["1 correction made.", "1 correction made."]
    assert "Pria → Priya" in client.requests[1]["messages"][0]["content"]  # the first meeting's correction, told to the second
    folder = make_meeting(tmp_path, "c")
    service.request(WORDS, str(folder))
    assert results[-1] == (
        WORDS, str(folder), True,
        "1 correction made. From now on the app writes “Pria” as “Priya” (Settings, Names and vocabulary).",
    )
    assert db.vocabulary() == [("Pria", "Priya")]


def test_editing_a_line_teaches_the_app_and_says_when_a_rule_is_made(qapp, db, data, tmp_path, monkeypatch):
    view = TranscriptView(db, ai_service=service_for(db, data, FakeClaude()))
    for number, name in enumerate(("a", "b")):
        view.open(str(make_meeting(tmp_path, name)))
        view.select_row(1)
        monkeypatch.setattr(
            QInputDialog, "getMultiLineText", staticmethod(lambda *args: ("Yes, Priya will send the figures by Friday.", True))
        )
        view.edit_text()
        assert MeetingTranscript(tmp_path / "meetings" / name).turns[1]["text"] == "Yes, Priya will send the figures by Friday."
        assert ("Pria" in view.notice()) == (number == 1)
    assert db.vocabulary() == [("Pria", "Priya")]
    assert view.notice() == "From now on the app writes “Pria” as “Priya” (Settings, Names and vocabulary)."


def test_putting_a_correction_back_on_the_screen_counts_against_it(qapp, db, data, tmp_path):
    switch_on(db, data, words=True)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude(answer=proposals((2, "Pria", "Priya", ""))))
    view = TranscriptView(db, ai_service=service)
    view.open(str(folder))
    service.request(WORDS, str(folder))
    assert learned_words.told(db) == [("Pria", "Priya", True)]
    view.select_row(1)
    view.put_back_words(0)
    assert MeetingTranscript(folder).turns[1]["text"] == "Yes, Pria will send the figures by Friday."
    pair = learned_words.load(db)[0]
    assert pair["put_back"] == [folder.name] and pair["ai"] == [] and learned_words.told(db) == []


def test_settings_has_the_switch_and_keeps_a_rule_learned_while_it_was_open(qapp, db, data):
    db.replace_vocabulary([("harbour line", "Harbourline")])
    dialog = SettingsDialog(db)
    assert dialog._learn.isChecked()
    db.add_vocabulary("kaleido", "Caledo")  # a word check finished meanwhile
    dialog._learn.setChecked(False)
    dialog.accept()
    assert db.vocabulary() == [("harbour line", "Harbourline"), ("kaleido", "Caledo")]
    assert not learned_words.is_on(db)
    dialog = SettingsDialog(db)
    assert not dialog._learn.isChecked()
    dialog._vocabulary.removeRow(1)  # a rule the user does not want
    dialog.accept()
    assert db.vocabulary() == [("harbour line", "Harbourline")]


def test_adding_a_rule_leaves_the_users_own_alone(db):
    assert db.add_vocabulary(" kaleido ", "Caledo")
    assert not db.add_vocabulary("Kaleido", "Calido") and not db.add_vocabulary("", "x")
    assert db.vocabulary() == [("kaleido", "Caledo")]
