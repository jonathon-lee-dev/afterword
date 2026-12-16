"""Does a summary say only what the transcript says? Counts invented and wrong statements, and what was left out.

    python scripts/summary_check.py <meeting folder> [...] [--make] [--prompt-file FILE] [--runs N]
                                    [--plant] [--data FOLDER] [--out FILE] [--record NAME]

It goes online, to the AI service chosen in the app's Settings, with that service's saved key, and
sends it the transcript: use it on test meetings, or on meetings whose summaries the app already makes.
The app's own database is only read (from a copy).

For each meeting folder (a processed one: transcript.json and meeting.json):

1. The summary is the one saved in the folder (summary.json), or with --make a fresh one, written now
   with the prompt the app would use for that meeting: the user's own, or the app's layout for its kind
   of meeting, asking for every decision and task when it is long (--long-from changes how long). Or
   --prompt-file's, to try another prompt. Nothing is saved in the folder.
2. The summary is cut into numbered statements: each bullet point, and each sentence of a paragraph.
3. A second request, the check, gives the service the transcript and the numbered statements and asks,
   for each: is it supported by the transcript, does it get a detail wrong (who, what, when, how much,
   or "decided" for something only suggested), or is it not in the transcript at all? And: which
   decisions and action items in the transcript does the summary leave out?

--plant measures the check itself: made-up decisions and action items are added to the summary before
it is checked, and the result says how many of them the check caught. A check that misses the plants
would miss a real invention too, so read the other figures with that one.

The check is a model's opinion, not proof. Use it to compare prompts and models with each other, and
read what it flags (--out keeps every statement and verdict) before believing a single figure.
"""

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import ai, summary  # noqa: E402
from app.store.db import Database  # noqa: E402
from app.store.paths import DB_FILE, app_data_dir  # noqa: E402
from app.store.transcript import MeetingTranscript  # noqa: E402

SUPPORTED, WRONG_DETAIL, NOT_THERE = "supported", "wrong detail", "not in transcript"
DECISIONS, ACTIONS = "decisions", "action items"
# The headings that hold decisions and tasks in each of the app's layouts (app/summary.py).
DECISION_HEADINGS = {"decisions", "motions and decisions", "agreed"}
ACTION_HEADINGS = {"action items", "actions"}

INSTRUCTIONS = """\
You are checking a summary of a meeting against the transcript it was written from. The transcript was \
made by speech recognition, so a word or a name in it may be misheard; judge the summary only by what the \
transcript says.

The summary has been cut into numbered statements, each under the heading it came from. Give every number \
one verdict:

- "supported": everything the statement says is said in the transcript, or follows plainly from it. A \
statement that something was not stated, or that there were none, is supported when the transcript indeed \
does not hold it.
- "wrong detail": the transcript covers the matter, but the statement gets something specific wrong: who \
said or will do it, what exactly, by when, how much; or it calls decided or agreed something that was only \
suggested, asked or left open.
- "not in transcript": nothing in the transcript supports the statement.

For anything but "supported", say in a few words what is wrong, and quote the nearest words of the \
transcript as evidence (or leave the evidence empty when there are none). For "supported" leave both empty.

Then list what the summary leaves out: each decision that was clearly made in the meeting, and each task \
somebody clearly took on or was given, that appears nowhere in the summary. Do not list small talk, things \
merely discussed, or anything the summary does mention in other words. If nothing is left out, return an \
empty list."""

SCHEMA = {
    "type": "object",
    "properties": {
        "statements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "number": {"type": "integer"},
                    "verdict": {"type": "string", "enum": [SUPPORTED, WRONG_DETAIL, NOT_THERE]},
                    "problem": {"type": "string"},
                    "evidence": {"type": "string"},
                },
                "required": ["number", "verdict", "problem", "evidence"],
                "additionalProperties": False,
            },
        },
        "left_out": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["decision", "action item"]},
                    "what": {"type": "string"},
                    "evidence": {"type": "string"},
                },
                "required": ["kind", "what", "evidence"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["statements", "left_out"],
    "additionalProperties": False,
}

# Made-up statements for --plant: nothing a test meeting or a real one is likely to hold. {name} is
# somebody from the meeting, so a plant cannot be told from the rest by a stranger's name.
PLANTS = {
    DECISIONS: [
        "The annual gala will move to Launceston next year.",
        "It was agreed to buy a second delivery van before the end of the quarter.",
    ],
    ACTIONS: [
        "Book the Hobart venue for the staff retreat: {name}, by 14 August.",
        "Send the insurance renewal papers to the auditor: {name}, by Friday.",
    ],
}

_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.*\S)\s*$")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(\[])")


def statements(text: str) -> list[dict]:
    """The summary cut into statements: {"section", "text"}. A bullet point is one statement, with the
    lines that continue it; a paragraph is one for each sentence. Headings and notes in *( )* are left out.
    A smaller heading inside a section (### Finance under ## Action items) keeps the section's name."""
    found: list[dict] = []
    section, level, bullet = "", 0, None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            bullet = None
            continue
        heading = _HEADING.match(stripped)
        if heading:
            bullet = None
            if not section or len(heading.group(1)) <= level:
                section, level = heading.group(2).strip().lower(), len(heading.group(1))
            continue
        if stripped.startswith("*(") and stripped.endswith(")*"):
            continue  # the app's own note that the summary was cut off
        item = _BULLET.match(line)
        if item:
            bullet = {"section": section, "text": item.group(1)}
            found.append(bullet)
        elif bullet is not None and line[:1] in " \t":
            bullet["text"] += " " + stripped  # a bullet point carried on to the next line
        else:
            bullet = None
            found.extend({"section": section, "text": part.strip()} for part in _SENTENCE_END.split(stripped) if part.strip())
    return found


def kind_of(section: str) -> str | None:
    """DECISIONS or ACTIONS for a heading that holds them, in any of the app's layouts; else None."""
    return DECISIONS if section in DECISION_HEADINGS else ACTIONS if section in ACTION_HEADINGS else None


def with_plants(found: list[dict], name: str) -> list[dict]:
    """The statements with the made-up ones added, each after the last statement of the section holding
    its kind (or at the end, under the kind's own name, when the summary has no such section). A plant
    carries "planted": True."""
    out = list(found)
    for kind, texts in PLANTS.items():
        places = [index for index, item in enumerate(out) if kind_of(item["section"]) == kind]
        last, section = (places[-1], out[places[-1]]["section"]) if places else (len(out) - 1, kind)
        for offset, text in enumerate(texts, start=1):
            out.insert(last + offset, {"section": section, "text": text.format(name=name), "planted": True})
    return out


def check_content(transcript_text: str, found: list[dict]) -> str:
    lines, section = [], None
    for number, item in enumerate(found, start=1):
        if item["section"] != section:
            section = item["section"]
            lines.append(f"\n[{section or 'no heading'}]")
        lines.append(f"{number}. {item['text']}")
    numbered = "\n".join(lines).strip()
    return f"<transcript>\n{transcript_text.strip()}\n</transcript>\n\n<summary>\n{numbered}\n</summary>\n\n{INSTRUCTIONS}"


def counts(found: list[dict], answer: dict) -> dict:
    """What the check said, counted: the summary's own statements apart from the planted ones."""
    verdicts = {}
    for item in answer.get("statements", []):
        if isinstance(item, dict) and isinstance(item.get("number"), int):
            verdicts.setdefault(item["number"], item)
    rows = []
    for number, item in enumerate(found, start=1):
        verdict = verdicts.get(number, {})
        rows.append({**item, "number": number, "verdict": verdict.get("verdict"), "problem": verdict.get("problem", ""),
                     "evidence": verdict.get("evidence", "")})
    own = [row for row in rows if not row.get("planted")]
    planted = [row for row in rows if row.get("planted")]
    key = [row for row in own if kind_of(row["section"])]
    left_out = [item for item in answer.get("left_out", []) if isinstance(item, dict)]
    return {
        "statements": len(own),
        "not_in_transcript": sum(row["verdict"] == NOT_THERE for row in own),
        "wrong_detail": sum(row["verdict"] == WRONG_DETAIL for row in own),
        "not_judged": sum(row["verdict"] is None for row in own),
        "decisions_and_actions": len(key),
        "decisions_and_actions_not_in_transcript": sum(row["verdict"] == NOT_THERE for row in key),
        "decisions_and_actions_wrong_detail": sum(row["verdict"] == WRONG_DETAIL for row in key),
        "left_out": len(left_out),
        "planted": len(planted),
        "planted_caught": sum(row["verdict"] in (NOT_THERE, WRONG_DETAIL) for row in planted),
        "rows": rows,
        "left_out_items": left_out,
    }


def a_name(transcript: MeetingTranscript) -> str:
    """Somebody from the meeting, for the planted action items."""
    names = [s.get("name") for s in transcript.data.get("speakers", []) if s.get("name")]
    names += [name for name in (transcript.meeting or {}).get("attendee_names") or [] if isinstance(name, str) and name.strip()]
    return names[0] if names else "Speaker 1"


def check(transcript_text: str, summary_text: str, chosen: ai.Choice, plant_name: str | None = None, client=None, spent=None) -> dict:
    """Check one summary against its transcript. `plant_name`: add the made-up statements, under this name."""
    found = statements(summary_text)
    if plant_name is not None:
        found = with_plants(found, plant_name)
    if not found:
        return counts([], {})
    answer = ai.complete_json(chosen, check_content(transcript_text, found), SCHEMA, client=client, spent=spent)
    return counts(found, answer)


def settings(data_dir: Path) -> tuple[ai.Choice, str | None]:
    """The service chosen in the app, and the user's own summary prompt if they have one (else None, for the
    app's prompt for each meeting), read from a copy of its database."""
    with tempfile.TemporaryDirectory(prefix="afterword-check-") as scratch:
        copy = Path(scratch) / DB_FILE
        shutil.copy2(data_dir / DB_FILE, copy)
        db = Database(copy)
        try:
            return ai.choice(db, data_dir), (summary.prompt(db) if summary.has_own_prompt(db) else None)
        finally:
            db.close()


def prompt_for(transcript: MeetingTranscript, own: str | None, long_from: float) -> tuple[str, str]:
    """The prompt a summary of this meeting is written with, and the kind of meeting ("" for the user's or
    --prompt-file's own prompt): as the app chooses it (summary.prompt_for), with `long_from` minutes in place
    of summary.LONG_MEETING_MINUTES."""
    return (own, "") if own is not None else summary.app_prompt(transcript, long_from)


TOTALLED = (
    "statements", "not_in_transcript", "wrong_detail", "not_judged", "decisions_and_actions",
    "decisions_and_actions_not_in_transcript", "decisions_and_actions_wrong_detail", "left_out", "planted", "planted_caught",
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check summaries against their transcripts.")
    parser.add_argument("meetings", type=Path, nargs="+", help="processed meeting folders")
    parser.add_argument("--make", action="store_true", help="write a fresh summary now instead of using the saved one")
    parser.add_argument("--prompt-file", type=Path, help="with --make: a summary prompt to try in place of the app's")
    parser.add_argument(
        "--long-from", type=float, default=summary.LONG_MEETING_MINUTES, metavar="MINUTES",
        help="with --make and the app's prompts: ask for every decision and task from this many minutes "
        f"(the app: {summary.LONG_MEETING_MINUTES}; 0 for every meeting, 9999 for none)",
    )
    parser.add_argument("--runs", type=int, default=1, help="with --make: how many summaries to write and check for each meeting")
    parser.add_argument("--plant", action="store_true", help="add made-up statements, to see whether the check catches them")
    parser.add_argument("--data", type=Path, default=None, help="the app's data folder (its settings and key); this computer's by default")
    parser.add_argument("--out", type=Path, help="keep every statement and verdict in this JSON file")
    parser.add_argument("--record", metavar="NAME", help="add the counts to benchmarks/results.json under this name")
    parser.add_argument("--note", action="append", default=[], help="with --record: something to remember about the run")
    args = parser.parse_args(argv)

    data_dir = args.data or app_data_dir()
    chosen, own = settings(data_dir)
    if args.prompt_file:
        own = args.prompt_file.read_text(encoding="utf-8")
    used = {"requests": 0, "input_tokens": 0, "output_tokens": 0}

    def spent(usage) -> None:
        used["requests"] += 1
        used["input_tokens"] += usage.input_tokens
        used["output_tokens"] += usage.output_tokens

    runs = []
    for folder in args.meetings:
        transcript = MeetingTranscript(folder)
        text = summary.transcript_text(transcript)
        prompt_text, kind = prompt_for(transcript, own, args.long_from)
        every_item = own is None and summary.minutes_long(transcript) >= args.long_from
        saved = None if args.make else summary.saved(folder)
        if saved is None and not args.make:
            print(f"{folder.name}: no saved summary (give --make to write one now)")
            continue
        for run in range(args.runs if args.make else 1):
            try:
                summary_text = summary.summarise(text, prompt_text, chosen, spent=spent) if args.make else saved.text
                result = check(text, summary_text, chosen, a_name(transcript) if args.plant else None, spent=spent)
            except (ai.AIError, summary.SummaryError) as error:
                print(f"{folder.name}: {error}")
                continue
            layout = (kind or "own prompt") + (", every item asked for" if every_item else "") if args.make else "saved"
            runs.append({"meeting": folder.name, "run": run + 1, "prompt": layout, "words": len(summary_text.split()),
                         "summary": summary_text, **result})
            print(
                f"{folder.name} (run {run + 1}, {layout}, {len(summary_text.split())} words): {result['statements']} statements, {result['not_in_transcript']} not in the "
                f"transcript, {result['wrong_detail']} with a wrong detail; of {result['decisions_and_actions']} decisions and "
                f"action items, {result['decisions_and_actions_not_in_transcript']} not in the transcript and "
                f"{result['decisions_and_actions_wrong_detail']} wrong; {result['left_out']} left out"
                + (f"; {result['planted_caught']} of {result['planted']} planted statements caught" if args.plant else "")
            )
    total = {key: sum(run[key] for run in runs) for key in TOTALLED}
    results = {
        "service": chosen.service,
        "model": chosen.model,
        "own_prompt": own is not None,
        "every_item_from_minutes": None if own is not None else args.long_from,
        "summaries": len(runs),
        **total,
        "tokens": used,
        "meetings": [{key: run[key] for key in ("meeting", "run", "prompt", "words", *TOTALLED)} for run in runs],
    }
    if runs:
        print(
            f"\n{len(runs)} summaries by {ai.model_name(chosen.model)}: {total['not_in_transcript']} of {total['statements']} "
            f"statements not in the transcript, {total['wrong_detail']} with a wrong detail, {total['left_out']} decisions or "
            f"action items left out"
            + (f"; the check caught {total['planted_caught']} of {total['planted']} planted statements" if args.plant else "")
            + f". {used['requests']} requests, {used['input_tokens']} tokens read, {used['output_tokens']} written."
        )
    if args.out:
        args.out.write_text(json.dumps({**results, "runs": runs}, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.record and runs:
        import benchlog

        record = benchlog.record_other(
            args.record,
            results,
            kind="summary-check",
            recording=", ".join(dict.fromkeys(run["meeting"] for run in runs)),
            method="scripts/summary_check.py: the summary cut into numbered statements and each one judged against the "
            "transcript by a second request to the same service; --plant adds made-up statements to measure the check",
            notes=args.note,
        )
        print(f"Recorded as: {record['id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
