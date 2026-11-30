import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import score  # noqa: E402


def _turn(start, end, speaker, text, track="mic"):
    step = (end - start) / len(text.split())
    words = [{"w": w, "start": start + i * step, "end": start + (i + 1) * step} for i, w in enumerate(text.split())]
    return {"start": start, "end": end, "speaker": speaker, "track": track, "text": text, "words": words}


def test_numbers_and_dates_match_whether_written_as_words_or_digits():
    assert score.normalise("the fourteenth of March") == score.normalise("The 14th of March.")
    assert score.normalise("eighty two percent") == score.normalise("82%")
    assert score.normalise("fifteen thousand dollars") == score.normalise("$15,000")
    assert score.normalise("the ninth of June") == score.normalise("the 9th of June")
    assert score.normalise("the twenty ninth of June") == score.normalise("the 29th of June")


def test_identical_transcript_scores_zero():
    reference = {"turns": [_turn(0, 2, "Alex", "We meet on the fourteenth of March"), _turn(3, 4, "Priya", "Will do")]}
    transcript = {"turns": [_turn(0, 2, "S1", "We meet on the 14th of March."), _turn(3, 4, "S2", "Will do.")]}
    assert score.word_errors(reference, transcript)["wer"] == 0
    speakers = score.speaker_errors(reference, transcript)
    assert speakers["wrong_speaker_share"] == 0
    assert speakers["mapping"] == {"S1": "Alex", "S2": "Priya"}


def test_wrong_and_missing_words_are_counted():
    reference = {"turns": [_turn(0, 2, "Alex", "the Harbourline launch date")]}
    transcript = {"turns": [_turn(0, 2, "S1", "the Harborland launch")]}
    result = score.word_errors(reference, transcript)
    assert (result["substitutions"], result["deletions"], result["insertions"]) == (1, 1, 0)
    assert result["wer"] == 0.5


def test_words_merged_into_another_speaker_count_as_wrong():
    reference = {"turns": [_turn(0, 4, "Alex", "one two three four"), _turn(4, 5, "Priya", "five")]}
    transcript = {"turns": [_turn(0, 5, "S1", "one two three four five")]}
    speakers = score.speaker_errors(reference, transcript)
    assert speakers["mapping"] == {"S1": "Alex"}
    assert speakers["wrong_words"] == 1
    assert speakers["wrong_speaker_share"] == 0.2
    assert (speakers["detected_speakers"], speakers["reference_speakers"]) == (1, 2)


def test_word_said_during_crosstalk_is_right_for_either_speaker():
    reference = {"turns": [_turn(0, 4, "Alex", "one two three four"), _turn(3, 6, "Tom", "five six seven")]}
    transcript = {"turns": [_turn(0, 3, "S1", "one two three"), _turn(3, 6, "S2", "four five six")]}
    assert score.speaker_errors(reference, transcript)["wrong_words"] == 0


def test_speakers_are_only_compared_within_their_own_track():
    reference = {"turns": [_turn(0, 2, "Alex", "hello there", "mic"), _turn(0, 2, "Tom", "good morning", "system")]}
    transcript = {"turns": [_turn(0, 2, "S1", "hello there", "mic"), _turn(0, 2, "S2", "good morning", "system")]}
    speakers = score.speaker_errors(reference, transcript)
    assert speakers["mapping"] == {"S1": "Alex", "S2": "Tom"}
    assert speakers["wrong_words"] == 0
