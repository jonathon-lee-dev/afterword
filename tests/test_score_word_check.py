"""The word check's scoring script (scripts/score_word_check.py): planting errors and counting what the
check did with them. The AI client is a stand-in: nothing goes online."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import score_word_check  # noqa: E402
from ai_fakes import CLAUDE, FakeClaude  # noqa: E402

LINES = [
    ("Alex", "Thanks for coming. Is Priya here yet?"),
    ("Tom", "Not yet. Priya said the Harbourline figures are late."),
    ("Alex", "Then Priya can send the Harbourline figures on Friday."),
    ("Tom", "I think that sounds find to me."),
    ("Alex", "The Kestrel contract is signed."),
    ("Tom", "And the Kestrel budget is separate."),
]


def make_folder(root):
    """A test meeting: the pipeline's transcript, with one real mishearing ("find" for "fine"), and its reference."""
    folder = root / "meeting"
    folder.mkdir()
    turns, reference_turns = [], []
    for number, (speaker, text) in enumerate(LINES):
        start = number * 10.0
        words = [{"w": w, "start": start + i, "end": start + i + 1, "conf": 0.3 if w == "find" else 0.95} for i, w in enumerate(text.split())]
        turns.append({"start": start, "end": start + 9, "speaker": f"S{1 + (speaker == 'Tom')}", "track": "mic", "text": text, "flags": [], "words": words})
        reference_turns.append({"start": start, "end": start + 9, "speaker": speaker, "track": "mic", "text": text.replace("find", "fine")})
    transcript = {
        "meta": {"mode": "board-room", "low_confidence_below": 0.6},
        "speakers": [{"id": "S1", "track": "mic", "name": None, "person_id": None}, {"id": "S2", "track": "mic", "name": None, "person_id": None}],
        "turns": turns,
    }
    (folder / "transcript.raw.json").write_text(json.dumps(transcript), encoding="utf-8")
    (folder / "reference.json").write_text(json.dumps({"attendees": ["Alex", "Priya", "Tom"], "turns": reference_turns}), encoding="utf-8")
    (folder / "meeting.json").write_text(json.dumps({"mode": "board-room", "attendee_names": ["Alex", "Priya", "Tom"], "owner": "Alex"}), encoding="utf-8")
    return folder


def proposals(*items):
    return json.dumps({"corrections": [dict(zip(("line", "wrong", "right", "reason"), item)) for item in items]})


def test_terms_are_misspelled_in_place_half_marked_unsure():
    transcript = json.loads(json.dumps({"turns": [
        {"text": "Ask (Priya) and Priya's team about Harbourline.", "start": 0, "end": 7, "words": [
            {"w": w, "start": i, "end": i + 1, "conf": 0.9} for i, w in enumerate("Ask (Priya) and Priya's team about Harbourline.".split())
        ]},
    ]}))
    planted = score_word_check.plant(transcript, {"Priya": ["Pria", "prayer"], "Harbourline": ["harbour line"]}, share=1.0, seed=1)
    assert transcript["turns"][0]["text"] == "Ask (Pria) and prayer's team about harbour line."
    assert [(item["place"], item["right"], item["wrong"], item["unsure"]) for item in planted] == [
        (1, "Priya", "Pria", True), (3, "Priya", "prayer", False), (6, "Harbourline", "harbour line", True),
    ]
    words = transcript["turns"][0]["words"]
    assert [word["conf"] for word in words] == [0.9, 0.3, 0.9, 0.95, 0.9, 0.9, 0.3, 0.3]
    assert (words[6]["start"], words[6]["end"], words[7]["start"], words[7]["end"]) == (6, 6.5, 6.5, 7)  # two words in the time of one
    assert score_word_check.plant(json.loads(json.dumps(transcript)), {"Priya": ["Pria"]}, share=0.0, seed=1) == []


def test_a_term_with_no_entry_is_misspelled_by_rule():
    assert score_word_check.misspell("Phillipa") != "Phillipa"
    for term in ("Tom", "Alex", "Mei", "Bob", "Xy", "Kestrel"):
        assert score_word_check.misspell(term) not in (term, "")


def test_the_check_is_scored_on_planted_errors_and_on_its_other_corrections(tmp_path):
    folder = make_folder(tmp_path)
    plants = {"Priya": ["Pria"], "Harbourline": ["harbour line"]}
    # Planted with every appearance misspelled: Pria (unsure), Pria (sure), harbour line (unsure), Pria (unsure), harbour line (sure).
    answer = proposals(
        (1, "Pria", "Priya", "an attendee"),  # caught
        (2, "Pria", "Maria", "a guess"),  # changed to something else: thrown out by the rules (sure, not close), so missed
        (2, "harbour line", "Harbourline", "the project"),  # caught (unsure words)
        (3, "Pria", "Prya", "close"),  # changed to something else
        (4, "find", "fine", "fits the sentence"),  # not planted, and right: helpful
        (4, "sounds", "seems", "style"),  # not planted, sure and not a close spelling: thrown out
        (1, "Thanks", "Thank", "wrong"),  # not planted, a close spelling, and wrong: harmful
    )
    client = FakeClaude(answer=answer)
    result = score_word_check.score(folder, CLAUDE, share=1.0, plants=plants, client=client)
    run = result["runs"]["not_told"]
    assert (run["planted"], run["planted_unsure"]) == (5, 3)
    assert (run["caught"], run["caught_unsure"], run["caught_sure"]) == (2, 2, 0)
    assert (run["changed_to_something_else"], run["missed"]) == (1, 2)
    assert (run["other_corrections_helpful"], run["other_corrections_neutral"], run["other_corrections_harmful"]) == (1, 0, 1)
    assert run["examples"]["harmful"] == ["Thanks → Thank"]
    assert run["examples"]["changed_to_something_else"] == ["Pria (should be Priya)"]
    assert result["word_errors_before_planting"] == 1 and result["word_errors_after_planting"] == 8
    assert run["word_errors_after_check"] == 8 - 2 - 1 - 1 + 1  # two caught (one of two words), "fine", and one made worse
    assert run["corrections_made"] == 5 and run["input_tokens"] == 1200
    assert "Corrected in earlier meetings" not in client.requests[0]["messages"][0]["content"]
    assert "planted errors caught: 2 of 5 (marked unsure 2 of 3, sure 0 of 2)" in score_word_check.report(result)


def test_told_the_pairs_the_check_may_correct_words_the_engine_was_sure_of(tmp_path):
    folder = make_folder(tmp_path)
    # Line 5 unsure, line 6 sure. "Castrol" is not a close spelling of "Kestrel", so a word the engine was sure of
    # may only change to it once it is a term the app has learned.
    plants = {"Kestrel": ["Castrol"]}
    answer = proposals((5, "Castrol", "Kestrel", ""), (6, "Castrol", "Kestrel", ""))
    client = FakeClaude(answer=answer)
    result = score_word_check.score(folder, CLAUDE, share=1.0, told="both", plants=plants, client=client)
    assert result["runs"]["not_told"]["caught"] == 1 and result["runs"]["told"]["caught"] == 2
    assert "Castrol → Kestrel" in client.requests[1]["messages"][0]["content"]
    assert "Corrected in earlier meetings" not in client.requests[0]["messages"][0]["content"]


def test_only_the_first_minutes_can_be_scored(tmp_path):
    folder = make_folder(tmp_path)
    result = score_word_check.score(folder, CLAUDE, minutes=0.3, share=1.0, plants={"Priya": ["Pria"]}, client=FakeClaude(answer=proposals()))
    assert result["lines"] == 2 and result["runs"]["not_told"]["planted"] == 2
