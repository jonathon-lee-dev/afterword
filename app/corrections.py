"""Suggested corrections to words the speech engine misheard, from the AI service (app/ai.py).

The model reads the transcript with the attendees, the speakers' names, the meeting's subject and the
vocabulary list, with the words the speech engine was unsure of marked, and proposes corrections:
which line, the words as they stand, what they should be, and why. Nothing changes until the user
accepts a suggestion on its line. The code throws out any proposal that breaks these rules:

- the line must exist and the words must really be in it;
- a few words at most, so a sentence is never rewritten;
- words the user (or the vocabulary list) already spelled are left alone;
- a number or date is changed only where the speech engine was unsure of it.

An accepted correction keeps the time span and punctuation of the words it replaces, as the
vocabulary list's corrections do (app/pipeline/vocabulary.py), and carries no confidence: the
spelling is now one a person chose. transcript.raw.json, the pipeline's own output, is never changed.

Nothing here touches the database or Qt; the request can run on a background thread.
"""

import re

from app import ai
from app.pipeline.flags import LOW_CONFIDENCE, SUGGESTED_WORDS

ENABLED_SETTING = "corrections_enabled"  # "1": suggest corrections (with the AI service switched on)
PENDING_FILE = "words.pending"  # in a meeting's folder: waiting to be checked when the computer is online

MAX_WRONG_WORDS = 4  # the most words one suggestion may replace
MAX_RIGHT_WORDS = 6  # and put in their place
MAX_SUGGESTIONS = 100  # in one meeting; past this the transcript needs processing again, not patching

# Punctuation before a word, the word, then a possessive ending and punctuation after it (as vocabulary.py).
_PARTS = re.compile(r"^(\W*)(.*?)((?:['’]s)?\W*)$", re.DOTALL)
_DIGIT = re.compile(r"\d")

INSTRUCTIONS = """\
You are checking a transcript made by automatic speech recognition for words it misheard. Each line \
starts with its number and the speaker. Words the speech engine was unsure of are marked like ⟨this⟩.

Suggest a correction only when you are confident a word is wrong: a misheard name of an attendee or \
speaker, an organisation or project name, a term from the vocabulary list, or a marked word that plainly \
does not fit what is being said. Do not correct grammar, filler words, repetitions or the way people \
speak, and do not change anything that is merely unusual. Do not change numbers, amounts or dates unless \
they are marked as unsure and the right value is certain from the transcript itself. Never add or remove \
sentences. Keep each correction to the fewest words that need to change. If nothing needs correcting, \
return an empty list.

For each correction give the line number, the words exactly as they appear in that line (without the \
⟨ ⟩ marks), the words that should replace them, and a short reason."""

SCHEMA = {
    "type": "object",
    "properties": {
        "corrections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": "integer"},
                    "wrong": {"type": "string"},
                    "right": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["line", "wrong", "right", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["corrections"],
    "additionalProperties": False,
}


# ---------------------------------------------------------------- settings


def is_on(db) -> bool:
    from app import summary  # the AI service's own switch lives with the summaries

    return summary.is_on(db) and db.get_setting(ENABLED_SETTING, "0") == "1"


def is_automatic(db) -> bool:
    from app import summary

    return is_on(db) and summary.is_automatic(db)


# ---------------------------------------------------------------- words


def key(word: str) -> str:
    """One word, lower-cased and without the punctuation around it."""
    return _PARTS.match(word).group(2).lower()


def find(words: list[dict], wrong: str) -> tuple[int, int] | None:
    """Where `wrong` stands in a line's words, as (first, last + 1); None when it is not there.
    Whole words, ignoring case and the punctuation around them."""
    wanted = [key(part) for part in wrong.split()]
    if not wanted or not all(wanted):
        return None
    keys = [key(word["w"]) for word in words]
    for first in range(len(keys) - len(wanted) + 1):
        if keys[first:first + len(wanted)] == wanted:
            return first, first + len(wanted)
    return None


def _unsure(word: dict, threshold: float) -> bool:
    return word.get("conf") is not None and word["conf"] < threshold


def apply(turn: dict, suggestion: dict, threshold: float) -> bool:
    """Put a suggestion into its line. False, and nothing changes, when its words are no longer there."""
    span = find(turn["words"], suggestion["wrong"])
    if span is None:
        return False
    first, last = span
    old = turn["words"][first:last]
    lead, tail = _PARTS.match(old[0]["w"]).group(1), _PARTS.match(old[-1]["w"]).group(3)
    right = suggestion["right"].split()
    start, end = old[0]["start"], old[-1]["end"]
    step = (end - start) / len(right)
    new = [
        {"w": text, "start": round(start + i * step, 2), "end": round(start + (i + 1) * step, 2), "conf": None}
        for i, text in enumerate(right)
    ]
    if lead and not new[0]["w"].startswith(lead):
        new[0]["w"] = lead + new[0]["w"]
    if tail and not new[-1]["w"].endswith(tail):
        new[-1]["w"] += tail
    new[0]["start"], new[-1]["end"] = start, end
    turn["words"][first:last] = new
    turn["text"] = " ".join(word["w"] for word in turn["words"])
    still_unsure = any(_unsure(word, threshold) for word in turn["words"])
    flags = [flag for flag in turn.get("flags", []) if flag != LOW_CONFIDENCE]
    turn["flags"] = flags + [LOW_CONFIDENCE] if still_unsure else flags
    return True


# ---------------------------------------------------------------- the request


def request_text(transcript, vocabulary: list[tuple[str, str]], owner: str | None) -> str:
    """What the model reads: what is known about the meeting, the numbered lines with unsure words marked,
    then the instructions."""
    meeting = transcript.meeting or {}
    names = transcript.names()
    threshold = transcript.low_confidence_below()
    known = []
    subject = ((meeting.get("calendar") or {}).get("subject") or "").strip()
    if subject:
        known.append(f"Subject: {subject}")
    attendees = [name for name in meeting.get("attendee_names") or [] if isinstance(name, str) and name.strip()]
    if owner and owner not in attendees:
        attendees.insert(0, owner)
    if attendees:
        known.append(f"Attendees: {', '.join(attendees)}")
    speakers = sorted({name for name in names.values() if not name.startswith("Speaker ")})
    if speakers:
        known.append(f"Speakers named so far: {', '.join(speakers)}")
    terms = sorted({right for _, right in vocabulary if right.strip()})
    if terms:
        known.append(f"Vocabulary (names and terms spelled this way): {', '.join(terms)}")
    lines = []
    for number, turn in enumerate(transcript.turns, start=1):
        words = turn.get("words") or [{"w": word} for word in turn["text"].split()]
        marked = " ".join(f"⟨{word['w']}⟩" if _unsure(word, threshold) else word["w"] for word in words)
        lines.append(f"{number}. {names.get(turn['speaker'], turn['speaker'])}: {marked}")
    about = "\n".join(known) or "Nothing is known about this meeting beyond the transcript."
    return f"<meeting>\n{about}\n</meeting>\n\n<transcript>\n" + "\n".join(lines) + f"\n</transcript>\n\n{INSTRUCTIONS}"


def check(transcript, vocabulary: list[tuple[str, str]], owner: str | None, chosen: ai.Choice, client=None) -> dict[int, list[dict]]:
    """Ask the chosen service for corrections, and keep the ones that pass the rules: {line index: suggestions}.
    Raises ai.AIError. Goes online: run it off the window's thread."""
    if not transcript.turns:
        raise ai.AIError("The transcript has no lines to check.", final=True)
    data = ai.complete_json(chosen, request_text(transcript, vocabulary, owner), SCHEMA, client)
    return valid(transcript, data.get("corrections"))


def valid(transcript, proposals) -> dict[int, list[dict]]:
    """The proposals that keep to the rules in this module's description, by line index."""
    threshold = transcript.low_confidence_below()
    kept: dict[int, list[dict]] = {}
    seen = set()
    count = 0
    for item in proposals if isinstance(proposals, list) else []:
        if count >= MAX_SUGGESTIONS:
            break
        if not isinstance(item, dict):
            continue
        line, wrong, right = item.get("line"), str(item.get("wrong") or "").strip(), str(item.get("right") or "").strip()
        reason = " ".join(str(item.get("reason") or "").split())[:200]
        if not isinstance(line, int) or not 1 <= line <= len(transcript.turns):
            continue
        if not wrong or not right or wrong == right:
            continue
        if len(wrong.split()) > MAX_WRONG_WORDS or len(right.split()) > MAX_RIGHT_WORDS:
            continue
        index = line - 1
        words = transcript.turns[index].get("words") or []
        span = find(words, wrong)
        if span is None:
            continue
        old = words[span[0]:span[1]]
        if any(word.get("conf") is None for word in old):
            continue  # spelled by the user or by the vocabulary list
        if (_DIGIT.search(wrong) or _DIGIT.search(right)) and not all(_unsure(word, threshold) for word in old):
            continue  # a number or date the speech engine was sure of
        if (index, key(wrong)) in seen:
            continue
        seen.add((index, key(wrong)))
        kept.setdefault(index, []).append({"wrong": wrong, "right": right, "reason": reason})
        count += 1
    return kept
