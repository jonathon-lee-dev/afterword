"""A summary of a meeting's transcript, written by Claude Sonnet through the Anthropic API.

Off until the user switches it on and saves an Anthropic API key under Settings. Then:

- the Summary button on a transcript sends the transcript's text, as it is now with the
  user's corrections, to Claude with the user's prompt, and keeps the answer in the meeting's
  folder (summary.json);
- with "Summarise automatically" also on, each meeting that finishes processing is marked as
  waiting (a summary.pending file in its folder) and summarised as soon as the computer is
  online. app/ui/summaries.py watches the connection.

Only the transcript's text goes to Anthropic: the heading (date, length, who spoke), the
meeting's subject and attendees if known, and the lines. Recordings and voiceprints never
leave the computer. The prompt is the user's to change; DEFAULT_PROMPT is used until they do,
and Reset puts it back.

The API key is kept in an encrypted file in the app's data folder (app/store/protected.py),
never in the database.

Nothing here touches the database or Qt, so the request can run on a background thread:
callers read the settings first and pass in what is needed.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from app.store.paths import TRANSCRIPT_JSON
from app.store.protected import read_private, write_private

MODEL = "claude-sonnet-5-5"
MODEL_NAME = "Claude Sonnet 5.5"
MAX_TOKENS = 16000
# How hard Claude thinks before it writes. A summary is reading and condensing, which "medium"
# does well; it keeps the answer quicker and cheaper than the model's default, "high".
EFFORT = "medium"
TIMEOUT_SECONDS = 300  # a long meeting's summary takes a minute or two; this leaves room

# If Claude Sonnet declines a request for policy reasons (a false alarm on, say, a meeting that
# discusses a cyber-security incident), the API tries the model's standard fallback in the same
# call, instead of returning no summary.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Settings (the settings table)
ENABLED_SETTING = "summary_enabled"  # "1": the Summary button, and summaries at all
AUTO_SETTING = "summary_auto"  # "1": summarise each new transcript once the computer is online
PROMPT_SETTING = "summary_prompt"  # the user's own prompt; empty or missing means DEFAULT_PROMPT

# Files: the key in the app's data folder, the rest in each meeting's folder.
KEY_FILE = "anthropic-key.bin"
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


class SummaryError(Exception):
    """No summary: the message says why, in words for the user.

    `try_later` is True when the cause may pass on its own (no connection, Anthropic busy), so a
    meeting waiting for its summary keeps waiting and is tried again soon. `final` is True when
    asking again would get the same answer (an empty transcript, Claude declining), so it stops
    waiting. Otherwise the user has something to fix, such as the key, and it is tried again the
    next time the app starts, the connection changes or Settings are saved.
    """

    def __init__(self, message: str, try_later: bool = False, final: bool = False):
        super().__init__(message)
        self.try_later = try_later
        self.final = final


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
    return is_on(db) and db.get_setting(AUTO_SETTING, "0") == "1"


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


# ---------------------------------------------------------------- the API key


def load_key(data_dir: Path) -> str | None:
    saved = read_private(Path(data_dir) / KEY_FILE)
    if saved is None:
        return None
    key = saved.decode("utf-8", errors="replace").strip()
    return key or None


def save_key(data_dir: Path, key: str) -> None:
    write_private(Path(data_dir) / KEY_FILE, key.strip().encode("utf-8"))


def forget_key(data_dir: Path) -> None:
    (Path(data_dir) / KEY_FILE).unlink(missing_ok=True)


def has_key(data_dir: Path) -> bool:
    return load_key(data_dir) is not None


def ready(db, data_dir: Path) -> bool:
    """Switched on, with a key to send."""
    return is_on(db) and has_key(data_dir)


# ---------------------------------------------------------------- what is sent


def transcript_text(transcript) -> str:
    """What Claude reads: the export's heading and lines, after the meeting's subject and the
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


def request(text: str, prompt_text: str) -> dict:
    """The Messages API request: the transcript first, then the instructions, as Anthropic
    recommends for a long document."""
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "output_config": {"effort": EFFORT},
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",
        "messages": [
            {
                "role": "user",
                "content": f"<transcript>\n{text.strip()}\n</transcript>\n\n{prompt_text.strip()}",
            }
        ],
    }


def make_client(key: str):
    import anthropic

    # The key is passed in, so a key in the environment or an `ant auth login` on this computer is not used instead.
    return anthropic.Anthropic(api_key=key, timeout=TIMEOUT_SECONDS, max_retries=2)


def _error(error: Exception) -> SummaryError:
    """An SDK error, in words for the user."""
    import anthropic

    if isinstance(error, anthropic.AuthenticationError):
        return SummaryError("Anthropic did not accept the API key. Check it under Settings.")
    if isinstance(error, anthropic.PermissionDeniedError):
        return SummaryError(f"This API key is not allowed to use {MODEL_NAME}. Check the key's workspace in the Claude Console.")
    if isinstance(error, anthropic.NotFoundError):
        return SummaryError(f"{MODEL_NAME} is not available to this API key.")
    if isinstance(error, anthropic.RateLimitError):
        return SummaryError("Anthropic is busy, or the account's usage limit was reached. It will try again later.", try_later=True)
    if isinstance(error, anthropic.BadRequestError):
        # For example "Your credit balance is too low": Anthropic's own words say what to do.
        return SummaryError(f"Anthropic refused the request: {error.message}")
    if isinstance(error, anthropic.APIStatusError):
        return SummaryError(f"Anthropic's service had a problem (error {error.status_code}). It will try again later.", try_later=True)
    if isinstance(error, anthropic.APIConnectionError):  # includes a timeout
        return SummaryError("Could not reach Anthropic. Check the internet connection. It will try again when online.", try_later=True)
    return SummaryError(f"The summary could not be made ({type(error).__name__}: {error}).")


def summarise(text: str, prompt_text: str, key: str, client=None) -> str:
    """Ask Claude for the summary. Raises SummaryError. Goes online; run it off the window's thread."""
    import anthropic

    if not text.strip():
        raise SummaryError("The transcript has no lines to summarise.", final=True)
    if not key:
        raise SummaryError("No Anthropic API key is saved. Add one under Settings.")
    client = client or make_client(key)
    try:
        # Streamed, so a long answer is not cut off by a request timeout.
        with client.beta.messages.stream(**request(text, prompt_text)) as stream:
            message = stream.get_final_message()
    except anthropic.APIError as error:
        raise _error(error) from error
    if message.stop_reason == "refusal":
        raise SummaryError("Claude declined to summarise this transcript.", final=True)
    answer = "".join(block.text for block in message.content if block.type == "text").strip()
    if not answer:
        raise SummaryError("Claude's answer was empty. Try again.", try_later=True)
    if message.stop_reason == "max_tokens":
        answer += "\n\n*(The summary was cut off because it reached its length limit.)*"
    return answer


def check_key(key: str, client=None) -> None:
    """Check that the key works and can use the model, without spending anything. Raises SummaryError."""
    import anthropic

    client = client or make_client(key)
    try:
        client.models.retrieve(MODEL)
    except anthropic.APIConnectionError as error:
        raise SummaryError("Could not reach Anthropic. Check the internet connection, then test again.") from error
    except anthropic.APIError as error:
        raise _error(error) from error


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
    (folder / SUMMARY_JSON).write_text(json.dumps(asdict(summary), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    clear_pending(folder)
    return True


def new_summary(text: str, answer: str, own_prompt: bool) -> Summary:
    return Summary(answer, MODEL, datetime.now().astimezone().isoformat(timespec="seconds"), text_sha(text), own_prompt)


def is_stale(summary: Summary, text: str) -> bool:
    """The transcript has changed since the summary was made (a name corrected, say)."""
    return summary.transcript_sha != text_sha(text)


# ---------------------------------------------------------------- meetings waiting for a summary


def mark_pending(folder: Path) -> None:
    (Path(folder) / PENDING_FILE).write_text("Waiting to be summarised when the computer is online.\n", encoding="utf-8")


def is_pending(folder: Path) -> bool:
    return (Path(folder) / PENDING_FILE).is_file()


def clear_pending(folder: Path) -> None:
    (Path(folder) / PENDING_FILE).unlink(missing_ok=True)


def pending_folders(folders) -> list[str]:
    """Of these meeting folders, the ones waiting for a summary that have a transcript to summarise."""
    return [str(folder) for folder in folders if is_pending(Path(folder)) and (Path(folder) / TRANSCRIPT_JSON).is_file()]
