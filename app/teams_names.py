"""Name the remote voices of a Teams call from the transcript Teams made of it.

Teams knows which participant each stretch of speech came from, because every
participant sends their own sound. Its transcript (WebVTT, from Microsoft Graph:
graph_calendar.py) therefore says who was speaking when. Afterword separated the
same voices by sound alone, on the computer-sound track. Laying one over the
other names Afterword's speakers without anyone typing a name, and their
voiceprints can then be kept for meetings where there is no Teams transcript,
such as one held in a room.

Only the names and times in the Teams transcript are used. Its words are not
kept: Afterword's own transcript stays the record.

A name is given only when the evidence is clear (see the constants). It cannot
help with people sharing one device: Teams has one name for the whole room.
"""

import re
from dataclasses import dataclass

import numpy as np

# The track the remote people are heard on.
REMOTE_TRACK = "system"

# The two timelines are laid over each other at this resolution.
_STEP_SECONDS = 0.2

# The Teams transcript and the recording must share at least this much speech, and
# at least this share of the speech in the time they both cover, to be lined up at all.
MIN_SHARED_SECONDS = 20.0
MIN_AGREEMENT = 0.6

# One of Afterword's speakers takes a Teams name when that name covers at least
# this much of their speech, and at least this share of what Teams heard them say.
# The share allows for Afterword's own mistakes: on the synthetic Teams call, one
# speaker held a fifth of other people's words, and the user would still give it
# that one name.
MIN_NAME_SECONDS = 5.0
MIN_NAME_SHARE = 0.7

# When several of Afterword's speakers match one Teams name, the largest takes
# it only if the others are scraps: it must hold this share of the name's time.
# Otherwise several people are probably sharing one device, and nobody is named.
MIN_SHARE_OF_NAME = 0.85

_TIME = r"(?:(\d+):)?(\d+):(\d+(?:[.,]\d+)?)"
_TIMING = re.compile(rf"^\s*{_TIME}\s*-->\s*{_TIME}")
_VOICE = re.compile(r"<v(?:\.[^\s>]*)?\s+([^>]+)>")


@dataclass(frozen=True)
class Cue:
    """One line of a Teams transcript: who spoke, and when, in seconds from where it starts."""

    start: float
    end: float
    speaker: str


@dataclass(frozen=True)
class TeamsName:
    """One of Afterword's speakers, and the name Teams has for that voice."""

    speaker_id: str
    name: str
    seconds: float  # of the speaker's speech that Teams gave to this name
    share: float  # of the speaker's speech that Teams heard at all


@dataclass(frozen=True)
class Result:
    names: list[TeamsName]
    lined_up: bool  # False when no Teams transcript could be laid over the recording
    shared: list[str]  # Teams names that several of Afterword's speakers matched: a shared device


def _seconds(hours: str | None, minutes: str, seconds: str) -> float:
    return int(hours or 0) * 3600 + int(minutes) * 60 + float(seconds.replace(",", "."))


def parse_vtt(text: str) -> list[Cue]:
    """The spoken lines of a WebVTT transcript that carry a speaker's name (`<v Name>`)."""
    cues: list[Cue] = []
    timing = None
    speaker = None
    for line in text.splitlines():
        found = _TIMING.match(line)
        if found:
            timing = (_seconds(*found.groups()[:3]), _seconds(*found.groups()[3:]))
            speaker = None
            continue
        if not line.strip():
            timing = None
            continue
        if timing is None:
            continue
        voice = _VOICE.search(line)
        if voice and speaker is None:  # one cue is one speaker; its later lines carry on the same voice
            speaker = " ".join(voice.group(1).split())
            if speaker and timing[1] > timing[0]:
                cues.append(Cue(timing[0], timing[1], speaker))
    return cues


def _spoken(turns: list[dict]) -> list[tuple[float, float]]:
    """When somebody was speaking, from the words where a turn has them."""
    spans = []
    for turn in turns:
        words = turn.get("words") or []
        if words:
            spans += [(word["start"], word["end"]) for word in words]
        else:
            spans.append((turn["start"], turn["end"]))
    return spans


def _activity(spans: list[tuple[float, float]], length: float) -> np.ndarray:
    """1 where somebody speaks and 0 elsewhere, one value per step."""
    signal = np.zeros(max(int(np.ceil(length / _STEP_SECONDS)), 1), dtype=np.float32)
    for start, end in spans:
        first, last = int(max(start, 0.0) / _STEP_SECONDS), int(np.ceil(max(end, 0.0) / _STEP_SECONDS))
        signal[first : max(last, first + 1)] = 1.0
    return signal


def line_up(cues: list[Cue], turns: list[dict]) -> float | None:
    """How many seconds into the recording the Teams transcript starts (negative: it started first).

    Teams' clock and the computer's are not trusted. The two records of when
    somebody was speaking are slid over each other, and the position where they
    agree most is taken. None when they never agree well enough.
    """
    ours_spans = _spoken(turns)
    if not cues or not ours_spans:
        return None
    ours = _activity(ours_spans, max(end for _, end in ours_spans))
    theirs = _activity([(cue.start, cue.end) for cue in cues], max(cue.end for cue in cues))
    size = len(ours) + len(theirs)
    # together[k] = how much speech coincides when theirs starts k steps into ours (k may be negative).
    together = np.fft.irfft(np.fft.rfft(ours, size) * np.conj(np.fft.rfft(theirs, size)), size)
    best = int(np.argmax(together))
    shift = best if best < len(ours) else best - size
    first, last = max(shift, 0), min(len(ours), shift + len(theirs))
    if last <= first:
        return None
    ours_part, theirs_part = ours[first:last], theirs[first - shift : last - shift]
    shared = float(np.minimum(ours_part, theirs_part).sum()) * _STEP_SECONDS
    least = min(float(ours_part.sum()), float(theirs_part.sum())) * _STEP_SECONDS
    if shared < MIN_SHARED_SECONDS or least <= 0 or shared / least < MIN_AGREEMENT:
        return None
    return shift * _STEP_SECONDS


def _overlap(spans: list[tuple[float, float]], cues: list[Cue]) -> dict[str, float]:
    """Seconds of these spans that fall inside each Teams speaker's lines."""
    heard: dict[str, float] = {}
    ordered = sorted(cues, key=lambda cue: cue.start)
    starts = np.array([cue.start for cue in ordered])
    # Only cues starting at most the longest cue's length before a span can reach it. Cues are mostly
    # short, but one person talking without a break can make a long one, which must not be missed.
    reach = max((cue.end - cue.start for cue in ordered), default=0.0)
    for start, end in spans:
        for cue in ordered[int(np.searchsorted(starts, start - reach)) : int(np.searchsorted(starts, end))]:
            both = min(end, cue.end) - max(start, cue.start)
            if both > 0:
                heard[cue.speaker] = heard.get(cue.speaker, 0.0) + both
    return heard


def name_speakers(transcript: dict, vtts: list[str], skip: tuple[str, ...] = ()) -> Result:
    """Match Afterword's speakers on the computer-sound track with the names in Teams' transcripts.

    `transcript` is the app's transcript (turns and speakers). `skip` holds
    names that must not be given to a remote voice: the laptop's owner, whose
    own speech is on the microphone track.
    """
    turns = transcript.get("turns") or []
    cues: list[Cue] = []
    for text in vtts:
        found = parse_vtt(text)
        shift = line_up(found, turns)
        if shift is not None:
            cues += [Cue(cue.start + shift, cue.end + shift, cue.speaker) for cue in found]
    if not cues:
        return Result([], False, [])

    skipped = {" ".join(name.split()).lower() for name in skip if name}
    candidates: dict[str, list[TeamsName]] = {}
    for speaker in transcript.get("speakers") or []:
        if speaker.get("track") != REMOTE_TRACK:
            continue
        spans = _spoken([turn for turn in turns if turn["speaker"] == speaker["id"]])
        heard = _overlap(spans, cues)
        if not heard:
            continue
        name, seconds = max(heard.items(), key=lambda item: item[1])
        total = sum(heard.values())
        if name.lower() in skipped or seconds < MIN_NAME_SECONDS or seconds / total < MIN_NAME_SHARE:
            continue
        candidates.setdefault(name, []).append(TeamsName(speaker["id"], name, round(seconds, 1), round(seconds / total, 3)))

    names, shared = [], []
    for name, matched in candidates.items():
        matched.sort(key=lambda found: -found.seconds)
        if matched[0].seconds / sum(found.seconds for found in matched) >= MIN_SHARE_OF_NAME:
            names.append(matched[0])
        else:
            shared.append(name)
    return Result(sorted(names, key=lambda found: found.speaker_id), True, sorted(shared))
