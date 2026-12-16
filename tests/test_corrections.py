"""Corrections to misheard words: what is sent, the rules that throw proposals out, making them on the
transcript and putting them back, and the suggestions left from checks before 0.2.40. The AI client is a
stand-in: nothing goes online."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from ai_fakes import CLAUDE, GROK, OPENAI, FakeClaude, FakeOpenAI, make_meeting, switch_on
from app import corrections
from app.pipeline.flags import CORRECTED_WORDS, LOW_CONFIDENCE, SUGGESTED_WORDS
from app.store.db import Database
from app.store.transcript import TYPED_OVER, MeetingTranscript, cut_typed_over
from app.ui.ai_service import WORDS, AIService
from app.ui.transcript_view import STRIPE_ROLE, TranscriptView, check_badges, turn_html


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
    assert text.index("<transcript>") < text.index("Correct these two kinds")  # the transcript first, then the instructions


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


def _sure_line(tmp_path, text):
    turns = [{"start": 0, "end": 9, "speaker": "S1", "track": "mic", "flags": [], "text": text,
              "words": [{"w": w, "start": i, "end": i + 1, "conf": 0.95} for i, w in enumerate(text.split())]}]
    return MeetingTranscript(make_meeting(tmp_path, turns=turns))


def test_stutters_and_repeats_may_be_taken_out_even_where_the_engine_was_sure(tmp_path):
    transcript = _sure_line(tmp_path, "So the the audio is tr converted, v which learning uh learning con contract.")
    stutters = [
        {"line": 1, "wrong": "the the", "right": "the", "reason": "repeat"},
        {"line": 1, "wrong": "tr converted,", "right": "converted,", "reason": "broken off"},
        {"line": 1, "wrong": "v which", "right": "which", "reason": "stray letter"},
        {"line": 1, "wrong": "learning uh learning", "right": "learning", "reason": "repeat with a filler"},
        {"line": 1, "wrong": "con contract.", "right": "contract.", "reason": "broken off"},
    ]
    kept = corrections.valid(transcript, stutters)
    assert [item["right"] for item in kept[0]] == ["the", "converted,", "which", "learning", "contract."]
    corrections.apply(transcript.turns[0], kept[0][0], transcript.low_confidence_below())
    assert transcript.turns[0]["text"].startswith("So the audio is")


def test_only_stutters_may_be_taken_out(tmp_path):
    """A filler on its own, a short real word, or any other word stays: taking words out may not change what
    was said."""
    transcript = _sure_line(tmp_path, "We uh approved it in investments for forward planning, add additional staff.")
    dropped = []
    kept = corrections.valid(transcript, [
        {"line": 1, "wrong": "We uh", "right": "We", "reason": "a filler on its own"},
        {"line": 1, "wrong": "approved it", "right": "it", "reason": "a word taken out"},
        {"line": 1, "wrong": "in investments", "right": "investments", "reason": "a short real word"},
        {"line": 1, "wrong": "for forward", "right": "forward", "reason": "a short real word"},
        {"line": 1, "wrong": "add additional", "right": "additional", "reason": "a short real word"},
    ], dropped=dropped)
    assert kept == {}
    assert {item["why"] for item in dropped} == {"takes out words that are not a stutter"}


def test_a_sure_word_may_change_its_first_letter_only_when_very_close_and_not_turned_around(tmp_path):
    transcript = _sure_line(tmp_path, "If Bank features are illegal and we approve them.")
    proposals_ = [
        {"line": 1, "wrong": "If Bank", "right": "Fbank", "reason": "a misheard term"},
        {"line": 1, "wrong": "illegal", "right": "legal", "reason": "turned around"},
        {"line": 1, "wrong": "approve", "right": "disapprove", "reason": "turned around"},
    ]
    kept = corrections.valid(transcript, proposals_)
    assert [item["right"] for item in kept[0]] == ["Fbank"]


def test_each_proposal_thrown_out_is_told_with_the_rule_it_broke(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    dropped = []
    kept = corrections.valid(transcript, [
        {"line": 2, "wrong": "Pria", "right": "Priya", "reason": "kept"},
        {"line": 9, "wrong": "Pria", "right": "Priya", "reason": "r1"},
        {"line": 2, "wrong": "Maria", "right": "Priya", "reason": "r2"},
        {"line": 2, "wrong": "figures", "right": "accounts", "reason": "r3"},
        "not even a dictionary",
    ], dropped=dropped)
    assert len(kept[1]) == 1
    assert [(item.get("reason"), item["why"]) for item in dropped] == [
        ("r1", "no such line"),
        ("r2", "words not in the line"),
        ("r3", "the engine was sure, and it is not a close spelling or a known name"),
        (None, "not a correction"),
    ]


def test_check_writes_down_what_it_kept_and_threw_out(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    client = FakeOpenAI(answer=proposals((2, "Pria", "Priya", "An attendee."), (1, "budget", "Siobhan", "A person.")))
    log = tmp_path / corrections.CHECK_LOG
    corrections.check(transcript, [], "Alex", GROK, client, log=log)
    record = json.loads(log.read_text(encoding="utf-8"))
    assert record["model"] == GROK.model
    assert record["kept"] == [{"line": 2, "wrong": "Pria", "right": "Priya", "reason": "An attendee."}]
    assert [(item["wrong"], item["right"]) for item in record["dropped"]] == [("budget", "Siobhan")]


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
    assert "reasoning_effort" not in client.requests[0]  # Grok keeps its own setting


def test_check_asks_openai_to_think_less(tmp_path):
    """Three times faster on a 30-minute meeting, with as many words fixed (benchmarks/results.json)."""
    transcript = MeetingTranscript(make_meeting(tmp_path))
    client = FakeOpenAI(answer=proposals())
    corrections.check(transcript, [], "Alex", OPENAI, client)
    assert client.requests[0]["reasoning_effort"] == corrections.OPENAI_EFFORT == "low"


# ---------------------------------------------------------------- on the transcript


def test_the_check_makes_its_corrections_and_marks_them(tmp_path):
    folder = make_meeting(tmp_path)
    transcript = MeetingTranscript(folder)
    found = {1: [{"wrong": "Pria", "right": "Priya", "reason": "An attendee."}]}
    assert transcript.correct_words(found, "claude-sonnet-5-5") == 1
    again = MeetingTranscript(folder)  # saved straight away
    turn = again.turns[1]
    assert turn["text"] == "Yes, Priya will send the figures by Friday."
    assert CORRECTED_WORDS in turn["flags"] and LOW_CONFIDENCE not in turn["flags"]  # Pria was the only unsure word
    made = again.word_corrections(1)
    assert [(item["wrong"], item["right"], item["reason"]) for item in made] == [("Pria", "Priya", "An attendee.")]
    assert made[0]["was"] == [{"w": "Pria", "start": 1, "end": 2, "conf": 0.3}]  # what Put back restores
    assert again.data["meta"]["words_checked"]["corrected"] == 1
    assert again.flagged() == []  # a correction made calls for no check: nothing is flagged
    assert not (folder / "transcript.raw.json").exists()


def test_a_correction_is_put_back_exactly_as_the_words_were(tmp_path):
    folder = make_meeting(tmp_path)
    transcript = MeetingTranscript(folder)
    before = json.loads(json.dumps(transcript.turns[1]))
    transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    assert transcript.put_back_words(1, 0)
    again = MeetingTranscript(folder)
    assert again.turns[1] == before  # words, times, confidence, text and the unsure-words flag
    assert again.word_corrections(1) == [] and again.flagged() == [1]


def test_two_corrections_in_a_line_are_put_back_one_at_a_time(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    found = {1: [{"wrong": "Pria", "right": "Priya", "reason": ""}, {"wrong": "figures", "right": "figure sheets", "reason": ""}]}
    assert transcript.correct_words(found, "m") == 2
    assert transcript.turns[1]["text"] == "Yes, Priya will send the figure sheets by Friday."
    assert transcript.put_back_words(1, 1)  # the second: the first stays
    assert transcript.turns[1]["text"] == "Yes, Priya will send the figures by Friday."
    assert [item["right"] for item in transcript.word_corrections(1)] == ["Priya"]
    assert CORRECTED_WORDS in transcript.turns[1]["flags"]


def test_the_same_word_said_again_is_not_the_one_put_back(tmp_path):
    def words(text, unsure=()):
        return [{"w": w, "start": i, "end": i + 1, "conf": 0.3 if w in unsure else 0.95} for i, w in enumerate(text.split())]

    turns = [{"start": 0, "end": 6, "speaker": "S1", "track": "mic", "text": "Ask Priya, then Pria", "flags": ["low-confidence"],
              "words": words("Ask Priya, then Pria", unsure=("Pria",))}]
    transcript = MeetingTranscript(make_meeting(tmp_path, turns=turns))
    transcript.turns[0]["words"][1]["conf"] = None  # "Priya," as the vocabulary list spelled it: no confidence either
    transcript.correct_words({0: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    assert transcript.turns[0]["text"] == "Ask Priya, then Priya"
    assert transcript.put_back_words(0, 0)
    assert transcript.turns[0]["text"] == "Ask Priya, then Pria"  # the later word, where the correction was made


def test_words_changed_since_leave_nothing_to_put_back(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    transcript.turns[1]["words"][1]["w"] = "Maria"  # changed some other way since
    assert not transcript.put_back_words(1, 0)
    assert transcript.word_corrections(1) == [] and CORRECTED_WORDS not in transcript.turns[1]["flags"]


def test_editing_a_line_by_hand_drops_its_corrections(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    transcript.set_text(1, "Yes, Priya will send them.")
    assert transcript.word_corrections(1) == [] and CORRECTED_WORDS not in transcript.turns[1]["flags"]


def test_a_split_line_keeps_each_correction_with_its_words(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    transcript.split(1, 3)  # "Yes, Priya will" | "send the figures by Friday."
    assert [item["right"] for item in transcript.word_corrections(1)] == ["Priya"]
    assert transcript.word_corrections(2) == [] and CORRECTED_WORDS not in transcript.turns[2]["flags"]
    assert transcript.put_back_words(1, 0) and transcript.turns[1]["text"] == "Yes, Pria will"


def test_a_check_replaces_suggestions_left_from_before(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.set_word_suggestions({0: [{"wrong": "budget?", "right": "budget, Tom?", "reason": ""}]}, "m")
    transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    assert not transcript.has_word_suggestions() and SUGGESTED_WORDS not in transcript.turns[0]["flags"]
    assert transcript.turns[0]["text"] == "Shall we agree the budget?"


def test_the_correction_badge_and_underline():
    turn = {"text": "Yes, Priya will", "flags": [LOW_CONFIDENCE, CORRECTED_WORDS],
            "words": [{"w": "Yes,", "start": 0, "conf": 0.9}, {"w": "Priya", "start": 1, "conf": None}, {"w": "will", "start": 2, "conf": 0.3}],
            "corrected_words": [{"wrong": "Pria", "right": "Priya", "reason": "", "was": [{"w": "Pria", "start": 1, "end": 2, "conf": 0.3}]}]}
    assert check_badges(turn, {}) == [("Unsure words", "unsure_ink"), ("Pria → Priya", "ok_ink")]  # the correction last
    html = turn_html(turn, 0.6, "#ff0", "#00f")
    assert '<span style="text-decoration: underline">Priya</span>' in html
    assert 'background-color:#ff0">will</span>' in html


def test_show_changes_strikes_through_the_words_a_correction_replaced():
    turn = {"text": "Yes, Priya will", "flags": [CORRECTED_WORDS],
            "words": [{"w": "Yes,", "start": 0, "conf": 0.9}, {"w": "Priya", "start": 1, "conf": None}, {"w": "will", "start": 2, "conf": 0.9}],
            "corrected_words": [{"wrong": "Pria", "right": "Priya", "reason": "", "was": [{"w": "Pria", "start": 1, "end": 2, "conf": 0.3}]}]}
    assert "line-through" not in turn_html(turn, 0.6, "#ff0", "#00f")  # off: only the underline
    html = turn_html(turn, 0.6, "#ff0", "#00f", "#888")
    assert html == ('Yes, <span style="color:#888; text-decoration: line-through">Pria</span> '
                    '<span style="text-decoration: underline">Priya</span> will')


def test_a_line_typed_over_keeps_what_was_heard_and_shows_it_struck_through(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))  # line 2: "Yes, Pria will send the figures by Friday."
    transcript.correct_words({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    transcript.set_text(1, "Yes, Priya will send them by Friday.")
    turn = MeetingTranscript(transcript.folder).turns[1]  # saved
    assert turn[TYPED_OVER] == "Yes, Pria will send the figures by Friday."  # as heard: the correction put back
    html = turn_html(turn, 0.6, "#ff0", "#00f", "#888")
    assert html == ('Yes, <span style="color:#888; text-decoration: line-through">Pria</span> '
                    '<span style="text-decoration: underline">Priya</span> will send '
                    '<span style="color:#888; text-decoration: line-through">the figures</span> '
                    '<span style="text-decoration: underline">them</span> by Friday.')
    assert turn_html(turn, 0.6, "#ff0", "#00f") == "Yes, Priya will send them by Friday."  # Show changes off

    transcript.set_text(1, "Yes, Priya will send it by Friday.")  # typed over again: still against what was heard
    assert transcript.turns[1][TYPED_OVER] == "Yes, Pria will send the figures by Friday."
    transcript.set_text(1, "Yes, Pria will send the figures by Friday.")  # typed back as it was heard
    assert TYPED_OVER not in transcript.turns[1]


def test_a_typed_over_line_split_in_two_gives_each_half_its_share_of_what_was_heard(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    transcript.set_text(1, "Yes, Priya will send them by Friday.")
    transcript.split(1, 3)  # "Yes, Priya will" | "send them by Friday."
    assert transcript.turns[1][TYPED_OVER] == "Yes, Pria will"
    assert transcript.turns[2][TYPED_OVER] == "send the figures by Friday."
    transcript.set_text(2, "send the figures by Friday.")
    assert TYPED_OVER not in transcript.turns[2]


def test_cutting_what_was_heard_follows_the_words_typed_in():
    heard = "one two three four five"
    assert cut_typed_over(heard, "one two three four five".split(), 2) == ("one two", "three four five")
    assert cut_typed_over(heard, "one TWO three four five".split(), 2) == ("one two", "three four five")
    assert cut_typed_over(heard, "one two three five".split(), 3) == ("one two three four", "five")  # a word taken out
    assert cut_typed_over(heard, "one two X Y three four five".split(), 3) == ("one two", "three four five")
    assert cut_typed_over(heard, "one two".split(), 1) == ("one", "two three four five")


def test_the_show_changes_button_shows_only_with_changes_and_draws_them(qapp, db, tmp_path):
    folder = make_meeting(tmp_path)
    view = TranscriptView(db)
    view.open(str(folder))
    button = view._buttons["changes"]
    assert button.isHidden()  # nothing changed yet
    view.select_row(1)
    view._change(view._transcript.set_text, 1, "Yes, Priya will send the figures by Friday.")
    view.refresh()
    assert not button.isHidden() and not button.isChecked()
    assert "line-through" not in view._table.item(1, 2).data(Qt.ItemDataRole.UserRole)
    button.click()
    assert button.isChecked() and "line-through" in view._table.item(1, 2).data(Qt.ItemDataRole.UserRole)
    view.undo()  # the line as heard again: the button stays while it is on, so it can be turned off
    assert not button.isHidden()
    button.click()
    assert button.isHidden()


def test_suggestions_are_kept_on_their_lines_and_accepted_or_kept(tmp_path):
    """Suggestions from a check before 0.2.40 still work as they did."""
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


def test_checking_words_makes_the_corrections_on_the_transcript(qapp, db, data, tmp_path):
    switch_on(db, data, words=True)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude(answer=proposals((2, "Pria", "Priya", "An attendee."))))
    results = []
    service.finished.connect(lambda *args: results.append(args))
    service.request(WORDS, str(folder))
    assert results == [(WORDS, str(folder), True, "1 correction made.")]
    transcript = MeetingTranscript(folder)
    assert transcript.turns[1]["text"] == "Yes, Priya will send the figures by Friday."
    assert transcript.word_corrections(1)[0]["wrong"] == "Pria" and not transcript.has_word_suggestions()


def test_a_line_changed_while_waiting_is_not_corrected(qapp, db, data, tmp_path):
    switch_on(db, data, words=True)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude(answer=proposals((2, "Pria", "Priya", ""))))
    held = []
    service.start_thread = lambda work: held.append(work)
    service.request(WORDS, str(folder))
    MeetingTranscript(folder).set_text(1, "Yes, Pria sends the figures.")  # edited before the answer came
    held[0]()
    transcript = MeetingTranscript(folder)
    assert transcript.turns[1]["text"] == "Yes, Pria sends the figures." and transcript.word_corrections(1) == []


def test_automatic_work_checks_words_then_summarises_the_corrected_words(qapp, db, data, tmp_path):
    """The check changes the words, so the summary waits for it, and is written from the corrected words. Another
    meeting's check can run beside this one's summary."""
    from app import summary
    from app.ui.ai_service import SUMMARY

    switch_on(db, data, automatic=True, words=True)
    folder, other = make_meeting(tmp_path, "a"), make_meeting(tmp_path, "b")
    client = FakeClaude(answer=proposals((2, "Pria", "Priya", "")))
    service = service_for(db, data, client)
    order = []
    service.started.connect(lambda kind, where: order.append((kind, where)))
    held = []
    service.start_thread = lambda work: held.append(work)
    db.add_meeting(folder, None, "own-laptop", "done")
    service.transcript_ready(str(folder))
    assert order == [(WORDS, str(folder))] and summary.is_pending(folder)  # the summary waits for the check
    db.add_meeting(other, None, "own-laptop", "done")
    service.transcript_ready(str(other))
    assert service.waiting_behind(WORDS, str(other)) and not service.busy(SUMMARY, str(other))

    held.pop(0)()  # the first meeting's check answers: its summary starts, and the second meeting's check beside it
    assert sorted(order[1:]) == sorted([(SUMMARY, str(folder)), (WORDS, str(other))])
    assert MeetingTranscript(folder).turns[1]["text"] == "Yes, Priya will send the figures by Friday."
    summary_job = held[[kind for kind, _ in order[1:]].index(SUMMARY)]
    client.answer = "The summary."
    summary_job()
    sent = client.requests[-1]["messages"][0]["content"]
    assert "Priya will send" in str(sent) and "Pria will" not in str(sent)  # written from the corrected words
    assert not summary.is_stale(summary.saved(folder), summary.transcript_text(MeetingTranscript(folder)))


def test_a_check_that_fails_lets_the_summary_go_ahead_and_is_not_asked_again_at_once(qapp, db, data, tmp_path):
    import anthropic

    from ai_fakes import connection_error
    from app.ui.ai_service import SUMMARY

    switch_on(db, data, automatic=True, words=True)
    folder = make_meeting(tmp_path)
    client = FakeClaude(error=connection_error(anthropic))
    service = service_for(db, data, client)
    order = []
    service.started.connect(lambda kind, where: order.append(kind))
    db.add_meeting(folder, None, "own-laptop", "done")
    service.transcript_ready(str(folder))
    assert order == [WORDS, SUMMARY]  # the check failed, so the summary went ahead from the words as they are
    assert (folder / corrections.PENDING_FILE).is_file()  # the check waits to be tried again later, not straight away


def _line_buttons(view, row):
    return [button.text() for button in view._table.cellWidget(row, 2).findChildren(type(view._buttons["words"]))]


def test_the_screen_shows_the_correction_made_and_puts_it_back(qapp, db, data, tmp_path, monkeypatch):
    switch_on(db, data, words=True)
    folder = make_meeting(tmp_path)
    service = service_for(db, data, FakeClaude(answer=proposals((2, "Pria", "Priya", "An attendee's name."))))
    view = TranscriptView(db, ai_service=service)
    view.open(str(folder))
    assert not view._buttons["words"].isHidden() and view._buttons["accept_words"].isHidden()
    told = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *args: told.append(args[2])))
    view._buttons["words"].click()
    assert told and told[0].startswith("1 correction made.") and "Put back" in told[0]
    assert view.transcript.turns[1]["text"] == "Yes, Priya will send the figures by Friday."
    assert view._buttons["accept_words"].isHidden()  # nothing left to accept
    assert _line_buttons(view, 1) == ["Put back “Pria”"]
    assert view._table.item(1, 0).data(STRIPE_ROLE) is None  # no stripe: nothing to check
    assert view._flag_count.text() == "0 flagged for checking"

    view.select_row(1)
    view.put_back_words(0)
    assert view.transcript.turns[1]["text"] == "Yes, Pria will send the figures by Friday."
    assert view._table.cellWidget(1, 2) is None
    view.undo()  # Undo takes back a Put back
    assert view.transcript.turns[1]["text"] == "Yes, Priya will send the figures by Friday."


def test_the_screen_still_offers_suggestions_left_from_before(qapp, db, data, tmp_path):
    switch_on(db, data, words=True)
    folder = make_meeting(tmp_path)
    MeetingTranscript(folder).set_word_suggestions({1: [{"wrong": "Pria", "right": "Priya", "reason": ""}]}, "m")
    view = TranscriptView(db, ai_service=service_for(db, data, FakeClaude()))
    view.open(str(folder))
    assert not view._buttons["accept_words"].isHidden()
    assert _line_buttons(view, 1) == ["Use “Priya”", "Keep “Pria”"]
    view.select_row(1)
    view.accept_word_suggestion(0)
    assert view.transcript.turns[1]["text"] == "Yes, Priya will send the figures by Friday."
    assert view._buttons["accept_words"].isHidden()


def test_no_check_words_button_unless_corrections_are_chosen(qapp, db, data, tmp_path):
    switch_on(db, data, words=False)
    view = TranscriptView(db, ai_service=service_for(db, data, FakeClaude()))
    view.open(str(make_meeting(tmp_path)))
    assert view._buttons["words"].isHidden() and not view._buttons["summary"].isHidden()
