import numpy as np

from app.pipeline.align import speaker_stretches
from app.pipeline.types import SpeakerSegment
from app.pipeline.voiceprints import (
    SpeakerPrint,
    check_segments,
    choose_audio,
    clean_intervals,
    match_people,
    speaker_print,
)

RATE = 16_000


class _FakeEmbedder:
    """Audio is a constant level per voice; the "voiceprint" points along that voice's axis."""

    def embed(self, samples):
        if len(samples) < RATE // 2:
            return None
        level = int(round(float(np.median(samples))))
        vector = np.zeros(4, dtype="float32")
        vector[level] = 1.0
        return vector


def _audio(*pieces):
    """A track built from (seconds, voice number) pieces."""
    return np.concatenate([np.full(int(seconds * RATE), voice, dtype="float32") for seconds, voice in pieces])


class _Known:
    def __init__(self, person_id, name, embedding):
        self.person_id, self.name, self.embedding = person_id, name, np.array(embedding, dtype="float32")


def test_clean_intervals_leave_out_the_time_others_talk():
    segments = [SpeakerSegment(0.0, 5.0, "A"), SpeakerSegment(4.0, 6.0, "B"), SpeakerSegment(8.0, 9.0, "A")]
    assert clean_intervals(segments, "A") == [(0.0, 4.0), (8.0, 9.0)]
    assert clean_intervals(segments, "B") == [(5.0, 6.0)]


def test_voiceprint_audio_is_the_longest_pieces_up_to_the_limit():
    intervals = [(0.0, 0.5), (10.0, 30.0), (40.0, 55.0), (60.0, 62.0)]
    assert choose_audio(intervals, seconds=30.0) == [(10.0, 30.0), (40.0, 50.0)]
    # Short pieces are used only when there is nothing longer.
    assert choose_audio([(0.0, 0.5), (2.0, 2.6)], seconds=30.0) == [(2.0, 2.6), (0.0, 0.5)]


def test_speaker_print_records_how_much_audio_it_used():
    found = speaker_print(_FakeEmbedder(), _audio((4, 1), (2, 2)), [(0.0, 4.0)])
    assert found.seconds == 4.0 and found.embedding[1] == 1.0
    assert speaker_print(_FakeEmbedder(), _audio((4, 1)), []) is None


def test_segment_that_sounds_like_another_speaker_is_marked_and_kept_apart():
    # Voice 1 talks, then voice 2 says a short line the diarizer gave to voice 1.
    samples = _audio((4, 1), (1.5, 2), (4, 1), (5, 2))
    segments = [
        SpeakerSegment(0.0, 4.0, "A"),
        SpeakerSegment(4.0, 5.5, "A"),
        SpeakerSegment(5.5, 9.5, "A"),
        SpeakerSegment(9.5, 14.5, "B"),
    ]
    prints = {"A": SpeakerPrint(_FakeEmbedder().embed(samples[:RATE]), 4.0), "B": SpeakerPrint(_FakeEmbedder().embed(samples[-RATE:]), 5.0)}

    counts = []
    assert check_segments(_FakeEmbedder(), samples, segments, prints, counted=lambda *count: counts.append(count)) == 1
    assert counts == [(0, 4), (1, 4), (2, 4), (3, 4), (4, 4)]  # for the progress: each segment, then all done
    assert [s.suggested for s in segments] == [None, "B", None, None]
    assert [(s.speaker, s.start, s.end, s.suggested) for s in speaker_stretches(segments)] == [
        ("A", 0.0, 4.0, None),
        ("A", 4.0, 5.5, "B"),
        ("A", 5.5, 9.5, None),
        ("B", 9.5, 14.5, None),
    ]


def test_a_voice_heard_only_briefly_is_flagged_as_the_closest_established_voice():
    # The diarizer split one early line of B off as a third "speaker".
    samples = _audio((6, 1), (1.2, 2), (6, 2))
    segments = [SpeakerSegment(0.0, 6.0, "A"), SpeakerSegment(6.0, 7.2, "EXTRA"), SpeakerSegment(7.2, 13.2, "B")]
    prints = {
        "A": SpeakerPrint(np.array([0, 1, 0, 0], dtype="float32"), 6.0),
        "EXTRA": SpeakerPrint(np.array([0, 0.3, 0.95, 0], dtype="float32"), 1.2),
        "B": SpeakerPrint(np.array([0, 0, 1, 0], dtype="float32"), 6.0),
    }
    assert check_segments(_FakeEmbedder(), samples, segments, prints) == 1
    assert [s.suggested for s in segments] == [None, "B", None]


def test_short_segments_are_not_second_guessed():
    samples = _audio((4, 1), (0.8, 2), (4, 2))
    segments = [SpeakerSegment(0.0, 4.0, "A"), SpeakerSegment(4.0, 4.8, "A"), SpeakerSegment(4.8, 8.8, "B")]
    prints = {"A": SpeakerPrint(np.array([0, 1, 0, 0], dtype="float32"), 4.0), "B": SpeakerPrint(np.array([0, 0, 1, 0], dtype="float32"), 4.0)}
    assert check_segments(_FakeEmbedder(), samples, segments, prints) == 0


def test_match_needs_a_high_score_and_a_clear_lead():
    priya, tom = _Known(1, "Priya", [1, 0]), _Known(2, "Tom", [0, 1])
    clear = np.array([0.96, 0.28], dtype="float32")
    assert match_people(clear, [priya, tom]).name == "Priya"
    assert match_people(np.array([0.6, 0.8], dtype="float32"), [priya]) is None  # below the threshold
    close = np.array([0.76, 0.65], dtype="float32")
    assert match_people(close, [priya, tom]) is None  # two people nearly as close
    assert match_people(clear, []) is None


def test_a_person_is_scored_by_their_best_voiceprint():
    known = [_Known(1, "Priya", [0, 1]), _Known(1, "Priya", [1, 0]), _Known(2, "Tom", [0.6, 0.8])]
    match = match_people(np.array([1, 0], dtype="float32"), known)
    assert (match.person_id, match.score, match.next_score) == (1, 1.0, 0.6)


def test_voiceprints_made_during_the_meeting_are_used_and_not_made_again(tmp_path):
    from app.pipeline import pieces

    samples = _audio((4, 1), (1.5, 2), (4, 1), (5, 2))
    segments = [
        SpeakerSegment(0.0, 4.0, "A"),
        SpeakerSegment(4.0, 5.5, "A"),
        SpeakerSegment(5.5, 9.5, "A"),
        SpeakerSegment(9.5, 14.5, "B"),
    ]
    prints = {"A": SpeakerPrint(np.array([0, 1, 0, 0], dtype="float32"), 4.0), "B": SpeakerPrint(np.array([0, 0, 1, 0], dtype="float32"), 5.0)}
    # The worker printed the doubtful segment with edges 0.05 s off, and one segment the pipeline will not ask for.
    made = pieces.PrintCache()
    made.add(4.05, 5.45, np.array([0, 0, 1, 0], dtype="float32"))
    made.add(20.0, 22.0, np.array([0, 1, 0, 0], dtype="float32"))
    pieces.save_prints(tmp_path, "mic", made)
    known = pieces.load_prints(tmp_path, "mic")

    class Counting(_FakeEmbedder):
        calls = 0

        def embed(self, samples):
            Counting.calls += 1
            return super().embed(samples)

    assert check_segments(Counting(), samples, segments, prints, known=known) == 1
    assert [s.suggested for s in segments] == [None, "B", None, None]
    assert (Counting.calls, known.reused) == (3, 1)  # three made now, one reused


def test_only_settled_segments_long_enough_to_check_are_printed_during_the_meeting():
    from app.pipeline.pieces import settled_segments

    segments = [SpeakerSegment(0.0, 0.8, "A"), SpeakerSegment(1.0, 6.0, "B"), SpeakerSegment(6.5, 9.0, "A")]
    # Scored to 9.5 s: the last segment could still grow.
    assert settled_segments(segments, 9.5, 1.0) == [(1.0, 6.0)]


# The invited people are compared first


class _Person:
    def __init__(self, person_id, name, embedding, email=None):
        self.person_id, self.name, self.email = person_id, name, email
        self.embedding = np.array(embedding, dtype="float32") / np.linalg.norm(embedding)


def _voice(*values):
    return np.array(values, dtype="float32") / np.linalg.norm(values)


def test_the_invited_people_are_found_by_email_or_by_exact_name():
    from app.pipeline.voiceprints import invited_ids

    known = [
        _Person(1, "Priya", [1, 0], "priya.shah@example.org"),
        _Person(2, "Tom Reid", [0, 1]),
        _Person(3, "Mei", [1, 1], "mei@example.org"),
        _Person(4, "Tom", [1, 2]),
    ]
    assert invited_ids(known, ["PRIYA.SHAH@example.org", ""], ["tom  reid"]) == {1, 2}
    assert invited_ids(known, [], []) == set()


def test_an_invited_person_is_named_though_a_stranger_to_the_meeting_sounds_nearly_as_close():
    priya = _Person(1, "Priya", [1.0, 0.0, 0.0])
    lookalike = _Person(2, "Dana", [0.97, 0.24, 0.0])  # not at this meeting
    tom = _Person(3, "Tom", [0.0, 0.0, 1.0])
    voice = _voice(0.99, 0.12, 0.0)  # Priya, a little towards Dana
    assert match_people(voice, [priya, lookalike, tom]) is None  # too close to call among everyone
    match = match_people(voice, [priya, lookalike, tom], invited={1, 3})
    assert (match.name, match.invited) == ("Priya", True)
    assert match.next_score < 0.1  # weighed against Tom, the other invited person


def test_two_invited_people_who_sound_alike_are_still_left_unnamed():
    priya, sister = _Person(1, "Priya", [1.0, 0.0]), _Person(2, "Asha", [0.97, 0.24])
    assert match_people(_voice(0.99, 0.12), [priya, sister], invited={1, 2}) is None


def test_someone_not_invited_who_is_clearly_the_better_match_is_named_and_marked():
    priya = _Person(1, "Priya", [1.0, 0.0])
    walked_in = _Person(2, "Sam", [0.6, 0.8])
    voice = _voice(0.6, 0.8)  # Sam exactly; Priya scores 0.6
    match = match_people(voice, [priya, walked_in], invited={1})
    assert (match.name, match.invited) == ("Sam", False)
    # Priya passes the threshold here, but Sam beats her by more than the margin: still Sam.
    voice, walked_in = _voice(0.8, 0.6), _Person(2, "Sam", [0.8, 0.6])  # Priya scores 0.8, Sam 1.0
    match = match_people(voice, [priya, walked_in], threshold=0.7, margin=0.15, invited={1})
    assert (match.name, match.invited) == ("Sam", False)
    # Were Sam only a little closer than Priya, the invited person would be named.
    nearly = _Person(1, "Priya", [0.9, 0.436])
    assert match_people(voice, [nearly, walked_in], threshold=0.7, margin=0.15, invited={1}).name == "Priya"


def test_with_nobody_invited_among_the_known_people_matching_is_as_before():
    priya, tom = _Person(1, "Priya", [1.0, 0.0]), _Person(2, "Tom", [0.0, 1.0])
    for invited in (None, set(), {99}):
        match = match_people(_voice(1.0, 0.05), [priya, tom], invited=invited)
        assert (match.name, match.invited) == ("Priya", None)
