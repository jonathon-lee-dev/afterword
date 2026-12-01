"""Cut a track into speaker stretches, build turns, and merge the tracks (plan.md section 7)."""

import numpy as np

from .types import SpeakerSegment, Turn, Word

# A pause this long starts a new turn even when the speaker does not change.
TURN_GAP_SECONDS = 1.5

# A diarizer segment shorter than this cannot hold a word and is ignored.
MIN_SEGMENT_SECONDS = 0.25


# A diarizer segment must hold at least this much detected speech, or half its
# own length if that is less. Otherwise it is a sound, not a voice.
MIN_SPEECH_SECONDS = 0.15


def spoken_segments(
    segments: list[SpeakerSegment],
    speech: list[tuple[float, float]],
    min_segment: float = MIN_SEGMENT_SECONDS,
    min_speech: float = MIN_SPEECH_SECONDS,
) -> list[SpeakerSegment]:
    """The diarizer segments long enough to hold a word and confirmed as speech.

    `speech` is where the voice activity detector heard speech. A segment it
    heard none in (a ring tone, a notification sound, a door) is left out.
    """
    kept = []
    for segment in segments:
        length = segment.end - segment.start
        if length < min_segment:
            continue
        heard = sum(max(0.0, min(segment.end, end) - max(segment.start, start)) for start, end in speech)
        if heard >= min(min_speech, length / 2):
            kept.append(segment)
    return kept


def assign_speakers(words: list[Word], segments: list[SpeakerSegment]) -> list[str]:
    """Return one speaker label per word.

    Each word goes to the speaker whose segments overlap it most. A word that
    overlaps no segment (the diarizer can miss very short turns) goes to the
    segment nearest in time.
    """
    if not segments:
        raise ValueError("no speaker segments to assign words to")

    labels = sorted({s.speaker for s in segments})
    index = {label: i for i, label in enumerate(labels)}
    starts = np.array([s.start for s in segments])
    ends = np.array([s.end for s in segments])
    owner = np.array([index[s.speaker] for s in segments])

    result = []
    for word in words:
        overlap = np.minimum(ends, word.end) - np.maximum(starts, word.start)
        if overlap.max() > 0:
            per_speaker = np.bincount(owner, weights=np.clip(overlap, 0, None), minlength=len(labels))
            result.append(labels[int(per_speaker.argmax())])
        else:
            # -overlap is the gap between the word and each segment.
            result.append(segments[int(overlap.argmax())].speaker)
    return result


def build_turns(
    words: list[Word],
    speakers: list[str],
    track: str,
    gap: float = TURN_GAP_SECONDS,
) -> list[Turn]:
    """Join consecutive words by one speaker into turns.

    A new turn starts when the speaker changes or after a pause of `gap` seconds.
    """
    turns: list[Turn] = []
    for word, speaker in zip(words, speakers, strict=True):
        last = turns[-1] if turns else None
        if last and last.speaker == speaker and word.start - last.end < gap:
            last.words.append(word)
            last.end = max(last.end, word.end)
        else:
            turns.append(Turn(word.start, word.end, speaker, track, [word]))
    return turns


def speaker_stretches(
    segments: list[SpeakerSegment],
    gap: float = TURN_GAP_SECONDS,
    min_segment: float = MIN_SEGMENT_SECONDS,
) -> list[SpeakerSegment]:
    """Join each speaker's neighbouring segments into stretches, each transcribed as one piece.

    Two segments by one speaker are joined when the pause between them is shorter
    than `gap` and nobody else speaks during it. Cutting the audio where the
    speaker changes matters: when one piece holds the end of one person and the
    start of the next with no pause, the speech model tends to drop the second.

    Segments shorter than `min_segment` are ignored. The diarizer emits slivers a
    few hundredths of a second long where speakers change; no word fits in one,
    and the speech model invents a filler ("Mm-hmm") when given one.

    A segment whose voice matches another speaker better (`suggested`) is kept
    apart from its neighbours, so the reviewer can move it on its own.
    """
    ordered = sorted((s for s in segments if s.end - s.start >= min_segment), key=lambda s: (s.start, s.end))
    stretches: list[SpeakerSegment] = []
    open_stretch: dict[str, SpeakerSegment] = {}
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


def uncovered(stretches: list[SpeakerSegment], duration: float, min_length: float = 0.5) -> list[tuple[float, float]]:
    """The parts of a track no stretch covers, at least `min_length` seconds long."""
    gaps = []
    position = 0.0
    for stretch in sorted(stretches, key=lambda s: s.start):
        if stretch.start - position >= min_length:
            gaps.append((position, stretch.start))
        position = max(position, stretch.end)
    if duration - position >= min_length:
        gaps.append((position, duration))
    return gaps


def coalesce_turns(turns: list[Turn], gap: float = TURN_GAP_SECONDS) -> list[Turn]:
    """Put one track's turns in time order and join neighbours by the same speaker."""
    result: list[Turn] = []
    for turn in sorted(turns, key=lambda t: (t.start, t.end)):
        last = result[-1] if result else None
        same = last and last.speaker == turn.speaker and last.suggested == turn.suggested
        if same and turn.start - last.end < gap:
            last.words.extend(turn.words)
            last.end = max(last.end, turn.end)
        else:
            result.append(turn)
    return result


def merge_tracks(*tracks: list[Turn]) -> list[Turn]:
    """Interleave the turns of every track by start time."""
    return sorted((t for track in tracks for t in track), key=lambda t: (t.start, t.end))
