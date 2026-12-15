"""Forgetting a voice everywhere it is kept, not only in the database.

A voiceprint is biometric data, so deleting a person or their voiceprints on the People page removes
more than the rows in app.db (db.py calls these):

- each meeting's embeddings.npz keeps the voice of every speaker in it. The entries of the person's
  speakers go, so the voice cannot be read from there, and renaming a speaker in an old transcript
  cannot quietly learn it again;
- the live/ folder of such a meeting keeps the voiceprints made while it was recorded. Its voice files
  go (they are worked out again if the meeting is processed again).

Transcripts keep their names and lines, as the People page says; recordings are not touched (deleting
the meeting removes those). A meeting deleted with its voices forgotten loses all of these files first
(forget_meeting), since its folder goes to the Recycle Bin, which would otherwise keep them.
"""

import json
import os
from pathlib import Path

import numpy as np

from .paths import EMBEDDINGS_NPZ, LIVE_DIR, TRANSCRIPT_JSON

LIVE_VOICE_FILES = ("*.prints.npz", "*.speakers.npz")  # in live/: the voiceprints made during the meeting


def speakers_of(folder: Path, person_id: int) -> set[str]:
    """The ids of the speakers in a meeting's transcript who are this person."""
    try:
        data = json.loads((Path(folder) / TRANSCRIPT_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {
        speaker["id"] for speaker in data.get("speakers") or []
        if isinstance(speaker, dict) and speaker.get("person_id") == person_id and "id" in speaker
    }


def drop_embeddings(folder: Path, unwanted) -> int:
    """Rewrite a meeting's embeddings.npz without the entries `unwanted(speaker_id, embedding)` picks.
    Returns how many went. A half-written file never replaces the old one."""
    path = Path(folder) / EMBEDDINGS_NPZ
    if not path.is_file():
        return 0
    try:
        with np.load(path) as saved:
            embeddings = {name: np.asarray(saved[name]) for name in saved.files}
    except (OSError, ValueError):
        return 0
    kept = {name: value for name, value in embeddings.items() if not unwanted(name, value)}
    gone = len(embeddings) - len(kept)
    if gone:
        partial = path.with_name(f"{path.stem}.partial.npz")
        try:
            with open(partial, "wb") as file:
                np.savez(file, **kept)
            os.replace(partial, path)
        finally:
            partial.unlink(missing_ok=True)
    return gone


def drop_live_voices(folder: Path) -> None:
    live = Path(folder) / LIVE_DIR
    for pattern in LIVE_VOICE_FILES:
        for path in live.glob(pattern):
            path.unlink(missing_ok=True)


def forget_person(folders, person_id: int, prints=()) -> None:
    """Remove a person's voice from the files of every meeting they spoke in.

    `prints` are the person's saved voiceprints, read before they were deleted. A speaker named as the
    person and then merged into another of theirs (transcript.py) is no longer in the transcript, but
    their voice is still in embeddings.npz, as the voiceprint saved when they were named: it goes too."""
    prints = [np.asarray(vector, dtype=np.float32) for vector in prints]

    def theirs(speakers: set[str]):
        def unwanted(name: str, value: np.ndarray) -> bool:
            if name in speakers:
                return True
            value = np.asarray(value, dtype=np.float32)
            return any(np.array_equal(value, vector) for vector in prints)

        return unwanted

    for folder in folders:
        speakers = speakers_of(folder, person_id)
        if not speakers and not prints:
            continue
        if drop_embeddings(folder, theirs(speakers)) or speakers:
            drop_live_voices(folder)


def forget_meeting(folder: Path) -> None:
    """Remove every voice from a meeting's files, before the folder goes to the Recycle Bin with its
    voiceprints forgotten: the bin would otherwise still hold them."""
    drop_embeddings(folder, lambda _, __: True)
    drop_live_voices(folder)


def forget_print(folder: Path, embedding: np.ndarray) -> None:
    """Remove one voiceprint from the files of the meeting it was learned from."""
    embedding = np.asarray(embedding, dtype=np.float32)
    if drop_embeddings(folder, lambda _, value: np.array_equal(np.asarray(value, np.float32), embedding)):
        drop_live_voices(folder)
