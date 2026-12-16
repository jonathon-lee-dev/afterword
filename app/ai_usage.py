"""A record of the tokens each request to the AI service used (app/ai.py), for summaries and for word
checks. It is kept in the background only: nothing in the app's windows or transcripts shows it.

One line of JSON per request is added to ai-usage.jsonl in the app's data folder: when, which job
(summary or words), the service and model, the meeting's folder name, the tokens read and
written, as the service counted them, and how many seconds the service took to answer (from
sending the request to the whole answer arriving), to see where the wait goes. When the service names the
tier it answered on (OpenAI: "default" or "fast", which sets the price of each token), that is kept too. A request that failed after the service answered (a refusal,
an answer that could not be read) is still recorded: the service charged for it. Nothing from the
transcript is kept here, and nothing here is sent anywhere.

Nothing here touches the database or Qt: record() runs on the AI service's background thread.
"""

import json
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app import ai

USAGE_FILE = "ai-usage.jsonl"
JOBS = ("summary", "words")

_lock = threading.Lock()  # one line at a time, should two requests ever finish together


@dataclass(frozen=True)
class Total:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def plus(self, input_tokens: int, output_tokens: int) -> "Total":
        return Total(self.requests + 1, self.input_tokens + input_tokens, self.output_tokens + output_tokens)


def record(data_dir: Path, job: str, folder: str, chosen: ai.Choice, usage: ai.Usage, now: datetime | None = None,
           seconds: float | None = None) -> None:
    """Add a request to the record. A record that cannot be written is skipped: the job itself still counts.
    `seconds`: how long the service took to answer; left out of the line when not known."""
    line = {
        "at": (now or datetime.now()).astimezone().isoformat(timespec="seconds"),
        "job": job,
        "service": chosen.service,
        "model": chosen.model,
        "meeting": Path(folder).name,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
    }
    if usage.tier:
        line["tier"] = usage.tier
    if seconds is not None:
        line["seconds"] = round(seconds, 1)
    try:
        with _lock, open(Path(data_dir) / USAGE_FILE, "a", encoding="utf-8") as file:
            file.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass


def entries(data_dir: Path) -> list[dict]:
    """Every request recorded, oldest first. A line that cannot be read (cut short, say) is passed over."""
    try:
        text = (Path(data_dir) / USAGE_FILE).read_text(encoding="utf-8")
    except OSError:
        return []
    found = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
            datetime.fromisoformat(entry["at"])
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(entry, dict) and isinstance(entry.get("input_tokens"), int) and isinstance(entry.get("output_tokens"), int):
            found.append(entry)
    return found


def totals(data_dir: Path, since: datetime | None = None) -> dict[str, Total]:
    """Tokens used by each job, since a time or ever: {"summary": Total, "words": Total}."""
    result = {job: Total() for job in JOBS}
    since = since.astimezone() if since is not None else None  # a time without a zone is taken as local
    for entry in entries(data_dir):
        if since is not None and datetime.fromisoformat(entry["at"]).astimezone() < since:
            continue
        job = entry.get("job")
        if job in result:
            result[job] = result[job].plus(entry["input_tokens"], entry["output_tokens"])
    return result
