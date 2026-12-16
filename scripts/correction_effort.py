"""How much a person had to fix in each transcript: counts only, read from the meeting's own files.

    python scripts/correction_effort.py [<app data folder or meetings folder or meeting folder> ...] [--json]

With no folder it reads this computer's own Afterword data. Nothing is changed and no words or names
are printed: only how many.

Every processed meeting keeps the transcript as the app made it (transcript.raw.json) beside the one
the person has since edited (transcript.json). The difference between the two is the work the app left
them:

- words changed by hand, and words the AI word check changed that were kept;
- lines given to another speaker, lines split, lines deleted;
- voices named by hand, names the app put on a voice that were kept or confirmed, and names it put on
  a voice that the person had to change (a wrong name).

"Edits per 1,000 words" adds the hand edits up: one for each word changed, each line moved, split or
deleted, and each voice named or renamed. A meeting nobody has opened shows 0, which is no sign of a
good transcript: read the figure together with whether its voices are named.

What it cannot see: a correction made and then undone, and an AI correction put back (both leave the
transcript as it was). Processing a meeting again starts both files afresh.
"""

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.store.paths import MEETINGS_DIR, app_data_dir  # noqa: E402

RAW, EDITED = "transcript.raw.json", "transcript.json"
_LETTERS = re.compile(r"[^\w']+", re.UNICODE)


def _words(turns: list[dict]) -> list[str]:
    found = []
    for turn in turns:
        for word in turn.get("words") or [{"w": w} for w in turn.get("text", "").split()]:
            plain = _LETTERS.sub("", str(word.get("w", "")).lower())
            if plain:
                found.append(plain)
    return found


def words_changed(raw: list[dict], edited: list[dict]) -> int:
    """Words put in, taken out or replaced between the two transcripts, whoever changed them."""
    matcher = difflib.SequenceMatcher(None, _words(raw), _words(edited), autojunk=False)
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in matcher.get_opcodes() if op != "equal")


def _overlap(a: dict, b: dict) -> float:
    return min(a["end"], b["end"]) - max(a["start"], b["start"])


def _came_from(turn: dict, raw: list[dict]) -> int | None:
    """The line of the raw transcript an edited line was made from: the one with its times, or else the
    one on its track it shares most with (lines spoken over each other overlap, so the longest shared
    stretch alone would pick the wrong one of two)."""
    best, best_share = None, 0.0
    for index, other in enumerate(raw):
        if other.get("track") != turn.get("track"):
            continue
        if other["start"] == turn["start"] and other["end"] == turn["end"]:
            return index
        shared = _overlap(turn, other)
        if shared <= 0:
            continue
        share = shared / (max(turn["end"], other["end"]) - min(turn["start"], other["start"]))
        if share > best_share:
            best, best_share = index, share
    return best


def measure(raw: dict, edited: dict) -> dict:
    raw_turns, turns = raw.get("turns", []), edited.get("turns", [])
    raw_speakers = {s["id"]: s for s in raw.get("speakers", [])}
    speakers = {s["id"]: s for s in edited.get("speakers", [])}

    origin = [_came_from(turn, raw_turns) for turn in turns]
    pieces: dict[int, int] = {}
    for index in origin:
        if index is not None:
            pieces[index] = pieces.get(index, 0) + 1
    split = sum(count - 1 for count in pieces.values())
    deleted = sum(1 for index in range(len(raw_turns)) if index not in pieces)

    # A voice merged into another moves all its lines in one action; a line moved by itself is one each.
    moved_to: dict[str, set[str]] = {}
    for turn, index in zip(turns, origin):
        if index is not None:
            moved_to.setdefault(raw_turns[index]["speaker"], set()).add(turn["speaker"])
    merged = {was for was, now in moved_to.items() if was not in speakers and len(now) == 1}
    moved = sum(
        1
        for turn, index in zip(turns, origin)
        if index is not None and raw_turns[index]["speaker"] != turn["speaker"] and raw_turns[index]["speaker"] not in merged
    )

    named = renamed = kept = confirmed = unnamed = 0
    for sid, speaker in speakers.items():
        was = raw_speakers.get(sid, {})
        name, was_name = speaker.get("name"), was.get("name")
        by_app_then = bool(was.get("auto_named")) and bool(was_name)
        if not name:
            unnamed += 1
        elif speaker.get("auto_named"):
            kept += 1  # the app's name (from a voiceprint, the owner's microphone or Teams), left as it is
        elif by_app_then and name == was_name:
            confirmed += 1
        elif by_app_then:
            renamed += 1  # the app's name was wrong
        else:
            named += 1

    ai_kept = [entry for turn in turns for entry in turn.get("corrected_words", [])]
    ai_words = sum(max(len(str(e.get("wrong", "")).split()), len(str(e.get("right", "")).split())) for e in ai_kept)
    changed = words_changed(raw_turns, turns)
    by_hand = max(0, changed - ai_words)
    total_words = len(_words(raw_turns))
    hand_edits = by_hand + moved + split + deleted + len(merged) + named + renamed
    return {
        "minutes": round(max((t["end"] for t in raw_turns), default=0.0) / 60, 1),
        "words": total_words,
        "lines": len(raw_turns),
        "words_changed_by_hand": by_hand,
        "ai_corrections_kept": len(ai_kept),
        "lines_given_to_another_speaker": moved,
        "voices_merged": len(merged),
        "lines_split": split,
        "lines_deleted": deleted,
        "voices": len(speakers),
        "voices_named_by_hand": named,
        "app_names_kept": kept,
        "app_names_confirmed": confirmed,
        "app_names_changed": renamed,
        "voices_left_unnamed": unnamed,
        "hand_edits": hand_edits,
        "hand_edits_per_1000_words": round(1000 * hand_edits / total_words, 1) if total_words else None,
    }


def meeting_folders(place: Path) -> list[Path]:
    if (place / RAW).is_file():
        return [place]
    if (place / MEETINGS_DIR).is_dir():
        place = place / MEETINGS_DIR
    return sorted(folder for folder in place.iterdir() if (folder / RAW).is_file() and (folder / EDITED).is_file()) if place.is_dir() else []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Count the edits a person made to each transcript.")
    parser.add_argument("places", type=Path, nargs="*", help="an app data folder, a meetings folder or one meeting's folder")
    parser.add_argument("--json", action="store_true", help="print the counts as JSON")
    args = parser.parse_args(argv)

    rows = []
    for place in args.places or [app_data_dir()]:
        for folder in meeting_folders(place):
            try:
                raw = json.loads((folder / RAW).read_text(encoding="utf-8"))
                edited = json.loads((folder / EDITED).read_text(encoding="utf-8"))
                rows.append({"meeting": folder.name, **measure(raw, edited)})
            except (OSError, ValueError, KeyError, TypeError) as error:
                rows.append({"meeting": folder.name, "error": type(error).__name__})
    good = [row for row in rows if "error" not in row]
    words = sum(row["words"] for row in good)
    total = {
        "meetings": len(good),
        "words": words,
        **{key: sum(row[key] for row in good) for key in (
            "words_changed_by_hand", "ai_corrections_kept", "lines_given_to_another_speaker", "voices_merged", "lines_split",
            "lines_deleted", "voices", "voices_named_by_hand", "app_names_kept", "app_names_confirmed", "app_names_changed",
            "voices_left_unnamed", "hand_edits",
        )},
    }
    total["hand_edits_per_1000_words"] = round(1000 * total["hand_edits"] / words, 1) if words else None
    if args.json:
        print(json.dumps({"total": total, "meetings": rows}, indent=1))
        return 0
    print(f"{'Meeting':20} {'min':>6} {'words':>6} {'words':>6} {'AI':>4} {'lines':>6} {'split':>5} {'del':>4} {'named':>6} {'wrong':>6} {'per 1,000':>9}")
    print(f"{'':20} {'':>6} {'':>6} {'fixed':>6} {'kept':>4} {'moved':>6} {'':>5} {'':>4} {'by hand':>6} {'names':>6} {'words':>9}")
    for row in rows:
        if "error" in row:
            print(f"{row['meeting']:20} could not be read ({row['error']})")
            continue
        print(
            f"{row['meeting']:20} {row['minutes']:6.1f} {row['words']:6d} {row['words_changed_by_hand']:6d} {row['ai_corrections_kept']:4d} "
            f"{row['lines_given_to_another_speaker']:6d} {row['lines_split']:5d} {row['lines_deleted']:4d} {row['voices_named_by_hand']:6d} "
            f"{row['app_names_changed']:6d} {row['hand_edits_per_1000_words']!s:>9}"
        )
    print(
        f"\n{total['meetings']} meetings, {total['words']} words: {total['hand_edits']} edits by hand "
        f"({total['hand_edits_per_1000_words']} per 1,000 words); {total['ai_corrections_kept']} AI corrections kept; "
        f"of {total['voices']} voices, {total['app_names_kept'] + total['app_names_confirmed']} kept the app's name, "
        f"{total['app_names_changed']} had it changed, {total['voices_named_by_hand']} were named by hand "
        f"and {total['voices_left_unnamed']} have no name."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
