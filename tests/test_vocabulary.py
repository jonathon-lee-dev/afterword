import json

import pytest

from app.pipeline.types import Turn, Word
from app.pipeline.vocabulary import Correction, apply_corrections, load_corrections, prompt_terms


def _turn(text, conf=0.9):
    words = [Word(w, float(i), float(i + 1), conf) for i, w in enumerate(text.split())]
    return Turn(0.0, float(len(words)), "A", "mic", words)


def test_wrong_spelling_is_rewritten_and_keeps_its_punctuation_and_times():
    turn = _turn("Preya, where is the Harborland's launch?")
    count = apply_corrections([turn], [Correction("preya", "Priya"), Correction("harborland", "Harbourline")])
    assert count == 2
    assert turn.text == "Priya, where is the Harbourline's launch?"
    assert (turn.words[0].start, turn.words[0].end) == (0.0, 1.0)


def test_two_words_become_one_spanning_both():
    turn = _turn("The Harbor Line launches soon.")
    turn.words[1].conf, turn.words[2].conf = 0.4, 0.8
    assert apply_corrections([turn], [Correction("harbor line", "Harbourline")]) == 1
    assert turn.text == "The Harbourline launches soon."
    # The corrected word is the user's own spelling, so it is no longer doubtful.
    assert (turn.words[1].start, turn.words[1].end, turn.words[1].conf) == (1.0, 3.0, None)


def test_one_word_can_become_two():
    turn = _turn("Ask fccvi.")
    apply_corrections([turn], [Correction("fccvi", "FCC VI")])
    assert [(w.text, w.start, w.end) for w in turn.words] == [("Ask", 0.0, 1.0), ("FCC", 1.0, 1.5), ("VI.", 1.5, 2.0)]


def test_only_whole_words_match():
    turn = _turn("The harbor lineup and Preyanka")
    assert apply_corrections([turn], [Correction("harbor line", "Harbourline"), Correction("preya", "Priya")]) == 0
    assert turn.text == "The harbor lineup and Preyanka"


def test_prompt_terms_are_attendees_then_right_spellings_without_repeats():
    corrections = [Correction("preya", "Priya"), Correction("harborland", "Harbourline")]
    assert prompt_terms(["Alex", "Priya"], corrections) == ["Alex", "Priya", "Harbourline"]


def test_corrections_load_from_a_json_list(tmp_path):
    path = tmp_path / "vocabulary.json"
    path.write_text(json.dumps([{"wrong": " harbor line ", "right": "Harbourline"}]), encoding="utf-8")
    assert load_corrections(path) == [Correction("harbor line", "Harbourline")]

    path.write_text('{"harbor line": "Harbourline"}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_corrections(path)
