"""The shared library: the meetings, people and voiceprints the server keeps for the computers that share
them (docs/shared-library-design.md).

Everything belongs to one library, and a computer's key reaches only its own (devices.py). The records
are in one SQLite database, library/library.db, which only the server process writes; each meeting's
files are in library/meetings/<the meeting's permanent id>/.

How computers stay in step with it:

- Every row carries the number of the change that last touched it. The numbers only go up, each change
  gets its own, and a computer asks for "everything changed after N" (changes). It is given the rows
  as they are now, not a history.
- Nothing is ever removed from that list. A person, voiceprint or meeting that is deleted stays as a
  row marked deleted, with its name, voice and files gone, so a computer that was switched off for a
  month still learns of it, and can never put the data back: saving to a deleted id is refused (410).
- Within a library no two people have the same name or the same email, as on each computer
  (app/store/db.py). A computer that offers a second one is told who has it, and decides whether they
  are the same person.
- A file is replaced only by a computer that has seen the version it replaces (accept_file).
- Each library has an id of its own, made when it is first used and sent with every list of changes. A
  computer that sees another id, or change numbers lower than it has seen, knows this is not the library
  it was in step with (the server was set up again, or put back from a backup) and starts again.

Forgetting a voice reaches the meetings' files here as it does on a computer (app/store/forget.py).
"""

import base64
import hashlib
import json
import logging
import os
import secrets
import shutil
import sqlite3
import threading
import time
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import numpy as np

from app.job_context import MAX_PEOPLE, MAX_TEXT, MAX_VOICEPRINTS
from app.store import forget
from app.store.db import normal_email
from app.store.ids import MEETING, PERSON_UID, valid_uid
from app.store.paths import EMBEDDINGS_NPZ, MEETING_JSON, TRACK_FILES, TRANSCRIPT_JSON, TRANSCRIPT_RAW_JSON

from .config import Config
from .jobs import JobError

log = logging.getLogger("afterword.server")

LAYOUT = 3
PAGE = 500  # the most rows one answer to "what changed" holds; the computer asks again for the rest

SUMMARY_JSON = "summary.json"  # app/summary.py's name for it, written out so the AI code is not loaded here

# The files kept for a meeting, and what each must be. Nothing else is accepted: exports are made again
# from the transcript on each computer, and live/ is working data from the recording.
SOUND, JSON, VOICES = "sound", "json", "voices"
FILES = {
    **{name: SOUND for name in TRACK_FILES.values()},
    MEETING_JSON: JSON,
    TRANSCRIPT_JSON: JSON,
    TRANSCRIPT_RAW_JSON: JSON,
    SUMMARY_JSON: JSON,
    EMBEDDINGS_NPZ: VOICES,
}

MAX_CLIP_BYTES = 2 * 1024**2  # a voiceprint's clip is about 100 KB (app/store/voice_clips.py)
MAX_VOICES = 10_000  # voices in one meeting's embeddings.npz; a meeting has a few dozen at most
MAX_STAMP = 64  # characters in a time or a mode

_SCHEMA = """
CREATE TABLE state (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
INSERT INTO state (key, value) VALUES ('change', 0);
CREATE TABLE people (
    uid TEXT PRIMARY KEY,
    library TEXT NOT NULL,
    name TEXT,
    name_key TEXT,
    email TEXT,
    deleted INTEGER NOT NULL DEFAULT 0,
    change INTEGER NOT NULL
);
CREATE TABLE voiceprints (
    uid TEXT PRIMARY KEY,
    library TEXT NOT NULL,
    person TEXT,
    embedding BLOB,
    track_type TEXT,
    meeting TEXT,
    created_at TEXT,
    clip BLOB,
    deleted INTEGER NOT NULL DEFAULT 0,
    change INTEGER NOT NULL
);
CREATE TABLE meetings (
    uid TEXT PRIMARY KEY,
    library TEXT NOT NULL,
    started_at TEXT,
    mode TEXT,
    device TEXT,
    deleted INTEGER NOT NULL DEFAULT 0,
    change INTEGER NOT NULL
);
CREATE TABLE files (
    meeting TEXT NOT NULL,
    name TEXT NOT NULL,
    library TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    version INTEGER NOT NULL,
    change INTEGER NOT NULL,
    PRIMARY KEY (meeting, name)
);
CREATE INDEX people_change ON people (library, change);
CREATE INDEX voiceprints_change ON voiceprints (library, change);
CREATE INDEX voiceprints_person ON voiceprints (person);
CREATE INDEX meetings_change ON meetings (library, change);
CREATE INDEX files_change ON files (library, change);
"""

# How a library.db of an earlier layout is brought up to date, as app/store/db.py does for app.db.
_UPGRADES = [
    # 2: whether a deleted voiceprint was forgotten (its voice taken out of the meeting it was learned from) or
    # only dropped to make room for a newer one; and each library's own id.
    """
ALTER TABLE voiceprints ADD COLUMN forgotten INTEGER NOT NULL DEFAULT 1;
CREATE TABLE libraries (name TEXT PRIMARY KEY, id TEXT NOT NULL);
""",
    # 3: when each file arrived, and whether a meeting's sound was deleted after the days it is kept for
    # (Config.keep_sound_days), its transcript kept.
    """
ALTER TABLE files ADD COLUMN accepted REAL;
ALTER TABLE files ADD COLUMN removed INTEGER NOT NULL DEFAULT 0;
""",
]

_TABLES = ("people", "voiceprints", "meetings", "files")


class LibraryError(JobError):
    """A request the library cannot take; `status` is the HTTP status, and `extra` goes in the answer beside
    the message: who already has a name, or which version of a file the server holds."""

    def __init__(self, message: str, status: int = 409, **extra):
        super().__init__(message, status)
        self.extra = extra


def _text(value, what: str, limit: int = MAX_TEXT, optional: bool = True) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise LibraryError(f"{what} must be text of at most {limit} characters.", 400)
    return value


def _digest(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as file:
        while chunk := file.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _replace(partial: Path, path: Path) -> None:
    """Put an uploaded file in place. On Windows the old one cannot be replaced for the moment something
    is reading it (a download, an antivirus scan), so it is tried a few times."""
    for attempt in range(5):
        try:
            os.replace(partial, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.1 * (attempt + 1))


def _timestamp(text) -> float | None:
    """A meeting's start, as written by the computer that recorded it, in seconds; None when it cannot be read."""
    try:
        return datetime.fromisoformat(text).timestamp() if isinstance(text, str) else None
    except ValueError:
        return None


def _modified(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _speakers_of(folder: Path, person: str) -> set[str]:
    """The ids of the speakers in a kept transcript who are this person. A transcript sent to the library
    carries each named speaker's permanent id (ids.PERSON_UID)."""
    try:
        data = json.loads((folder / TRANSCRIPT_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    speakers = data.get("speakers") if isinstance(data, dict) else None
    return {
        speaker["id"]
        for speaker in speakers or []
        if isinstance(speaker, dict) and speaker.get(PERSON_UID) == person and isinstance(speaker.get("id"), str)
    }


class Library:
    def __init__(self, config: Config):
        self.config = config
        self._meetings_dir = config.library_dir / "meetings"
        self._meetings_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()  # one change at a time, so the change numbers are saved in order
        self._db = sqlite3.connect(str(config.library_dir / "library.db"), check_same_thread=False, timeout=10.0)
        # Deleted rows are overwritten, not just marked free, so a forgotten voiceprint cannot be read back.
        self._db.execute("PRAGMA secure_delete = ON")
        layout = self._db.execute("PRAGMA user_version").fetchone()[0]
        if layout > LAYOUT:
            self._db.close()
            raise RuntimeError(f"The library in {config.library_dir} was saved by a newer version of the server.")
        if layout == 0:
            self._db.executescript(f"BEGIN;\n{_SCHEMA}\nPRAGMA user_version = 1;\nCOMMIT;")
            layout = 1
        for number in range(layout, LAYOUT):
            self._db.executescript(f"BEGIN;\n{_UPGRADES[number - 1]}\nPRAGMA user_version = {number + 1};\nCOMMIT;")
        # The newest change in each library, for a computer waiting to hear of one (latest).
        self._latest: dict[str, int] = {}
        for table in _TABLES:
            for library, change in self._db.execute(f"SELECT library, MAX(change) FROM {table} GROUP BY library"):
                self._latest[library] = max(self._latest.get(library, 0), change)
        self._tidy()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _tidy(self) -> None:
        """What a stop part way left behind: uploads never finished, and the folder of a meeting that was
        deleted while one of its files was in use."""
        kept = {uid for (uid,) in self._db.execute("SELECT uid FROM meetings WHERE deleted = 0")}
        for folder in self._meetings_dir.iterdir():
            if folder.name not in kept:
                shutil.rmtree(folder, ignore_errors=True)
                continue
            for partial in folder.glob("*.partial*"):
                partial.unlink(missing_ok=True)

    def _folder(self, meeting: str) -> Path:
        return self._meetings_dir / meeting

    @contextmanager
    def _write(self, library: str):
        """One change to a library: all of it is saved, or none. Gives the function that numbers each row
        changed. A computer waiting for changes is only told once they are saved."""
        with self._lock:
            numbers: list[int] = []

            def number() -> int:
                self._db.execute("UPDATE state SET value = value + 1 WHERE key = 'change'")
                numbers.append(self._db.execute("SELECT value FROM state WHERE key = 'change'").fetchone()[0])
                return numbers[-1]

            with self._db:
                yield number
            if numbers:
                self._latest[library] = numbers[-1]

    def library_id(self, library: str) -> str:
        """The library's own id, made the first time it is asked for."""
        with self._lock:
            row = self._db.execute("SELECT id FROM libraries WHERE name = ?", (library,)).fetchone()
            if row is None:
                with self._db:
                    self._db.execute("INSERT INTO libraries (name, id) VALUES (?, ?)", (library, "l_" + secrets.token_hex(16)))
                row = self._db.execute("SELECT id FROM libraries WHERE name = ?", (library,)).fetchone()
            return row[0]

    def latest(self, library: str) -> int:
        """The number of the newest change in a library; 0 when it holds nothing."""
        return self._latest.get(library, 0)

    # What changed

    def changes(self, library: str, after: int, limit: int = PAGE) -> dict:
        """Every row of a library changed after change `after`, as it is now, oldest change first; at most
        `limit` of them, with "more" when there are others to ask for, from "next".

        A row may come before one it points to: a voiceprint before its person, when the person was
        renamed later. So a computer takes the whole list before it acts on it."""
        limit = min(max(1, limit), PAGE)
        with self._lock:
            rows: list[tuple[int, str, dict]] = []
            for uid, name, email, deleted, change in self._db.execute(
                "SELECT uid, name, email, deleted, change FROM people WHERE library = ? AND change > ? ORDER BY change LIMIT ?",
                (library, after, limit + 1),
            ):
                rows.append((change, "people", {"uid": uid, "name": name, "email": email, "deleted": bool(deleted), "change": change}))
            for row in self._db.execute(
                "SELECT uid, person, embedding, track_type, meeting, created_at, clip IS NOT NULL, deleted, change, forgotten "
                "FROM voiceprints WHERE library = ? AND change > ? ORDER BY change LIMIT ?",
                (library, after, limit + 1),
            ):
                rows.append((row[8], "voiceprints", self._voiceprint(row)))
            for uid, started_at, mode, device, deleted, change in self._db.execute(
                "SELECT uid, started_at, mode, device, deleted, change FROM meetings WHERE library = ? AND change > ? ORDER BY change LIMIT ?",
                (library, after, limit + 1),
            ):
                item = {"uid": uid, "started_at": started_at, "mode": mode, "device": device, "deleted": bool(deleted), "change": change}
                rows.append((change, "meetings", item))
            for meeting, name, sha256, size, version, change, removed in self._db.execute(
                "SELECT meeting, name, sha256, size, version, change, removed FROM files WHERE library = ? AND change > ? "
                "ORDER BY change LIMIT ?",
                (library, after, limit + 1),
            ):
                item = {"meeting": meeting, "name": name, "sha256": sha256, "size": size, "version": version, "change": change}
                if removed:
                    item["removed"] = True  # the sound is no longer kept (keep_sound_days)
                rows.append((change, "files", item))
            newest = self._db.execute("SELECT value FROM state WHERE key = 'change'").fetchone()[0]
        rows.sort(key=lambda row: row[0])
        more = len(rows) > limit
        rows = rows[:limit]
        answer: dict = {"people": [], "voiceprints": [], "meetings": [], "files": []}
        for _, kind, item in rows:
            answer[kind].append(item)
        # With nothing left to ask for, the computer has seen everything up to the newest change anywhere.
        answer["next"] = rows[-1][0] if more else max(after, newest)
        answer["more"] = more
        answer["newest"] = newest  # lower than a computer has seen: the library was put back from a backup
        answer["library"] = self.library_id(library)
        return answer

    @staticmethod
    def _voiceprint(row) -> dict:
        uid, person, embedding, track_type, meeting, created_at, has_clip, deleted, change, forgotten = row
        return {
            "uid": uid,
            "person": person,
            "embedding": base64.b64encode(embedding).decode("ascii") if embedding is not None else None,
            "track_type": track_type,
            "meeting": meeting,
            "created_at": created_at,
            "has_clip": bool(has_clip),
            "deleted": bool(deleted),
            "change": change,
            # Of a deleted one: its voice was also taken out of the meeting it was learned from.
            "forgotten": bool(deleted and forgotten),
        }

    def _row(self, table: str, library: str, uid: str, what: str, columns: str = "deleted"):
        """A row's `columns` when the id is this library's; None when nobody has the id. An id another
        library has is refused: it is never shown, changed or taken over."""
        row = self._db.execute(f"SELECT library, {columns} FROM {table} WHERE uid = ?", (uid,)).fetchone()
        if row is None:
            return None
        if row[0] != library:
            raise LibraryError(f"That id cannot be used for {what}.", 409)
        return row[1:]

    def _existing(self, table: str, library: str, uid: str, what: str, columns: str = "deleted"):
        """As _row, for something that must be there: unknown here and in another library are both "no such"."""
        row = self._db.execute(f"SELECT library, {columns} FROM {table} WHERE uid = ?", (uid,)).fetchone()
        if row is None or row[0] != library:
            raise LibraryError(f"No such {what}.", 404)
        return row[1:]

    # People

    def put_person(self, library: str, uid: str, name, email) -> dict:
        """Add a person, or change their name or email: the later change wins. Refused (409) with who has
        it, as "existing", when someone else in the library has the email or the name."""
        name = (_text(name, "A person's name", optional=False) or "").strip()
        if not name:
            raise LibraryError("A person needs a name.", 400)
        email = normal_email(_text(email, "A person's email"))
        with self._write(library) as number:
            row = self._row("people", library, uid, "a person", "deleted, name, email")
            if row is not None and row[0]:
                raise LibraryError("This person was forgotten on another computer.", 410)
            for clash, column, value in (("email", "email", email), ("name", "name_key", name.casefold())):
                other = value and self._db.execute(
                    f"SELECT uid FROM people WHERE library = ? AND deleted = 0 AND uid != ? AND {column} = ?", (library, uid, value)
                ).fetchone()
                if other:
                    raise LibraryError(f"Someone else in the library already has this {clash}.", 409, clash=clash, existing=other[0])
            if row is None:
                count = self._db.execute("SELECT COUNT(*) FROM people WHERE library = ? AND deleted = 0", (library,)).fetchone()[0]
                if count >= MAX_PEOPLE:
                    raise LibraryError("The library holds as many people as it can.", 409)
                self._db.execute(
                    "INSERT INTO people (uid, library, name, name_key, email, change) VALUES (?, ?, ?, ?, ?, ?)",
                    (uid, library, name, name.casefold(), email, number()),
                )
            elif (row[1], row[2]) != (name, email):
                self._db.execute(
                    "UPDATE people SET name = ?, name_key = ?, email = ?, change = ? WHERE uid = ?",
                    (name, name.casefold(), email, number(), uid),
                )
            uid, name, email, change = self._db.execute("SELECT uid, name, email, change FROM people WHERE uid = ?", (uid,)).fetchone()
        return {"uid": uid, "name": name, "email": email, "deleted": False, "change": change}

    def forget_person(self, library: str, uid: str) -> None:
        """Forget a person everywhere: their name, email and voiceprints go, and their voice goes from every
        kept meeting's embeddings.npz. Transcripts keep their names and lines, as on a computer."""
        with self._write(library) as number:
            (deleted,) = self._existing("people", library, uid, "person")
            if deleted:
                return
            blobs = self._db.execute("SELECT embedding FROM voiceprints WHERE library = ? AND person = ? AND deleted = 0", (library, uid)).fetchall()
            prints = [np.frombuffer(blob, dtype=np.float32) for (blob,) in blobs]
            meetings = self._db.execute("SELECT meeting FROM files WHERE library = ? AND name = ?", (library, EMBEDDINGS_NPZ)).fetchall()
            for (meeting,) in meetings:
                speakers = _speakers_of(self._folder(meeting), uid)
                if not speakers and not prints:
                    continue

                def theirs(name: str, value: np.ndarray, speakers=speakers) -> bool:
                    if name in speakers:
                        return True
                    value = np.asarray(value, dtype=np.float32)
                    return any(np.array_equal(value, vector) for vector in prints)

                self._drop_voices(library, meeting, theirs, number)
            for (voice,) in self._db.execute("SELECT uid FROM voiceprints WHERE library = ? AND person = ? AND deleted = 0", (library, uid)).fetchall():
                self._forget_voiceprint(voice, number)
            self._db.execute("UPDATE people SET name = NULL, name_key = NULL, email = NULL, deleted = 1, change = ? WHERE uid = ?", (number(), uid))
        log.info("library %s: person %s forgotten, with %d voiceprints", library, uid, len(prints))

    # Voiceprints

    def put_voiceprint(self, library: str, uid: str, person: str, embedding: np.ndarray, track_type, meeting, created_at, clip) -> dict:
        """Add a voiceprint, move one to the right person, or give one its clip. The voice itself never
        changes. Refused (409) with the one already there, as "existing", when the library has this same
        voice under another id: two computers named the same speaker of the same meeting."""
        track_type = _text(track_type, "A voiceprint's source")
        created_at = _text(created_at, "A voiceprint's time", MAX_STAMP)
        if meeting is not None and not valid_uid(MEETING, meeting):
            raise LibraryError("A voiceprint's meeting must be a meeting's id.", 400)
        if clip is not None and (len(clip) > MAX_CLIP_BYTES or clip[:4] != b"fLaC"):
            raise LibraryError("A voiceprint's clip must be a short FLAC recording.", 400)
        blob = np.asarray(embedding, dtype="<f4").tobytes()
        with self._write(library) as number:
            row = self._row("voiceprints", library, uid, "a voiceprint", "deleted, embedding, person, track_type, meeting, clip IS NOT NULL")
            if row is not None and row[0]:
                raise LibraryError("This voiceprint was deleted on another computer.", 410)
            owner = self._db.execute("SELECT deleted FROM people WHERE uid = ? AND library = ?", (person, library)).fetchone()
            if owner is None:
                raise LibraryError("This voiceprint's person is not in the library.", 409, clash="person")
            if owner[0]:
                raise LibraryError("This person's voice was forgotten on another computer.", 410)
            if row is None:
                same = self._db.execute(
                    "SELECT uid FROM voiceprints WHERE library = ? AND deleted = 0 AND embedding = ?", (library, blob)
                ).fetchone()
                if same:
                    raise LibraryError("This voiceprint is already in the library.", 409, clash="voiceprint", existing=same[0])
                other = self._db.execute(
                    "SELECT 1 FROM voiceprints WHERE library = ? AND deleted = 0 AND LENGTH(embedding) != ? LIMIT 1", (library, len(blob))
                ).fetchone()
                if other:
                    raise LibraryError("This voiceprint was made by a different voice model from the library's.", 400)
                count = self._db.execute("SELECT COUNT(*) FROM voiceprints WHERE library = ? AND deleted = 0", (library,)).fetchone()[0]
                if count >= MAX_VOICEPRINTS:
                    raise LibraryError("The library holds as many voiceprints as it can.", 409)
                self._db.execute(
                    "INSERT INTO voiceprints (uid, library, person, embedding, track_type, meeting, created_at, clip, change) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (uid, library, person, blob, track_type, meeting, created_at, clip, number()),
                )
            else:
                if bytes(row[1]) != blob:
                    raise LibraryError("A voiceprint's voice cannot be changed. Delete it and add another.", 409)
                if (row[2], row[3], row[4]) != (person, track_type, meeting) or (clip is not None and not row[5]):
                    self._db.execute(
                        "UPDATE voiceprints SET person = ?, track_type = ?, meeting = ?, clip = COALESCE(clip, ?), change = ? WHERE uid = ?",
                        (person, track_type, meeting, clip, number(), uid),
                    )
            saved = self._db.execute(
                "SELECT uid, person, embedding, track_type, meeting, created_at, clip IS NOT NULL, deleted, change, forgotten "
                "FROM voiceprints WHERE uid = ?",
                (uid,),
            ).fetchone()
        return self._voiceprint(saved)

    def voice_clip(self, library: str, uid: str) -> bytes:
        """The few seconds of speech kept with a voiceprint, for the People page to play."""
        with self._lock:
            deleted, clip = self._existing("voiceprints", library, uid, "voiceprint", "deleted, clip")
        if deleted or clip is None:
            raise LibraryError("This voiceprint has no clip.", 404)
        return bytes(clip)

    def delete_voiceprint(self, library: str, uid: str, forget: bool = True) -> None:
        """Delete one voiceprint, and the same voice in the files of the meeting it was learned from.
        With `forget` false only the voiceprint goes: a person keeps ten, and this one made room for a newer."""
        with self._write(library) as number:
            deleted, blob, meeting = self._existing("voiceprints", library, uid, "voiceprint", "deleted, embedding, meeting")
            if deleted:
                return
            if forget and meeting is not None:
                voice = np.frombuffer(blob, dtype=np.float32)
                self._drop_voices(library, meeting, lambda _, value: np.array_equal(np.asarray(value, dtype=np.float32), voice), number)
            self._forget_voiceprint(uid, number, forgotten=forget)
        log.info("library %s: voiceprint %s deleted", library, uid)

    def _forget_voiceprint(self, uid: str, number, forgotten: bool = True) -> None:
        self._db.execute(
            "UPDATE voiceprints SET person = NULL, embedding = NULL, track_type = NULL, meeting = NULL, created_at = NULL, "
            "clip = NULL, deleted = 1, forgotten = ?, change = ? WHERE uid = ?",
            (int(forgotten), number(), uid),
        )

    def _drop_voices(self, library: str, meeting: str, unwanted, number) -> None:
        """Take the voices `unwanted(speaker id, voiceprint)` picks out of embeddings.npz in one of this
        library's kept meetings. The file is then a new version, which the computers fetch."""
        row = self._db.execute(
            "SELECT 1 FROM files WHERE library = ? AND meeting = ? AND name = ?", (library, meeting, EMBEDDINGS_NPZ)
        ).fetchone()
        if row is None or not forget.drop_embeddings(self._folder(meeting), unwanted):
            return
        sha256, size = _digest(self._folder(meeting) / EMBEDDINGS_NPZ)
        self._db.execute(
            "UPDATE files SET sha256 = ?, size = ?, version = version + 1, change = ? WHERE meeting = ? AND name = ?",
            (sha256, size, number(), meeting, EMBEDDINGS_NPZ),
        )

    # Meetings

    def put_meeting(self, library: str, uid: str, started_at, mode, device: str) -> dict:
        """Add a meeting, so its files can be sent, or change when it started or its mode. `device` is the
        name of the computer that adds it: the one that recorded it."""
        started_at = _text(started_at, "A meeting's start", MAX_STAMP)
        mode = _text(mode, "A meeting's mode", MAX_STAMP)
        with self._write(library) as number:
            row = self._row("meetings", library, uid, "a meeting", "deleted, started_at, mode")
            if row is not None and row[0]:
                raise LibraryError("This meeting was deleted on another computer.", 410)
            if row is None:
                self._db.execute(
                    "INSERT INTO meetings (uid, library, started_at, mode, device, change) VALUES (?, ?, ?, ?, ?, ?)",
                    (uid, library, started_at, mode, device, number()),
                )
            elif (row[1], row[2]) != (started_at, mode):
                self._db.execute("UPDATE meetings SET started_at = ?, mode = ?, change = ? WHERE uid = ?", (started_at, mode, number(), uid))
            started_at, mode, device, change = self._db.execute(
                "SELECT started_at, mode, device, change FROM meetings WHERE uid = ?", (uid,)
            ).fetchone()
        return {"uid": uid, "started_at": started_at, "mode": mode, "device": device, "deleted": False, "change": change}

    def file_tracks(self, library: str, uid: str, started_at, mode, device: str, folder: Path) -> int:
        """File the tracks of a meeting just processed for a laptop that shares its meetings, moved from the
        job's folder (the job is done with them), so the laptop need not send them again. Returns how many.

        A meeting deleted on another computer meanwhile, or an id this library cannot take, files nothing."""
        try:
            self.put_meeting(library, uid, started_at, mode, device)
        except LibraryError as error:
            log.info("library %s: meeting %s not filed: %s", library, uid, error)
            return 0
        filed = 0
        for name in TRACK_FILES.values():
            source = folder / name
            if not source.is_file():
                continue
            try:
                partial = self.partial_file(library, uid, name)
                shutil.move(str(source), str(partial))
                sha256, size = _digest(partial)
                with self._lock:
                    held = self._db.execute("SELECT version FROM files WHERE meeting = ? AND name = ?", (uid, name)).fetchone()
                self.accept_file(library, uid, name, partial, sha256, size, held[0] if held else 0)
                filed += 1
            except LibraryError as error:
                log.info("library %s: meeting %s %s not filed: %s", library, uid, name, error)
        log.info("library %s: meeting %s filed from its job, %d tracks", library, uid, filed)
        return filed

    def drop_old_sound(self, now: float | None = None) -> int:
        """Delete the sound of each kept meeting older than Config.keep_sound_days, keeping its transcript, summary
        and voices. The computers learn of it as a new version of the track, marked removed. Returns how many
        tracks went. With keep_sound_days 0 (the default), nothing goes."""
        days = self.config.keep_sound_days
        if days <= 0:
            return 0
        cutoff = (now if now is not None else time.time()) - days * 86_400
        with self._lock:
            rows = self._db.execute(
                "SELECT f.library, f.meeting, f.name, m.started_at, f.accepted FROM files f JOIN meetings m ON m.uid = f.meeting "
                f"WHERE f.removed = 0 AND f.name IN ({', '.join('?' for _ in TRACK_FILES)})",
                tuple(TRACK_FILES.values()),
            ).fetchall()
        dropped = 0
        for library, meeting, name, started_at, accepted in rows:
            when = _timestamp(started_at)
            if when is None:
                when = accepted if accepted is not None else _modified(self._folder(meeting) / name)
            if when is None or when >= cutoff:
                continue
            with self._write(library) as number:
                self._db.execute(
                    "UPDATE files SET removed = 1, sha256 = '', size = 0, version = version + 1, change = ? "
                    "WHERE meeting = ? AND name = ? AND removed = 0",
                    (number(), meeting, name),
                )
            (self._folder(meeting) / name).unlink(missing_ok=True)
            dropped += 1
        if dropped:
            log.info("library: the sound of meetings older than %g days deleted, %d tracks", days, dropped)
        return dropped

    def delete_meeting(self, library: str, uid: str, forget_voices: bool = False) -> None:
        """Delete a meeting and its files everywhere. The voiceprints learned from it are deleted too when
        `forget_voices`; otherwise they are kept, no longer tied to it, as on a computer."""
        with self._write(library) as number:
            (deleted,) = self._existing("meetings", library, uid, "meeting")
            if deleted:
                return
            for (voice,) in self._db.execute("SELECT uid FROM voiceprints WHERE library = ? AND meeting = ? AND deleted = 0", (library, uid)).fetchall():
                if forget_voices:
                    self._forget_voiceprint(voice, number)
                else:
                    self._db.execute("UPDATE voiceprints SET meeting = NULL, change = ? WHERE uid = ?", (number(), voice))
            self._db.execute("DELETE FROM files WHERE meeting = ?", (uid,))
            self._db.execute(
                "UPDATE meetings SET started_at = NULL, mode = NULL, device = NULL, deleted = 1, change = ? WHERE uid = ?", (number(), uid)
            )
        with self._lock:
            shutil.rmtree(self._folder(uid), ignore_errors=True)  # anything still in use goes when the server next starts
        log.info("library %s: meeting %s deleted", library, uid)

    # A meeting's files

    def _kept_meeting(self, library: str, meeting: str) -> None:
        (deleted,) = self._existing("meetings", library, meeting, "meeting")
        if deleted:
            raise LibraryError("This meeting was deleted on another computer.", 410)

    def partial_file(self, library: str, meeting: str, name: str) -> Path:
        """Where to write an upload of one of a meeting's files until it is known to have arrived whole."""
        if name not in FILES:
            raise LibraryError(f"The file must be one of {', '.join(sorted(FILES))}.", 404)
        with self._lock:
            self._kept_meeting(library, meeting)
            self._folder(meeting).mkdir(exist_ok=True)
        # A name of its own for each upload, so two uploads of the same file at once cannot mix.
        return self._folder(meeting) / f"{name}.{secrets.token_hex(4)}.partial"

    def _check_content(self, name: str, partial: Path, size: int) -> None:
        kind = FILES[name]
        if size > (self.config.max_track_bytes if kind == SOUND else self.config.max_file_bytes):
            raise LibraryError("The file is larger than the server accepts.", 413)
        with open(partial, "rb") as file:
            if kind == SOUND:
                if file.read(4) != b"fLaC":
                    raise LibraryError("A recording must be a FLAC file.", 400)
            elif kind == VOICES:
                # Forgetting a voice opens this file here (forget.py), so it is checked now: a zip of arrays
                # that open to no more than a file may hold, however small it was made to travel.
                try:
                    with zipfile.ZipFile(file) as archive:
                        entries = archive.infolist()
                except zipfile.BadZipFile:
                    raise LibraryError(f"{name} is not the file a meeting's voices are kept in.", 400) from None
                if len(entries) > MAX_VOICES or sum(entry.file_size for entry in entries) > self.config.max_file_bytes:
                    raise LibraryError("The file is larger than the server accepts.", 413)
            else:
                try:
                    data = json.loads(file.read().decode("utf-8"))
                except ValueError:  # not UTF-8, or not JSON
                    data = None
                if not isinstance(data, dict):
                    raise LibraryError(f"{name} must be a JSON object.", 400)

    def accept_file(self, library: str, meeting: str, name: str, partial: Path, sha256: str, size: int, replaces: int) -> dict:
        """Put an uploaded file in place as the meeting's next version of it.

        `replaces` is the version the computer last saw, 0 for none. If the server holds another, the
        upload is refused (409, with the "version" held): another computer changed the file first. The same
        bytes the server already holds are accepted and change nothing, so an upload can be sent again
        after a dropped connection."""
        try:
            if not partial.is_file():  # the meeting was deleted while this was sent, and its folder with it
                self._kept_meeting(library, meeting)
                raise LibraryError("This meeting was deleted on another computer.", 410)
            self._check_content(name, partial, size)
            with self._write(library) as number:
                self._kept_meeting(library, meeting)  # it may have been deleted while this was sent
                held = self._db.execute("SELECT sha256, version, removed FROM files WHERE meeting = ? AND name = ?", (meeting, name)).fetchone()
                if held is not None and held[2]:
                    raise LibraryError("The server no longer keeps this meeting's recording.", 409, clash="removed", version=held[1])
                if held is None or held[0] != sha256:
                    if (held[1] if held else 0) != replaces:
                        raise LibraryError(
                            "Another computer changed this file first.", 409, clash="version", version=held[1] if held else 0
                        )
                    _replace(partial, self._folder(meeting) / name)
                    self._db.execute(
                        "INSERT INTO files (meeting, name, library, sha256, size, version, change, accepted) VALUES (?, ?, ?, ?, ?, 1, ?, ?) "
                        "ON CONFLICT(meeting, name) DO UPDATE SET sha256 = excluded.sha256, size = excluded.size, "
                        "version = version + 1, change = excluded.change, accepted = excluded.accepted",
                        (meeting, name, library, sha256, size, number(), time.time()),
                    )
                return self._file(meeting, name)
        finally:
            partial.unlink(missing_ok=True)

    def _file(self, meeting: str, name: str) -> dict:
        sha256, size, version, change = self._db.execute(
            "SELECT sha256, size, version, change FROM files WHERE meeting = ? AND name = ?", (meeting, name)
        ).fetchone()
        return {"meeting": meeting, "name": name, "sha256": sha256, "size": size, "version": version, "change": change}

    def file(self, library: str, meeting: str, name: str) -> tuple[Path, dict]:
        """One of a meeting's files, to send: where it is, and its entry as in the list of changes."""
        with self._lock:
            self._kept_meeting(library, meeting)
            held = self._db.execute("SELECT removed FROM files WHERE meeting = ? AND name = ?", (meeting, name)).fetchone()
            if held is None:
                raise LibraryError("This meeting has no such file.", 404)
            if held[0]:
                raise LibraryError("The server no longer keeps this meeting's recording.", 404)
            return self._folder(meeting) / name, self._file(meeting, name)


def sizes(config: Config) -> dict[str, dict[str, int]]:
    """For the command line: what each library holds: people, voiceprints, meetings, and the bytes of the
    meetings' files. Only reads, so it can be asked while the server runs."""
    path = config.library_dir / "library.db"
    found: dict[str, dict[str, int]] = {}
    if not path.is_file():
        return found
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=10.0)
    try:
        for table in ("people", "voiceprints", "meetings"):
            for library, count in connection.execute(f"SELECT library, COUNT(*) FROM {table} WHERE deleted = 0 GROUP BY library"):
                found.setdefault(library, {})[table] = count
        for library, size in connection.execute("SELECT library, SUM(size) FROM files GROUP BY library"):
            found.setdefault(library, {})["bytes"] = size
        sound = tuple(TRACK_FILES.values())
        for library, size in connection.execute(
            f"SELECT library, SUM(size) FROM files WHERE name IN ({', '.join('?' for _ in sound)}) GROUP BY library", sound
        ):
            found.setdefault(library, {})["sound_bytes"] = size
    finally:
        connection.close()
    return found
