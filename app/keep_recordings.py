"""How long this computer keeps meetings' recordings: for good, unless a number of days is chosen in Settings
(Recording). After that many days a processed meeting's two sound tracks are deleted here, and everything else
is kept: its transcript, its summary and the voices saved from it.

A meeting is left alone while it is recorded, processed, waiting to be processed or open, and, when meetings
are shared (app/library_meetings.py), until the shared library has its recording. A recording the library still
keeps is fetched again when the meeting is next opened here, and deleted again later. The processing server has
its own limit for the library (AFTERWORD_SERVER_KEEP_SOUND_DAYS)."""

import logging
from datetime import datetime, timedelta
from pathlib import Path

from app import library_sync
from app.store.db import Database, Meeting
from app.store.paths import TRACK_FILES, TRANSCRIPT_JSON, meeting_folder_time

log = logging.getLogger(__name__)

DAYS_SETTING = "keep_recordings_days"  # 0, or missing: kept for good
# The choices in Settings: the days, the words in the list, and the words in a sentence ("more than … old").
CHOICES = (
    (0, "For good", ""),
    (7, "For a week", "a week"),
    (30, "For 30 days", "30 days"),
    (90, "For 90 days", "90 days"),
    (180, "For 6 months", "6 months"),
    (365, "For a year", "a year"),
)
FIRST_CHECK_MS = 60 * 1000  # the first look, a minute after the app starts, so starting up is not slowed
CHECK_EVERY_MS = 60 * 60 * 1000
PROCESSED = "done"  # a meeting being recorded, processed, waiting or failed keeps its recording


def days(db: Database) -> int:
    """The number of days recordings are kept here; 0 for good."""
    try:
        return max(0, int(float(db.get_setting(DAYS_SETTING, "0") or 0)))
    except (TypeError, ValueError):
        return 0


def described(limit: int) -> str:
    """The days in words for a sentence: "30 days", "a year"."""
    return next((words for number, _, words in CHOICES if number == limit), f"{limit} day{'' if limit == 1 else 's'}")


def started(meeting: Meeting) -> datetime | None:
    """When the meeting started, as a time with its zone; None when it cannot be told."""
    try:
        when = datetime.fromisoformat(meeting.started_at) if meeting.started_at else meeting_folder_time(Path(meeting.folder).name)
    except ValueError:
        try:
            when = meeting_folder_time(Path(meeting.folder).name)
        except ValueError:
            return None
    return when.astimezone()  # one without a zone is taken as this computer's time


def old_recordings(db: Database, limit: int, keep=(), now: datetime | None = None) -> list[tuple[Meeting, list[Path]]]:
    """The processed meetings more than `limit` days old that still have sound here, with their track files.
    `keep`: the folders of meetings being recorded, processed, waiting or open, left alone."""
    if limit <= 0:
        return []
    cutoff = (now or datetime.now().astimezone()) - timedelta(days=limit)
    keep = {str(Path(folder)) for folder in keep if folder}
    sharing = library_sync.meetings_on(db)
    found = []
    for meeting in db.meetings():
        folder = Path(meeting.folder)
        if meeting.status != PROCESSED or str(folder) in keep or not (folder / TRANSCRIPT_JSON).is_file():
            continue
        when = started(meeting)
        if when is None or when > cutoff:
            continue
        tracks = [folder / name for name in TRACK_FILES.values() if (folder / name).is_file()]
        if not tracks or (sharing and meeting.uid and not _in_library(db, meeting.uid, tracks)):
            continue
        found.append((meeting, tracks))
    return found


def deleted_here(db: Database, meeting: Meeting, now: datetime | None = None) -> bool:
    """Whether a meeting's recording is missing because of the time chosen in Settings: a processed meeting
    older than that, with no sound here."""
    limit = days(db)
    if not limit or meeting.status != PROCESSED:
        return False
    folder = Path(meeting.folder)
    if any((folder / name).is_file() for name in TRACK_FILES.values()):
        return False
    when = started(meeting)
    return when is not None and when <= (now or datetime.now().astimezone()) - timedelta(days=limit)


def _in_library(db: Database, uid: str, tracks: list[Path]) -> bool:
    """Whether the shared library has had each of these tracks, so deleting the copy here takes nothing from it:
    one not sent yet is kept until it has been."""
    listed = {row[1] for row in db.library_files(uid)}
    return all(path.name in listed for path in tracks)


def size_of(found: list[tuple[Meeting, list[Path]]]) -> int:
    total = 0
    for _, tracks in found:
        for path in tracks:
            try:
                total += path.stat().st_size
            except OSError:
                pass
    return total


def delete_old_recordings(db: Database, keep=(), now: datetime | None = None) -> int:
    """Delete the recordings kept longer than Settings says; the number of meetings whose recording went.
    A file in use (being played, say) stays, and goes at a later look."""
    gone = 0
    for meeting, tracks in old_recordings(db, days(db), keep, now):
        deleted = False
        for path in tracks:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as error:
                log.warning("keeping recordings: %s could not be deleted: %s", path, error)
                continue
            deleted = True
            if meeting.uid:
                db.library_file_gone_here(meeting.uid, path.name)  # fetched again if the meeting is opened
        if deleted:
            log.info("keeping recordings: the recording of %s was deleted after %s days", Path(meeting.folder).name, days(db))
            gone += 1
    return gone
