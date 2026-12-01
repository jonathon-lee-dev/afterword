from app.pipeline.flags import CROSSTALK, LOW_CONFIDENCE, flag_turns
from app.pipeline.types import SpeakerSegment, Turn, Word


def test_turn_with_a_doubtful_word_is_flagged():
    turns = [
        Turn(0.0, 1.0, "A", "mic", [Word("the", 0.0, 0.5, 0.98), Word("Harborland", 0.5, 1.0, 0.31)]),
        Turn(2.0, 3.0, "A", "mic", [Word("launch", 2.0, 3.0, 0.9), Word("date", 2.5, 3.0, None)]),
    ]
    flag_turns(turns, {})
    assert [t.flags for t in turns] == [[LOW_CONFIDENCE], []]


def test_turn_another_speaker_talks_over_is_flagged_on_the_same_track_only():
    segments = {"mic": [SpeakerSegment(0.0, 5.0, "A"), SpeakerSegment(4.5, 8.0, "B"), SpeakerSegment(9.0, 9.1, "B")]}
    turns = [
        Turn(0.0, 5.0, "A", "mic", [Word("one", 0.0, 5.0, 0.9)]),
        Turn(4.5, 8.0, "B", "mic", [Word("two", 4.5, 8.0, 0.9)]),
        Turn(8.5, 9.5, "A", "mic", [Word("three", 8.5, 9.5, 0.9)]),  # only a sliver of B: not crosstalk
        Turn(4.0, 6.0, "C", "system", [Word("four", 4.0, 6.0, 0.9)]),  # another track
    ]
    flag_turns(turns, segments)
    assert [t.flags for t in turns] == [[CROSSTALK], [CROSSTALK], [], []]
