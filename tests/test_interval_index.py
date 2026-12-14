"""The interval lookups give the same answers as looking at every interval (align.IntervalIndex)."""

import random

import pytest

from app.pipeline.align import MIN_SEGMENT_SECONDS, IntervalIndex, speaker_stretches, spoken_segments
from app.pipeline.flags import CROSSTALK_MIN_SECONDS, flag_turns
from app.pipeline.types import SpeakerSegment, Turn, Word
from app.pipeline.voiceprints import clean_intervals


def spoken_segments_every(segments, speech, min_segment=MIN_SEGMENT_SECONDS, min_speech=0.15):
    kept = []
    for segment in segments:
        length = segment.end - segment.start
        if length < min_segment:
            continue
        heard = sum(max(0.0, min(segment.end, end) - max(segment.start, start)) for start, end in speech)
        if heard >= min(min_speech, length / 2):
            kept.append(segment)
    return kept


def speaker_stretches_every(segments, gap=1.5, min_segment=MIN_SEGMENT_SECONDS):
    ordered = sorted((s for s in segments if s.end - s.start >= min_segment), key=lambda s: (s.start, s.end))
    stretches, open_stretch = [], {}
    for segment in ordered:
        current = open_stretch.get(segment.speaker)
        if current is not None:
            pause = segment.start - current.end
            interrupted = pause > 0 and any(
                other.speaker != segment.speaker and other.start < segment.start and other.end > current.end
                for other in ordered
            )
            if pause < gap and not interrupted and segment.suggested == current.suggested:
                current.end = max(current.end, segment.end)
                continue
        current = SpeakerSegment(segment.start, segment.end, segment.speaker, segment.suggested)
        open_stretch[segment.speaker] = current
        stretches.append(current)
    return sorted(stretches, key=lambda s: (s.start, s.end))


def clean_intervals_every(segments, speaker):
    others = sorted((s.start, s.end) for s in segments if s.speaker != speaker)
    result = []
    for segment in segments:
        if segment.speaker != speaker:
            continue
        position = segment.start
        for start, end in others:
            if end <= position or start >= segment.end:
                continue
            if start > position:
                result.append((position, start))
            position = max(position, end)
        if position < segment.end:
            result.append((position, segment.end))
    return sorted(result, key=lambda interval: interval[0] - interval[1])


def talked_over_every(turn, segments):
    for segment in segments:
        if segment.speaker == turn.speaker or segment.end - segment.start < MIN_SEGMENT_SECONDS:
            continue
        if min(segment.end, turn.end) - max(segment.start, turn.start) >= CROSSTALK_MIN_SECONDS:
            return True
    return False


def random_segments(rng, count, speakers=4, length=600.0, grid=None):
    """Segments that overlap, touch, share starts and ends, and include slivers."""
    result = []
    for _ in range(count):
        start = rng.uniform(0, length)
        size = rng.choice([0.02, 0.1, 0.25, rng.uniform(0.3, 3.0), rng.uniform(3.0, 20.0)])
        if grid:
            start, size = round(start / grid) * grid, max(grid, round(size / grid) * grid)
        suggested = rng.choice([None, None, None, f"S{rng.randrange(speakers)}"])
        result.append(SpeakerSegment(start, start + size, f"S{rng.randrange(speakers)}", suggested))
    return result


def random_speech(rng, length=600.0, grid=None):
    """Sorted, non-overlapping speech intervals, as the speech detector gives them."""
    speech, position = [], 0.0
    while position < length:
        start = position + rng.uniform(0.0, 3.0)
        end = start + rng.uniform(0.05, 8.0)
        if grid:
            start, end = round(start / grid) * grid, round(end / grid) * grid
        if end > start:
            speech.append((start, end))
        position = end
    return speech


@pytest.mark.parametrize("seed", range(40))
def test_same_answers_as_looking_at_every_interval(seed):
    rng = random.Random(seed)
    grid = 0.08 if seed % 2 else None  # whole frames, as the speaker model gives them: many equal edges
    segments = random_segments(rng, rng.choice([0, 1, 5, 60, 300]), grid=grid)
    speech = random_speech(rng, grid=grid)

    assert spoken_segments(segments, speech) == spoken_segments_every(segments, speech)
    shuffled = speech[:]
    rng.shuffle(shuffled)  # out of order: every interval is looked at
    assert spoken_segments(segments, shuffled) == spoken_segments_every(segments, shuffled)

    def copies():
        return [SpeakerSegment(s.start, s.end, s.speaker, s.suggested) for s in segments]

    assert speaker_stretches(copies()) == speaker_stretches_every(copies())
    for speaker in {s.speaker for s in segments}:
        assert clean_intervals(segments, speaker) == clean_intervals_every(segments, speaker)

    turns = [Turn(s.start, s.end, s.speaker, "mic", [Word("x", s.start, s.end, 0.9)]) for s in random_segments(rng, 50, grid=grid)]
    flag_turns(turns, {"mic": segments})
    from app.pipeline.flags import CROSSTALK

    for turn in turns:
        assert (CROSSTALK in turn.flags) == talked_over_every(turn, segments)


def test_index_bounds():
    index = IntervalIndex([(0.0, 5.0), (1.0, 2.0), (3.0, 4.0), (6.0, 7.0)])
    assert index.between(4.5, 5.5) == (0, 3)  # the first one still reaches past 4.5
    assert index.between(5.0, 6.0) == (3, 3)  # touching edges do not overlap
    assert index.between(7.0, 9.0) == (4, 4)
    assert IntervalIndex([]).between(0.0, 1.0) == (0, 0)
