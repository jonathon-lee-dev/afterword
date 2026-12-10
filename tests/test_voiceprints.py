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

    assert check_segments(_FakeEmbedder(), samples, segments, prints) == 1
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
