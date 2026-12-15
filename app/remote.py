"""Processing a meeting on the organisation's processing server instead of this laptop (docs/server-design.md).

Off unless chosen under Settings, Processing server. When it is on, a meeting that has been recorded
is sent to the server: its two tracks, meeting.json and the job context (app/job_context.py). The
server runs the same pipeline and sends back the files the pipeline writes, which go into the
meeting folder as if the laptop had made them. The laptop always keeps the recording, so nothing is
lost if the server goes away: the meeting is then processed here, or waits for the server, as chosen
in Settings.

Nothing here touches Qt. RemoteRun works on a thread of its own and reports progress as the
pipeline's own JSON lines, which the processing panel already reads (app/ui/processing.py).

Only a server that gives no answer at all is waited for. One that answers and refuses (a key it does
not know, a certificate not trusted, a different voice model) would refuse again, so the meeting is
then processed here, or fails with the server's words, and is never left waiting for ever.
"""

import hashlib
import http.client
import json
import os
import queue
import ssl
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import quote, urlparse

from app import job_context
from app.ai import is_local, same_address_form
from app.store.db import Database
from app.store.files import write_json
from app.store.paths import MEETING_JSON, TRACK_FILES, TRANSCRIPT_JSON
from app.store.protected import read_private, write_private

# Settings (the app's settings table).
WHERE_SETTING = "processing_where"  # LAPTOP or SERVER
ADDRESS_SETTING = "processing_server_address"
FINGERPRINT_SETTING = "processing_server_fingerprint"  # only for a server whose certificate is its own
FALLBACK_SETTING = "processing_server_fallback"  # LAPTOP or WAIT: when the server cannot be used
KEY_ADDRESS_SETTING = "processing_server_key_address"  # the address the saved key belongs to
KEY_FILE = "processing_server.key"  # in the data folder, encrypted for the Windows user (protected.py)
LAPTOP, SERVER, WAIT = "laptop", "server", "wait"

# How a run ended (RemoteRun.outcome).
DONE, FAILED, FALLBACK, CANCELLED = "done", "failed", "fallback", "cancelled"

TIMEOUT = 15.0  # seconds for a short request, and for each read or write of a long one
CANCEL_TIMEOUT = 3.0  # seconds the app waits, as it quits, for the server to take the job back
EVENTS_WAIT = 20.0  # seconds the server holds a request for progress before answering with none
GIVE_UP_AFTER = 120.0  # seconds without an answer from the server, part way through, before the laptop takes over
MAX_ANSWER = 1024**2  # an ordinary answer: some JSON
MAX_RESULT = 2 * 1024**3  # the zip of what the pipeline wrote
MAX_RESULT_FILE = 1024**3


class ServerError(Exception):
    """The server could not be used for this meeting: it cannot be reached, refused, or failed for
    reasons of its own. The meeting can still be processed on the laptop."""


class Refused(ServerError):
    """The server answered and said no: `status` is its HTTP status and `answer` the JSON it sent with it
    (the shared library says there who already has a name, say)."""

    def __init__(self, message: str, status: int, answer: dict | None = None):
        super().__init__(message)
        self.status = status
        self.answer = answer or {}


class Unreachable(ServerError):
    """No answer at all: the server is off, or this laptop is not on its network."""


class SendAgain(Unreachable):
    """The server lost the job without it failing on the meeting (it restarted part way, say) and asks for it
    to be sent again. Handled as no answer: a laptop set to wait for the server sends it again when it answers."""


class JobFailed(Exception):
    """The pipeline itself failed on the meeting, on the server. It would fail on the laptop too."""


class Cancelled(Exception):
    pass


# Settings


def use_server(db) -> bool:
    return db.get_setting(WHERE_SETTING, LAPTOP) == SERVER


def fallback(db) -> str:
    """What to do when the server cannot be used: process on the laptop (LAPTOP) or wait for it (WAIT)."""
    return WAIT if db.get_setting(FALLBACK_SETTING, LAPTOP) == WAIT else LAPTOP


def address(db) -> str:
    return (db.get_setting(ADDRESS_SETTING, "") or "").strip()


def address_problem(text: str) -> str | None:
    """Why this server address cannot be used, in words for the user; None when it can. Recordings
    and the key travel to it, so only https will do, except for a server on this computer."""
    parts = urlparse(text.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "Enter the server's web address, starting with https://, for example https://afterword.example.org:8443."
    if parts.scheme == "http" and not is_local(text):
        return "The server's address must start with https://, so recordings are encrypted on their way to it."
    if parts.query or parts.fragment or parts.username:
        return "Enter only the server's address, without anything after a ? or # and without a name or password."
    return None


def normal_fingerprint(text: str | None) -> str | None:
    """A certificate's SHA-256 fingerprint as typed (with or without colons or spaces), as 64 lower-case
    hex digits; None when blank. Raises ValueError when it is not a fingerprint."""
    cleaned = "".join((text or "").split()).replace(":", "").lower()
    if not cleaned:
        return None
    if len(cleaned) != 64 or any(c not in "0123456789abcdef" for c in cleaned):
        raise ValueError("A certificate fingerprint is 64 letters and digits (SHA-256), as your IT team gives it.")
    return cleaned


def save_key(db, data_dir: Path, key: str, server_address: str) -> None:
    """Keep the server key, encrypted, tied to the address it was given for."""
    write_private(Path(data_dir) / KEY_FILE, key.strip().encode("utf-8"))
    db.set_setting(KEY_ADDRESS_SETTING, server_address.strip())


def saved_key(db, data_dir: Path, server_address: str) -> str | None:
    """The saved key, if it belongs to `server_address`: a key never goes to an address it was not given for."""
    saved = read_private(Path(data_dir) / KEY_FILE)
    if not saved:
        return None
    if same_address_form(db.get_setting(KEY_ADDRESS_SETTING, "") or "") != same_address_form(server_address):
        return None
    return saved.decode("utf-8", errors="replace").strip() or None


def has_key(data_dir: Path) -> bool:
    return (Path(data_dir) / KEY_FILE).is_file()


def forget_key(db, data_dir: Path) -> None:
    (Path(data_dir) / KEY_FILE).unlink(missing_ok=True)
    db.set_setting(KEY_ADDRESS_SETTING, "")


# Talking to the server


class Client:
    """The server's /v1 interface, over HTTPS checked against Windows' trusted certificates, or against
    the one fingerprint given in Settings for a server whose certificate is its own."""

    def __init__(self, server_address: str, key: str, fingerprint: str | None = None, timeout: float = TIMEOUT):
        problem = address_problem(server_address)
        if problem:
            raise ServerError(problem)
        parts = urlparse(server_address.strip())
        self._https = parts.scheme == "https"
        self._host = parts.hostname
        self._port = parts.port or (443 if self._https else 80)
        self._base = parts.path.rstrip("/")
        self._key = key
        self._fingerprint = fingerprint
        self._timeout = timeout

    def _connect(self, timeout: float) -> http.client.HTTPConnection:
        if not self._https:
            connection = http.client.HTTPConnection(self._host, self._port, timeout=timeout)
            connection.connect()
            return connection
        context = ssl.create_default_context()  # on Windows this trusts what Windows trusts, the organisation's own authority included
        if self._fingerprint:
            # The certificate is checked by its fingerprint below instead: a server with a certificate of its own.
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        connection = http.client.HTTPSConnection(self._host, self._port, timeout=timeout, context=context)
        connection.connect()
        if self._fingerprint:
            seen = hashlib.sha256(connection.sock.getpeercert(binary_form=True) or b"").hexdigest()
            if seen != self._fingerprint:
                connection.close()
                raise ServerError(
                    "The processing server's certificate is not the one set up in Settings, so nothing was sent. "
                    "If your IT team has changed it, enter the new fingerprint."
                )
        return connection

    def call(
        self,
        method: str,
        path: str,
        body=None,
        headers: dict | None = None,
        timeout: float | None = None,
        into: Path | None = None,
        limit: int = MAX_ANSWER,
        raw: bool = False,
    ):
        """Make a request and return its JSON answer (None for an empty one), of at most `limit` bytes. With
        `into`, the answer is written to that file instead; with `raw`, it is returned as bytes."""
        url = self._base + path
        sent = {"Authorization": f"Bearer {self._key}", "User-Agent": "Afterword", **(headers or {})}
        try:
            connection = self._connect(timeout or self._timeout)
        except ssl.SSLCertVerificationError:
            raise ServerError(
                "This computer does not trust the processing server's certificate, so nothing was sent. Ask your IT "
                "team to install the certificate of the authority that issued it, or for its fingerprint to enter in Settings."
            ) from None
        except ServerError:
            raise
        except (OSError, http.client.HTTPException) as error:
            raise Unreachable(f"The processing server could not be reached ({error}).") from None
        try:
            try:
                connection.request(method, url, body=body, headers=sent)
                response = connection.getresponse()
                if response.status >= 300:
                    raise self._refusal(response)
                if into is not None:
                    self._save(response, into)
                    return None
                data = response.read(limit + 1)
            except (OSError, http.client.HTTPException) as error:
                raise Unreachable(f"The connection to the processing server was lost ({error}).") from None
            if len(data) > limit:
                raise ServerError("The processing server's answer was too large.")
            if raw:
                return data
            if not data:
                return None
            try:
                return json.loads(data)
            except ValueError:
                raise ServerError("The processing server's answer could not be read. Is the address right?") from None
        finally:
            connection.close()

    @staticmethod
    def _refusal(response) -> Refused:
        try:
            answer = json.loads(response.read(64 * 1024))
        except (ValueError, OSError, http.client.HTTPException):
            answer = None
        answer = answer if isinstance(answer, dict) else {}
        message = answer.get("error") if isinstance(answer.get("error"), str) else None
        if response.status == 401:
            text = message or "The processing server did not accept this laptop's key."
        elif message:
            text = f"The processing server refused: {message}"
        else:
            text = f"The processing server answered {response.status} {response.reason}."
        return Refused(text, response.status, answer)

    @staticmethod
    def _save(response, path: Path) -> None:
        size = 0
        with open(path, "wb") as file:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_RESULT:
                    raise ServerError("The transcript the processing server sent was too large.")
                file.write(chunk)

    def health(self) -> dict:
        answer = self.call("GET", "/v1/health")
        if not isinstance(answer, dict) or answer.get("server") != "afterword":
            raise ServerError("That address is not an Afterword processing server.")
        return answer

    def create_job(self, meeting: dict, context: dict, library: bool = False) -> str:
        """`library`: this laptop shares its meetings, so the server files the tracks in the shared library
        once the job is done, and the laptop need not send them again (app/library_meetings.py)."""
        body = json.dumps({"meeting": meeting, "context": context, **({"library": True} if library else {})}).encode("utf-8")
        answer = self.call("POST", "/v1/jobs", body=body, headers={"Content-Type": "application/json"}, timeout=60)
        if not isinstance(answer, dict) or not isinstance(answer.get("id"), str):
            raise ServerError("The processing server's answer could not be read.")
        return answer["id"]

    def upload(self, job: str, track: str, path: Path) -> None:
        digest = hashlib.sha256()
        with open(path, "rb") as file:
            while chunk := file.read(1024 * 1024):
                digest.update(chunk)
        with open(path, "rb") as file:
            headers = {
                "Content-Type": "audio/flac",
                "Content-Length": str(os.fstat(file.fileno()).st_size),
                "X-Content-SHA256": digest.hexdigest(),
            }
            self.call("PUT", f"/v1/jobs/{quote(job)}/tracks/{quote(track)}", body=file, headers=headers, timeout=60)

    def start(self, job: str) -> None:
        self.call("POST", f"/v1/jobs/{quote(job)}/start")

    def events(self, job: str, after: int, wait: float = EVENTS_WAIT) -> dict:
        answer = self.call("GET", f"/v1/jobs/{quote(job)}/events?after={after}&wait={wait:g}", timeout=wait + TIMEOUT)
        if not isinstance(answer, dict) or not isinstance(answer.get("events"), list):
            raise ServerError("The processing server's answer could not be read.")
        return answer

    def result(self, job: str, into: Path) -> None:
        self.call("GET", f"/v1/jobs/{quote(job)}/result", into=into, timeout=60)

    def delete(self, job: str) -> None:
        self.call("DELETE", f"/v1/jobs/{quote(job)}")


def client_for(db, data_dir: Path) -> Client:
    """A client from the saved settings. Raises ServerError when they are not complete."""
    server_address = address(db)
    problem = address_problem(server_address)
    if problem:
        raise ServerError(f"The processing server is not set up: {problem}")
    key = saved_key(db, data_dir, server_address)
    if not key:
        raise ServerError("No key is saved for the processing server's address. Paste it under Settings, Processing server.")
    try:
        fingerprint = normal_fingerprint(db.get_setting(FINGERPRINT_SETTING, ""))
    except ValueError as error:
        raise ServerError(str(error)) from None
    return Client(server_address, key, fingerprint)


def check_server(client: Client) -> dict:
    """Ask the server how it is, and refuse it when its voiceprints would not match this laptop's.
    Returns its health answer."""
    health = client.health()
    mine = job_context.voiceprint_model()
    if mine is None or health.get("voiceprint_model") != mine:
        raise ServerError(
            "The processing server has a different version of Afterword's voice model, so voices would not be "
            "recognised. Meetings are not sent to it until the two match."
        )
    return health


def unpack(archive_path: Path, folder: Path) -> None:
    """Put the files of the server's answer into the meeting folder. Only the files the pipeline writes
    are taken, each by its exact name, so the answer cannot write anywhere else. meeting.json stays the
    laptop's own; only a length the pipeline worked out is copied into it."""
    folder = Path(folder)
    with zipfile.ZipFile(archive_path) as archive:
        entries = {info.filename: info for info in archive.infolist()}
        if TRANSCRIPT_JSON not in entries:
            raise ServerError("The processing server's answer had no transcript in it.")
        for name in job_context.RESULT_FILES:
            info = entries.get(name)
            if info is None:
                continue
            if info.file_size > MAX_RESULT_FILE:
                raise ServerError("A file in the processing server's answer was too large.")
            data = archive.read(info)
            if name == MEETING_JSON:
                _take_duration(folder / MEETING_JSON, data)
                continue
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_name(target.name + ".partial")
            partial.write_bytes(data)
            os.replace(partial, target)


def _take_duration(path: Path, data: bytes) -> None:
    try:
        theirs = json.loads(data)
        mine = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    duration = theirs.get("duration") if isinstance(theirs, dict) else None
    if isinstance(mine, dict) and mine.get("duration") is None and isinstance(duration, (int, float)):
        mine["duration"] = duration
        write_json(path, mine)


def reachable(db, data_dir: Path) -> bool:
    """Whether the server answers and can be used now (for meetings waiting for it)."""
    try:
        check_server(client_for(db, data_dir))
    except ServerError:
        return False
    return True


class RemoteRun(threading.Thread):
    """Processes one meeting on the server, on a thread of its own.

    `lines` gets progress as JSON lines, in the pipeline's own form, so the processing panel shows it
    as it shows the pipeline's. When the thread ends, `outcome` is DONE (the transcript is in the
    folder), FAILED (the pipeline failed on the meeting; `message` says why), FALLBACK (the server
    could not be used; `message` says why, and the laptop may process it) or CANCELLED.
    """

    def __init__(self, folder: str | Path, db_path: Path, data_dir: Path):
        super().__init__(name="remote-processing", daemon=True)
        self.folder = Path(folder)
        self._db_path = Path(db_path)
        self._data_dir = Path(data_dir)
        self.lines: queue.Queue[str] = queue.Queue()
        self.outcome: str | None = None
        self.message = ""
        # With FALLBACK: the server gave no answer at all, so waiting for it may help. Otherwise it answered
        # and refused (a key it does not know, a certificate not trusted, a meeting too large), and
        # waiting would only repeat that.
        self.unreachable = False
        self._cancelled = threading.Event()
        self._client: Client | None = None
        self._job: str | None = None

    def cancel(self) -> None:
        """Stop, because the app is quitting. The server is told to delete the job now, briefly, as this
        thread may not get the chance: it may be waiting on the server, and ends with the app."""
        self._cancelled.set()
        job, client = self._job, self._client
        if job is not None and client is not None:
            try:
                client.call("DELETE", f"/v1/jobs/{quote(job)}", timeout=CANCEL_TIMEOUT)
            except ServerError:
                pass  # the server deletes it after a day

    def _say(self, **event) -> None:
        self.lines.put(json.dumps(event))

    def _check_cancel(self) -> None:
        if self._cancelled.is_set():
            raise Cancelled()

    def run(self) -> None:
        try:
            self._run()
            self.outcome = DONE
        except Cancelled:
            self.outcome = CANCELLED
        except Exception as error:  # noqa: BLE001 - the laptop takes over rather than the meeting being lost
            if self._cancelled.is_set():
                # Asked to stop: cancel() has the server delete the job at once, so a request made meanwhile
                # (such as asking for progress) fails because the job is gone. That is the stop, not a fault.
                self.outcome = CANCELLED
            elif isinstance(error, JobFailed):
                self.outcome, self.message = FAILED, str(error)
            elif isinstance(error, ServerError):
                self.outcome, self.message = FALLBACK, str(error)
                self.unreachable = isinstance(error, Unreachable)
            else:
                self.outcome, self.message = FALLBACK, f"Sending the meeting to the processing server went wrong ({type(error).__name__}: {error})."
        finally:
            if self._job is not None and self._client is not None:
                try:
                    self._client.delete(self._job)  # the server deletes it anyway after a day
                except ServerError:
                    pass

    def _run(self) -> None:
        from app import library_sync  # here, as it uses this module

        db = Database(self._db_path)
        try:
            self._client = client_for(db, self._data_dir)
            context = job_context.from_database(db)
            sharing = library_sync.meetings_on(db)
            listed = next((m for m in db.meetings() if Path(m.folder) == self.folder), None)
        finally:
            db.close()
        self._say(stage="connect")
        check_server(self._client)
        self._check_cancel()

        meeting = json.loads((self.folder / MEETING_JSON).read_text(encoding="utf-8"))
        tracks = {}
        from app.pipeline.audio import repair, unfinished  # soundfile only, no models

        for name, filename in TRACK_FILES.items():
            path = self.folder / filename
            if path.is_file():
                if unfinished(path):
                    repair(path)  # what the pipeline would do first; the server then gets a whole file
                tracks[name] = path
        if not tracks:
            raise JobFailed(f"No recording found in {self.folder} (expected {' and '.join(TRACK_FILES.values())})")

        if sharing and listed is not None and listed.uid:
            # The meeting's permanent id and start as the list has them, which is what the laptop shares it under
            # (a meeting recorded before ids were written has none in its meeting.json).
            meeting = {**meeting, "uid": listed.uid, "started_at": listed.started_at or meeting.get("started_at")}
        self._job = self._client.create_job(meeting, context, library=sharing and bool(meeting.get("uid")))
        self._say(stage="upload")
        for name, path in tracks.items():
            self._check_cancel()
            self._client.upload(self._job, name, path)
        self._client.start(self._job)
        self._follow()

        self._say(stage="download")
        partial = self.folder / "server-result.zip.partial"
        try:
            self._client.result(self._job, partial)
            self._check_cancel()
            try:
                unpack(partial, self.folder)
            except (zipfile.BadZipFile, OSError) as error:
                raise ServerError(f"The transcript from the processing server could not be read ({error}).") from None
        finally:
            partial.unlink(missing_ok=True)
        try:
            self._client.delete(self._job)
        except ServerError:
            pass  # the server deletes it after a day
        self._job = None
        self._say(stage="done")

    def _follow(self) -> None:
        """Pass on the server's progress until the job is done. A short loss of the network is waited
        out; a long one gives the meeting back to the laptop."""
        after, silent_since, ahead = 0, None, None
        while True:
            self._check_cancel()
            try:
                answer = self._client.events(self._job, after)
            except Unreachable:
                silent_since = silent_since or time.monotonic()
                if time.monotonic() - silent_since > GIVE_UP_AFTER:
                    raise
                self._cancelled.wait(2)
                continue
            silent_since = None
            for event in answer["events"]:
                # "done" is said once the transcript is in the folder; an error comes with the job's state below.
                if isinstance(event, dict) and event.get("stage") not in ("done", "error"):
                    self.lines.put(json.dumps(event))
            after = answer.get("next", after)
            state = answer.get("state")
            if state == "queued" and answer.get("position") != ahead:
                ahead = answer.get("position")
                self._say(stage="queued", ahead=ahead)
            if state == "done":
                return
            if state == "failed":
                message = answer.get("error") or "Processing failed on the processing server."
                if answer.get("retry"):
                    raise SendAgain(message)  # not the meeting's fault: sent again, or done here, as Settings say
                raise JobFailed(message)
