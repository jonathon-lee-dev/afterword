"""How often a voice named in one meeting is given the right name in another.

    python scripts/known_voices.py <work folder> <meeting folder> <meeting folder> [...] [--again] [--record NAME]

Speaker accuracy (scripts/score.py) says how well the voices of ONE meeting are told apart. This says
what the user sees next: whether a person they named last week comes up already named, and whether
anybody is given a name that is not theirs.

Each meeting folder needs its recording and a reference.json. Each is processed once, in a copy under
the work folder (kept there, so a second run is quick; --again processes them afresh). Then, for every
ordered pair "first meeting, later meeting":

1. every voice of the first meeting with enough speech is saved under its true name, as naming it in
   the transcript does (the voiceprint the pipeline made, through the app's own database);
2. every voice of the later meeting is put to voiceprints.match_people, as the pipeline does, twice:
   with the later meeting's attendee names given (people expected are matched first) and without.

A voice then falls in one of five groups. For someone the app has met: named right, named as someone
else, or left without a name. For someone new: left without a name (right), or given a name (wrong).
A voice with too little speech to match is counted on its own. The owner's microphone in an online
meeting is matched here like any other voice; in the app it is named without matching.
"""

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import score  # noqa: E402

from app.pipeline.voiceprints import MATCH_MARGIN, MATCH_THRESHOLD, MIN_PRINT_SECONDS, invited_ids, match_people  # noqa: E402
from app.store.db import Database  # noqa: E402
from app.store.paths import MEETING_JSON, TRACK_FILES  # noqa: E402

GROUPS = ("named_right", "named_wrong", "known_left_unnamed", "new_left_unnamed", "new_given_a_name", "too_little_speech")


def processed(source: Path, work: Path, again: bool) -> Path:
    """A copy of the meeting under `work`, processed by the pipeline as it is now."""
    folder = work / source.name
    if again or not (folder / "transcript.raw.json").is_file():
        from app.pipeline.run import run

        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        for name in (*TRACK_FILES.values(), MEETING_JSON, "reference.json"):
            if (source / name).is_file():
                shutil.copy2(source / name, folder / name)
        run(folder, use_live=False)
    return folder


def voices(folder: Path) -> list[dict]:
    """Each voice the pipeline found in a processed meeting: who it really is, its voiceprint, how much speech."""
    transcript = json.loads((folder / "transcript.raw.json").read_text(encoding="utf-8"))
    really = score.score_folder(folder)["speakers"]["mapping"]
    prints = np.load(folder / "embeddings.npz")
    found = []
    for speaker in transcript["speakers"]:
        if speaker["id"] not in really:
            continue  # no words came out under this voice, so nothing says whose it is
        found.append({
            "id": speaker["id"],
            "track": speaker["track"],
            "really": really[speaker["id"]],
            "seconds": speaker["voice_seconds"],
            "print": prints[speaker["id"]] if speaker["id"] in prints else None,
        })
    return found


def compare(first: list[dict], later: list[dict], attendees: list[str] | None, threshold: float, margin: float) -> dict:
    """Name the voices of `later` from those of `first`. `attendees`: the later meeting's attendee names, or None."""
    with tempfile.TemporaryDirectory(prefix="afterword-voices-") as scratch:
        db = Database(Path(scratch) / "app.db")
        try:
            for voice in first:
                if voice["print"] is not None and voice["seconds"] >= MIN_PRINT_SECONDS:
                    db.save_voiceprint(db.get_or_add_person(voice["really"]).id, voice["print"], voice["track"])
            known = db.voiceprints()
        finally:
            db.close()
    met = {item.name for item in known}
    invited = invited_ids(known, [], attendees) if attendees is not None else None
    counts = dict.fromkeys(GROUPS, 0)
    rows = []
    for voice in later:
        row = {"voice": voice["id"], "really": voice["really"], "seconds": round(voice["seconds"], 1), "met_before": voice["really"] in met}
        if voice["print"] is None or voice["seconds"] < MIN_PRINT_SECONDS:
            group = "too_little_speech"
        else:
            scores = sorted(((float(np.dot(item.embedding, voice["print"])), item.name) for item in known), reverse=True)
            own = [value for value, name in scores if name == voice["really"]]
            others = [value for value, name in scores if name != voice["really"]]
            row["own_score"] = round(own[0], 3) if own else None
            row["best_other_score"] = round(others[0], 3) if others else None
            match = match_people(voice["print"], known, threshold, margin, invited)
            row["named"] = match.name if match else None
            if match is None:
                group = "known_left_unnamed" if row["met_before"] else "new_left_unnamed"
            elif match.name == voice["really"]:
                group = "named_right"
            else:
                group = "named_wrong" if row["met_before"] else "new_given_a_name"
        row["group"] = group
        counts[group] += 1
        rows.append(row)
    return {"known_people": sorted(met), "counts": counts, "voices": rows}


def totals(pairs: list[dict], key: str) -> dict:
    total = dict.fromkeys(GROUPS, 0)
    for pair in pairs:
        for group, count in pair[key]["counts"].items():
            total[group] += count
    known = total["named_right"] + total["named_wrong"] + total["known_left_unnamed"]
    new = total["new_left_unnamed"] + total["new_given_a_name"]
    return {
        **total,
        "known_voices": known,
        "known_named_right_share": round(total["named_right"] / known, 3) if known else None,
        "new_voices": new,
        "wrong_names": total["named_wrong"] + total["new_given_a_name"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="How often a voice named in one meeting is named right in another.")
    parser.add_argument("work", type=Path, help="where the processed copies are kept")
    parser.add_argument("meetings", type=Path, nargs="+", help="two or more meeting folders, each with a reference.json")
    parser.add_argument("--again", action="store_true", help="process the meetings afresh, even if a copy is there")
    parser.add_argument("--threshold", type=float, default=MATCH_THRESHOLD)
    parser.add_argument("--margin", type=float, default=MATCH_MARGIN)
    parser.add_argument("--record", metavar="NAME", help="add the result to benchmarks/results.json under this name")
    parser.add_argument("--note", action="append", default=[], help="with --record: something to remember about the run")
    args = parser.parse_args(argv)
    if len(args.meetings) < 2:
        parser.error("give at least two meetings")

    heard, attendees = {}, {}
    for source in args.meetings:
        folder = processed(source, args.work, args.again)
        heard[source.name] = voices(folder)
        attendees[source.name] = json.loads((folder / MEETING_JSON).read_text(encoding="utf-8")).get("attendee_names") or []

    pairs = []
    for first in heard:
        for later in heard:
            if first == later:
                continue
            pair = {
                "first": first,
                "later": later,
                "attendees_given": compare(heard[first], heard[later], attendees[later], args.threshold, args.margin),
                "no_attendees": compare(heard[first], heard[later], None, args.threshold, args.margin),
            }
            pairs.append(pair)
            print(f"\n{first} -> {later}   (known: {', '.join(pair['no_attendees']['known_people'])})")
            for row, with_names in zip(pair["no_attendees"]["voices"], pair["attendees_given"]["voices"]):
                print(
                    f"  {row['voice']:4} really {row['really']:8} {row['seconds']:6.1f} s  own {row.get('own_score')!s:6} "
                    f"other {row.get('best_other_score')!s:6} -> {row['group']}"
                    + ("" if with_names["group"] == row["group"] else f"   (attendees given: {with_names['group']})")
                )
    results = {
        "threshold": args.threshold,
        "margin": args.margin,
        "meetings": list(heard),
        "attendees_given": totals(pairs, "attendees_given"),
        "no_attendees": totals(pairs, "no_attendees"),
        "pairs": pairs,
    }
    own = [row["own_score"] for pair in pairs for row in pair["no_attendees"]["voices"] if row.get("own_score") is not None]
    other = [row["best_other_score"] for pair in pairs for row in pair["no_attendees"]["voices"] if row.get("best_other_score") is not None]
    results["lowest_score_against_own_voice"] = min(own) if own else None
    results["highest_score_against_another_voice"] = max(other) if other else None

    print()
    for key, label in (("no_attendees", "No attendee names"), ("attendees_given", "Attendee names given")):
        total = results[key]
        print(
            f"{label}: {total['named_right']} of {total['known_voices']} known voices named right, "
            f"{total['known_left_unnamed']} left unnamed, {total['wrong_names']} wrong names "
            f"({total['new_voices']} new voices, {total['too_little_speech']} with too little speech)"
        )
    print(f"Lowest score against a voice's own print: {results['lowest_score_against_own_voice']}; "
          f"highest against another person's: {results['highest_score_against_another_voice']} "
          f"(named at {args.threshold} or more, {args.margin} clear of the next)")
    (args.work / "known_voices.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    if args.record:
        import benchlog

        record = benchlog.record_other(
            args.record,
            results,
            kind="known-voices",
            recording=", ".join(heard),
            method="scripts/known_voices.py: each meeting processed once; for every ordered pair, the first meeting's "
            "voices saved under their true names and the later meeting's voices put to voiceprints.match_people",
            notes=args.note,
        )
        print(f"Recorded as: {record['id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
