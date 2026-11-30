"""Plain-text export: one line per turn, `[hh:mm:ss] Name: words` (F9)."""

from pathlib import Path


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


def export_lines(transcript: dict) -> list[tuple[str, str]]:
    """One (label, words) pair per turn, shared by every export so they always match."""
    names = display_names(transcript)
    return [(f"[{hhmmss(t['start'])}] {names[t['speaker']]}:", t["text"]) for t in transcript["turns"]]


def render_txt(transcript: dict) -> str:
    return "".join(f"{label} {words}\n" for label, words in export_lines(transcript))


def write_txt(transcript: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_txt(transcript), encoding="utf-8")
