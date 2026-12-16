"""Spellings the app learns from the corrections made to its transcripts, so the same word is not
corrected by hand in every meeting.

Two things are watched:

- a person changes a few words of a line (Edit line): "kaleido" becomes "Caledo";
- the word check (app/corrections.py) corrects words, and nobody puts them back.

Each such pair (as heard, as it should be written) is remembered with the meetings it was seen in.
The memory is used twice:

1. **The word check is told.** The next meeting's request lists the pairs, and the spellings that look
   like names or terms (a capital letter inside a sentence) count as known terms, so the check may
   correct a word the speech engine was sure of to one of them. Those corrections are marked on their
   lines and can be put back like any other.
2. **A pair that keeps coming back becomes a vocabulary rule** ("always write", Settings, Names and
   vocabulary), which the pipeline applies to every later transcript without asking the AI service.
   A rule is applied blindly and leaves no mark, so the bar is high:

   - the pair was corrected in at least MIN_MEETINGS meetings that the correction left *clean* (the
     words as heard stand nowhere else in the meeting), scoring at least MIN_SCORE: a correction by a
     person counts HAND_WEIGHT, one by the word check counts 1;
   - "will" to "Will" (a name) never gets there, because "will" is also a word and stays in every
     meeting, so none is clean;
   - the word check, told the pair, never went through a meeting that held the words as heard and
     left them all alone: that says they are sometimes right;
   - nobody ever put the correction back;
   - pairs only the word check made must look like a name or term;
   - numbers, amounts, dates and "not" are never learned (as the word check may not change them), and
     the user's own rule for the same words wins.

   The rule is an ordinary row of the vocabulary list: it can be changed or removed there, and a rule
   removed is not made again.

The memory is one JSON value in the settings table (SETTING), so it needs no new table and goes
wherever the database goes. It holds words from meetings, as the vocabulary list does, and never
leaves the computer except as the pairs sent with a word check. Settings has the switch
(ENABLED_SETTING); off, nothing is remembered, told or made a rule.

Nothing here touches Qt. Everything runs on the window's thread, where the database is used.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher

from app import corrections

SETTING = "learned_words"  # the memory, as JSON
ENABLED_SETTING = "learn_words"  # "1" (the default): learn spellings from corrections

HAND_WEIGHT = 2  # what a person's correction counts, against 1 for the word check's
MIN_SCORE = 3  # a pair becomes a vocabulary rule at this score...
MIN_MEETINGS = 2  # ...over at least this many meetings
MAX_PAIRS = 400  # remembered at most; the ones seen longest ago go first
MAX_TOLD = 60  # pairs listed in one word check's request, the ones seen last
MAX_MEETINGS = 20  # meetings kept against one pair
MAX_EDIT_CHANGES = 4  # an edit that changes more places than this is a rewrite, not a correction

_SENTENCE_END = (".", "!", "?", "…")


@dataclass(frozen=True)
class Found:
    """One correction seen: the words as heard, the words as they should be written, and whether the
    spelling looks like a name or term (a capital letter that is not just the start of a sentence)."""

    wrong: str
    right: str
    term: bool


def is_on(db) -> bool:
    return db.get_setting(ENABLED_SETTING, "1") == "1"


# ---------------------------------------------------------------- the memory


def load(db) -> list[dict]:
    """The pairs remembered, oldest first. An unreadable memory is an empty one."""
    try:
        pairs = json.loads(db.get_setting(SETTING, "") or "{}").get("pairs")
    except (ValueError, AttributeError):
        return []
    kept = []
    for pair in pairs if isinstance(pairs, list) else []:
        if isinstance(pair, dict) and isinstance(pair.get("wrong"), str) and isinstance(pair.get("right"), str):
            for name in ("hand", "ai", "put_back", "left"):
                pair[name] = [m for m in pair.get(name) or [] if isinstance(m, str)] if isinstance(pair.get(name), list) else []
            kept.append(pair)
    return kept


def _save(db, pairs: list[dict]) -> None:
    pairs = sorted(pairs, key=lambda pair: pair.get("last") or "")[-MAX_PAIRS:]
    db.set_setting(SETTING, json.dumps({"pairs": pairs}, ensure_ascii=False))


def _same(pair: dict, wrong: str, right: str) -> bool:
    return _joined(pair["wrong"]) == _joined(wrong) and pair["right"] == right


def _joined(text: str) -> str:
    return " ".join(corrections.key(part) for part in text.split())


def _pair(pairs: list[dict], found: Found) -> dict:
    """The remembered pair for a correction, added if it is new."""
    for pair in pairs:
        if _same(pair, found.wrong, found.right):
            return pair
    pair = {"wrong": found.wrong, "right": found.right, "hand": [], "ai": [], "put_back": [], "left": [], "term": False, "rule": False}
    pairs.append(pair)
    return pair


def _seen(pair: dict, name: str, meeting: str) -> None:
    pair[name] = [m for m in pair[name] if m != meeting][-(MAX_MEETINGS - 1):] + [meeting]
    pair["last"] = datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- finding corrections


def _core(word: str) -> str:
    """A word without the punctuation around it, in its own case."""
    return corrections._PARTS.match(word).group(2)


def _starts_sentence(words: list[dict], index: int) -> bool:
    return index == 0 or words[index - 1]["w"].rstrip("\"'”’)").endswith(_SENTENCE_END)


def _term_like(right: list[str], starts_sentence: bool) -> bool:
    """A capital letter that is more than the start of a sentence: "Caledo", "FCCVI", "the Harbourline"."""
    for index, word in enumerate(right):
        letters = _core(word)
        if index == 0 and starts_sentence:
            letters = letters[1:]
        if any(letter.isupper() for letter in letters):
            return True
    return False


def _found(old: list[dict], new: list[str], starts_sentence: bool) -> Found | None:
    """The correction that changing `old` (a line's words) into `new` is, if it is one to learn from."""
    if not old or not new or len(old) > corrections.MAX_WRONG_WORDS or len(new) > corrections.MAX_RIGHT_WORDS:
        return None
    if any(word.get("conf") is None for word in old):
        return None  # not the speech engine's words: a person, the vocabulary list or the word check wrote them
    wrong = " ".join(_core(word["w"]) for word in old)
    lead, tail = corrections._PARTS.match(new[0]).group(1), corrections._PARTS.match(new[-1]).group(3)
    right = " ".join(new)
    right = right[len(lead):len(right) - len(tail)] if tail else right[len(lead):]
    if not _joined(wrong) or not _joined(right) or not all(corrections.key(part) for part in wrong.split()):
        return None
    if corrections._numeric(wrong) or corrections._numeric(right) or corrections._negations(wrong) != corrections._negations(right):
        return None  # a number, amount, date or "not": never a rule
    term = _term_like(right.split(), starts_sentence)
    if _joined(wrong) == _joined(right) and not term:
        return None  # only the capitals changed, and not to a name: "Budget" to "budget" would undo sentence starts
    if wrong == right:
        return None
    return Found(wrong, right, term)


def from_edit(old: list[dict], text: str) -> list[Found]:
    """The corrections in a person's edit of a line: `old` is the line's words before, `text` what they typed.
    Only words changed for others count; words added or taken away, or a line rewritten, teach nothing."""
    new = text.split()
    old_keys, new_keys = [corrections.key(word["w"]) for word in old], [corrections.key(word) for word in new]
    found: list[Found] = []
    changes = 0
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, old_keys, new_keys, autojunk=False).get_opcodes():
        if tag == "replace":
            changes += 1
            item = _found(old[i1:i2], new[j1:j2], _starts_sentence(old, i1))
            if item is not None:
                found.append(item)
        elif tag == "equal":  # the same words: a capital letter may still have changed
            for i, j in zip(range(i1, i2), range(j1, j2)):
                if _core(old[i]["w"]) != _core(new[j]) and not _starts_sentence(old, i):
                    item = _found([old[i]], [new[j]], False)
                    if item is not None:
                        found.append(item)
        else:
            changes += 1
    return found if changes <= MAX_EDIT_CHANGES else []


def from_check(turn: dict) -> list[Found]:
    """The corrections the word check made on a line (its corrected_words), as pairs to learn from."""
    found = []
    words = turn.get("words") or []
    for item in turn.get("corrected_words") or []:
        was = item.get("was") or []
        if not was or not isinstance(item.get("right"), str):
            continue
        if corrections.is_removal(" ".join(word["w"] for word in was), item["right"]):
            continue  # a stutter taken out ("the the" to "the"): nothing about spelling to learn
        index = next(
            (i for i, word in enumerate(words) if word.get("conf") is None and word.get("start") == was[0].get("start")), None
        )
        starts = index is None or _starts_sentence(words, index)
        learned = _found(was, item["right"].split(), starts)
        if learned is not None:
            found.append(learned)
    return found


def _still_heard(turns: list[dict], wrong: str) -> bool:
    """Whether the words as heard still stand somewhere in the meeting, as the speech engine wrote them."""
    wanted = [corrections.key(part) for part in wrong.split()]
    for turn in turns:
        words = turn.get("words") or []
        keys = [corrections.key(word["w"]) for word in words]
        for first in range(len(keys) - len(wanted) + 1):
            if keys[first:first + len(wanted)] == wanted and all(w.get("conf") is not None for w in words[first:first + len(wanted)]):
                return True
    return False


# ---------------------------------------------------------------- remembering


def _look(pair: dict, meeting: str, turns: list[dict]) -> None:
    """Note whether this meeting, as it is now, still holds the pair's words as heard."""
    pair["left"] = [m for m in pair["left"] if m != meeting]
    if _still_heard(turns, pair["wrong"]):
        pair["left"] = pair["left"][-(MAX_MEETINGS - 1):] + [meeting]


def note_edit(db, meeting: str, old: list[dict], text: str, turns: list[dict]) -> list[tuple[str, str]]:
    """A person changed a line from `old` (its words before) to `text`; `turns` is the transcript after the
    change. Returns the vocabulary rules made because of it, as (the app writes, always write)."""
    if not is_on(db):
        return []
    found = from_edit(old, text)
    if not found:
        return []
    pairs = load(db)
    touched = []
    for item in found:
        pair = _pair(pairs, item)
        pair["term"] = bool(pair.get("term")) or item.term
        _seen(pair, "hand", meeting)
        _look(pair, meeting, turns)
        touched.append(pair)
    made = _make_rules(db, touched)
    _save(db, pairs)
    return made


def note_check(db, meeting: str, turns: list[dict]) -> list[tuple[str, str]]:
    """The word check has corrected a meeting; `turns` is the transcript afterwards. Remembers what it
    corrected, looks for the words every remembered pair was heard as, and returns the rules made."""
    if not is_on(db):
        return []
    pairs = load(db)
    touched = []
    for turn in turns:
        for item in from_check(turn):
            pair = _pair(pairs, item)
            pair["term"] = bool(pair.get("term")) or item.term
            if meeting not in pair["put_back"]:  # put back here before, and made again by a second check: not counted twice
                _seen(pair, "ai", meeting)
            touched.append(pair)
    for pair in pairs:
        if not pair.get("rule"):
            _look(pair, meeting, turns)
    made = _make_rules(db, touched)
    if pairs:
        _save(db, pairs)
    return made


def note_put_back(db, meeting: str, correction: dict) -> None:
    """A person put back a correction the word check made (a turn's corrected_words item): it was wrong here,
    so it stops counting towards a rule, and for good."""
    if not is_on(db):
        return
    was = correction.get("was") or []
    right = correction.get("right")
    if not was or not isinstance(right, str):
        return
    wrong = " ".join(_core(word["w"]) for word in was)
    pairs = load(db)
    for pair in pairs:
        if _joined(pair["wrong"]) == _joined(wrong) and _joined(pair["right"]) == _joined(right):
            pair["ai"] = [m for m in pair["ai"] if m != meeting]
            _seen(pair, "put_back", meeting)
    _save(db, pairs)


# ---------------------------------------------------------------- using it


def _standing(pair: dict) -> bool:
    """Corrected more often than put back, so still worth telling the word check about."""
    return len(pair["hand"]) + len(pair["ai"]) > len(pair["put_back"])


def told(db) -> list[tuple[str, str, bool]]:
    """What the word check is told: (as heard, as it should be written, looks like a name or term), the pairs
    seen last first. Pairs that are vocabulary rules are left out: the vocabulary list already says them."""
    if not is_on(db):
        return []
    pairs = [pair for pair in load(db) if _standing(pair) and not pair.get("rule")]
    pairs.sort(key=lambda pair: pair.get("last") or "", reverse=True)
    return [(pair["wrong"], pair["right"], bool(pair.get("term"))) for pair in pairs[:MAX_TOLD]]


def score(pair: dict) -> int:
    """What a pair's corrections count towards a rule: only meetings the correction left clean."""
    clean_hand = [m for m in pair["hand"] if m not in pair["left"]]
    clean_ai = [m for m in pair["ai"] if m not in pair["left"] and m not in clean_hand]
    return HAND_WEIGHT * len(clean_hand) + len(clean_ai)


def left_alone(pair: dict) -> list[str]:
    """The meetings that hold the words as heard and where nothing corrected them: there they may be right."""
    return [m for m in pair["left"] if m not in pair["hand"] and m not in pair["ai"]]


def ready(pair: dict) -> bool:
    """Whether a pair has earned a vocabulary rule (this module's description gives the bar)."""
    if pair.get("rule") or pair["put_back"] or left_alone(pair):
        return False
    clean = {m for m in [*pair["hand"], *pair["ai"]] if m not in pair["left"]}
    if len(clean) < MIN_MEETINGS or score(pair) < MIN_SCORE:
        return False
    return bool(pair["hand"]) or bool(pair.get("term"))


def _make_rules(db, pairs: list[dict]) -> list[tuple[str, str]]:
    """Add the pairs that have earned it to the vocabulary list. A pair is marked as a rule either way, so one
    the user later removes, or already has their own rule for, is not made again."""
    made = []
    for pair in pairs:
        if not ready(pair):
            continue
        pair["rule"] = True
        if db.add_vocabulary(pair["wrong"], pair["right"]):
            made.append((pair["wrong"], pair["right"]))
    return made


def rules_text(made: list[tuple[str, str]]) -> str:
    """What to tell the user about new rules, or "" for none."""
    if not made:
        return ""
    listed = ", ".join(f"“{wrong}” as “{right}”" for wrong, right in made)
    return f"From now on the app writes {listed} (Settings, Names and vocabulary)."
