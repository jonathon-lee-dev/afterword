"""Who was invited to the meeting being recorded, from the user's Microsoft 365 calendar (Microsoft Graph).

Off until the user signs in under Settings. Then, when recording starts, the
app asks Graph for the calendar event happening now and uses its invitees:

- their names fill the Attendees box when it is empty, so the transcript can
  be named and the vocabulary knows the names;
- a call with one other person needs no speaker separation on the computer
  sound, and the worker that starts processing during the meeting is told so.

- their email addresses identify them among the people the app knows, so a
  voice is compared with the invited people first (pipeline/voiceprints.py).

Only the user's own calendar is read (the delegated Calendars.Read permission),
and only events within a few minutes of now. Nothing about the recording is
sent. Signing in needs an app registration in the organisation's Microsoft
Entra tenant: its application (client) ID goes in Settings (docs/INSTALL.md).
All of it is optional: the app does everything else without it.

A second, separate choice in Settings also reads the transcript Teams made of
an online meeting, which says who was speaking when. The app uses only those
names and times, to name the remote voices it separated (teams_names.py). That
needs two more delegated permissions (TRANSCRIPT_SCOPES), which an
administrator must approve.

The sign-in is kept in a token file in the app's data folder, encrypted for the
Windows user (DPAPI) on Windows.
"""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Calendars.Read"]
# To find the Teams meeting behind a calendar event, and to read the transcript Teams made of it.
TRANSCRIPT_SCOPES = ["OnlineMeetings.Read", "OnlineMeetingTranscript.Read.All"]
TIMEOUT_SECONDS = 10

# Settings (the settings table)
CLIENT_ID_SETTING = "graph_client_id"
TENANT_SETTING = "graph_tenant"  # a tenant ID or domain; "organizations" lets any work account sign in
DEFAULT_TENANT = "organizations"
ACCOUNT_SETTING = "graph_account"  # the signed-in account's email, shown in Settings; empty when signed out
TRANSCRIPTS_SETTING = "graph_transcripts"  # "1": also read Teams transcripts to name remote speakers

# A Teams transcript belongs to a recording when it started within this long of it. One Teams
# meeting can hold many transcripts (every week of a recurring meeting, or one stopped and restarted).
TRANSCRIPT_SLACK = timedelta(minutes=20)

TOKEN_FILE = "graph-token.bin"

# An event counts as "now" from this long before it starts until it ends.
EARLY_MINUTES = 10


class CalendarError(Exception):
    """The calendar could not be read: the message says why, in words for the user."""


@dataclass(frozen=True)
class Invitee:
    name: str
    email: str
    kind: str = "required"  # required, optional or resource (a room)
    response: str = "none"  # accepted, tentativelyAccepted, declined, none, ...
    organizer: bool = False


@dataclass(frozen=True)
class CalendarMeeting:
    subject: str
    start: datetime
    end: datetime
    online: bool
    invitees: list[Invitee] = field(default_factory=list)
    join_url: str = ""  # the Teams link, for an online meeting

    def people(self, me: str | None = None) -> list[Invitee]:
        """The invited people, organiser included, without rooms, people who declined, or `me` (an email)."""
        mine = (me or "").lower()
        return [
            person
            for person in self.invitees
            if person.kind != "resource" and person.response != "declined" and person.email.lower() != mine
        ]

    def names(self, me: str | None = None) -> list[str]:
        """The people's names, for the Attendees box."""
        seen, names = set(), []
        for person in self.people(me):
            name = person.name.strip() or person.email.split("@")[0]
            if name and name.lower() not in seen:
                seen.add(name.lower())
                names.append(name)
        return names

    def to_json(self, me: str | None = None) -> dict:
        """What is kept in meeting.json: the subject, the invited people and the Teams link."""
        kept = {
            "subject": self.subject,
            "start": self.start.isoformat(timespec="minutes"),
            "end": self.end.isoformat(timespec="minutes"),
            "online": self.online,
            "invitees": self.names(me),
            # Name and email together: the email is how the app knows the person again (store/db.py).
            "people": [
                {"name": person.name.strip() or person.email.split("@")[0], "email": person.email.strip().lower()}
                for person in self.people(me)
                if person.email.strip()
            ],
        }
        if self.join_url:
            kept["join_url"] = self.join_url
        return kept


def _time(value: dict) -> datetime:
    """A Graph dateTimeTimeZone. Requests ask for UTC, so the zone is UTC unless it says otherwise."""
    text = value["dateTime"].split(".")[0]
    moment = datetime.fromisoformat(text)
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment


def parse_event(event: dict) -> CalendarMeeting:
    organizer = ((event.get("organizer") or {}).get("emailAddress") or {}).get("address", "").lower()
    invitees = []
    listed = set()
    for attendee in event.get("attendees") or []:
        address = attendee.get("emailAddress") or {}
        email = address.get("address") or ""
        listed.add(email.lower())
        invitees.append(
            Invitee(
                name=address.get("name") or "",
                email=email,
                kind=attendee.get("type") or "required",
                response=(attendee.get("status") or {}).get("response") or "none",
                organizer=email.lower() == organizer and bool(organizer),
            )
        )
    # The organiser is not always in the attendee list, but they are in the meeting.
    if organizer and organizer not in listed:
        address = event["organizer"]["emailAddress"]
        invitees.insert(0, Invitee(address.get("name") or "", address.get("address") or "", response="organizer", organizer=True))
    return CalendarMeeting(
        subject=event.get("subject") or "",
        start=_time(event["start"]),
        end=_time(event["end"]),
        online=bool(event.get("isOnlineMeeting")) or bool(event.get("onlineMeeting")),
        invitees=invitees,
        join_url=(event.get("onlineMeeting") or {}).get("joinUrl") or "",
    )


def invited_people(meeting: dict) -> list[dict]:
    """The invited people kept in a meeting.json, as {"name", "email"} (see CalendarMeeting.to_json)."""
    people = (meeting.get("calendar") or {}).get("people") or []
    return [person for person in people if isinstance(person, dict) and person.get("email")]


def email_for(meeting: dict, name: str) -> str | None:
    """The email of the invited person of exactly this name, when one and only one has it."""
    wanted = " ".join(name.split()).lower()
    found = {person["email"] for person in invited_people(meeting) if " ".join(person.get("name", "").split()).lower() == wanted}
    return found.pop() if len(found) == 1 else None


def pick_meeting(events: list[dict], now: datetime, online: bool | None = None) -> CalendarMeeting | None:
    """The event the user is most likely recording now.

    Cancelled, all-day and "free" events are passed over. With `online` (a Teams
    call is being recorded) an online meeting is preferred; otherwise one in
    person. Among the rest, the one that started closest to now wins.
    """
    candidates = []
    for event in events:
        if event.get("isCancelled") or event.get("isAllDay") or event.get("showAs") == "free":
            continue
        try:
            meeting = parse_event(event)
        except (KeyError, ValueError):
            continue
        if meeting.start - timedelta(minutes=EARLY_MINUTES) <= now < meeting.end:
            candidates.append(meeting)
    if not candidates:
        return None

    def rank(meeting: CalendarMeeting):
        mismatch = online is not None and meeting.online != online
        return (mismatch, abs((meeting.start - now).total_seconds()))

    return min(candidates, key=rank)


# ---------------------------------------------------------------- the token file


def _protect(data: bytes) -> bytes:
    """Encrypt for the signed-in Windows user. Elsewhere the file is only made private to the user."""
    if sys.platform != "win32":
        return data
    return _dpapi(data, protect=True)


def _unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    return _dpapi(data, protect=False)


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(data, len(data))
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = call(ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(result))  # 0x1: no UI
    if not ok:
        raise OSError("The saved Microsoft 365 sign-in could not be read.")
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(result.pbData)


class _TokenFile:
    """msal's token cache, kept in one encrypted file."""

    def __init__(self, path: Path):
        import msal

        self.path = path
        self.cache = msal.SerializableTokenCache()
        if path.is_file():
            try:
                self.cache.deserialize(_unprotect(path.read_bytes()).decode("utf-8"))
            except (OSError, ValueError):
                pass  # unreadable (another Windows user, or damaged): sign in again

    def save(self) -> None:
        if self.cache.has_state_changed:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            partial = self.path.with_suffix(".partial")
            partial.write_bytes(_protect(self.cache.serialize().encode("utf-8")))
            if sys.platform != "win32":
                partial.chmod(0o600)
            partial.replace(self.path)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


# ---------------------------------------------------------------- the calendar


def _graph_open(url: str, token: str, accept: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}", "Accept": accept, "Prefer": 'outlook.timezone="UTC"'},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise NotThere() from error
        if error.code in (401, 403):
            raise CalendarError("Microsoft 365 refused the request. Sign in again under Settings.") from error
        raise CalendarError(f"Microsoft 365 did not answer (error {error.code}). Try again later.") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise CalendarError("Could not reach Microsoft 365. Check the internet connection.") from error


def _graph_get(url: str, token: str) -> dict:
    try:
        return json.loads(_graph_open(url, token, "application/json"))
    except ValueError as error:
        raise CalendarError("Microsoft 365's answer could not be read.") from error


def _graph_get_text(url: str, token: str) -> str:
    return _graph_open(url, token, "text/vtt").decode("utf-8", errors="replace")


class NotThere(CalendarError):
    """Microsoft 365 has no such thing (error 404): no transcript, or not one this user may read."""

    def __init__(self):
        super().__init__("Microsoft 365 has nothing there.")


class Calendar:
    """The signed-in user's calendar. `app`, `get` and `get_text` replace msal and the web requests in tests.

    `transcripts` asks at sign-in for the permissions to read Teams transcripts as well.
    """

    def __init__(
        self,
        client_id: str,
        token_path: Path,
        tenant: str = DEFAULT_TENANT,
        app=None,
        get: Callable[[str, str], dict] = _graph_get,
        get_text: Callable[[str, str], str] = _graph_get_text,
        transcripts: bool = False,
    ):
        if not client_id.strip():
            raise CalendarError("No application ID is set for Microsoft 365 (Settings).")
        self._tokens = None
        if app is None:
            import msal

            self._tokens = _TokenFile(token_path)
            app = msal.PublicClientApplication(
                client_id.strip(),
                authority=f"https://login.microsoftonline.com/{tenant.strip() or DEFAULT_TENANT}",
                token_cache=self._tokens.cache,
            )
        self._app = app
        self._get = get
        self._get_text = get_text
        self._transcripts = transcripts

    def account(self) -> str | None:
        """The signed-in account's user name (an email), or None."""
        accounts = self._app.get_accounts()
        return accounts[0].get("username") if accounts else None

    def sign_in(self) -> str:
        """Open the Microsoft sign-in page in the browser. Returns the account's user name."""
        scopes = SCOPES + (TRANSCRIPT_SCOPES if self._transcripts else [])
        result = self._app.acquire_token_interactive(scopes, prompt="select_account")
        self._save()
        if "access_token" not in result:
            raise CalendarError(result.get("error_description") or "Signing in to Microsoft 365 did not finish.")
        return (result.get("id_token_claims") or {}).get("preferred_username") or self.account() or ""

    def sign_out(self) -> None:
        for account in self._app.get_accounts():
            self._app.remove_account(account)
        if self._tokens is not None:
            self._tokens.clear()

    def _token(self, scopes: list[str] = SCOPES) -> str:
        accounts = self._app.get_accounts()
        result = self._app.acquire_token_silent(scopes, account=accounts[0]) if accounts else None
        self._save()
        if not result or "access_token" not in result:
            if scopes is not SCOPES:
                raise CalendarError(
                    "This sign-in does not allow reading Teams transcripts. Sign in again under Settings, "
                    "once your IT team has approved it."
                )
            raise CalendarError("The Microsoft 365 sign-in has expired. Sign in again under Settings.")
        return result["access_token"]

    def _save(self) -> None:
        if self._tokens is not None:
            self._tokens.save()

    def meeting_now(self, now: datetime | None = None, online: bool | None = None) -> CalendarMeeting | None:
        """The calendar event happening now, or None. Raises CalendarError when the calendar cannot be read."""
        now = now or datetime.now(timezone.utc)
        query = urllib.parse.urlencode(
            {
                "startDateTime": (now - timedelta(hours=12)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "endDateTime": (now + timedelta(minutes=EARLY_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "$select": "subject,start,end,attendees,organizer,isOnlineMeeting,onlineMeeting,isCancelled,isAllDay,showAs",
                "$top": "50",
            }
        )
        found = self._get(f"{GRAPH}/me/calendarView?{query}", self._token())
        return pick_meeting(found.get("value") or [], now, online)

    def teams_transcripts(self, join_url: str, started: datetime, ended: datetime) -> list[str]:
        """The transcripts Teams made of this meeting while it was recorded, as WebVTT text. Often none.

        `join_url` is the Teams link from the calendar event; `started` and `ended`
        are when the recording ran. There is none when nobody switched
        transcription on, when Teams has not finished it yet, or when this user
        may not read it. Raises CalendarError when the sign-in does not allow it.
        """
        token = self._token(TRANSCRIPT_SCOPES)
        literal = join_url.replace("'", "''")
        # Spaces as %20 and every other mark escaped, the link's own escapes included: Graph asks for the link "URL encoded".
        query = urllib.parse.urlencode({"$filter": f"JoinWebUrl eq '{literal}'"}, quote_via=urllib.parse.quote, safe="")
        try:
            meetings = self._get(f"{GRAPH}/me/onlineMeetings?{query}", token).get("value") or []
            if not meetings:
                return []
            meeting_id = urllib.parse.quote(meetings[0]["id"], safe="")
            listed = self._get(f"{GRAPH}/me/onlineMeetings/{meeting_id}/transcripts", token).get("value") or []
            texts = []
            for transcript in listed:
                if not _during(transcript, started, ended):
                    continue
                transcript_id = urllib.parse.quote(transcript["id"], safe="")
                url = f"{GRAPH}/me/onlineMeetings/{meeting_id}/transcripts/{transcript_id}/content?$format=text/vtt"
                texts.append(self._get_text(url, token))
            return texts
        except NotThere:
            return []
        except KeyError as error:
            raise CalendarError("Microsoft 365's answer could not be read.") from error


def _during(transcript: dict, started: datetime, ended: datetime) -> bool:
    """Whether a Teams transcript (a Graph callTranscript) was made while the recording ran."""
    try:
        created = _stamp(transcript["createdDateTime"])
        finished = _stamp(transcript.get("endDateTime") or transcript["createdDateTime"])
    except (KeyError, ValueError):
        return False
    return created <= ended + TRANSCRIPT_SLACK and max(created, finished) >= started - TRANSCRIPT_SLACK


def _stamp(text: str) -> datetime:
    """A Graph timestamp such as 2026-12-10T01:02:03.4567891Z."""
    moment = datetime.fromisoformat(text.split(".")[0].rstrip("Z"))
    return moment.replace(tzinfo=timezone.utc)


# msal asks Microsoft about the tenant as soon as a Calendar is made, so the
# window only reads settings; Calendar objects are made on background threads.


def calendar_settings(db) -> tuple[str, str] | None:
    """The application ID and tenant, if the user has signed in (Settings). Reads the settings only."""
    client_id = (db.get_setting(CLIENT_ID_SETTING, "") or "").strip()
    if not client_id or not (db.get_setting(ACCOUNT_SETTING, "") or "").strip():
        return None
    return client_id, (db.get_setting(TENANT_SETTING, "") or "").strip() or DEFAULT_TENANT


def open_signed_in(client_id: str, tenant: str, data_dir: Path) -> Calendar:
    """The calendar of the signed-in user. Raises CalendarError when that sign-in is gone. Goes online."""
    try:
        calendar = Calendar(client_id, data_dir / TOKEN_FILE, tenant)
    except (ImportError, OSError, ValueError) as error:
        raise CalendarError(f"Microsoft 365 could not be set up ({error}).") from error
    if not calendar.account():
        raise CalendarError("The Microsoft 365 sign-in has expired. Sign in again under Settings.")
    return calendar


def forget_sign_in(db, data_dir: Path) -> None:
    """Sign out without going online: the saved sign-in is deleted."""
    (data_dir / TOKEN_FILE).unlink(missing_ok=True)
    db.set_setting(ACCOUNT_SETTING, "")
