"""Mark the doubtful parts of a transcript for review (plan.md section 3.2, lever 4).

Flags point the reviewer at a passage; they never change the text.
"""

from .align import MIN_SEGMENT_SECONDS, IntervalIndex
from .types import SpeakerSegment, Turn

LOW_CONFIDENCE = "low-confidence"
CROSSTALK = "crosstalk"
SPEAKER_DOUBT = "speaker-doubt"
# Set by the app, not the pipeline: the AI service suggested a correction to words in the line (app/corrections.py).
# Only transcripts checked before 0.2.40 have these: a check now makes its corrections itself.
SUGGESTED_WORDS = "suggested-words"
# Set by the app: the AI service's word check corrected words in the line. It marks the line, so the change can be
# seen and put back, without calling for it to be checked.
CORRECTED_WORDS = "corrected-words"
# Flags that only say what was done, not that anything needs a person's look.
FOR_INFORMATION = frozenset({CORRECTED_WORDS})

# A word the speech model gave less than this probability counts as doubtful.
# A starting value: on the synthetic test recordings it marks about three words
# in a hundred, and roughly a third of those are wrong. At 0.7 it marked a word
# in most lines, which is too many to review. Calibrate on real recordings.
LOW_CONFIDENCE_BELOW = 0.6

# Another speaker must talk over a turn for at least this long to flag it.
CROSSTALK_MIN_SECONDS = 0.25


def flag_turns(
    turns: list[Turn],
    diarization: dict[str, list[SpeakerSegment]],
    low_confidence_below: float = LOW_CONFIDENCE_BELOW,
) -> None:
    """Set each turn's flags.

    `diarization` maps a track name to the diarizer's full output for it (the one
    that keeps overlapping speech), with the same speaker labels the turns carry.
    """
    # Each track's segments in time order, so a turn is compared only with the ones near it.
    ordered = {}
    for track, segments in diarization.items():
        kept = sorted(
            (s for s in segments if s.end - s.start >= MIN_SEGMENT_SECONDS), key=lambda s: (s.start, s.end)
        )
        ordered[track] = (kept, IntervalIndex([(s.start, s.end) for s in kept]))
    for turn in turns:
        flags = []
        if any(word.conf is not None and word.conf < low_confidence_below for word in turn.words):
            flags.append(LOW_CONFIDENCE)
        segments, index = ordered.get(turn.track, ([], None))
        near = segments[slice(*index.between(turn.start, turn.end))] if index is not None else []
        if _talked_over(turn, near):
            flags.append(CROSSTALK)
        if turn.suggested:
            # The voice matches another speaker of the meeting better (voiceprints.py).
            flags.append(SPEAKER_DOUBT)
        turn.flags = flags


def _talked_over(turn: Turn, segments: list[SpeakerSegment]) -> bool:
    for segment in segments:
        if segment.speaker == turn.speaker or segment.end - segment.start < MIN_SEGMENT_SECONDS:
            continue
        if min(segment.end, turn.end) - max(segment.start, turn.start) >= CROSSTALK_MIN_SECONDS:
            return True
    return False
