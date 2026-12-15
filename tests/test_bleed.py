from app.pipeline.bleed import remove_bleed
from app.pipeline.types import Turn, Word


def _turn(start, speaker, track, text, step=0.4):
    words = [Word(w, round(start + i * step, 2), round(start + (i + 1) * step, 2)) for i, w in enumerate(text.split())]
    return Turn(words[0].start, words[-1].end, speaker, track, words)


def test_remote_line_heard_by_the_microphone_is_removed():
    system = [_turn(10.0, "SPEAKER_00", "system", "We're on track for the fourteenth of March.")]
    mic = [
        _turn(2.0, "OWNER", "mic", "Where are we on the launch?"),
        _turn(10.1, "OWNER", "mic", "We're on track for the fourteenth of March"),
    ]
    kept, removed = remove_bleed(mic, system)
    assert [t.text for t in kept] == ["Where are we on the launch?"]
    assert [t.text for t in removed] == ["We're on track for the fourteenth of March"]


def test_owner_words_in_the_same_turn_as_the_bleed_are_kept():
    # The owner asks, the remote answers at once, and the microphone hears both as one turn.
    system = [_turn(4.0, "SPEAKER_00", "system", "Yes, loud and clear.")]
    mic = [_turn(2.0, "OWNER", "mic", "Can you hear me? Yes loud in clear. Great.")]
    kept, removed = remove_bleed(mic, system, gap=5.0)
    assert [t.text for t in kept] == ["Can you hear me? Great."]
    assert [t.text for t in removed] == ["Yes loud in clear."]


def test_same_words_said_at_a_different_time_are_kept():
    system = [_turn(10.0, "SPEAKER_00", "system", "Thanks everyone, bye all.")]
    mic = [_turn(30.0, "OWNER", "mic", "Thanks everyone, bye all.")]
    kept, removed = remove_bleed(mic, system)
    assert kept == mic and removed == []


def test_owner_talking_over_a_remote_speaker_is_kept():
    system = [_turn(10.0, "SPEAKER_00", "system", "I think the export bug took us four days last time")]
    mic = [_turn(10.2, "OWNER", "mic", "Sorry, can I stop you there for a moment")]
    kept, removed = remove_bleed(mic, system)
    assert kept == mic and removed == []


def test_one_shared_word_is_not_enough():
    system = [_turn(10.0, "SPEAKER_00", "system", "Okay, thanks.")]
    mic = [_turn(10.0, "OWNER", "mic", "Okay, next item.")]
    kept, removed = remove_bleed(mic, system)
    assert kept == mic and removed == []


def test_a_doubt_about_who_spoke_stays_with_what_is_left_of_the_turn():
    # Board room: both tracks are separated, and the check after the meeting doubted the microphone turn's speaker.
    system = [_turn(4.0, "SPEAKER_00", "system", "Yes, loud and clear.")]
    mic = [_turn(2.0, "SPEAKER_01", "mic", "Can you hear me? Yes loud in clear. Great.")]
    mic[0].suggested = "SPEAKER_02"
    kept, removed = remove_bleed(mic, system, gap=5.0)
    assert [(t.text, t.suggested) for t in kept] == [("Can you hear me? Great.", "SPEAKER_02")]