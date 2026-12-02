"""Plain-text export: a short heading, then one line per turn, `[hh:mm:ss] Name: words` (F9)."""

from datetime import datetime
from pathlib import Path

TITLE = "Meeting transcript"


def display_names(transcript: dict) -> dict[str, str]:
    """Map each speaker id to the name shown to the user.

    Speakers without a name become "Speaker 1", "Speaker 2", ... in the order
    they first speak.
    """
    names = {s["id"]: s.get("name") for s in transcript["speakers"]}
    unnamed = 0
    result: dict[str, str] = {}
    for turn in transcript["turns"]:
        sid = turn["speaker"]
        if sid in result:
            continue
        if names.get(sid):
            result[sid] = names[sid]
        else:
            unnamed += 1
            result[sid] = f"Speaker {unnamed}"
    return result


def hhmmss(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def length_words(seconds: float) -> str:
    """A meeting's length in words: "28 minutes", "1 hour 5 minutes"."""
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under a minute"
    if minutes < 60:
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    hours, rest = divmod(minutes, 60)
    text = f"{hours} hour{'' if hours == 1 else 's'}"
    return text + (f" {rest} minute{'' if rest == 1 else 's'}" if rest else "")


def started_at(meeting: dict, folder: Path | None = None) -> datetime | None:
    """When the meeting started: from meeting.json, or else from its folder's name, which is its start."""
    try:
        return datetime.fromisoformat(meeting.get("started_at"))
    except (TypeError, ValueError):
        pass
    if folder is not None:
        try:
            return datetime.strptime(Path(folder).name, "%Y-%m-%d_%H%M%S")
        except ValueError:
            pass
    return None


def header_lines(meeting: dict, transcript: dict, folder: Path | None = None) -> list[str]:
    """The heading over an export: a title, when the meeting was, how long it lasted and who spoke.

    The length is the recording's, or else runs to the last thing said (a recording
    cut short by a crash has no length written down). A line that is not known is left out.
    """
    lines = [TITLE]
    started = started_at(meeting, folder)
    if started:
        lines.append(f"Date: {started:%A} {started.day} {started:%B %Y}, {started:%H:%M}")
    try:
        seconds = float(meeting.get("duration") or 0)
    except (TypeError, ValueError):
        seconds = 0.0
    seconds = seconds or max((turn["end"] for turn in transcript["turns"]), default=0.0)
    if seconds:
        lines.append(f"Length: {length_words(seconds)}")
    speakers = list(dict.fromkeys(display_names(transcript).values()))  # in the order they first spoke, each once
    if speakers:
        lines.append(f"Speakers: {', '.join(speakers)}")
    return lines


def export_lines(transcript: dict) -> list[tuple[str, str]]:
    """One (label, words) pair per turn, shared by every export so they always match."""
    names = display_names(transcript)
    return [(f"[{hhmmss(t['start'])}] {names[t['speaker']]}:", t["text"]) for t in transcript["turns"]]


def render_txt(transcript: dict, header: list[str] | tuple[str, ...] = ()) -> str:
    """The transcript's lines, under the heading lines and a blank line when there is a heading."""
    top = "".join(f"{line}\n" for line in header) + ("\n" if header else "")
    return top + "".join(f"{label} {words}\n" for label, words in export_lines(transcript))


def write_txt(transcript: dict, path: Path, header: list[str] | tuple[str, ...] = ()) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_txt(transcript, header), encoding="utf-8")
