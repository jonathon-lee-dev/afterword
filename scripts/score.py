"""Score a transcript against a hand-checked reference (plan.md section 3.5).

    python scripts/score.py <meeting folder> [<meeting folder> ...]

Each folder needs reference.json and the pipeline's transcript.raw.json. Two
numbers are reported per recording:

  Word error rate      Words wrong, missing or extra, as a share of the reference
                       words. Both sides are normalised first (case, punctuation,
                       numbers and dates written as digits or as words), and each
                       track is compared with its own reference turns.

  Wrong-speaker share  The share of transcribed words placed under the wrong
                       speaker. Detected speakers have no names yet, so each is
                       first mapped to the reference speaker it overlaps most.
                       A word is right when its mapped speaker was talking, on
                       the same track, at the moment the word was said.
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import jiwer  # noqa: E402
from whisper_normalizer.english import EnglishTextNormalizer  # noqa: E402

from app.export.txt import display_names  # noqa: E402
from app.store.paths import TRANSCRIPT_JSON, TRANSCRIPT_RAW_JSON  # noqa: E402

REFERENCE_JSON = "reference.json"
SPEAKER_DOUBT = "speaker-doubt"

# Reference turn times are allowed to be this far out when deciding who was talking.
COLLAR_SECONDS = 0.25

_normalizer = EnglishTextNormalizer()

# The normaliser turns every ordinal word into digits except "ninth", which it
# only knows under the spelling "nineth".
_NINTH = re.compile(r"\bninth\b", re.IGNORECASE)


def normalise(text: str) -> str:
    """Lower-case, drop punctuation, and write numbers and dates one way on both sides."""
    return _normalizer(_NINTH.sub("nineth", text))


def word_errors(reference: dict, transcript: dict) -> dict:
    """Word error rate, comparing each track with the reference turns on that track."""
    ref_by_track: dict[str, list] = defaultdict(list)
    hyp_by_track: dict[str, list] = defaultdict(list)
    for turn in reference["turns"]:
        ref_by_track[turn.get("track", "all")].append(turn)
    for turn in transcript["turns"]:
        hyp_by_track[turn["track"] if "track" in reference["turns"][0] else "all"].append(turn)

    totals = Counter()
    differences = []
    for track in sorted(set(ref_by_track) | set(hyp_by_track)):
        ref = normalise(" ".join(t["text"] for t in sorted(ref_by_track[track], key=lambda t: t["start"])))
        hyp = normalise(" ".join(t["text"] for t in sorted(hyp_by_track[track], key=lambda t: t["start"])))
        if not ref:
            totals["insertions"] += len(hyp.split())
            differences += [("extra", "", word) for word in hyp.split()]
            continue
        result = jiwer.process_words(ref, hyp)
        totals["reference_words"] += len(ref.split())
        totals["substitutions"] += result.substitutions
        totals["deletions"] += result.deletions
        totals["insertions"] += result.insertions
        ref_words, hyp_words = result.references[0], result.hypotheses[0]
        for chunk in result.alignments[0]:
            if chunk.type == "equal":
                continue
            kind = {"substitute": "wrong", "delete": "missing", "insert": "extra"}[chunk.type]
            differences.append(
                (
                    kind,
                    " ".join(ref_words[chunk.ref_start_idx : chunk.ref_end_idx]),
                    " ".join(hyp_words[chunk.hyp_start_idx : chunk.hyp_end_idx]),
                )
            )

    errors = totals["substitutions"] + totals["deletions"] + totals["insertions"]
    n = totals["reference_words"]
    return {
        "wer": errors / n if n else None,
        "errors": errors,
        "differences": differences,
        **{key: totals[key] for key in ("reference_words", "substitutions", "deletions", "insertions")},
    }


def speaker_errors(reference: dict, transcript: dict) -> dict:
    """Wrong-speaker share, after mapping each detected speaker to a reference speaker."""
    ref_turns = reference["turns"]
    tracked = all("track" in t for t in ref_turns)

    def talking(time: float, track: str) -> set[str]:
        """Reference speakers talking at `time`; the nearest one if nobody was."""
        pool = [t for t in ref_turns if t["track"] == track] if tracked else ref_turns
        pool = pool or ref_turns
        active = {t["speaker"] for t in pool if t["start"] - COLLAR_SECONDS <= time <= t["end"] + COLLAR_SECONDS}
        if active:
            return active
        nearest = min(pool, key=lambda t: max(t["start"] - time, time - t["end"]))
        return {nearest["speaker"]}

    words = []  # (detected speaker, reference speakers talking, word, start time, turn is flagged)
    for turn in transcript["turns"]:
        doubted = SPEAKER_DOUBT in turn.get("flags", [])
        for word in turn["words"]:
            middle = (word["start"] + word["end"]) / 2
            words.append((turn["speaker"], talking(middle, turn["track"]), word["w"], word["start"], doubted))

    overlap: dict[str, Counter] = defaultdict(Counter)
    for detected, actual, *_ in words:
        overlap[detected].update(actual)
    mapping = {detected: counts.most_common(1)[0][0] for detected, counts in overlap.items()}

    wrong = [
        (start, text, mapping[detected], actual)
        for detected, actual, text, start, _ in words
        if mapping[detected] not in actual
    ]
    return {
        "wrong_speaker_share": len(wrong) / len(words) if words else None,
        "wrong_words": len(wrong),
        "words": len(words),
        # How well the speaker-doubt flag points the reviewer at the wrong words.
        "doubt_turns": sum(SPEAKER_DOUBT in turn.get("flags", []) for turn in transcript["turns"]),
        "doubt_words": sum(doubted for *_, doubted in words),
        "wrong_words_in_doubt_turns": sum(
            doubted for detected, actual, _, _, doubted in words if mapping[detected] not in actual
        ),
        "mapping": mapping,
        "detected_speakers": len(mapping),
        "reference_speakers": len({t["speaker"] for t in ref_turns}),
        "wrong": wrong,
    }


def score_folder(folder: Path, edited: bool = False, accept_suggestions: bool = False) -> dict:
    """Score one meeting folder.

    `accept_suggestions` scores the transcript as it would be if every
    speaker-doubt turn were moved to the speaker the pipeline suggested. The
    pipeline never does that itself; this shows what a reviewer who accepted
    them all would end up with.
    """
    reference = json.loads((folder / REFERENCE_JSON).read_text(encoding="utf-8"))
    transcript_file = TRANSCRIPT_JSON if edited else TRANSCRIPT_RAW_JSON
    transcript = json.loads((folder / transcript_file).read_text(encoding="utf-8"))
    if accept_suggestions:
        for turn in transcript["turns"]:
            turn["speaker"] = turn.get("suggested_speaker", turn["speaker"])
    return {
        "folder": str(folder),
        "transcript": transcript_file,
        "engine": transcript.get("meta", {}).get("engine"),
        "names": display_names(transcript),
        "words": word_errors(reference, transcript),
        "speakers": speaker_errors(reference, transcript),
    }


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def print_report(score: dict, details: bool) -> None:
    w, s = score["words"], score["speakers"]
    print(f"\n{score['folder']}  ({score['transcript']}, engine: {score['engine']})")
    print(
        f"  Word error rate:      {_percent(w['wer'])}  "
        f"({w['errors']} errors in {w['reference_words']} reference words: "
        f"{w['substitutions']} wrong, {w['deletions']} missing, {w['insertions']} extra)"
    )
    print(
        f"  Wrong-speaker share:  {_percent(s['wrong_speaker_share'])}  "
        f"({s['wrong_words']} of {s['words']} transcribed words)"
    )
    if s["doubt_turns"]:
        print(
            f"  Speaker-doubt flag:   {s['doubt_turns']} turns ({s['doubt_words']} words) flagged, "
            f"holding {s['wrong_words_in_doubt_turns']} of the {s['wrong_words']} wrongly placed words"
        )
    print(f"  Speakers:             {s['detected_speakers']} detected, {s['reference_speakers']} in the reference")
    for detected, actual in s["mapping"].items():
        print(f"    {score['names'].get(detected, detected)} = {actual}")
    if details:
        print("  Word differences (reference -> transcript):")
        for kind, ref, hyp in w["differences"]:
            print(f"    {kind:8} {ref or '-'} -> {hyp or '-'}")
        print("  Words under the wrong speaker:")
        for start, text, given, actual in s["wrong"]:
            print(f"    {start:8.2f}s  {text!r} given to {given}, said by {' or '.join(sorted(actual))}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score transcripts against reference.json.")
    parser.add_argument("folders", nargs="+", type=Path, help="meeting folders to score")
    parser.add_argument("--edited", action="store_true", help="score transcript.json (with corrections) instead of the raw engine output")
    parser.add_argument("--details", action="store_true", help="list every word difference and every wrongly attributed word")
    parser.add_argument("--json", action="store_true", help="print the scores as JSON")
    parser.add_argument(
        "--accept-suggestions",
        action="store_true",
        help="score as if every speaker-doubt turn were moved to the suggested speaker",
    )
    args = parser.parse_args(argv)

    scores = [score_folder(folder, args.edited, args.accept_suggestions) for folder in args.folders]
    if args.json:
        for score in scores:
            score["speakers"]["wrong"] = [(a, b, c, sorted(d)) for a, b, c, d in score["speakers"]["wrong"]]
        print(json.dumps(scores, indent=2))
    else:
        for score in scores:
            print_report(score, args.details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
