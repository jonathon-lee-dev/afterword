"""Ask Microsoft 365 for the transcript Teams made of a meeting, and work out the names it gives the remote voices.

Off unless the user signed in to Microsoft 365 and ticked the box under
Settings (graph_calendar.TRANSCRIPTS_SETTING). It runs once processing has
finished, and again when the user asks from the transcript's naming panel:
Teams can take a few minutes after a meeting to have its transcript ready.

The request goes off the window's thread. What it finds is applied on the
window's thread by MeetingTranscript.name_from_teams.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app import graph_calendar, teams_names
from app.graph_calendar import CalendarError
from app.store.db import Database
from app.store.paths import MEETING_JSON, TRANSCRIPT_JSON, app_data_dir

NO_TRANSCRIPT = (
    "Teams has no transcript of this meeting that you can read. Transcription has to be switched on in the "
    "meeting, and the transcript can take a few minutes to appear after it ends."
)


def join_url(meeting: dict) -> str:
    """The Teams link of the calendar event a meeting was recorded under, if it had one."""
    return (meeting.get("calendar") or {}).get("join_url") or ""


def wanted(db: Database) -> bool:
    """The user is signed in to Microsoft 365 and chose to have remote speakers named from Teams transcripts."""
    return graph_calendar.calendar_settings(db) is not None and db.get_setting(graph_calendar.TRANSCRIPTS_SETTING, "0") == "1"


def available(db: Database, meeting: dict) -> bool:
    """Whether names can be asked for: the choice is on, and the meeting was an online one from the calendar."""
    return bool(join_url(meeting)) and wanted(db)


def calendar_lookup(db: Database):
    """A function that opens the signed-in user's Microsoft 365, to be called off the window's thread."""
    client_id, tenant = graph_calendar.calendar_settings(db)
    data_dir = app_data_dir()
    return lambda: graph_calendar.open_signed_in(client_id, tenant, data_dir)


def find_names(folder: Path, calendar, owner: str | None) -> teams_names.Result | None:
    """The names Teams' transcript gives the meeting's remote voices. None when Teams has no transcript of it."""
    meeting = json.loads((folder / MEETING_JSON).read_text(encoding="utf-8"))
    transcript = json.loads((folder / TRANSCRIPT_JSON).read_text(encoding="utf-8"))
    started = datetime.fromisoformat(meeting["started_at"])
    if started.tzinfo is None:
        started = started.astimezone()
    ended = started + timedelta(seconds=float(meeting.get("duration") or 0.0))
    texts = calendar.teams_transcripts(join_url(meeting), started, ended)
    if not texts:
        return None
    return teams_names.name_speakers(transcript, texts, skip=(owner,) if owner else ())


def _listed(names: list[str]) -> str:
    """Names as they are said: "Priya", "Priya and Tom", "Priya, Tom and Mei"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def message(result: teams_names.Result | None, given: list[str], saved: list[str] = ()) -> str:
    """What happened, in words for the naming panel. `saved`: those of the names given whose voices were
    saved for later meetings (MeetingTranscript.name_from_teams). The rest are saved once the user confirms
    them: a guest's name, say, or a voice that did not sound like the person of that name."""
    if result is None:
        return NO_TRANSCRIPT
    if not result.lined_up:
        return "The Teams transcript could not be matched with this recording, so no names were taken from it."
    parts = []
    if given:
        parts.append(f"Named from the Teams transcript: {_listed(given)}.")
        unsaved = [name for name in given if name not in saved]
        if not unsaved:
            parts.append("Their voices are saved for later meetings." if len(given) > 1 else "The voice is saved for later meetings.")
        elif saved:
            parts.append(f"Saved for later meetings: {_listed(list(saved))}. Confirm the other names to save those voices too.")
        else:
            parts.append("Confirm each name to save the voice for later meetings.")
    else:
        parts.append("The Teams transcript gave no clear name for a voice that is not named already.")
    if result.shared:
        parts.append(f"Several voices came through one device ({_listed(result.shared)}), so they are left for you to name.")
    return " ".join(parts)


class TeamsNamesWorker(QThread):
    done = Signal(str, object)  # the meeting folder; a teams_names.Result, None, or a CalendarError

    def __init__(self, folder: str, open_calendar, owner: str | None, parent=None):
        super().__init__(parent)
        self._folder, self._open_calendar, self._owner = folder, open_calendar, owner

    def run(self) -> None:
        try:
            self.done.emit(self._folder, find_names(Path(self._folder), self._open_calendar(), self._owner))
        except CalendarError as error:
            self.done.emit(self._folder, error)
        except Exception as error:  # noqa: BLE001 - shown in the naming panel instead of closing the app
            self.done.emit(self._folder, CalendarError(f"The Teams transcript could not be used ({type(error).__name__})."))
