"""Remove remote voices picked up by the microphone (plan.md section 7, step 4).

On laptop speakers the microphone also hears the remote attendees, so their
lines would appear twice: once from the computer-sound track, and once more on
the microphone track, under the wrong name.
"""

import re

from rapidfuzz.distance import Levenshtein

from .align import TURN_GAP_SECONDS, build_turns
from .types import Turn, Word

# A microphone word repeats a computer-sound word only when the two were heard
# within this many seconds of each other.
MAX_TIME_APART_SECONDS = 0.6

# Microphone words are compared with a computer-sound turn when they fall
# inside it, give or take this margin.
WINDOW_MARGIN_SECONDS = 0.5

# A run of microphone words is removed when at least this many of them repeat
# the computer-sound turn...
MIN_REPEATED_WORDS = 2

# ...and they make up at least this share of the run. The rest are the same
# words misheard: the microphone's copy is quieter and echoes.
MIN_REPEATED_SHARE = 0.6

_NOT_A_LETTER_OR_DIGIT = re.compile(r"[^\w]+", re.UNICODE)


def _plain(text: str) -> str:
    return _NOT_A_LETTER_OR_DIGIT.sub("", text).lower()


def _middle(word: Word) -> float:
    return (word.start + word.end) / 2


def remove_bleed(
    mic_turns: list[Turn], system_turns: list[Turn], gap: float = TURN_GAP_SECONDS
) -> tuple[list[Turn], list[Turn]]:
    """Return the microphone turns without the remote voices, and what was removed.

    The plan drops a whole microphone turn that matches a computer-sound turn.
    This works on words instead, because on the owner's own track a turn often
    holds the owner's words and then the remote reply they triggered. Each
    computer-sound turn is lined up with the microphone words heard during it;
    the run from the first repeated word to the last is removed when enough of
    it repeats.
    """
    removed_ids: set[int] = set()
    for turn in mic_turns:
        for system_turn in system_turns:
            start = system_turn.start - WINDOW_MARGIN_SECONDS
            end = system_turn.end + WINDOW_MARGIN_SECONDS
            if turn.end < start or turn.start > end:
                continue
            heard = [w for w in turn.words if start <= _middle(w) <= end and _plain(w.text)]
            said = [w for w in system_turn.words if _plain(w.text)]
            for word in _repeated_run(heard, said):
                removed_ids.add(id(word))

    if not removed_ids:
        return mic_turns, []

    kept: list[Turn] = []
    removed: list[Turn] = []
    for turn in mic_turns:
        stay = [w for w in turn.words if id(w) not in removed_ids]
        gone = [w for w in turn.words if id(w) in removed_ids]
        if gone:
            removed += build_turns(gone, [turn.speaker] * len(gone), turn.track, gap)
            rebuilt = build_turns(stay, [turn.speaker] * len(stay), turn.track, gap)
            for part in rebuilt:
                part.suggested = turn.suggested  # a doubt about who spoke stays with what is left of the turn
            kept += rebuilt
        else:
            kept.append(turn)
    return kept, removed


def _repeated_run(heard: list[Word], said: list[Word]) -> list[Word]:
    """The microphone words that repeat a computer-sound turn, or none."""
    if len(heard) < MIN_REPEATED_WORDS or len(said) < MIN_REPEATED_WORDS:
        return []
    matches = []
    for tag, heard_start, heard_end, said_start, _ in Levenshtein.opcodes(
        [_plain(w.text) for w in heard], [_plain(w.text) for w in said]
    ):
        if tag != "equal":
            continue
        for offset in range(heard_end - heard_start):
            mic_word, system_word = heard[heard_start + offset], said[said_start + offset]
            if abs(_middle(mic_word) - _middle(system_word)) <= MAX_TIME_APART_SECONDS:
                matches.append(heard_start + offset)
    if len(matches) < MIN_REPEATED_WORDS:
        return []
    run = heard[matches[0] : matches[-1] + 1]
    if len(matches) / len(run) < MIN_REPEATED_SHARE:
        return []
    return run
