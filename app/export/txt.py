"""Plain-text export: a short heading, then one line per turn, `[hh:mm:ss] Name: words` (F9)."""

from datetime import datetime
from pathlib import Path

from app.store.paths import meeting_folder_time

TITLE = "Meeting transcript"


def voice_numbers(transcript: dict) -> dict[str, int]:
    """The number each voice without a name goes by: 2 for "Speaker 2".

    A voice keeps the number stored on it ("number"; MeetingTranscript stores them when a transcript is
    opened), so naming another voice or deleting lines never renumbers the rest. A voice with no number yet
    is numbered after the highest one given: in the order the voices first speak, then those with no lines.
    """
    speakers = transcript["speakers"]
    numbers = {s["id"]: int(s["number"]) for s in speakers if s.get("number")}
    last = max(numbers.values(), default=0)
    named = {s["id"] for s in speakers if s.get("name")}
    order = list(dict.fromkeys(turn["speaker"] for turn in transcript["turns"]))
    order += [s["id"] for s in speakers if s["id"] not in order]
    for sid in order:
        if sid not in numbers and sid not in named:
            last += 1
            numbers[sid] = last
    return numbers


def display_names(transcript: dict) -> dict[str, str]:
    """Map the id of each speaker with lines to the name shown to the user, in the order they first speak.

    Speakers without a name are "Speaker 1", "Speaker 2", ..., each by its own number (voice_numbers).
    """
    names = {s["id"]: s.get("name") for s in transcript["speakers"]}
    numbers = voice_numbers(transcript)
    result: dict[str, str] = {}
    for turn in transcript["turns"]:
        sid = turn["speaker"]
        if sid not in result:
            result[sid] = names.get(sid) or f"Speaker {numbers[sid]}"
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
            return meeting_folder_time(Path(folder).name)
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
