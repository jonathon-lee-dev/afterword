"""Meetings kept in step with the shared library on the processing server (docs/shared-library-design.md,
step 4). Used by app/library_sync.py, in the same passes as people and voiceprints.

Off unless "Share meetings too" is ticked under Settings, Processing server, beside sharing people. Then:

- Each processed meeting on this computer goes to the library: its details, transcript, summary and voices
  first, its two sound tracks after them, one track a pass. A file changed here (a correction, a summary)
  is sent again, as the next version of it.
- Each meeting the library holds comes here, without its sound: a new folder in the meetings folder, made
  whole in a folder of its own first, so a stop part way never leaves half a meeting in the list. Its
  sound is fetched when someone opens it here (LibrarySync.want_sound).
- A file changed elsewhere replaces the one here. If it had also been changed here, and not yet sent, the
  copy here is kept beside it as transcript.conflict-<when>.json, so nothing is lost without a trace.
- A meeting deleted on one computer is deleted on all: on the others its folder is removed for good.

A transcript in the library names each speaker's person by their permanent id (ids.PERSON_UID); here it
also carries this computer's own number for them (person_id), which every computer fills in for itself.

The library's version of each file and the version here are in the database (layout 6); the size and time
of each file here are kept too, so a file is read again only when they change.
"""

import hashlib
import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from app import remote
from app.store.db import Database
from app.store.files import write_text_safely
from app.store.ids import MEETING, PERSON_UID, valid_uid
from app.store.paths import EMBEDDINGS_NPZ, MEETING_JSON, TRACK_FILES, TRANSCRIPT_JSON, TRANSCRIPT_RAW_JSON, new_meeting_folder

log = logging.getLogger("afterword.library")

MEETINGS_SETTING = "library_meetings"  # "1" when this computer's meetings are shared too
INCOMING_DIR = "library-incoming"  # in the data folder: a meeting from the library, until it is whole

SUMMARY_JSON = "summary.json"  # app/summary.py's name for it, written out so the AI code is not loaded here
SOUND = tuple(TRACK_FILES.values())
SMALL = (MEETING_JSON, TRANSCRIPT_JSON, TRANSCRIPT_RAW_JSON, SUMMARY_JSON, EMBEDDINGS_NPZ)
KEPT_ON_CONFLICT = (TRANSCRIPT_JSON, SUMMARY_JSON)  # changed here and elsewhere: the copy here is kept beside
SHARED_STATUS = "done"  # only a processed meeting is shared; one being recorded or processed waits
TRACKS_PER_PASS = 1
MAX_SOUND = 2 * 1024**3


def _stat(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def shareable(db: Database) -> list:
    """The meetings here that go to the library: processed, with a transcript."""
    return [
        meeting
        for meeting in db.meetings()
        if meeting.uid and meeting.status == SHARED_STATUS and (Path(meeting.folder) / TRANSCRIPT_JSON).is_file()
    ]


def upload_size(db: Database) -> tuple[int, int]:
    """(how many meetings, how many bytes) sharing meetings would send from this computer, for Settings to say."""
    meetings = shareable(db)
    size = 0
    for meeting in meetings:
        for name in SMALL + SOUND:
            path = Path(meeting.folder) / name
            if path.is_file():
                size += path.stat().st_size
    return len(meetings), size


def transcript_to_library(data: bytes, db: Database) -> bytes:
    """A transcript as the library keeps it: each named speaker also carries their person's permanent id."""
    transcript = json.loads(data.decode("utf-8"))
    uids = {person.id: person.uid for person in db.people()}
    for speaker in transcript.get("speakers") or []:
        if isinstance(speaker, dict):
            speaker[PERSON_UID] = uids.get(speaker.get("person_id"))
    return (json.dumps(transcript, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def transcript_from_library(data: bytes, db: Database) -> bytes:
    """A transcript from the library as this computer keeps it: each speaker's person by this computer's number."""
    transcript = json.loads(data.decode("utf-8"))
    numbers = {person.uid: person.id for person in db.people()}
    for speaker in transcript.get("speakers") or []:
        if isinstance(speaker, dict):
            speaker["person_id"] = numbers.get(speaker.get(PERSON_UID))
    return (json.dumps(transcript, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


class MeetingSync:
    """The meetings' part of one pass (see the module's description)."""

    def __init__(self, db: Database, client: remote.Client, data_dir: Path, meetings_dir: Path, wanted: set[str] | None = None):
        self.db = db
        self.client = client
        self.data_dir = Path(data_dir)
        self.meetings_dir = Path(meetings_dir)
        self.wanted = wanted if wanted is not None else set()  # meetings whose sound is asked for here
        self.changed = False  # the list of meetings, or a meeting's files, changed here
        self.removed: list[str] = []  # folders of meetings deleted here because they were deleted elsewhere

    def _local(self) -> dict:
        return {meeting.uid: meeting for meeting in self.db.meetings() if meeting.uid}

    # What the library said

    def take(self, meetings: list[dict], files: list[dict]) -> None:
        """Note what the library holds. Done whether or not meetings are shared here, so that ticking the box
        later finds everything already listed. A meeting deleted here, and not yet in the library, is left as it is:
        what the library says of it (this computer's own earlier changes, say) does not bring it back."""
        pending = {uid for uid, _ in self.db.shared_deletions()}
        meetings = [item for item in meetings if item.get("uid") not in pending or item.get("deleted")]
        files = [item for item in files if item.get("meeting") not in pending]
        for item in meetings:
            uid = item.get("uid")
            if not valid_uid(MEETING, uid):
                continue
            if item.get("deleted"):
                self._remove(uid)
            else:
                self.db.set_library_meeting(uid, sent=json.dumps([item.get("started_at"), item.get("mode")]), device=item.get("device") or "")
        known = self.db.library_meetings()
        for item in files:
            meeting, name = item.get("meeting"), item.get("name")
            if meeting in known and name in SMALL + SOUND and isinstance(item.get("version"), int):
                # A track the server no longer keeps (AFTERWORD_SERVER_KEEP_SOUND_DAYS) is listed with no contents.
                sha256 = "" if item.get("removed") else item.get("sha256") or ""
                self.db.library_file_listed(meeting, name, item["version"], sha256, int(item.get("size") or 0))

    def _remove(self, uid: str) -> None:
        """Deleted on another computer: deleted here, for good. Its voices go only if the library says so,
        as voiceprints deleted in the same list of changes."""
        meeting = self._local().get(uid)
        self.db.forget_library_meeting(uid)
        if meeting is None:
            return
        self.db.delete_meeting(meeting.id, forget_voices=False)
        folder = Path(meeting.folder)
        (folder / MEETING_JSON).unlink(missing_ok=True)  # first, so a file still in use never brings it back to the list
        shutil.rmtree(folder, ignore_errors=True)
        self.removed.append(meeting.folder)
        self.changed = True

    # Bringing this computer's copies up to date

    def settle(self) -> None:
        """Fetch what the library holds and this computer does not have: new meetings, newer files, and the
        sound of meetings asked for."""
        known = self.db.library_meetings()
        for uid, _ in self.db.shared_deletions():
            known.pop(uid, None)
        local = self._local()
        rows: dict[str, list[tuple]] = {}
        for row in self.db.library_files():
            rows.setdefault(row[0], []).append(row)
        for uid, files in rows.items():
            if uid not in known:
                continue
            behind = [row for row in files if row[5] < row[2]]
            if not behind:
                continue
            meeting = local.get(uid)
            if meeting is None:
                if any(row[1] == TRANSCRIPT_JSON for row in files):
                    self._arrive(uid, known[uid], files)
                continue
            folder = Path(meeting.folder)
            for row in sorted(behind, key=lambda row: row[1] in SOUND):
                if row[1] in SOUND:
                    self._sound(uid, folder, row)
                else:
                    self._fetch(folder, row)
        # A meeting asked for whose sound is all here, or not in the library, is asked for no more.
        missing = {row[0] for row in self.db.library_files() if row[1] in SOUND and row[5] < row[2] and row[3]}
        self.wanted.intersection_update(missing)

    def _arrive(self, uid: str, known: tuple, files: list[tuple]) -> None:
        """A meeting another computer recorded: made whole in a folder of its own, then put in the list."""
        staging = self.data_dir / INCOMING_DIR / uid
        staging.mkdir(parents=True, exist_ok=True)
        small = sorted((row for row in files if row[1] in SMALL), key=lambda row: row[1] == MEETING_JSON)  # meeting.json last
        for row in small:
            self._fetch(staging, row, fresh=True)
        try:
            started_at, mode = json.loads(known[0] or "[null, null]")
        except (ValueError, TypeError):
            started_at, mode = None, None
        try:
            started = datetime.fromisoformat(started_at).astimezone() if started_at else datetime.now()
        except ValueError:
            started = datetime.now()
        folder = new_meeting_folder(self.meetings_dir, started)
        folder.rmdir()
        os.replace(staging, folder)
        self.db.add_meeting(folder, started_at, mode, SHARED_STATUS, uid=uid)
        self.db.set_library_meeting(uid, ours=False)
        self.changed = True

    def _fetch(self, folder: Path, row: tuple, fresh: bool = False) -> None:
        """Fetch the library's version of a small file into `folder`, keeping the copy here first when it was
        changed here too."""
        meeting, name, version, sha256, size, have, local_sha, _, _ = row
        partial = folder / f"{name}.library.partial"
        try:
            self.client.call("GET", f"/v1/library/meetings/{quote(meeting)}/files/{quote(name)}", into=partial, timeout=60)
            if _sha(partial) != sha256:
                return  # changed again as it came: the next list of changes has the newer one
            data = partial.read_bytes()
        finally:
            partial.unlink(missing_ok=True)
        if name == TRANSCRIPT_JSON:
            try:
                data = transcript_from_library(data, self.db)
            except (ValueError, UnicodeDecodeError, AttributeError):
                log.warning("library: meeting %s has a transcript that cannot be read; left out", meeting)
                return
        target = folder / name
        if not fresh and target.is_file() and name in KEPT_ON_CONFLICT:
            here = _sha(target)
            changed_here = here != local_sha if have else here != hashlib.sha256(data).hexdigest()
            if changed_here:
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                shutil.copy2(target, folder / f"{Path(name).stem}.conflict-{stamp}{Path(name).suffix}")
        if name.endswith(".json"):
            write_text_safely(target, data.decode("utf-8"))
        else:
            self._put_in_place(target, data)
        if fresh:
            return self._remember_fresh(meeting, name, version, sha256, size, target)
        self.db.library_file_here(meeting, name, version, sha256, size, (_sha(target), *_stat(target)))
        self.changed = True

    def _remember_fresh(self, meeting, name, version, sha256, size, target: Path) -> None:
        """A file of a meeting still being made whole: its size and time change when the folder moves on
        some disks, so only its contents are remembered; the next look takes its size and time."""
        self.db.library_file_here(meeting, name, version, sha256, size, (hashlib.sha256(target.read_bytes()).hexdigest(), -1, -1))

    @staticmethod
    def _put_in_place(target: Path, data: bytes) -> None:
        partial = target.with_name(target.name + ".partial")
        partial.write_bytes(data)
        os.replace(partial, target)

    def _sound(self, uid: str, folder: Path, row: tuple) -> None:
        meeting, name, version, sha256, size = row[:5]
        target = folder / name
        if not sha256:
            return  # the server no longer keeps it: a copy here stays here
        if target.is_file():
            here = _sha(target)
            if here == sha256:  # this computer recorded it
                self.db.library_file_here(meeting, name, version, sha256, size, (here, *_stat(target)))
            return
        if uid not in self.wanted:
            return  # fetched when the meeting is opened here
        partial = folder / f"{name}.library.partial"
        try:
            self.client.call("GET", f"/v1/library/meetings/{quote(meeting)}/files/{quote(name)}", into=partial, timeout=60)
            if _sha(partial) != sha256:
                return
            os.replace(partial, target)
        finally:
            partial.unlink(missing_ok=True)
        self.db.library_file_here(meeting, name, version, sha256, size, (sha256, *_stat(target)))
        self.changed = True

    # Sending this computer's meetings

    def send(self) -> None:
        tracks = 0
        for meeting in shareable(self.db):
            known = self.db.library_meeting(meeting.uid)
            sent = json.dumps([meeting.started_at, meeting.mode])
            if known is None or known[0] != sent:
                body = json.dumps({"started_at": meeting.started_at, "mode": meeting.mode}).encode("utf-8")
                try:
                    answer = self.client.call(
                        "PUT", f"/v1/library/meetings/{quote(meeting.uid)}", body=body, headers={"Content-Type": "application/json"}
                    )
                except remote.Refused as error:
                    if error.status == 410:
                        self._remove(meeting.uid)
                        continue
                    raise
                answer = answer if isinstance(answer, dict) else {}
                self.db.set_library_meeting(meeting.uid, sent=sent, device=answer.get("device") or "", ours=True if known is None else None)
            files = {row[1]: row for row in self.db.library_files(meeting.uid)}
            for name in SMALL + SOUND:
                if name in SOUND and tracks >= TRACKS_PER_PASS:
                    break
                outcome = self._send_file(meeting, name, files.get(name))
                if outcome == "gone":
                    break
                if outcome == "sent" and name in SOUND:
                    tracks += 1

    def _send_file(self, meeting, name: str, row: tuple | None) -> str | None:
        path = Path(meeting.folder) / name
        if not path.is_file():
            return None
        if row is not None and row[5] < row[2]:
            return None  # a newer version is in the library: fetched first (settle)
        size, mtime = _stat(path)
        if row is not None and row[5] and (row[7], row[8]) == (size, mtime):
            return None
        here = _sha(path)
        if row is not None and row[5] and here == row[6]:
            self.db.library_file_seen(meeting.uid, name, (here, size, mtime))
            return None
        url = f"/v1/library/meetings/{quote(meeting.uid)}/files/{quote(name)}?replaces={row[2] if row else 0}"
        try:
            if name in SOUND:
                with open(path, "rb") as file:
                    headers = {"Content-Type": "audio/flac", "Content-Length": str(size), "X-Content-SHA256": here}
                    answer = self.client.call("PUT", url, body=file, headers=headers, timeout=120)
            else:
                data = path.read_bytes()
                if name == TRANSCRIPT_JSON:
                    data = transcript_to_library(data, self.db)
                headers = {"Content-Type": "application/octet-stream", "X-Content-SHA256": hashlib.sha256(data).hexdigest()}
                answer = self.client.call("PUT", url, body=data, headers=headers, timeout=60)
        except remote.Refused as error:
            if error.status == 410:
                self._remove(meeting.uid)
                return "gone"
            if error.status == 507:
                raise  # the server's disk is nearly full: said in Settings, tried again later
            if error.status != 409:
                log.warning("library: meeting %s %s refused: %s", meeting.uid, name, error)
            return None  # another computer changed it first: the next list of changes brings theirs
        except (ValueError, UnicodeDecodeError, AttributeError):
            log.warning("library: meeting %s %s cannot be read; not sent", meeting.uid, name)
            return None
        if not isinstance(answer, dict) or not isinstance(answer.get("version"), int):
            raise remote.ServerError("The processing server's answer could not be read.")
        self.db.library_file_here(meeting.uid, name, answer["version"], answer.get("sha256") or "", int(answer.get("size") or 0), (here, size, mtime))
        return "sent"
