"""Australian spelling of what the speech engines write (app/pipeline/spelling.py)."""

from app.pipeline.spelling import SPELLINGS, australian
from app.pipeline.types import Turn, Word
from app.pipeline.vocabulary import Correction, apply_corrections


def _turn(text, conf=0.9):
    words = [Word(w, float(i), float(i + 1), conf) for i, w in enumerate(text.split())]
    return Turn(0.0, float(len(words)), "A", "mic", words)


def test_american_spellings_become_australian_and_keep_their_punctuation_times_and_confidence():
    turn = _turn("They're focussed on organizing the center's color, and analyzed behavior.")
    turn.words[2].conf = 0.3  # "focussed", which the engine was unsure of: it stays marked unsure
    assert australian([turn]) == 6
    assert turn.text == "They're focused on organising the centre's colour, and analysed behaviour."
    assert (turn.words[2].start, turn.words[2].end, turn.words[2].conf) == (2.0, 3.0, 0.3)


def test_capitals_are_kept_and_a_capitalised_word_inside_a_sentence_is_taken_for_a_name():
    turn = _turn("Organization matters. The World Health Organization said so. Color? COLOR!")
    assert australian([turn]) == 3
    assert turn.text == "Organisation matters. The World Health Organization said so. Colour? COLOUR!"


def test_words_that_keep_their_spelling_or_mean_two_things_are_left_alone():
    text = "Check the meter and the program, size the prize, then practice and license it for Labor."
    turn = _turn(text)
    assert australian([turn]) == 0
    assert turn.text == text
    assert not {"size", "prize", "seize", "humorous", "meter", "program", "labor", "check"} & set(SPELLINGS)


def test_the_built_forms_are_right():
    assert SPELLINGS["colorful"] == "colourful"
    assert SPELLINGS["neighborhood"] == "neighbourhood"
    assert SPELLINGS["prioritization"] == "prioritisation"
    assert SPELLINGS["normalized"] == "normalised"
    assert SPELLINGS["paralyzing"] == "paralysing"


def test_the_vocabulary_list_has_the_last_word():
    """The spelling runs first, so a vocabulary rule written for the Australian spelling still matches."""
    turn = _turn("our organization chart")
    australian([turn])
    apply_corrections([turn], [Correction("organisation chart", "Org Chart")])
    assert turn.text == "our Org Chart"
