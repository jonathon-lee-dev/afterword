"""Score the AI word check (app/corrections.py) on a test meeting, by planting known errors.

    python scripts/score_word_check.py <meeting folder> [--minutes 30] [--told both] [--share 0.5]
                                       [--plants plants.json] [--data <app data folder>] [--out result.json]

The folder needs the pipeline's transcript.raw.json and a reference.json (scripts/score.py), as the
folders under test-data have. The script:

1. misspells some of the names and terms in the transcript the way a speech engine mishears them
   ("Priya" as "Pria", "Harbourline" as "harbour line"), half of them marked as words the engine was
   unsure of and half as words it was sure of;
2. sends the transcript to the AI service exactly as the app does, and makes the corrections that
   come back and pass the app's rules;
3. counts
   - **planted errors caught**: put back to the right spelling,
   - **planted errors changed to something else**, and those **missed**,
   - **other corrections**: each one judged by whether it moves the transcript nearer to the
     reference (helpful), further from it (harmful: a wrong change) or neither (neutral, such as a
     capital letter),
   - the word error rate before planting, after planting and after the check.

`--told yes` also tells the check the planted pairs as corrections learned in earlier meetings
(app/learned_words.py), which is what the app does once a person has corrected a word; `--told both`
runs the check without and with, on the same planted transcript, to show what the learning is worth.

The transcript's text goes to the AI service set up in the app (its key is read from the app's data
folder; the database is opened read-only and nothing in the app's data is changed), so run it on test
meetings, not on real ones. Each run is one request, as one word check is. Record a result with
`python scripts/benchlog.py add "..." --results-file <the --out file>`.
"""

import argparse
import copy
import json
import random
import sqlite3
import sys
import tempfile
import time
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import ai, corrections  # noqa: E402
from app.store.paths import DB_FILE, MEETING_JSON, TRANSCRIPT_JSON, TRANSCRIPT_RAW_JSON, app_data_dir  # noqa: E402
from app.store.transcript import MeetingTranscript  # noqa: E402

REFERENCE_JSON = "reference.json"
UNSURE = 0.3  # the confidence given to a planted word the engine "was unsure of"
SURE = 0.95

# How the names and terms of the test meetings are misheard: a close spelling first, then other words.
# A term not listed here is misspelled by rule (misspell). --plants gives a list of your own.
PLANTS = {
    "Priya": ["Pria", "prayer"],
    "Alex": ["Alec", "Alix"],
    "Tom": ["Thom", "Tong"],
    "James": ["Jaymes", "games"],
    "Helen": ["Hellen", "Ellen"],
    "Mei": ["Mae", "my"],
    "Harbourline": ["harbour line", "Harbor Lane"],
    "Kestrel": ["Kestral", "Castrol"],
    "Northgate": ["north gate", "Norgate"],
    "Brisbane": ["Brisbin", "Brisband"],
    "Sydney": ["Sidney", "Sydnee"],
}


class ReadOnlySettings:
    """The app's settings, read from its database without changing it (not even its layout)."""

    def __init__(self, path: Path):
        self._db = sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True)

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self._db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def close(self) -> None:
        self._db.close()


def misspell(term: str) -> str:
    """A term misspelled by rule, for one with no entry in the list: the first change that applies."""
    lower = term.lower()
    swaps = (("ph", "f"), ("ck", "k"), ("ee", "ea"), ("ou", "ow"), ("y", "i"), ("ie", "y"), ("c", "k"), ("s", "z"))
    for old, new in swaps:
        at = lower.find(old, 1)
        if at > 0:
            return term[:at] + new + term[at + len(old):]
    for at in range(1, len(term) - 1):
        if lower[at] == lower[at + 1]:
            return term[:at] + term[at + 1:]  # a doubled letter said once
    vowels = {"a": "e", "e": "a", "i": "y", "o": "u", "u": "o"}
    for at in range(1, len(term)):
        if lower[at] in vowels:
            return term[:at] + vowels[lower[at]] + term[at + 1:]
    return term + "e"


def cut(data: dict, minutes: float | None) -> dict:
    """The transcript or reference up to `minutes`."""
    if not minutes:
        return data
    return {**data, "turns": [turn for turn in data["turns"] if turn["start"] < minutes * 60]}


def plant(transcript: dict, terms: dict[str, list[str]], share: float, seed: int) -> list[dict]:
    """Misspell about `share` of each term's appearances in the transcript, in place. Returns what was planted:
    the line, the word's place in the line as it was, the right and wrong spelling, and whether it is marked unsure."""
    chooser = random.Random(seed)
    by_key = {corrections.key(term): term for term in terms}
    planted: list[dict] = []
    seen: dict[str, int] = {}
    for line, turn in enumerate(transcript["turns"]):
        words = turn.get("words") or []
        new_words: list[dict] = []
        for place, word in enumerate(words):
            term = by_key.get(corrections.key(word["w"]))
            if term is None or chooser.random() >= share:
                new_words.append(word)
                continue
            number = seen[term] = seen.get(term, 0) + 1
            choices = terms[term] or [misspell(term)]
            wrong = choices[(number - 1) % len(choices)]
            unsure = number % 2 == 1
            lead, core, tail = corrections._PARTS.match(word["w"]).groups()
            parts = wrong.split()
            step = (word["end"] - word["start"]) / len(parts)
            for i, part in enumerate(parts):
                text = (lead if i == 0 else "") + part + (tail if i == len(parts) - 1 else "")
                start = word["start"] if i == 0 else round(word["start"] + i * step, 2)
                end = word["end"] if i == len(parts) - 1 else round(word["start"] + (i + 1) * step, 2)
                new_words.append({"w": text, "start": start, "end": end, "conf": UNSURE if unsure else SURE})
            planted.append({"line": line, "place": place, "right": core, "wrong": wrong, "unsure": unsure, "start": word["start"]})
        turn["words"] = new_words
        turn["text"] = " ".join(word["w"] for word in new_words)
    return planted


def errors(reference: dict, transcript: dict) -> tuple[int, int]:
    """Word errors against the reference, and the reference's words (scripts/score.py)."""
    from score import word_errors

    result = word_errors(reference, transcript)
    return result["errors"], result["reference_words"]


def judge(original: dict, planted_transcript: dict, corrected: dict, planted: list[dict], reference: dict) -> dict:
    """Count what the check did: `original` is the transcript before planting, `corrected` after the check."""
    caught = {True: 0, False: 0}
    counts = {"changed_to_something_else": 0, "missed": 0}
    examples: dict[str, list[str]] = {"changed_to_something_else": [], "missed": [], "harmful": []}
    planted_starts: dict[int, set] = {}
    for item in planted:
        planted_starts.setdefault(item["line"], set()).add(item["start"])
    touched: dict[int, set] = {}
    for line, turn in enumerate(corrected["turns"]):
        for made in turn.get("corrected_words") or []:
            touched.setdefault(line, set()).update(word.get("start") for word in made.get("was") or [])
    for item in planted:
        before = [corrections.key(word["w"]) for word in original["turns"][item["line"]]["words"]]
        after = [corrections.key(word["w"]) for word in corrected["turns"][item["line"]]["words"]]
        same = SequenceMatcher(None, before, after, autojunk=False).get_matching_blocks()
        if any(block.a <= item["place"] < block.a + block.size for block in same):
            caught[item["unsure"]] += 1
        else:
            kind = "changed_to_something_else" if item["start"] in touched.get(item["line"], set()) else "missed"
            counts[kind] += 1
            examples[kind].append(f"{item['wrong']} (should be {item['right']})")

    # The corrections that were not to planted words: each one alone, against the reference.
    base, _ = errors(reference, planted_transcript)
    others = {"helpful": 0, "neutral": 0, "harmful": 0}
    threshold = float(planted_transcript.get("meta", {}).get("low_confidence_below", 0.0))
    for line, turn in enumerate(corrected["turns"]):
        for made in turn.get("corrected_words") or []:
            if planted_starts.get(line, set()) & {word.get("start") for word in made.get("was") or []}:
                continue
            alone = copy.deepcopy(planted_transcript)
            if corrections.apply(alone["turns"][line], made, threshold) is None:
                continue
            now, _ = errors(reference, alone)
            kind = "helpful" if now < base else "harmful" if now > base else "neutral"
            others[kind] += 1
            if kind == "harmful":
                examples["harmful"].append(f"{made['wrong']} → {made['right']}")
    return {
        "planted": len(planted),
        "planted_unsure": sum(item["unsure"] for item in planted),
        "caught": caught[True] + caught[False],
        "caught_unsure": caught[True],
        "caught_sure": caught[False],
        **counts,
        "other_corrections_helpful": others["helpful"],
        "other_corrections_neutral": others["neutral"],
        "other_corrections_harmful": others["harmful"],
        "examples": {kind: found[:10] for kind, found in examples.items() if found},
    }


def run_check(planted_transcript: dict, meeting: dict, chosen: ai.Choice, owner: str | None, learned, client=None) -> tuple[dict, dict]:
    """One word check on the planted transcript, as the app makes it. Returns the transcript afterwards, and
    how long the service took and the tokens it counted."""
    with tempfile.TemporaryDirectory(prefix="afterword-word-check-") as folder:
        folder = Path(folder)
        (folder / TRANSCRIPT_JSON).write_text(json.dumps(planted_transcript), encoding="utf-8")
        (folder / MEETING_JSON).write_text(json.dumps(meeting), encoding="utf-8")
        transcript = MeetingTranscript(folder)
        used = {}

        def spent(usage: ai.Usage) -> None:
            used.update(input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)

        started = time.monotonic()
        found = corrections.check(transcript, [], owner, chosen, client, spent=spent, learned=learned)
        used["seconds"] = round(time.monotonic() - started, 1)
        used["corrections_made"] = transcript.correct_words(found, chosen.model)
        return json.loads((folder / TRANSCRIPT_JSON).read_text(encoding="utf-8")), used


def score(folder: Path, chosen: ai.Choice, minutes: float | None = None, share: float = 0.5, seed: int = 1,
          told: str = "no", plants: dict[str, list[str]] | None = None, client=None) -> dict:
    """Plant, check and count (this module's description). `told`: "no", "yes" or "both"."""
    folder = Path(folder)
    original = cut(json.loads((folder / TRANSCRIPT_RAW_JSON).read_text(encoding="utf-8")), minutes)
    reference = cut(json.loads((folder / REFERENCE_JSON).read_text(encoding="utf-8")), minutes)
    meeting_file = folder / MEETING_JSON
    meeting = json.loads(meeting_file.read_text(encoding="utf-8")) if meeting_file.is_file() else {}
    owner = meeting.get("owner")
    attendees = [name for name in meeting.get("attendee_names") or reference.get("attendees") or [] if isinstance(name, str)]
    listed = plants if plants is not None else PLANTS
    terms = {name: listed.get(name, []) for name in attendees}
    terms.update(listed)
    planted_transcript = copy.deepcopy(original)
    planted = plant(planted_transcript, terms, share, seed)
    before, words = errors(reference, original)
    after_planting, _ = errors(reference, planted_transcript)
    result = {
        "recording": folder.name,
        "minutes": minutes,
        "lines": len(original["turns"]),
        "service": chosen.service,
        "model": chosen.model,
        "share": share,
        "seed": seed,
        "reference_words": words,
        "word_errors_before_planting": before,
        "word_errors_after_planting": after_planting,
        "runs": {},
    }
    pairs = sorted({(item["wrong"], item["right"]) for item in planted})
    for name in (("not_told", "told") if told == "both" else ("told",) if told == "yes" else ("not_told",)):
        learned = [(wrong, right, True) for wrong, right in pairs] if name == "told" else []
        corrected, used = run_check(planted_transcript, meeting, chosen, owner, learned, client)
        left, _ = errors(reference, corrected)
        run = {**judge(original, planted_transcript, corrected, planted, reference), "word_errors_after_check": left, **used}
        result["runs"][name] = run
    return result


def report(result: dict) -> str:
    words = result["reference_words"]
    lines = [
        f"{result['recording']}: {result['lines']} lines, {words} reference words, {result['service']} {result['model']}",
        f"  word errors: {result['word_errors_before_planting']} before planting, {result['word_errors_after_planting']} after",
    ]
    for name, run in result["runs"].items():
        sure = run["planted"] - run["planted_unsure"]
        lines += [
            f"  {name.replace('_', ' ')}: {run['seconds']} s, {run.get('input_tokens', '?')} tokens in, {run.get('output_tokens', '?')} out",
            f"    planted errors caught: {run['caught']} of {run['planted']} "
            f"(marked unsure {run['caught_unsure']} of {run['planted_unsure']}, sure {run['caught_sure']} of {sure})",
            f"    changed to something else: {run['changed_to_something_else']}; missed: {run['missed']}",
            f"    other corrections: {run['other_corrections_helpful']} helpful, {run['other_corrections_neutral']} neutral, "
            f"{run['other_corrections_harmful']} harmful",
            f"    word errors after the check: {run['word_errors_after_check']} ({run['word_errors_after_check'] / words:.2%})",
        ]
        for kind, found in run.get("examples", {}).items():
            lines.append(f"    {kind.replace('_', ' ')}: {'; '.join(found)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path, help="a test meeting's folder, with transcript.raw.json and reference.json")
    parser.add_argument("--minutes", type=float, help="only the first so many minutes")
    parser.add_argument("--share", type=float, default=0.5, help="the share of each term's appearances to misspell (default 0.5)")
    parser.add_argument("--seed", type=int, default=1, help="which appearances are chosen (default 1)")
    parser.add_argument("--told", choices=("no", "yes", "both"), default="no",
                        help="tell the check the planted pairs as corrections learned in earlier meetings")
    parser.add_argument("--plants", type=Path, help='a JSON file of {"right spelling": ["as misheard", ...]} to use instead of the built-in list')
    parser.add_argument("--data", type=Path, help="the app's data folder, for the AI service and its key (default: the app's own)")
    parser.add_argument("--out", type=Path, help="write the result here as JSON")
    args = parser.parse_args(argv)

    data = args.data or app_data_dir()
    settings = ReadOnlySettings(data / DB_FILE)
    try:
        chosen = ai.choice(settings, data)
        configured = ai.configured(settings, data)
    finally:
        settings.close()
    if not configured:
        print(f"No AI service is set up in {data}: choose one and add its key under Settings in the app.", file=sys.stderr)
        return 2
    plants = json.loads(args.plants.read_text(encoding="utf-8")) if args.plants else None
    try:
        result = score(args.folder, chosen, args.minutes, args.share, args.seed, args.told, plants)
    except ai.AIError as error:
        print(f"The AI service could not be asked: {error}", file=sys.stderr)
        return 1
    print(report(result))
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
