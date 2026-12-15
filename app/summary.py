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
computer. The prompt is the user's to change; DEFAULT_PROMPT is used until they do, and Reset
puts it back.

Nothing here touches the database or Qt, so the request can run on a background thread:
callers read the settings first and pass in what is needed.
"""

import hashlib
import json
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


@dataclass(frozen=True)
class Summary:
    text: str
    model: str
    made_at: str  # local time, ISO 8601
    transcript_sha: str  # of the text that was summarised, to tell when the transcript has changed since
    own_prompt: bool  # made with the user's own prompt rather than the default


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
        return Summary(**{name: data[name] for name in Summary.__dataclass_fields__})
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


def new_summary(text: str, answer: str, own_prompt: bool, model: str) -> Summary:
    return Summary(answer, model, datetime.now().astimezone().isoformat(timespec="seconds"), text_sha(text), own_prompt)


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
