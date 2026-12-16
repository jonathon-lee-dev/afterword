"""Corrections to words the speech engine misheard or misspelled, and stutters taken out, from the AI service
(app/ai.py).

The model reads the transcript with the attendees, the speakers' names, the meeting's subject, the
vocabulary list and the corrections made in earlier meetings (app/learned_words.py), with the words
the speech engine was unsure of marked, and proposes corrections:
which line, the words as they stand, what they should be, and why. The code throws out any proposal
that breaks the rules below, and makes the rest itself, without anyone having to accept them. Each
correction stays marked on its line with the words it replaced, so a person can see it and put the
old words back (put_back). (Before 0.2.40 they were only suggested, and a person accepted each one;
transcripts checked then may still hold such suggestions.) The rules:

- the line must exist and the words must really be in it;
- a few words at most, so a sentence is never rewritten;
- words the user (or the vocabulary list) already spelled are left alone;
- a number, amount or date, in digits or in words ("fifteen", "March", "Tuesday"), is changed only
  where the speech engine was unsure of it;
- a "not", "no", "never" or "-n't" is added or taken away only where the speech engine was unsure of
  the words, so a correction cannot turn a statement around;
- words the speech engine was sure of change only to a close spelling of themselves ("Kaleido" to
  "Caledo"; starting with another letter, closer still: "If Bank" to "Fbank", but never "illegal" to
  "legal") or to a name or term the app knows (an attendee, a speaker, a person saved in the app, the
  vocabulary list, a name or term corrected to in an earlier meeting), so "approved" cannot become
  "rejected", nor "increase" become "decrease";
- words are taken out only as a stutter: a word said again ("the the"), a word broken off before it is
  said in full ("con contract"), a stray letter or two that is not a short word ("v which"), and a filler
  ("uh") only beside a repeat, never on its own.

What was said in the meeting reaches the model, so a participant could try to steer it; these rules,
applied here rather than asked of the model, are what keep a correction to a misheard word. They matter
more now that nobody approves a correction before it is made.

A correction keeps the time span and punctuation of the words it replaces, as the
vocabulary list's corrections do (app/pipeline/vocabulary.py), and carries no confidence: the
spelling is now one a person chose. transcript.raw.json, the pipeline's own output, is never changed.

Each check is written down in the meeting's folder, in word-check.json: every correction the model
proposed, the ones made, and why each of the others was thrown out, to see where misheard words slip
through. It stays on this computer (the shared library does not send it) and nothing in the app shows it.

Nothing here touches the database or Qt; the request can run on a background thread.
"""

import json
import re
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from app import ai
from app.pipeline.flags import LOW_CONFIDENCE, SUGGESTED_WORDS

ENABLED_SETTING = "corrections_enabled"  # "1" (the default): correct misheard words (with the AI service switched on)
PENDING_FILE = "words.pending"  # in a meeting's folder: waiting to be checked when the computer is online
CHECK_LOG = "word-check.json"  # in a meeting's folder: what the last check proposed, made and threw out

MAX_WRONG_WORDS = 4  # the most words one suggestion may replace
MAX_RIGHT_WORDS = 6  # and put in their place
MAX_SUGGESTIONS = 300  # in one meeting (stutters included); past this the transcript needs processing again
# How hard OpenAI's model thinks before checking the words. On a 30-minute meeting "low" took 15.5 s against 48.8 s
# without it, and fixed as many words (benchmarks/results.json, 15 Dec 2026). Other services keep their own setting.
OPENAI_EFFORT = "low"

# Punctuation before a word, the word, then a possessive ending and punctuation after it (as vocabulary.py).
_PARTS = re.compile(r"^(\W*)(.*?)((?:['’]s)?\W*)$", re.DOTALL)
_DIGIT = re.compile(r"\d")

# Words that carry a number, an amount or a date as much as digits do, so "fifteen" to "fifty" or "March" to
# "May" is held to the same rule as "15" to "50".
_NUMBER_WORDS = frozenset(
    """zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
    seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million
    billion trillion dozen half quarter double triple first second third fourth fifth sixth seventh eighth ninth
    tenth eleventh twelfth twentieth thirtieth hundredth thousandth percent cent cents dollar dollars
    january february march april may june july august september october november december
    jan feb mar apr jun jul aug sep sept oct nov dec
    monday tuesday wednesday thursday friday saturday sunday today tomorrow yesterday
    fortnight week weeks month months year years quarterly annual annually""".split()
)
# Words that turn a statement around; a correction may not add or take one away.
_NEGATIONS = frozenset("not no never none nobody nothing nowhere neither nor cannot without".split())

# Words the speech engine was sure of may change only to a close spelling of themselves: at least this alike
# (difflib's ratio, 0 to 1), and starting with the same letter or one that can sound the same. "Kaleido" to
# "Caledo" is 0.77; "increase" to "decrease" is 0.75 but starts differently; "approved" to "rejected" is 0.38.
CLOSE_SPELLING = 0.6
_SAME_FIRST_SOUND = ("ckq", "cs", "sz", "gj", "iy")
# Starting with another letter, a spelling must be closer still: "If Bank" to "Fbank" is 0.91. Not when one is
# the other with a prefix that turns it around ("illegal" to "legal", "approve" to "disapprove").
CLOSE_SPELLING_OTHER_START = 0.8
_TURNING_PREFIXES = ("un", "in", "im", "il", "ir", "dis", "non", "de", "a", "anti", "mis")

# A stutter may be taken out: a word said again, a word broken off before it is said in full, or a stray letter
# or two. A filler ("uh") goes only with a repeat ("decided uh decided"), never on its own. Short real words are
# never taken for a stray fragment, so "in investments" or "for forward planning" stay as they are.
_FILLERS = frozenset("uh um uhm er erm ah eh hmm mm".split())
_SHORT_WORDS = frozenset(
    """a i o am an as at be by do go he hi if in is it me my no of oh ok on or so to up us we
    the and for but not are was can all any our you his her its she who how why out off too two one new now
    see may has had did get got let per via yes add own use""".split()
)

INSTRUCTIONS = """\
You are checking a transcript made by automatic speech recognition, so that its words read clearly. Each \
line starts with its number and the speaker. Words the speech engine was unsure of are marked like ⟨this⟩.

Correct these two kinds of mistake, and only these:

1. Misspelled and misheard words. A word that is not a real word, is spelled wrongly, or sounds like the \
word meant but makes no sense where it stands: "recieve" for "receive", "a cross the board" for "across \
the board", "filtered bank" for "filter bank" where a filter bank is meant. Look hardest at names of \
attendees and speakers, organisation and project names, terms from the vocabulary list, and words \
corrected in an earlier meeting that are plainly the same mishearing here. Use Australian spelling.

2. Stutters and repeats. A word said twice in a row ("the the meeting"), a word broken off and said again \
("con contract", "decided uh decided"), or a stray letter or two that is not a word ("v which"). Give the \
words with the stutter and the same words without it: "the the meeting" becomes "the meeting".

Be confident a word is wrong before you correct it. Leave everything else as it was said: do not correct \
grammar, do not take out filler words such as "uh" or "um" on their own, and do not reword anything that \
is merely informal or unusual. Do not change numbers, amounts or dates unless they are marked as unsure \
and the right value is certain from the transcript itself. Never add or remove sentences. Keep each \
correction to the fewest words that need to change. If nothing needs correcting, return an empty list.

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

    return summary.is_on(db) and db.get_setting(ENABLED_SETTING, "1") == "1"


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


def _numeric(text: str) -> bool:
    """Digits, or a word for a number, an amount or a date."""
    return bool(_DIGIT.search(text)) or any(key(part) in _NUMBER_WORDS for part in text.split())


def _negations(text: str) -> int:
    parts = [key(part).replace("’", "'") for part in text.split()]
    return sum(part in _NEGATIONS or part.endswith("n't") for part in parts)


def _changed(wrong: str, right: str) -> tuple[list[str], list[str]]:
    """The words that differ, without the ones the two share at the start and the end."""
    old, new = [key(part) for part in wrong.split()], [key(part) for part in right.split()]
    while old and new and old[0] == new[0]:
        old, new = old[1:], new[1:]
    while old and new and old[-1] == new[-1]:
        old, new = old[:-1], new[:-1]
    return old, new


def _close_spelling(wrong: str, right: str) -> bool:
    """`right` is a close spelling of `wrong`: what a misheard word looks like, rather than another word."""
    old, new = ("".join(part).casefold() for part in _changed(wrong, right))
    if not old or not new:
        return False  # words only added or taken away
    same_start = old[0] == new[0] or any(old[0] in group and new[0] in group for group in _SAME_FIRST_SOUND)
    ratio = SequenceMatcher(None, old, new).ratio()
    if same_start:
        return ratio >= CLOSE_SPELLING
    longer, shorter = (old, new) if len(old) > len(new) else (new, old)
    if longer.endswith(shorter) and longer[: len(longer) - len(shorter)] in _TURNING_PREFIXES:
        return False  # "illegal" to "legal": the sense turned around
    return ratio >= CLOSE_SPELLING_OTHER_START


def _removed(wrong: str, right: str) -> list[str] | None:
    """The words taken out, when `right` is `wrong` with words taken out and none changed; otherwise None."""
    old, new = [key(part) for part in wrong.split()], [key(part) for part in right.split()]
    if not new or len(new) >= len(old):
        return None
    out, matched = [], 0
    for word in old:
        if matched < len(new) and word == new[matched]:
            matched += 1
        else:
            out.append(word)
    return out if matched == len(new) else None


def _stutter(wrong: str, right: str) -> bool:
    """`right` is `wrong` with only a stutter taken out: a word said again, a word broken off before it is said in
    full ("con contract"), a stray letter or two ("v which"), and a filler only beside a repeat ("decided uh
    decided")."""
    removed = _removed(wrong, right)
    if not removed:
        return False
    kept = {key(part) for part in right.split()}
    repeat = any(word in kept for word in removed)
    for word in removed:
        if word in kept or (word in _FILLERS and repeat):
            continue
        broken_off = word.isalpha() and word not in _SHORT_WORDS and word not in _FILLERS and (
            len(word) <= 2 or any(other.startswith(word) and other != word for other in kept)
        )
        if not broken_off:
            return False
    return True


def is_removal(wrong: str, right: str) -> bool:
    """A correction that only takes words out (a stutter), rather than spelling a word anew."""
    return _removed(wrong, right) is not None


class Known:
    """The names and terms the app knows for a meeting: a correction to one of these is a misheard name."""

    def __init__(self, names=(), terms=()):
        names = [name for name in names if isinstance(name, str) and name.strip()]
        terms = [term for term in terms if isinstance(term, str) and term.strip()]
        self._whole = {_joined(text) for text in [*names, *terms]}
        self._name_words = {key(part) for name in names for part in name.split()} - {""}

    def has(self, wrong: str, right: str) -> bool:
        """`right` is a known name or term, or only puts in words of people's names ("Pria" to "Priya")."""
        if _joined(right) in self._whole:
            return True
        _, new = _changed(wrong, right)
        return bool(new) and all(part in self._name_words for part in new)


def _joined(text: str) -> str:
    return " ".join(key(part) for part in text.split())


def known(transcript, vocabulary: list[tuple[str, str]], owner: str | None, people=(), learned=()) -> Known:
    """What the app knows about the meeting's names and terms: its attendees and the owner, the speakers named
    so far, the people saved in the app, the vocabulary list, and the names and terms that words were corrected
    to in earlier meetings (`learned`, as learned_words.told gives them)."""
    meeting = transcript.meeting or {}
    attendees = [name for name in meeting.get("attendee_names") or [] if isinstance(name, str) and name.strip()]
    speakers = [name for name in transcript.names().values() if not name.startswith("Speaker ")]
    terms = [right for _, right in vocabulary] + [right for _, right, term in learned if term]
    return Known([*attendees, *([owner] if owner else []), *speakers, *people], terms)


def unsure(word: dict, threshold: float) -> bool:
    return word.get("conf") is not None and word["conf"] < threshold


def apply(turn: dict, suggestion: dict, threshold: float) -> list[dict] | None:
    """Put a suggestion into its line, and return the words it replaced, as they were (what undo puts back).
    None, and nothing changes, when its words are no longer there."""
    span = find(turn["words"], suggestion["wrong"])
    if span is None:
        return None
    first, last = span
    old = [dict(word) for word in turn["words"][first:last]]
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
    _words_changed(turn, threshold)
    return old


def put_back(turn: dict, correction: dict, threshold: float) -> bool:
    """Undo a correction made by `apply`: its words go back as they were, with their times and confidence.
    False, and nothing changes, when the corrected words are no longer in the line (a person edited it)."""
    right = [key(part) for part in correction["right"].split()]
    was = correction.get("was") or []
    if not right or not was:
        return False
    words = turn["words"]
    for first in range(len(words) - len(right) + 1):
        span = words[first:first + len(right)]
        # The corrected words start where the old ones did and carry no confidence: that tells them from the same
        # words said elsewhere in the line.
        if (
            [key(word["w"]) for word in span] == right
            and all(word.get("conf") is None for word in span)
            and span[0].get("start") == was[0].get("start")
        ):
            words[first:first + len(right)] = [dict(word) for word in was]
            _words_changed(turn, threshold)
            return True
    return False


def _words_changed(turn: dict, threshold: float) -> None:
    """The line's text and its unsure-words flag, after its words changed."""
    turn["text"] = " ".join(word["w"] for word in turn["words"])
    still_unsure = any(unsure(word, threshold) for word in turn["words"])
    flags = [flag for flag in turn.get("flags", []) if flag != LOW_CONFIDENCE]
    turn["flags"] = flags + [LOW_CONFIDENCE] if still_unsure else flags


# ---------------------------------------------------------------- the request


def request_text(transcript, vocabulary: list[tuple[str, str]], owner: str | None, learned=()) -> str:
    """What the model reads: what is known about the meeting, the numbered lines with unsure words marked,
    then the instructions. `learned`: corrections made in earlier meetings, as learned_words.told gives them."""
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
    earlier = [f"{wrong} → {right}" for wrong, right, _ in learned if wrong.strip() and right.strip()]
    if earlier:
        known.append(f"Corrected in earlier meetings (as heard → as it should be written): {'; '.join(earlier)}")
    lines = []
    for number, turn in enumerate(transcript.turns, start=1):
        words = turn.get("words") or [{"w": word} for word in turn["text"].split()]
        marked = " ".join(f"⟨{word['w']}⟩" if unsure(word, threshold) else word["w"] for word in words)
        lines.append(f"{number}. {names.get(turn['speaker'], turn['speaker'])}: {marked}")
    about = "\n".join(known) or "Nothing is known about this meeting beyond the transcript."
    return f"<meeting>\n{about}\n</meeting>\n\n<transcript>\n" + "\n".join(lines) + f"\n</transcript>\n\n{INSTRUCTIONS}"


def check(transcript, vocabulary: list[tuple[str, str]], owner: str | None, chosen: ai.Choice, client=None,
          spent=None, people=(), learned=(), log: Path | None = None) -> dict[int, list[dict]]:
    """Ask the chosen service for corrections, and keep the ones that pass the rules: {line index: suggestions}.
    `spent` is told the tokens used (ai.complete). `people`: the names of the people saved in the app.
    `learned`: the corrections made in earlier meetings (learned_words.told). `log`: where to write down what
    was proposed and what was thrown out (write_log).
    Raises ai.AIError. Goes online: run it off the window's thread."""
    if not transcript.turns:
        raise ai.AIError("The transcript has no lines to check.", final=True)
    text = request_text(transcript, vocabulary, owner, learned)
    data = ai.complete_json(chosen, text, SCHEMA, client, spent, OPENAI_EFFORT)
    dropped: list[dict] = []
    kept = valid(transcript, data.get("corrections"), known(transcript, vocabulary, owner, people, learned), dropped)
    if log is not None:
        write_log(log, chosen, kept, dropped)
    return kept


def write_log(path: Path, chosen: ai.Choice, kept: dict[int, list[dict]], dropped: list[dict]) -> None:
    """Write down a check: the corrections kept and those thrown out, with why. The last check replaces the one
    before. A log that cannot be written is skipped: the corrections still count."""
    record = {
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "service": chosen.service,
        "model": chosen.model,
        "kept": [{"line": index + 1, **item} for index, items in sorted(kept.items()) for item in items],
        "dropped": dropped,
    }
    try:
        Path(path).write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def valid(transcript, proposals, names: Known | None = None, dropped: list | None = None) -> dict[int, list[dict]]:
    """The proposals that keep to the rules in this module's description, by line index. `names`: the names
    and terms known for the meeting; without them, those the transcript itself holds. `dropped`, when given,
    is told each proposal thrown out: its line, words and reason, and `why`, the rule it broke."""
    names = names or known(transcript, [], None)
    threshold = transcript.low_confidence_below()
    kept: dict[int, list[dict]] = {}
    seen = set()
    count = 0

    def drop(item, why: str) -> None:
        if dropped is None:
            return
        if isinstance(item, dict):
            dropped.append({**{name: item.get(name) for name in ("line", "wrong", "right", "reason")}, "why": why})
        else:
            dropped.append({"item": str(item)[:200], "why": why})

    for item in proposals if isinstance(proposals, list) else []:
        if count >= MAX_SUGGESTIONS:
            drop(item, "past the most corrections one meeting may have")
            continue
        if not isinstance(item, dict):
            drop(item, "not a correction")
            continue
        line, wrong, right = item.get("line"), str(item.get("wrong") or "").strip(), str(item.get("right") or "").strip()
        reason = " ".join(str(item.get("reason") or "").split())[:200]
        if not isinstance(line, int) or isinstance(line, bool) or not 1 <= line <= len(transcript.turns):
            drop(item, "no such line")
            continue
        if not wrong or not right or wrong == right:
            drop(item, "empty or unchanged")
            continue
        if len(wrong.split()) > MAX_WRONG_WORDS or len(right.split()) > MAX_RIGHT_WORDS:
            drop(item, "too many words")
            continue
        index = line - 1
        words = transcript.turns[index].get("words") or []
        span = find(words, wrong)
        if span is None:
            drop(item, "words not in the line")
            continue
        old = words[span[0]:span[1]]
        if any(word.get("conf") is None for word in old):
            drop(item, "spelled by the user or the vocabulary list")
            continue
        engine_unsure = all(unsure(word, threshold) for word in old)
        if (_numeric(wrong) or _numeric(right)) and not engine_unsure:
            drop(item, "a number, amount or date the engine was sure of")
            continue
        if _negations(wrong) != _negations(right) and not engine_unsure:
            drop(item, "adds or takes away a 'not' the engine was sure of")
            continue
        removal = is_removal(wrong, right)
        if removal and not _stutter(wrong, right):
            drop(item, "takes out words that are not a stutter")
            continue
        if not removal and not engine_unsure and not _close_spelling(wrong, right) and not names.has(wrong, right):
            drop(item, "the engine was sure, and it is not a close spelling or a known name")
            continue
        if (index, key(wrong)) in seen:
            drop(item, "already corrected in this line")
            continue
        seen.add((index, key(wrong)))
        kept.setdefault(index, []).append({"wrong": wrong, "right": right, "reason": reason})
        count += 1
    return kept
