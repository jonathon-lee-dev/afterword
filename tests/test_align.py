from app.pipeline.align import (
    assign_speakers,
    build_turns,
    coalesce_turns,
    merge_tracks,
    speaker_stretches,
    spoken_segments,
    uncovered,
)
from app.pipeline.types import SpeakerSegment, Turn, Word


def _spans(stretches):
    return [(s.speaker, s.start, s.end) for s in stretches]


def test_one_speakers_segments_join_across_a_short_pause():
    segments = [SpeakerSegment(0.0, 2.0, "A"), SpeakerSegment(2.5, 4.0, "A"), SpeakerSegment(6.0, 7.0, "A")]
    assert _spans(speaker_stretches(segments)) == [("A", 0.0, 4.0), ("A", 6.0, 7.0)]


def test_segments_do_not_join_when_someone_else_speaks_in_the_pause():
    segments = [SpeakerSegment(0.0, 2.0, "A"), SpeakerSegment(2.1, 2.6, "B"), SpeakerSegment(2.8, 4.0, "A")]
    assert _spans(speaker_stretches(segments)) == [("A", 0.0, 2.0), ("B", 2.1, 2.6), ("A", 2.8, 4.0)]


def test_an_interruption_that_overlaps_gets_its_own_stretch():
    # B starts before A finishes: both stretches keep the overlapped audio.
    segments = [SpeakerSegment(0.0, 5.0, "A"), SpeakerSegment(4.6, 8.0, "B"), SpeakerSegment(8.3, 9.0, "A")]
    assert _spans(speaker_stretches(segments)) == [("A", 0.0, 5.0), ("B", 4.6, 8.0), ("A", 8.3, 9.0)]


def test_slivers_too_short_to_hold_a_word_are_ignored():
    segments = [SpeakerSegment(0.0, 2.0, "A"), SpeakerSegment(2.0, 2.05, "B"), SpeakerSegment(2.05, 4.0, "A")]
    assert _spans(speaker_stretches(segments)) == [("A", 0.0, 4.0)]


def test_segments_with_no_speech_in_them_are_dropped():
    # A ring tone the diarizer took for a speaker, then real speech.
    segments = [
        SpeakerSegment(2.0, 2.5, "RING"),
        SpeakerSegment(4.0, 4.4, "RING"),
        SpeakerSegment(10.0, 11.0, "RING"),  # "Hello?" really is speech
        SpeakerSegment(12.0, 20.0, "A"),
        SpeakerSegment(20.0, 20.1, "A"),  # too short to hold a word
        SpeakerSegment(30.0, 30.3, "A"),  # a quick "Yes."
    ]
    speech = [(10.1, 10.9), (12.0, 19.8), (30.05, 30.3)]
    assert [(s.speaker, s.start) for s in spoken_segments(segments, speech)] == [("RING", 10.0), ("A", 12.0), ("A", 30.0)]


def test_uncovered_lists_the_audio_no_stretch_covers():
    stretches = [SpeakerSegment(1.0, 3.0, "A"), SpeakerSegment(2.5, 4.0, "B"), SpeakerSegment(4.2, 6.0, "A")]
    assert uncovered(stretches, duration=9.0) == [(0.0, 1.0), (6.0, 9.0)]


def test_uncovered_leaves_out_the_padding_the_stretches_are_heard_with():
    stretches = [SpeakerSegment(1.0, 3.0, "A"), SpeakerSegment(3.5, 6.0, "B")]
    # The gap of half a second between the stretches is all padding: nothing is left of it to hear again.
    assert uncovered(stretches, duration=9.0, padding=0.25) == [(0.0, 0.75), (6.25, 9.0)]
    assert uncovered([], duration=9.0, padding=0.25) == [(0.0, 9.0)]  # the ends of the track are not padding


def test_coalesce_orders_turns_and_joins_neighbours_by_one_speaker():
    turns = [
        Turn(5.0, 6.0, "A", "mic", [Word("c", 5.0, 6.0)]),
        Turn(0.0, 1.0, "A", "mic", [Word("a", 0.0, 1.0)]),
        Turn(1.2, 2.0, "A", "mic", [Word("b", 1.2, 2.0)]),
        Turn(2.1, 3.0, "B", "mic", [Word("x", 2.1, 3.0)]),
    ]
    assert [(t.speaker, t.text, t.start, t.end) for t in coalesce_turns(turns)] == [
        ("A", "a b", 0.0, 2.0),
        ("B", "x", 2.1, 3.0),
        ("A", "c", 5.0, 6.0),
    ]


def test_word_goes_to_the_speaker_who_overlaps_it_most():
    segments = [SpeakerSegment(0.0, 2.0, "A"), SpeakerSegment(2.0, 4.0, "B")]
    words = [Word("one", 0.5, 1.0), Word("two", 1.8, 2.5), Word("three", 3.0, 3.5)]
    assert assign_speakers(words, segments) == ["A", "B", "B"]


def test_word_outside_every_segment_goes_to_the_nearest():
    segments = [SpeakerSegment(0.0, 2.0, "A"), SpeakerSegment(10.0, 12.0, "B")]
    words = [Word("early", 2.5, 2.9), Word("late", 9.0, 9.4)]
    assert assign_speakers(words, segments) == ["A", "B"]


def test_zero_length_word_inside_a_segment_stays_with_it():
    segments = [SpeakerSegment(0.0, 2.0, "A"), SpeakerSegment(2.0, 4.0, "B")]
    assert assign_speakers([Word("x", 3.0, 3.0)], segments) == ["B"]


def test_turn_breaks_on_speaker_change_and_on_a_long_pause():
    words = [Word("a", 0.0, 0.4), Word("b", 0.5, 0.9), Word("c", 1.0, 1.4), Word("d", 4.0, 4.4)]
    turns = build_turns(words, ["A", "A", "B", "B"], "mic")
    assert [(t.speaker, t.text, t.start, t.end) for t in turns] == [
        ("A", "a b", 0.0, 0.9),
        ("B", "c", 1.0, 1.4),
        ("B", "d", 4.0, 4.4),
    ]


def test_tracks_are_interleaved_by_start_time():
    mic = [Turn(0.0, 1.0, "OWNER", "mic"), Turn(5.0, 6.0, "OWNER", "mic")]
    system = [Turn(2.0, 3.0, "SPEAKER_00", "system")]
    assert [t.start for t in merge_tracks(mic, system)] == [0.0, 2.0, 5.0]
