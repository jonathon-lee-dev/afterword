"""The app's SQLite database: people, voiceprints, meetings, vocabulary, settings (plan.md section 11).

The app writes it; the pipeline only reads it. Voiceprints identify people and
never leave this file.
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .ids import MEETING, PERSON, VOICEPRINT, valid_uid

# A person keeps this many voiceprints. The same voice sounds different through
# a laptop microphone, a table microphone and Teams, so several are kept and
# the best one is matched; the oldest goes when the limit is passed.
MAX_VOICEPRINTS_PER_PERSON = 10

# Where a voiceprint came from, kept in its track_type. One learned from a meeting carries the
# track it was heard on ("mic" or "system"); one made on the People page carries one of these.
FROM_SAMPLE = "sample"  # the person read a passage to the microphone
FROM_FILE = "file"  # made from a sound file the user chose

# The highest id a person has ever had, so a deleted person's id is never given to someone new:
# transcripts already made still carry it.
_LAST_PERSON_ID = "last_person_id"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    is_owner INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS voiceprints (
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    embedding BLOB NOT NULL,
    track_type TEXT,
    meeting_id INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY,
    folder TEXT NOT NULL UNIQUE,
    started_at TEXT,
    mode TEXT,
    status TEXT
);
CREATE TABLE IF NOT EXISTS vocabulary (
    id INTEGER PRIMARY KEY,
    wrong TEXT NOT NULL,
    right TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Each version of the app must open a database that an older version wrote, because an update
# keeps the data folder. So _SCHEMA above is layout 1 and is never edited. A change to the layout
# goes at the end of this list as the SQL that upgrades the layout before it, for example
# "ALTER TABLE meetings ADD COLUMN title TEXT;", and never changes once released. The database
# records its layout number (SQLite's user_version), and opening it runs whichever upgrades it
# has not had yet, after saving a copy of it.
_UPGRADES: list[str] = [
    # 2: a person's work email, from a Microsoft 365 calendar invite (graph_calendar.py). It tells two people
    # with the same first name apart, and lets the pipeline compare a voice with the invited people first.
    "ALTER TABLE people ADD COLUMN email TEXT;",
    # 3: a few seconds of the speech a voiceprint was made from (voice_clips.py), so the People page can play it.
    "ALTER TABLE voiceprints ADD COLUMN clip BLOB;",
    # 4: a permanent id for each person, voiceprint and meeting (ids.py), the same on every computer it is
    # later copied to. The rows already there are given one, and a row saved without one gets one as it is
    # saved, whoever saves it.
    "".join(
        f"""
ALTER TABLE {table} ADD COLUMN uid TEXT;
UPDATE {table} SET uid = '{kind}_' || lower(hex(randomblob(16)));
CREATE UNIQUE INDEX {table}_uid ON {table} (uid);
CREATE TRIGGER {table}_uid_new AFTER INSERT ON {table} WHEN NEW.uid IS NULL
BEGIN
    UPDATE {table} SET uid = '{kind}_' || lower(hex(randomblob(16))) WHERE id = NEW.id;
END;
"""
        for table, kind in (("people", PERSON), ("voiceprints", VOICEPRINT), ("meetings", MEETING))
    ),
]
LAYOUT = 1 + len(_UPGRADES)


class NewerDatabaseError(RuntimeError):
    """The database was written by a newer version of Afterword, which this one would damage."""


@dataclass(frozen=True)
class Person:
    id: int
    name: str
    is_owner: bool
    email: str | None = None  # lower case; None until a calendar invite or the user gives it
    uid: str | None = None  # their permanent id (ids.py), the same on every computer


@dataclass(frozen=True)
class Voiceprint:
    id: int
    person_id: int
    name: str
    embedding: np.ndarray
    track_type: str | None
    email: str | None = None  # the person's
    uid: str | None = None  # the voiceprint's permanent id (ids.py)


@dataclass(frozen=True)
class SavedVoice:
    """One of a person's voiceprints, as the People page lists it."""

    id: int
    source: str | None  # "mic" or "system" (learned from a meeting), FROM_SAMPLE or FROM_FILE
    created_at: str
    meeting_started_at: str | None  # None when it was not learned from a meeting, or the meeting was deleted
    has_clip: bool = False  # whether a stretch of the speech it was made from is kept, to play back
    meeting_folder: str | None = None  # the meeting it was learned from, while that is still in the list


@dataclass(frozen=True)
class Meeting:
    id: int
    folder: str
    started_at: str | None
    mode: str | None
    status: str | None
    # Its permanent id (ids.py). The folder's name is not one: two computers can start a meeting in the same second.
    uid: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normal_email(email: str | None) -> str | None:
    """An email address as it is stored and compared: trimmed and lower case, or None when blank."""
    email = (email or "").strip().lower()
    return email or None


_PERSON = "SELECT id, name, is_owner, email, uid FROM people"


def _person(row) -> "Person | None":
    return Person(row[0], row[1], bool(row[2]), row[3], row[4]) if row else None


COPY_DAYS = 30  # how long the copy saved before an upgrade is kept (see _upgrade)
# How long a connection waits for another process to finish writing before it gives up (SQLite's busy timeout).
# The rollback journal is kept, not WAL: the copies, backups and deletions of app.db know nothing of -wal files.
BUSY_SECONDS = 10.0
_WIPED = "deleted_data_wiped"  # set once the space left by data deleted before secure_delete was on is cleared


class Database:
    def __init__(self, path: Path):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), timeout=BUSY_SECONDS)
        # The app, the pipeline and the live worker each have the database open. One that finds another
        # writing waits for it, rather than failing at once with "database is locked".
        self._db.execute(f"PRAGMA busy_timeout = {int(BUSY_SECONDS * 1000)}")
        self._db.execute("PRAGMA foreign_keys = ON")
        # Deleted rows are overwritten, not just marked free, so a forgotten voiceprint cannot be read back
        # from the file.
        self._db.execute("PRAGMA secure_delete = ON")
        try:
            self._upgrade(self._path)
        except BaseException:
            self._db.close()
            raise
        self._drop_copies(older_than_days=COPY_DAYS)
        self._wipe_old_deletions()

    def _copies(self) -> list[Path]:
        return sorted(self._path.parent.glob(f"{self._path.stem}-layout-*{self._path.suffix}"))

    def _drop_copies(self, older_than_days: float = 0) -> None:
        """Remove the copies saved before upgrades: once they are old enough that the upgrade plainly worked,
        and at once when a voice is forgotten, since they still hold every voiceprint."""
        cutoff = datetime.now().timestamp() - older_than_days * 86_400
        for copy in self._copies():
            try:
                if copy.stat().st_mtime <= cutoff:
                    copy.unlink()
            except OSError:
                pass  # in use or already gone: tried again next time

    def _wipe_old_deletions(self) -> None:
        """Clear, once, the space that data deleted before secure_delete was switched on still sits in."""
        if self.get_setting(_WIPED) is not None:
            return
        try:
            self._db.execute("VACUUM")
        except sqlite3.Error:
            return  # another process has the database open: done another time
        self.set_setting(_WIPED, _now())

    def _meeting_folders(self, meeting_id: int | None = None) -> list[Path]:
        if meeting_id is None:
            rows = self._db.execute("SELECT folder FROM meetings")
        else:
            rows = self._db.execute("SELECT folder FROM meetings WHERE id = ?", (meeting_id,))
        return [Path(folder) for (folder,) in rows]

    def _person_prints(self, person_id: int) -> list[np.ndarray]:
        """A person's saved voiceprints, read before they are deleted so the same voices can go from the meetings' files."""
        rows = self._db.execute("SELECT embedding FROM voiceprints WHERE person_id = ?", (person_id,))
        return [np.frombuffer(blob, dtype=np.float32).copy() for (blob,) in rows]

    def _forget_voice_files(
        self, person_id: int | None = None, voice: tuple[np.ndarray, int | None] | None = None, prints=()
    ) -> None:
        """After voiceprints are deleted: the same voices go from the meetings' files and the upgrade copies (forget.py).
        `prints` are the person's voiceprints as they were before they were deleted."""
        from . import forget

        if person_id is not None:
            forget.forget_person(self._meeting_folders(), person_id, prints)
        if voice is not None and voice[1] is not None:
            for folder in self._meeting_folders(voice[1]):
                forget.forget_print(folder, voice[0])
        self._drop_copies()

    def _upgrade(self, path: Path) -> None:
        """Bring the database to this version's layout (see _UPGRADES)."""
        layout = self._db.execute("PRAGMA user_version").fetchone()[0]
        if layout > LAYOUT:
            raise NewerDatabaseError(
                f"The data in {path.parent} was saved by a newer version of Afterword, which this older "
                "version cannot use without damaging it. Install the newer version again."
            )
        new = False
        if layout == 0:  # a new database, or one from before the layout was numbered, which is layout 1
            new = self._db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'people'").fetchone() is None
            self._db.executescript(_SCHEMA + "PRAGMA user_version = 1;")
            layout = 1
        if layout == LAYOUT:
            return
        if new:  # nothing in it yet, so there is nothing to keep a copy of
            for number in range(layout, LAYOUT):
                self._db.executescript(f"BEGIN;\n{_UPGRADES[number - 1]}\nPRAGMA user_version = {number + 1};\nCOMMIT;")
            return
        # A copy first, so the data can be got back if an upgrade goes wrong: app-layout-1.db and so on.
        copy = sqlite3.connect(str(path.with_name(f"{path.stem}-layout-{layout}{path.suffix}")), timeout=BUSY_SECONDS)
        try:
            self._db.backup(copy)
        finally:
            copy.close()
        for number in range(layout, LAYOUT):
            # One upgrade and its new layout number commit together, or not at all.
            try:
                self._db.executescript(f"BEGIN;\n{_UPGRADES[number - 1]}\nPRAGMA user_version = {number + 1};\nCOMMIT;")
            except sqlite3.Error:
                self._db.rollback()
                raise

    def close(self) -> None:
        self._db.close()

    # People

    def people(self) -> list[Person]:
        return [_person(row) for row in self._db.execute(f"{_PERSON} ORDER BY name COLLATE NOCASE")]

    def person(self, person_id: int) -> Person | None:
        return _person(self._db.execute(f"{_PERSON} WHERE id = ?", (person_id,)).fetchone())

    def owner(self) -> Person | None:
        return _person(self._db.execute(f"{_PERSON} WHERE is_owner = 1").fetchone())

    def person_with_email(self, email: str | None) -> Person | None:
        email = normal_email(email)
        return _person(self._db.execute(f"{_PERSON} WHERE email = ?", (email,)).fetchone()) if email else None

    def set_email(self, person_id: int, email: str | None) -> bool:
        """Give a person their email, or clear it with None. False, and nothing changes, when someone else has it."""
        email = normal_email(email)
        other = self.person_with_email(email)
        if other is not None and other.id != person_id:
            return False
        with self._db:
            self._db.execute("UPDATE people SET email = ? WHERE id = ?", (email, person_id))
        return True

    def set_owner(self, name: str) -> Person | None:
        """Name the laptop's owner. Once there is one, their own person is renamed, so their voiceprints stay
        theirs; None, and nothing changes, when someone else already has the name (owner_name_taken).
        Before there is one, an existing person of that name becomes the owner."""
        name = name.strip()
        current = self.owner()
        existing = self.person_named(name)
        if current is not None and existing is not None and existing.id != current.id:
            return None
        with self._db:
            if current:
                self._db.execute("UPDATE people SET name = ? WHERE id = ?", (name, current.id))
            elif existing:
                self._db.execute("UPDATE people SET is_owner = 1 WHERE id = ?", (existing.id,))
            else:
                self._db.execute("INSERT INTO people (id, name, is_owner) VALUES (?, ?, 1)", (self._next_person_id(), name))
        return self.owner()

    def owner_name_taken(self, name: str) -> Person | None:
        """The person other than the owner who already has this name, if there is an owner and someone does."""
        current, existing = self.owner(), self.person_named(name)
        return existing if current is not None and existing is not None and existing.id != current.id else None

    def _next_person_id(self) -> int:
        """An id no person has had before, not even one since deleted."""
        highest = self._db.execute("SELECT COALESCE(MAX(id), 0) FROM people").fetchone()[0]
        return max(highest, int(self.get_setting(_LAST_PERSON_ID, "0"))) + 1

    def person_named(self, name: str) -> Person | None:
        """The person of this name, whatever its case. Compared in Python: SQLite's NOCASE folds only A to Z,
        so "Jürgen" and "JÜRGEN" would be two people."""
        name = name.strip()
        found = [person for person in self.people() if person.name.casefold() == name.casefold()]
        return next((person for person in found if person.name == name), found[0] if found else None)

    def get_or_add_person(self, name: str, email: str | None = None) -> Person:
        """The person of this email, else of this name, else someone new.

        With an email (from a calendar invite) the person who has it is found
        even under another spelling of their name ("Priya" and "Priya Shah"),
        and someone found by name alone is given it if they have none yet.
        """
        email = normal_email(email)
        found = self.person_with_email(email)
        if found:
            return found
        found = self.person_named(name)
        if found:
            if email and found.email is None:
                self.set_email(found.id, email)
                return self.person(found.id)
            return found
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO people (id, name, email) VALUES (?, ?, ?)", (self._next_person_id(), name.strip(), email)
            )
        return self.person(cursor.lastrowid)  # read back, so it carries the permanent id it was just given

    def rename_person(self, person_id: int, name: str) -> bool:
        """Change a person's name. False, and nothing changes, when the name is blank or someone else has it."""
        name = name.strip()
        other = self.person_named(name)
        if not name or (other is not None and other.id != person_id):
            return False
        with self._db:
            self._db.execute("UPDATE people SET name = ? WHERE id = ?", (name, person_id))
        return True

    def delete_person(self, person_id: int) -> int:
        """Remove a person and every voiceprint of theirs. Returns how many voiceprints went with them.

        Transcripts already made keep the name; the id is never used again (see _LAST_PERSON_ID).
        """
        prints = self._person_prints(person_id)
        with self._db:
            last = self._next_person_id() - 1
            self._db.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (_LAST_PERSON_ID, str(last)),
            )
            forgotten = self._db.execute("DELETE FROM voiceprints WHERE person_id = ?", (person_id,)).rowcount
            self._db.execute("DELETE FROM people WHERE id = ?", (person_id,))
        self._forget_voice_files(person_id=person_id, prints=prints)
        return forgotten

    # Voiceprints

    def voiceprints(self) -> list[Voiceprint]:
        rows = self._db.execute(
            "SELECT v.id, v.person_id, p.name, v.embedding, v.track_type, p.email, v.uid "
            "FROM voiceprints v JOIN people p ON p.id = v.person_id ORDER BY v.id"
        )
        return [
            Voiceprint(id, person_id, name, np.frombuffer(blob, dtype=np.float32).copy(), track_type, email, uid)
            for id, person_id, name, blob, track_type, email, uid in rows
        ]

    def voiceprint_counts(self) -> dict[int, int]:
        return dict(self._db.execute("SELECT person_id, COUNT(*) FROM voiceprints GROUP BY person_id"))

    def save_voiceprint(
        self,
        person_id: int,
        embedding: np.ndarray,
        track_type: str | None,
        meeting_id: int | None = None,
        clip: bytes | None = None,
    ) -> None:
        """Save a speaker's voiceprint under a person, with a clip of the speech it came from if there is one.

        If this same voiceprint was saved under someone else (an automatic name
        that turned out wrong), it moves to the right person.
        """
        blob = np.asarray(embedding, dtype=np.float32).tobytes()
        with self._db:
            moved = self._db.execute(
                "UPDATE voiceprints SET person_id = ?, clip = COALESCE(?, clip) WHERE embedding = ? AND meeting_id IS ?",
                (person_id, clip, blob, meeting_id),
            ).rowcount
            if not moved:
                self._db.execute(
                    "INSERT INTO voiceprints (person_id, embedding, track_type, meeting_id, created_at, clip) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (person_id, blob, track_type, meeting_id, _now(), clip),
                )
            self._db.execute(
                "DELETE FROM voiceprints WHERE person_id = ? AND id NOT IN "
                "(SELECT id FROM voiceprints WHERE person_id = ? ORDER BY id DESC LIMIT ?)",
                (person_id, person_id, MAX_VOICEPRINTS_PER_PERSON),
            )

    def delete_voiceprints(self, person_id: int) -> int:
        """Forget a person's voice (plan.md section 10), in the meetings' files too. Returns how many were deleted."""
        prints = self._person_prints(person_id)
        with self._db:
            forgotten = self._db.execute("DELETE FROM voiceprints WHERE person_id = ?", (person_id,)).rowcount
        self._forget_voice_files(person_id=person_id, prints=prints)
        return forgotten

    def person_voices(self, person_id: int) -> list[SavedVoice]:
        """A person's voiceprints with where each came from, newest first."""
        rows = self._db.execute(
            "SELECT v.id, v.track_type, v.created_at, m.started_at, v.clip IS NOT NULL, m.folder FROM voiceprints v "
            "LEFT JOIN meetings m ON m.id = v.meeting_id WHERE v.person_id = ? ORDER BY v.id DESC",
            (person_id,),
        )
        return [SavedVoice(id, source, made, started, bool(clip), folder) for id, source, made, started, clip, folder in rows]

    def voice_clip(self, voiceprint_id: int) -> bytes | None:
        """The stretch of speech kept with a voiceprint (voice_clips.py), or None."""
        row = self._db.execute("SELECT clip FROM voiceprints WHERE id = ?", (voiceprint_id,)).fetchone()
        return bytes(row[0]) if row and row[0] is not None else None

    def set_voice_clip(self, voiceprint_id: int, clip: bytes) -> None:
        with self._db:
            self._db.execute("UPDATE voiceprints SET clip = ? WHERE id = ?", (clip, voiceprint_id))

    def voiceprint_embedding(self, voiceprint_id: int) -> np.ndarray | None:
        row = self._db.execute("SELECT embedding FROM voiceprints WHERE id = ?", (voiceprint_id,)).fetchone()
        return np.frombuffer(row[0], dtype=np.float32).copy() if row else None

    def delete_voiceprint(self, voiceprint_id: int) -> None:
        """Delete one voiceprint, and the same voice in the files of the meeting it was learned from."""
        row = self._db.execute("SELECT embedding, meeting_id FROM voiceprints WHERE id = ?", (voiceprint_id,)).fetchone()
        with self._db:
            self._db.execute("DELETE FROM voiceprints WHERE id = ?", (voiceprint_id,))
        if row is not None:
            self._forget_voice_files(voice=(np.frombuffer(row[0], dtype=np.float32), row[1]))

    # Meetings

    def add_meeting(
        self, folder: Path, started_at: str | None, mode: str | None, status: str, uid: str | None = None
    ) -> int:
        """Put a meeting folder in the list, or bring its row up to date. Returns the meeting's number here.

        `uid` is the permanent id written in its meeting.json (ids.py), so a folder that comes back to the
        list is the same meeting as before. It is used only for a folder not yet in the list, and only when
        no other meeting has it (a copy of a folder carries the original's): otherwise the meeting keeps
        the id it has, or is given a new one."""
        with self._db:
            if not valid_uid(MEETING, uid) or self._db.execute("SELECT 1 FROM meetings WHERE uid = ?", (uid,)).fetchone():
                uid = None
            self._db.execute(
                "INSERT INTO meetings (folder, started_at, mode, status, uid) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(folder) DO UPDATE SET started_at = excluded.started_at, mode = excluded.mode, "
                "status = excluded.status",
                (str(folder), started_at, mode, status, uid),
            )
        return self._db.execute("SELECT id FROM meetings WHERE folder = ?", (str(folder),)).fetchone()[0]

    def set_meeting_status(self, meeting_id: int, status: str) -> None:
        with self._db:
            self._db.execute("UPDATE meetings SET status = ? WHERE id = ?", (status, meeting_id))

    def meetings(self) -> list[Meeting]:
        rows = self._db.execute("SELECT id, folder, started_at, mode, status, uid FROM meetings ORDER BY started_at DESC, id DESC")
        return [Meeting(*row) for row in rows]

    def meeting_voices(self, meeting_id: int) -> list[str]:
        """The names of the people whose voiceprints were saved from this meeting."""
        rows = self._db.execute(
            "SELECT DISTINCT p.name FROM voiceprints v JOIN people p ON p.id = v.person_id "
            "WHERE v.meeting_id = ? ORDER BY p.name COLLATE NOCASE",
            (meeting_id,),
        )
        return [name for (name,) in rows]

    def delete_meeting(self, meeting_id: int, forget_voices: bool = False) -> int:
        """Remove a meeting from the list. Its files are the caller's to remove.

        The voiceprints saved from it are deleted with it when `forget_voices`; otherwise they are
        kept, no longer tied to it, so a later meeting given the same id does not inherit them.
        Returns how many voiceprints were deleted.
        """
        with self._db:
            if forget_voices:
                forgotten = self._db.execute("DELETE FROM voiceprints WHERE meeting_id = ?", (meeting_id,)).rowcount
            else:
                forgotten = 0
                self._db.execute("UPDATE voiceprints SET meeting_id = NULL WHERE meeting_id = ?", (meeting_id,))
            self._db.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))
        if forgotten:
            self._drop_copies()  # they still hold the voices just forgotten
        return forgotten

    # Vocabulary

    def vocabulary(self) -> list[tuple[str, str]]:
        return list(self._db.execute("SELECT wrong, right FROM vocabulary ORDER BY id"))

    def replace_vocabulary(self, pairs: list[tuple[str, str]]) -> None:
        with self._db:
            self._db.execute("DELETE FROM vocabulary")
            self._db.executemany(
                "INSERT INTO vocabulary (wrong, right) VALUES (?, ?)",
                [(wrong.strip(), right.strip()) for wrong, right in pairs if wrong.strip() and right.strip()],
            )

    # Settings

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self._db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
