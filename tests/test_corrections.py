"""Suggested corrections to misheard words: what is sent, the rules that throw proposals out, applying one,
and accepting or keeping them on the transcript. The AI client is a stand-in: nothing goes online."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from ai_fakes import CLAUDE, GROK, FakeClaude, FakeOpenAI, make_meeting, switch_on
from app import corrections
from app.pipeline.flags import LOW_CONFIDENCE, SUGGESTED_WORDS
from app.store.db import Database
from app.store.transcript import MeetingTranscript
from app.ui.ai_service import WORDS, AIService
from app.ui.transcript_view import TranscriptView, check_badges, turn_html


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
    return folder


@pytest.fixture
def db(data):
    database = Database(data / "app.db")
    database.set_owner("Alex")
    database.replace_vocabulary([("harbour line", "Harbourline")])
    yield database
    database.close()


# ---------------------------------------------------------------- what is sent


def test_the_request_marks_unsure_words_and_gives_the_names_and_vocabulary(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    text = corrections.request_text(transcript, [("harbour line", "Harbourline")], "Alex")
    assert "Subject: Budget review" in text
    assert "Attendees: Alex, Priya, Tom" in text
    assert "Speakers named so far: Alex" in text
    assert "Vocabulary (names and terms spelled this way): Harbourline" in text
    assert "2. Speaker 1: Yes, ⟨Pria⟩ will send the figures by Friday." in text
    assert text.index("<transcript>") < text.index("Suggest a correction only")  # the transcript first, then the instructions


# ---------------------------------------------------------------- the rules


def test_proposals_that_break_the_rules_are_thrown_out(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.turns[0]["words"][4]["conf"] = None  # "budget?" as the user spelled it
    kept = corrections.valid(transcript, [
        {"line": 2, "wrong": "Pria", "right": "Priya", "reason": "An attendee's name."},  # kept
        {"line": 9, "wrong": "Pria", "right": "Priya", "reason": "no such line"},
        {"line": 2, "wrong": "Maria", "right": "Priya", "reason": "not in the line"},
        {"line": 2, "wrong": "will send the figures by", "right": "sends", "reason": "too many words"},
        {"line": 1, "wrong": "budget", "right": "Budget", "reason": "the user's own spelling"},
        {"line": 3, "wrong": "40", "right": "14", "reason": "a number the engine was sure of"},
        {"line": 2, "wrong": "Pria", "right": "Priya", "reason": "the same again"},
        {"line": "2", "wrong": "Yes", "right": "Yeah", "reason": "line is not a number"},
        {"line": 2, "wrong": "Yes,", "right": "Yes,", "reason": "no change"},
        "not even a dictionary",
    ])
    assert kept == {1: [{"wrong": "Pria", "right": "Priya", "reason": "An attendee's name."}]}


def test_a_number_may_change_where_the_engine_was_unsure_of_it(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.turns[2]["words"][4]["conf"] = 0.2  # "40"
    assert corrections.valid(transcript, [{"line": 3, "wrong": "40", "right": "14", "reason": "Said again later."}])


def test_numbers_and_dates_in_words_and_negations_are_held_to_the_same_rule(tmp_path):
    """What is said in the meeting reaches the model, so someone could try to steer it into changing a day
    or turning a statement around. The rules, not the model, stop that."""
    transcript = MeetingTranscript(make_meeting(tmp_path))  # line 2: "Yes, Pria will send the figures by Friday."
    steered = [
        {"line": 2, "wrong": "Friday", "right": "Monday", "reason": "a day the engine was sure of"},
        {"line": 2, "wrong": "will send", "right": "will not send", "reason": "a 'not' added"},
        {"line": 2, "wrong": "will", "right": "won't", "reason": "a '-n't' added"},
        {"line": 2, "wrong": "figures", "right": "fifteen figures", "reason": "a number in words"},
    ]
    assert corrections.valid(transcript, steered) == {}
    for word in transcript.turns[1]["words"]:
        if corrections.key(word["w"]) in ("friday", "will"):
            word["conf"] = 0.2  # unsure of them: then a correction may touch them
    kept = corrections.valid(transcript, steered[:3])
    assert [item["right"] for item in kept[1]] == ["Monday", "won't"]  # "will send": still sure of "send"


def test_words_the_engine_was_sure_of_change_only_to_a_close_spelling_or_a_known_name(tmp_path):
    """A participant could steer the model into changing what was decided. A word the speech engine was sure
    of may only become a close spelling of itself, or a name or term the app knows."""
    turns = [
        {"start": 0, "end": 9, "speaker": "S1", "track": "mic", "flags": [],
         "text": "The board approved the increase before Kaleido signed with Jon.",
         "words": [{"w": w, "start": i, "end": i + 1, "conf": 0.95}
                   for i, w in enumerate("The board approved the increase before Kaleido signed with Jon.".split())]},
    ]
    transcript = MeetingTranscript(make_meeting(tmp_path, turns=turns))
    changed_meaning = [
        {"line": 1, "wrong": "approved", "right": "rejected", "reason": "steered"},
        {"line": 1, "wrong": "increase before", "right": "decrease after", "reason": "steered"},
        {"line": 1, "wrong": "increase", "right": "decrease", "reason": "close spelling, another word"},
        {"line": 1, "wrong": "board", "right": "committee", "reason": "steered"},
        {"line": 1, "wrong": "before", "right": "after", "reason": "steered"},
        {"line": True, "wrong": "board", "right": "Board", "reason": "true is not line 1"},
    ]
    assert corrections.valid(transcript, changed_meaning) == {}

    misheard = [
        {"line": 1, "wrong": "Kaleido", "right": "Caledo", "reason": "close spelling of the company's name"},
        {"line": 1, "wrong": "Jon.", "right": "John", "reason": "close spelling"},
    ]
    assert [item["right"] for item in corrections.valid(transcript, misheard)[0]] == ["Caledo", "John"]

    names = corrections.known(transcript, [("harbour line", "Harbourline")], "Alex", people=["Siobhan Kelly"])
    known_names = [
        {"line": 1, "wrong": "board", "right": "Harbourline", "reason": "a vocabulary term"},
        {"line": 1, "wrong": "with Jon.", "right": "with Siobhan", "reason": "a person saved in the app"},
        {"line": 1, "wrong": "Kaleido", "right": "Priya", "reason": "an attendee"},
    ]
    assert len(corrections.valid(transcript, known_names, names)[0]) == 3
    kept = corrections.valid(transcript, known_names)
    assert [item["right"] for item in kept[0]] == ["Priya"]  # without them, only the attendee is known


def test_check_knows_the_people_saved_in_the_app(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    client = FakeOpenAI(answer=proposals((1, "budget", "Siobhan", "A person.")))
    assert corrections.check(transcript, [], "Alex", GROK, client) == {}
    assert corrections.check(transcript, [], "Alex", GROK, client, people=["Siobhan"]) == {0: [{"wrong": "budget", "right": "Siobhan", "reason": "A person."}]}


def test_words_are_matched_whole_ignoring_case_and_punctuation():
    words = [{"w": w} for w in "Yes, Pria's figures, harbour line.".split()]
    assert corrections.find(words, "pria") == (1, 2)
    assert corrections.find(words, "Harbour Line") == (3, 5)
    assert corrections.find(words, "Pri") is None


# ---------------------------------------------------------------- applying one


def test_a_correction_keeps_the_time_span_and_punctuation_of_the_words_it_replaces(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    turn = transcript.turns[1]
    assert corrections.apply(turn, {"wrong": "Pria", "right": "Priya"}, 0.6)
    assert turn["text"] == "Yes, Priya will send the figures by Friday."
    priya = turn["words"][1]
    assert (priya["w"], priya["start"], priya["end"], priya["conf"]) == ("Priya", 1, 2, None)
    assert turn["words"][0] == {"w": "Yes,", "start": 0, "end": 1, "conf": 0.95}  # the others keep their timing
    assert LOW_CONFIDENCE not in turn["flags"]  # Pria was the only unsure word

    turn = transcript.turns[2]
    corrections.apply(turn, {"wrong": "thousand", "right": "thousand dollars"}, 0.6)
    assert turn["text"] == "Thanks. The total is 40 thousand dollars."  # the full stop moves to the end


def test_a_correction_whose_words_are_gone_changes_nothing(tmp_path):
    turn = MeetingTranscript(make_meeting(tmp_path)).turns[1]
    before = json.dumps(turn)
    assert not corrections.apply(turn, {"wrong": "Maria", "right": "Priya"}, 0.6)
    assert json.dumps(turn) == before


def test_check_asks_and_returns_what_passes(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    client = FakeOpenAI(answer=proposals((2, "Pria", "Priya", "An attendee."), (3, "40", "14", "Guess.")))
    assert corrections.check(transcript, [], "Alex", GROK, client) == {1: [{"wrong": "Pria", "right": "Priya", "reason": "An attendee."}]}
    assert client.requests[0]["response_format"]["json_schema"]["schema"] == corrections.SCHEMA


# ---------------------------------------------------------------- on the transcript


def test_suggestions_are_kept_on_their_lines_and_accepted_or_kept(tmp_path):
    folder = make_meeting(tmp_path)
    transcript = MeetingTranscript(folder)
    found = {1: [{"wrong": "Pria", "right": "Priya", "reason": "a"}, {"wrong": "Friday.", "right": "Thursday.", "reason": "b"}]}
    assert transcript.set_word_suggestions(found, "grok-4.3") == 2
    again = MeetingTranscript(folder)  # saved straight away
    assert SUGGESTED_WORDS in again.turns[1]["flags"] and again.has_word_suggestions()
    assert again.data["meta"]["words_checked"]["model"] == "grok-4.3"

    again.keep_words(1, 1)
    assert [item["right"] for item in again.word_suggestions(1)] == ["Priya"]
    assert again.accept_word_suggestion(1, 0)
    assert again.turns[1]["text"] == "Yes, Priya will send the figures by Friday."
    assert not again.has_word_suggestions() and SUGGESTED_WORDS not in again.turns[1]["flags"]
    raw_untouched = not (folder / "transcript.raw.json").exists()
    assert raw_untouched


def test_accept_all_and_a_fresh_check_replaces_the_old_suggestions(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.set_word_suggestions({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    transcript.set_word_suggestions({0: [{"wrong": "budget?", "right": "budget, Tom?", "reason": ""}]}, "m")
    assert transcript.word_suggestions(1) == []
    assert transcript.accept_all_word_suggestions() == 1
    assert transcript.turns[0]["text"] == "Shall we agree the budget, Tom?"


def test_editing_a_line_by_hand_drops_its_suggestions(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.set_word_suggestions({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    transcript.set_text(1, "Yes, Priya will send them.")
    assert transcript.word_suggestions(1) == [] and SUGGESTED_WORDS not in transcript.turns[1]["flags"]


def test_the_badge_and_the_highlight():
    turn = {"text": "Yes, Pria will", "flags": [SUGGESTED_WORDS], "words": [{"w": "Yes,"}, {"w": "Pria"}, {"w": "will"}],
            "suggested_words": [{"wrong": "Pria", "right": "Priya", "reason": ""}]}
    assert check_badges(turn, {}) == [("Pria → Priya?", "info_ink")]
    html = turn_html(turn, 0.6, "#ff0", "#00f")
    assert 'background-color:#00f; text-decoration: underline">Pria</span>' in html and html.startswith("Yes,")


# ---------------------------------------------------------------- the service and the screen


def service_for(db, data, client):
    service = AIService(db, data, watch_network=False)
    service.client = client
    service.start_thread = lambda work: work()
    return service


def test_checking_words_saves_the_suggestions_on_the_transcript(qapp, db, data, tmp_path):
    switch_on(db, data, words=True)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude(answer=proposals((2, "Pria", "Priya", "An attendee."))))
    results = []
    service.finished.connect(lambda *args: results.append(args))
    service.request(WORDS, str(folder))
    assert results == [(WORDS, str(folder), True, "1 suggested correction.")]
    assert MeetingTranscript(folder).word_suggestions(1)[0]["right"] == "Priya"


def test_a_line_changed_while_waiting_gets_no_suggestion(qapp, db, data, tmp_path):
    switch_on(db, data, words=True)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude(answer=proposals((2, "Pria", "Priya", ""))))
    held = []
    service.start_thread = lambda work: held.append(work)
    service.request(WORDS, str(folder))
    MeetingTranscript(folder).set_text(1, "Yes, Pria sends the figures.")  # edited before the answer came
    held[0]()
    assert not MeetingTranscript(folder).has_word_suggestions()


def test_automatic_work_checks_words_and_summarises_at_once(qapp, db, data, tmp_path):
    """Both are asked for together (the summary can be made again once names are added); another meeting's
    check and summary wait until one of the same kind has finished."""
    from app.ui.ai_service import SUMMARY

    switch_on(db, data, automatic=True, words=True)
    folder, other = make_meeting(tmp_path, "a"), make_meeting(tmp_path, "b")
    service = service_for(db, data, FakeClaude(answer=proposals()))
    order = []
    service.started.connect(lambda kind, where: order.append((kind, where)))
    held = []
    service.start_thread = lambda work: held.append(work)
    db.add_meeting(folder, None, "own-laptop", "done")
    service.transcript_ready(str(folder))
    assert sorted(order) == sorted([(WORDS, str(folder)), (SUMMARY, str(folder))])
    assert sorted(service.running_jobs) == sorted(order) and (folder / corrections.PENDING_FILE).is_file()
    db.add_meeting(other, None, "own-laptop", "done")
    service.transcript_ready(str(other))
    assert len(order) == 2 and service.waiting_behind(WORDS, str(other)) and service.waiting_behind(SUMMARY, str(other))
    held.pop(0)()  # the first meeting's check answers: the second meeting's check starts, its summary still waits
    assert order[2] == (WORDS, str(other)) and service.waiting_behind(SUMMARY, str(other))


def test_the_screen_shows_the_suggestion_with_its_two_answers(qapp, db, data, tmp_path, monkeypatch):
    switch_on(db, data, words=True)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude(answer=proposals((2, "Pria", "Priya", "An attendee's name."))))
    view = TranscriptView(db, ai_service=service)
    view.open(str(folder))
    assert not view._buttons["words"].isHidden() and view._buttons["accept_words"].isHidden()
    told = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *args: told.append(args[2])))
    view._buttons["words"].click()
    assert told and "1 suggested correction" in told[0]
    assert not view._buttons["accept_words"].isHidden()
    answers = [button.text() for button in view._table.cellWidget(1, 2).findChildren(type(view._buttons["words"]))]
    assert answers == ["Use “Priya”", "Keep “Pria”"]

    view.select_row(1)
    view.accept_word_suggestion(0)
    assert view.transcript.turns[1]["text"] == "Yes, Priya will send the figures by Friday."
    assert view._buttons["accept_words"].isHidden()


def test_no_check_words_button_unless_corrections_are_chosen(qapp, db, data, tmp_path):
    switch_on(db, data, words=False)
    view = TranscriptView(db, ai_service=service_for(db, data, FakeClaude()))
    view.open(str(make_meeting(tmp_path)))
    assert view._buttons["words"].isHidden() and not view._buttons["summary"].isHidden()
