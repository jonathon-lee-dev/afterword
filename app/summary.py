"""A summary of a meeting's transcript, written by the AI service chosen under Settings (app/ai.py).

Off until the user switches the AI service on under Settings. Then:

- the Summary button on a transcript sends the transcript's text, as it is now with the
  user's corrections, with the user's prompt, and keeps the answer in the meeting's folder
  (summary.json);
- with "automatically" also on (the default), each meeting that finishes processing is
  marked as waiting (a summary.pending file in its folder) and summarised as soon as the
  computer is online. app/ui/ai_service.py watches the connection.

Only the transcript's text is sent: the heading (date, length, who spoke), the meeting's
subject and attendees if known, and the lines. Recordings and voiceprints never leave the
computer. The prompt is the user's to change; until they do, the app picks one of its own to suit
the meeting (meeting_kind): draft minutes for a formal meeting of a board or committee, a
two-person layout for a one-to-one, and DEFAULT_PROMPT for everything else. For a meeting of 45
minutes or more it adds a request to leave no decision or task out (EVERY_ITEM). Reset puts that back.

Nothing here touches the database or Qt, so the request can run on a background thread:
callers read the settings first and pass in what is needed.
"""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from app import ai
from app.store.files import write_json
from app.store.paths import TRANSCRIPT_JSON

SummaryError = ai.AIError  # the name the summary code has always used

# Settings (the settings table). The first two cover the word corrections too (app/corrections.py).
ENABLED_SETTING = "summary_enabled"  # "1": the AI service is switched on
AUTO_SETTING = "summary_auto"  # "1" (the default): new transcripts are summarised (and checked) once the computer is online
PROMPT_SETTING = "summary_prompt"  # the user's own prompt; empty or missing means DEFAULT_PROMPT

# Files in each meeting's folder.
SUMMARY_JSON = "summary.json"
PENDING_FILE = "summary.pending"

DEFAULT_PROMPT = """\
Summarise this meeting for the people who attended and for anyone who missed it.

The transcript was made automatically by speech recognition, so some words and names may be \
wrong, and a voice that was not identified is labelled "Speaker 1", "Speaker 2" and so on. \
Where something is unclear, say so rather than guessing.

Write the summary in Australian English, under these headings:

## Overview
Two to four sentences: what the meeting was about and what came of it.

## Key points
The main topics discussed, as short bullet points, with who raised them where that is clear.

## Decisions
Each decision that was made. If none were made, write "No decisions were recorded."

## Action items
Each task as a bullet point: what is to be done, who will do it, and by when if a date was \
mentioned. Write "not stated" for a missing person or date. If there are none, write \
"No action items were recorded."

## Open questions
Questions or issues left unresolved, if any.

Keep it concise and factual. Use only what is in the transcript: add no information, opinions \
or advice of your own, and leave out small talk."""


# The kinds of meeting the app has a prompt of its own for (meeting_kind).
GENERAL, ONE_TO_ONE, FORMAL = "general", "one-to-one", "formal"

_UNSURE = """\
The transcript was made automatically by speech recognition, so some words and names may be \
wrong, and a voice that was not identified is labelled "Speaker 1", "Speaker 2" and so on. \
Where something is unclear, say so rather than guessing."""

_ONLY_THE_TRANSCRIPT = """\
Use only what is in the transcript: add no information, opinions or advice of your own, and leave out small talk."""

ONE_TO_ONE_PROMPT = f"""\
Summarise this conversation between two people, for the two of them.

{_UNSURE}

Write the summary in Australian English, under these headings:

## Overview
Two or three sentences: what the conversation was about and where it ended up.

## What was discussed
The main topics, as short bullet points, with each person's view where the two differed.

## Agreed
What the two agreed or decided. If nothing was, write "Nothing was agreed."

## Actions
Each task as a bullet point under the name of the person who will do it: what is to be done, and \
by when if a date was mentioned. Write "not stated" for a missing date. If there are none, write \
"No actions were recorded."

## To follow up
Questions left open, and anything either person said they would come back to, if any.

Keep it concise and factual. {_ONLY_THE_TRANSCRIPT} Where feedback or a concern was raised, report \
it plainly, in the speaker's own terms, and do not judge it."""

FORMAL_PROMPT = f"""\
Draft the minutes of this meeting, for the person who will write them up and for anyone who missed it.

{_UNSURE}

Write the draft in Australian English, under these headings:

## Meeting
What body met and when, who chaired, who was present and who sent apologies, as far as the \
transcript shows. Write "not stated" for anything it does not show.

## Matters discussed
Each item in the order it was taken, under a short heading of its own: what was reported or \
discussed, and the main points made, with who made them where that is clear.

## Motions and decisions
Each motion or decision as a bullet point: its wording as near as the transcript gives it, who \
moved and who seconded it, and the outcome (carried, lost or deferred), with the votes or the names \
of those against or abstaining if they were stated, an informal show of hands or tally included. \
Write "not stated" for a mover, seconder or outcome the transcript does not give; never write that no \
votes were taken or counted unless the transcript shows that. If there were none, write "No motions or \
decisions were recorded."

## Action items
Each task as a bullet point: what is to be done, who will do it, and by when if a date was \
mentioned. Write "not stated" for a missing person or date. If there are none, write \
"No action items were recorded."

## Held over
Items deferred, questions left unresolved, and the date of the next meeting if one was set.

Keep it concise and factual: record what was reported and decided, not every remark. \
{_ONLY_THE_TRANSCRIPT} This is a draft for the minute-taker to check, not the official record."""

# A long meeting's summary is asked for every decision and task. With the prompts above alone, summaries of
# the hour-long test meeting left out 8-11 of them each time, and of its first 15-45 minutes 1-4 (benchmarks,
# 16 Dec 2026). Asking for all of them brought the hour down to 1-3 and 45 minutes from 3 to 1-2, but did
# nothing at 30 minutes, and made the summaries 20-45% longer: so it is asked of meetings of 45 minutes or more.
LONG_MEETING_MINUTES = 45
# Each layout's headings for decisions and for tasks, which the request for all of them names.
_DECISIONS_AND_TASKS = {
    GENERAL: ("Decisions", "Action items"),
    FORMAL: ("Motions and decisions", "Action items"),
    ONE_TO_ONE: ("Agreed", "Actions"),
}
EVERY_ITEM = """\
This was a long meeting, and in a long meeting small decisions and tasks are easily missed. Under \
"{decisions}" and "{tasks}", go through the transcript from start to finish and leave none out, however \
small: a proposal the others agreed to ("agreed", "that works", "that stays the same") is a decision, and \
"I'll tell them", "I'll pass that on" and "please thank her for me" are tasks."""

# How a summary made with one of the app's own prompts is described where it is shown.
LAID_OUT = {ONE_TO_ONE: "laid out for a conversation between two people", FORMAL: "laid out as draft minutes"}

# What tells a formal meeting: a subject naming the body, or the words such meetings are run with. Each
# pattern is one sign; FORMAL_SIGNS of them, in a meeting with no telling subject, make it formal.
_FORMAL_SUBJECT = re.compile(r"\b(board|committee|council|trustees?|directors'?|agm|annual general|general meeting)\b", re.IGNORECASE)
_FORMAL_SIGNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bi (would like to |will |so )?move (that|a motion)\b|\bmove that\b|\bmoved by\b|\bmotion\b",
        r"\bi('ll| will)? second\b|\bseconded\b|\bseconder\b",
        r"\ball (those )?in favou?r\b|\b(any|those) against\b|\babstain|\bmotion (is |was )?carried\b|\bcarried unanimously\b",
        r"\bapolog(y|ies) (from|received)\b|\bany apologies\b|\bapologies (have been|were) received\b",
        r"\bminutes of the (previous|last)\b|\b(previous|last) (meeting's )?minutes\b|\bconfirm the minutes\b",
        r"\bquorum\b",
        r"\b(general|other|any other) business\b|\bbusiness arising\b|\bmatters arising\b",
        r"\bconflicts? of interest\b|\bdeclarations? of interest\b",
        r"\b(treasurer|chair|president|secretary)('s|s)? report\b",
        r"\bdeclare the meeting\b|\bmeeting (is |was )?(now )?(open|opened|closed)\b",
    )
]
FORMAL_SIGNS = 3
# A conversation between two people: two voices hold nearly all the words, and neither is a bystander.
TWO_VOICES_SHARE = 0.97
SECOND_VOICE_SHARE = 0.1
MIN_WORDS = 50  # shorter than this, there is too little to tell by


@dataclass(frozen=True)
class Summary:
    text: str
    model: str
    made_at: str  # local time, ISO 8601
    transcript_sha: str  # of the text that was summarised, to tell when the transcript has changed since
    own_prompt: bool  # made with the user's own prompt rather than one of the app's
    kind: str = ""  # which of the app's prompts it was made with (GENERAL, ONE_TO_ONE, FORMAL); "" before there were several


# ---------------------------------------------------------------- settings


def is_on(db) -> bool:
    return db.get_setting(ENABLED_SETTING, "0") == "1"


def is_automatic(db) -> bool:
    return is_on(db) and db.get_setting(AUTO_SETTING, "1") == "1"


def ready(db, data_dir: Path) -> bool:
    """Switched on, with a service set up to send to."""
    return is_on(db) and ai.configured(db, data_dir)


def prompt(db) -> str:
    """The prompt to send: the user's own, or the default."""
    return (db.get_setting(PROMPT_SETTING, "") or "").strip() or DEFAULT_PROMPT


def has_own_prompt(db) -> bool:
    return prompt(db) != DEFAULT_PROMPT


def meeting_kind(transcript) -> str:
    """Which of the app's prompts suits this meeting, told from the meeting itself: FORMAL for a board or
    committee meeting (its subject says so, or it was run with motions, seconders, apologies and the like),
    ONE_TO_ONE when two voices hold nearly all the words, GENERAL otherwise."""
    meeting = transcript.meeting or {}
    subject = ((meeting.get("calendar") or {}).get("subject") or "").strip()
    if _FORMAL_SUBJECT.search(subject):
        return FORMAL
    spoken: dict[str, int] = {}
    said = []
    for turn in transcript.turns:
        spoken[turn["speaker"]] = spoken.get(turn["speaker"], 0) + len(turn["text"].split())
        said.append(turn["text"])
    words = sum(spoken.values())
    if words < MIN_WORDS:
        return GENERAL
    everything = " ".join(said)
    if sum(1 for sign in _FORMAL_SIGNS if sign.search(everything)) >= FORMAL_SIGNS:
        return FORMAL
    most = sorted(spoken.values(), reverse=True)
    if len(most) >= 2 and sum(most[:2]) >= TWO_VOICES_SHARE * words and most[1] >= SECOND_VOICE_SHARE * words:
        return ONE_TO_ONE
    return GENERAL


def prompt_for(db, transcript) -> tuple[str, str]:
    """The prompt to send for this meeting, and the kind of meeting it is for: the user's own prompt for
    every meeting (kind ""), or else the app's prompt for the kind of meeting this is."""
    if has_own_prompt(db):
        return prompt(db), ""  # the user's own, word for word, however long the meeting
    return app_prompt(transcript)


def minutes_long(transcript) -> float:
    """How long the meeting ran, in minutes, as far as its lines show."""
    return max((float(turn.get("end") or 0.0) for turn in transcript.turns), default=0.0) / 60


def app_prompt(transcript, long_from: float = LONG_MEETING_MINUTES) -> tuple[str, str]:
    """The app's own prompt for this meeting, and the kind of meeting it is for: the layout for its kind
    (meeting_kind), asking for every decision and task when it ran `long_from` minutes or more."""
    kind = meeting_kind(transcript)
    text = {ONE_TO_ONE: ONE_TO_ONE_PROMPT, FORMAL: FORMAL_PROMPT}.get(kind, DEFAULT_PROMPT)
    if minutes_long(transcript) >= long_from:
        decisions, tasks = _DECISIONS_AND_TASKS[kind]
        text += "\n\n" + EVERY_ITEM.format(decisions=decisions, tasks=tasks)
    return text, kind


def how_made(summary: "Summary") -> str:
    """The end of the sentence saying who wrote a summary: ", with your own prompt.", ", laid out as draft
    minutes." or just the full stop."""
    if summary.own_prompt:
        return ", with your own prompt."
    return f", {LAID_OUT[summary.kind]}." if summary.kind in LAID_OUT else "."


def set_prompt(db, text: str) -> None:
    """Keep the user's prompt. A blank prompt, or the default itself, is stored as "use the default",
    so a better default in a later version reaches everyone who never changed it."""
    text = text.strip()
    db.set_setting(PROMPT_SETTING, "" if text == DEFAULT_PROMPT.strip() else text)


def reset_prompt(db) -> None:
    db.set_setting(PROMPT_SETTING, "")


# ---------------------------------------------------------------- what is sent


def transcript_text(transcript) -> str:
    """What the model reads: the export's heading and lines, after the meeting's subject and the
    names of the people invited when they are known (they help with names the speech engine got wrong)."""
    meeting = transcript.meeting or {}
    extra = []
    subject = ((meeting.get("calendar") or {}).get("subject") or "").strip()
    if subject:
        extra.append(f"Subject: {subject}")
    attendees = [name for name in meeting.get("attendee_names") or [] if isinstance(name, str) and name.strip()]
    if attendees:
        extra.append(f"Attendees: {', '.join(attendees)}")
    text = transcript.text()
    if extra:
        first, _, rest = text.partition("\n")  # after the title line
        text = "\n".join([first, *extra, rest])
    return text


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content(text: str, prompt_text: str) -> str:
    """The transcript first, then the instructions, as the model makers recommend for a long document."""
    return f"<transcript>\n{text.strip()}\n</transcript>\n\n{prompt_text.strip()}"


def summarise(text: str, prompt_text: str, chosen: ai.Choice, client=None, spent=None, on_text=None) -> str:
    """Ask the chosen service for the summary. `spent` is told the tokens used, and `on_text` the summary so
    far as it is written (ai.complete). Raises SummaryError. Goes online: run it off the window's thread."""
    if not text.strip():
        raise SummaryError("The transcript has no lines to summarise.", final=True)
    answer, cut_off = ai.complete(chosen, content(text, prompt_text), client=client, spent=spent, on_text=on_text)
    if cut_off:
        answer += "\n\n*(The summary was cut off because it reached its length limit.)*"
    return answer


# ---------------------------------------------------------------- saved summaries


def saved(folder: Path) -> Summary | None:
    path = Path(folder) / SUMMARY_JSON
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fields = {name: data[name] for name in Summary.__dataclass_fields__ if name != "kind"}
        return Summary(**fields, kind=str(data.get("kind") or ""))  # a summary saved before there were kinds has none
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save(folder: Path, summary: Summary) -> bool:
    """Keep the summary in the meeting's folder. False when the folder is gone (the meeting was deleted)."""
    folder = Path(folder)
    if not (folder / TRANSCRIPT_JSON).is_file():
        return False
    write_json(folder / SUMMARY_JSON, asdict(summary))
    clear_pending(folder)
    return True


def new_summary(text: str, answer: str, own_prompt: bool, model: str, kind: str = "") -> Summary:
    made_at = datetime.now().astimezone().isoformat(timespec="seconds")
    return Summary(answer, model, made_at, text_sha(text), own_prompt, "" if own_prompt else kind)


def is_stale(summary: Summary, text: str) -> bool:
    """The transcript has changed since the summary was made (a name corrected, say)."""
    return summary.transcript_sha != text_sha(text)


# ---------------------------------------------------------------- meetings waiting for a summary


PENDING_FOR = "For: "  # the line in a waiting marker naming where the work is to go (ai.destination)
PENDING_TRIES = "Tries: "  # the line counting the answers that could not be used (ai.AIError.answered)
MAX_TRIES = 3  # then the work stops waiting: each try sends the whole transcript, on the user's account


def write_marker(path: Path, words: str, destination: str = "") -> None:
    """A file saying a meeting is waiting for the AI service, and which service it was meant for."""
    Path(path).write_text(words + "\n" + (f"{PENDING_FOR}{destination}\n" if destination else ""), encoding="utf-8")


def _marker_line(path: Path, start: str) -> str | None:
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    return next((line[len(start):].strip() for line in lines if line.startswith(start)), None)


def marked_for(path: Path) -> str | None:
    """The service a waiting marker was written for; None when it does not say (written before markers did)."""
    return _marker_line(path, PENDING_FOR)


def tries(path: Path) -> int:
    """How many answers to the work a waiting marker stands for could not be used."""
    count = _marker_line(path, PENDING_TRIES)
    return int(count) if count and count.isdigit() else 0


def count_try(path: Path) -> int:
    """Add one to a waiting marker's tries, and return the new count."""
    path = Path(path)
    count = tries(path) + 1
    try:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith(PENDING_TRIES)]
        path.write_text("\n".join([*lines, f"{PENDING_TRIES}{count}"]) + "\n", encoding="utf-8")
    except OSError:
        pass  # the marker went meanwhile (the meeting was deleted, say)
    return count


def mark_pending(folder: Path, destination: str = "") -> None:
    write_marker(Path(folder) / PENDING_FILE, "Waiting to be summarised when the computer is online.", destination)


def is_pending(folder: Path) -> bool:
    return (Path(folder) / PENDING_FILE).is_file()


def clear_pending(folder: Path) -> None:
    (Path(folder) / PENDING_FILE).unlink(missing_ok=True)


def pending_folders(folders) -> list[str]:
    """Of these meeting folders, the ones waiting for a summary that have a transcript to summarise."""
    return [str(folder) for folder in folders if is_pending(Path(folder)) and (Path(folder) / TRANSCRIPT_JSON).is_file()]
