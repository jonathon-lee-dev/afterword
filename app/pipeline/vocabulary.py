"""Names, project names and acronyms the engines get wrong (plan.md section 3.2, lever 5).

The list is pairs of "the engine writes this" and "always write that". Parakeet
takes no hints, so the pairs are applied to its output. Whisper takes a prompt,
so it is also shown the right spellings before it starts.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .types import Turn, Word

# Punctuation before a word, the word, then a possessive ending and punctuation after it.
_PARTS = re.compile(r"^(\W*)(.*?)((?:['’]s)?\W*)$", re.DOTALL)


@dataclass(frozen=True)
class Correction:
    wrong: str
    right: str


def load_corrections(path: Path) -> list[Correction]:
    """Read a JSON list of {"wrong": ..., "right": ...} pairs."""
    try:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
        corrections = [Correction(str(row["wrong"]).strip(), str(row["right"]).strip()) for row in rows]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f'{path} must hold a JSON list of {{"wrong": ..., "right": ...}} pairs ({error})') from error
    return [c for c in corrections if c.wrong and c.right]


def prompt_terms(attendees: list[str], corrections: list[Correction]) -> list[str]:
    """The spellings worth showing a speech engine that accepts a prompt."""
    terms: list[str] = []
    for term in [*attendees, *(c.right for c in corrections)]:
        if term and term not in terms:
            terms.append(term)
    return terms


def apply_corrections(turns: list[Turn], corrections: list[Correction]) -> int:
    """Rewrite every occurrence of a `wrong` phrase as its `right` one. Returns how many.

    Matching ignores case and punctuation and only matches whole words. The
    corrected words keep the time span, punctuation and lowest confidence of the
    words they replace.
    """
    rules = [([_key(part) for part in c.wrong.split()], c.right.split()) for c in corrections]
    # Longest phrase first, so "harbor line" wins over a rule for "harbor" alone.
    rules = sorted((rule for rule in rules if rule[0] and all(rule[0])), key=lambda rule: -len(rule[0]))
    if not rules:
        return 0

    count = 0
    for turn in turns:
        keys = [_key(word.text) for word in turn.words]
        words: list[Word] = []
        i = 0
        while i < len(turn.words):
            for wrong, right in rules:
                n = len(wrong)
                if keys[i : i + n] == wrong:
                    replaced = _replace(turn.words[i : i + n], right)
                    if [w.text for w in replaced] != [w.text for w in turn.words[i : i + n]]:
                        count += 1
                    words += replaced
                    i += n
                    break
            else:
                words.append(turn.words[i])
                i += 1
        turn.words = words
    return count


def _key(word: str) -> str:
    """One word, lower-cased and without the punctuation around it."""
    return _PARTS.match(word).group(2).lower()


def _replace(old: list[Word], right: list[str]) -> list[Word]:
    lead = _PARTS.match(old[0].text).group(1)
    tail = _PARTS.match(old[-1].text).group(3)
    start, end = old[0].start, old[-1].end
    confs = [w.conf for w in old if w.conf is not None]
    conf = min(confs) if confs else None
    step = (end - start) / len(right)
    words = [
        Word(text, round(start + i * step, 2), round(start + (i + 1) * step, 2), conf) for i, text in enumerate(right)
    ]
    words[0].text = lead + words[0].text
    words[-1].text += tail
    words[0].start, words[-1].end = start, end
    return words
