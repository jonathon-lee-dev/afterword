"""Keeping this computer's people and voiceprints in step with the shared library on the processing server
(docs/shared-library-design.md, step 3).

Off unless ticked under Settings, Processing server. Once it is on, every person and voiceprint here is
offered to the library, and every one the library holds comes here, so a voice named on any computer is
recognised on all of them. Forgetting a person or deleting a voiceprint here deletes it in the library, and
a deletion made elsewhere is made here: the voice also goes from the meetings' files (app/store/forget.py).

Nothing waits for the server. The app works with its own copies, and what changed while the server could
not be reached is sent when it can.

How a pass goes (Sync.run_once):

1. Ask the library what changed since the last change seen here, all of it before acting on any. A library
   with another id, or one whose changes stop short of what was seen (put back from a backup), is joined
   again from the start: what is here is offered to it as this computer's own.
2. Take what came: deletions first, then people, then voiceprints. A person the library has that is not
   here yet is matched with one of this computer's own, which then takes the library's id: by email first,
   then by name when their voices match or one of the two has none. Two people of the same name and
   different voices stay two: the one here is renamed "Name (2)". This computer's owner is matched by name
   only when both have voices and they match: with no voice yet, they too are renamed "Name (2)", and the
   app says so until they choose another name. A change made here and not yet sent is
   kept, and sent next: the later change wins.
3. Send what changed here: deletions, then people, then voiceprints. The library refuses a name or email
   someone else has; the one here is then renamed, or loses the email, and is sent again.
4. Fetch a few voiceprints' clips, so the People page can play them. The rest come on later passes.

Nothing here touches Qt. LibrarySync runs the passes on a thread of its own, with its own connection to
the database, and says when the people here have changed.
"""

import base64
import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import numpy as np

from app import remote
from app.ai import same_address_form
from app.library_meetings import MEETINGS_SETTING, MeetingSync
from app.store.db import Database
from app.store.ids import MEETING, PERSON, VOICEPRINT, valid_uid
from app.store.paths import MEETINGS_DIR

log = logging.getLogger("afterword.library")

# Settings (the app's settings table).
ON_SETTING = "library_on"  # "1" when this computer shares its people and voices
CURSOR_SETTING = "library_cursor"  # the last change seen in the library
ID_SETTING = "library_id"  # the library's own id, as it gave it
ADDRESS_SETTING = "library_address"  # the server the two above belong to
# The name this computer's owner was given to make way for someone else's of the same name, "Alex (2)", so
# the app can say so while they still have it (app/ui/people_view.py, app/ui/main_window.py).
OWNER_RENAMED_SETTING = "library_owner_renamed"
OWNER_RENAMED_NOTED_SETTING = "library_owner_renamed_noted"  # that name, once a note by the clock has said so

WAIT = 5.0  # seconds the server holds a request for changes when nothing here waits to be sent
CLIPS_PER_PASS = 20
MAX_CHANGES = 16 * 1024**2  # bytes in one answer of changes: 500 voiceprints, with room to spare
RETRY_SECONDS = (5, 10, 30, 60)  # waits after the server could not be reached, one after another
REFUSED_SECONDS = 60  # wait after the server answered and refused
HEALTH_EVERY = 50  # passes between checks that the server still keeps a library and has the same voice model
DEFAULT_THRESHOLD = 0.7  # app/pipeline/voiceprints.py's MATCH_THRESHOLD, unless Settings change it


def is_on(db) -> bool:
    return db.get_setting(ON_SETTING, "0") == "1"


def meetings_on(db) -> bool:
    """Whether this computer's meetings are shared too (app/library_meetings.py). Only with people and voices."""
    return is_on(db) and db.get_setting(MEETINGS_SETTING, "0") == "1"


def person_sent(name: str, email: str | None) -> str:
    """What the library agreed for a person, as kept in the database's `shared` table."""
    return json.dumps([name, email])


def voiceprint_sent(person: str, meeting: str | None, track_type: str | None, has_clip: bool) -> str:
    """The same for a voiceprint. Its voice is not in it: a voiceprint's voice never changes."""
    return json.dumps([person, meeting, track_type, bool(has_clip)])


def _similar(ours: list[np.ndarray], theirs: list[np.ndarray], threshold: float) -> bool:
    """Whether any voice of one list is as close to one of the other as naming a speaker needs."""
    for a in ours:
        for b in theirs:
            if len(a) != len(b):
                continue
            norm = float(np.linalg.norm(a) * np.linalg.norm(b))
            if norm and float(np.dot(a, b)) / norm >= threshold:
                return True
    return False


def check_library(client: remote.Client) -> dict:
    """Ask the server how it is; refuse it unless it keeps a library and has this computer's voice model."""
    health = remote.check_server(client)
    if not health.get("library"):
        raise remote.ServerError(
            "The processing server does not keep a shared library, so people and voices are not shared. "
            "Your IT team can switch it on (server/README.md)."
        )
    return health


class Sync:
    """One pass of keeping a database in step with the library (see the module's description)."""

    def __init__(self, db: Database, client: remote.Client, data_dir: Path | None = None, wanted: set[str] | None = None):
        self.db = db
        self.client = client
        self.changed = False  # people or voiceprints here changed in this pass
        # The meetings' part of the pass, with the data folder they are kept in; `wanted` names the meetings whose
        # sound is asked for here.
        self.meetings = (
            MeetingSync(db, client, Path(data_dir), Path(data_dir) / MEETINGS_DIR, wanted) if data_dir is not None else None
        )
        self._meeting_uids: dict[int, str] = {}  # each meeting's permanent id, by its number here

    # The library's calls

    def _changes(self, after: int, wait: float) -> dict:
        answer = self.client.call(
            "GET", f"/v1/library/changes?after={after}&wait={wait:g}", timeout=wait + remote.TIMEOUT, limit=MAX_CHANGES
        )
        if not isinstance(answer, dict) or not isinstance(answer.get("next"), int):
            raise remote.ServerError("The processing server's answer could not be read.")
        return answer

    def _put(self, path: str, body: dict) -> dict:
        data = json.dumps(body).encode("utf-8")
        answer = self.client.call("PUT", path, body=data, headers={"Content-Type": "application/json"}, timeout=60)
        return answer if isinstance(answer, dict) else {}

    # A pass

    def run_once(self, wait: float = 0.0) -> bool:
        """One pass. Returns whether the people or voiceprints here changed."""
        self._join_check()
        if self.db.shared_deletions() or self._unsent_people() or self._unsent_voiceprints():
            wait = 0.0  # something here waits to be sent: no waiting for news first
        people, prints, meetings, files, cursor = self._pull(wait)
        if people or prints:
            self._take(people, prints)
        if self.meetings is not None:
            self.meetings.take(meetings, files)
        self.db.set_setting(CURSOR_SETTING, str(cursor))
        sharing_meetings = self.meetings is not None and meetings_on(self.db)
        if sharing_meetings:
            self.meetings.settle()
        self._send_deletions()
        self._send_people()
        self._send_voiceprints()
        if sharing_meetings:
            self.meetings.send()
        self._fetch_clips()
        if self.meetings is not None and self.meetings.changed:
            self.changed = True
        return self.changed

    def _join_check(self) -> None:
        """A different server from the one this computer was in step with: start again with it."""
        here = same_address_form(remote.address(self.db))
        if self.db.get_setting(ADDRESS_SETTING, "") != here:
            self._leave()
            self.db.set_setting(ADDRESS_SETTING, here)

    def _leave(self) -> None:
        self.db.leave_library()
        self.db.set_setting(CURSOR_SETTING, "0")
        self.db.set_setting(ID_SETTING, "")

    def _pull(self, wait: float) -> tuple[list, list, list, list, int]:
        """Everything changed in the library since the last change seen here, every page of it."""
        cursor = int(self.db.get_setting(CURSOR_SETTING, "0") or 0)
        people: list[dict] = []
        prints: list[dict] = []
        meetings: list[dict] = []
        files: list[dict] = []
        while True:
            answer = self._changes(cursor, wait)
            wait = 0.0
            library = answer.get("library")
            known = self.db.get_setting(ID_SETTING, "")
            if (known and library != known) or int(answer.get("newest", cursor)) < cursor:
                log.info("library: not the one this computer was in step with; joining it again")
                self._leave()
                cursor, people, prints, meetings, files = 0, [], [], [], []
                self.db.set_setting(ID_SETTING, library or "")
                continue
            if not known and library:
                self.db.set_setting(ID_SETTING, library)
            people += [item for item in answer.get("people", []) if isinstance(item, dict) and valid_uid(PERSON, item.get("uid"))]
            prints += [item for item in answer.get("voiceprints", []) if isinstance(item, dict) and valid_uid(VOICEPRINT, item.get("uid"))]
            meetings += [item for item in answer.get("meetings", []) if isinstance(item, dict)]
            files += [item for item in answer.get("files", []) if isinstance(item, dict)]
            cursor = max(cursor, answer["next"])
            if not answer.get("more"):
                return people, prints, meetings, files, cursor

    # Taking what came from the library

    def _take(self, people: list[dict], prints: list[dict]) -> None:
        # Deleted here and not yet in the library: a change to it there does not bring it back.
        pending = {uid for uid, _ in self.db.shared_deletions()}
        people = [item for item in people if item["uid"] not in pending or item.get("deleted")]
        prints = [item for item in prints if item["uid"] not in pending or item.get("deleted")]
        for item in people:
            if item.get("deleted"):
                self._forget_person(item["uid"])
        for item in prints:
            if item.get("deleted"):
                self._delete_voiceprint(item["uid"], forgotten=bool(item.get("forgotten", True)))
        voices: dict[str, list[np.ndarray]] = {}
        for item in prints:
            if not item.get("deleted") and isinstance(item.get("embedding"), str):
                voices.setdefault(item.get("person"), []).append(self._voice(item))
        for item in people:
            if not item.get("deleted"):
                self._take_person(item, voices.get(item["uid"], []))
        meetings = self.db.meeting_numbers()
        self._meeting_uids = {number: uid for uid, number in meetings.items()}
        for item in prints:
            if not item.get("deleted"):
                self._take_voiceprint(item, meetings)

    @staticmethod
    def _voice(item: dict) -> np.ndarray:
        try:
            return np.frombuffer(base64.b64decode(item["embedding"]), dtype="<f4").astype(np.float32)
        except (ValueError, TypeError):
            return np.zeros(0, dtype=np.float32)

    def _forget_person(self, uid: str) -> None:
        person = self.db.person_with_uid(uid)
        self.db.unshare(uid)
        if person is None:
            return
        self.db.delete_person(person.id)  # their voice goes from this computer's meetings' files too
        if person.is_owner:
            # Forgotten on another computer, but still who uses this one: "Your name" stays, with no voice.
            self.db.set_owner(person.name, person.email)
        self.changed = True

    def _delete_voiceprint(self, uid: str, forgotten: bool) -> None:
        row = self.db.voiceprint_with_uid(uid)
        self.db.unshare(uid)
        if row is None:
            return
        if forgotten:
            self.db.delete_voiceprint(row[0])  # and the same voice in the meeting it was learned from
        else:
            self.db.drop_voiceprint(row[0])  # only made room for a newer one on another computer
        self.changed = True

    def _take_person(self, item: dict, voices: list[np.ndarray]) -> None:
        uid, name, email = item["uid"], (item.get("name") or "").strip(), item.get("email")
        if not name:
            return
        sent = person_sent(name, email)
        known = self.db.shared_row(uid)
        person = self.db.person_with_uid(uid)
        if person is None:
            person = self._match(name, email, voices, self.db.shared_state())
            if person is not None:
                if not self.db.set_uid("people", person.id, uid):
                    return
                person = self.db.person(person.id)
                # Their name and email as the library has them; an email only this computer knew is kept, and sent.
                self.db.update_person_from_library(person.id, person, name, email or person.email)
                self.db.mark_shared(uid, sent)
                self.changed = True
                return
            self.db.add_person_from_library(uid, name, email)
            self.db.mark_shared(uid, sent)
            self.changed = True
            return
        if known is not None and known[0] != person_sent(person.name, person.email):
            return  # changed here since the library last agreed: this computer's change is sent instead
        if known is None and person_sent(person.name, person.email) != sent:
            return  # the library was joined again: what is here is offered to it
        if (person.name, person.email) != (name, email):
            if not self.db.update_person_from_library(person.id, person, name, email):
                return  # changed here this moment: taken next pass
            self.changed = True
        self.db.mark_shared(uid, sent)

    def _match(self, name: str, email: str | None, voices: list[np.ndarray], state: dict):
        """One of this computer's own people (not yet in the library) who is this person of the library's, or
        None. When someone here has the name but is plainly someone else, they are renamed to make way."""
        own = [person for person in self.db.people() if person.uid not in state]
        found = self.db.person_with_email(email)
        if found is not None and found.uid not in state:
            return found
        same_name = [person for person in own if person.name.casefold() == name.casefold()]
        if not same_name:
            return None
        person = same_name[0]
        if person.email and email and person.email != email:
            self._rename_aside(person)  # two people with different emails are two people
            return None
        ours = self.db.person_embeddings(person.id)
        threshold = float(self.db.get_setting("match_threshold", str(DEFAULT_THRESHOLD)) or DEFAULT_THRESHOLD)
        if person.is_owner:
            # Whoever uses this computer is the library's person of the same name only with the same email
            # (found above) or the same voice. Two Alexes on two laptops, or a new laptop whose owner has no
            # voice yet, must never become one person: their voices would be mixed, and renaming one would
            # rename the other.
            if ours and voices and _similar(ours, voices, threshold):
                return person
        elif not ours or not voices or _similar(ours, voices, threshold):
            return person
        self._rename_aside(person)
        return None

    def _rename_aside(self, person) -> None:
        """Give one of this computer's people a name nobody has, "Priya (2)", so a different person of the
        library's can have theirs. Merged or renamed by hand on the People page, if they were the same.
        When it is the owner, the app says so while they keep that name (OWNER_RENAMED_SETTING)."""
        number = 2
        while self.db.person_named(f"{person.name} ({number})") is not None:
            number += 1
        name = f"{person.name} ({number})"
        if self.db.rename_person(person.id, name) and person.is_owner:
            self.db.set_setting(OWNER_RENAMED_SETTING, name)
        self.changed = True

    def _take_voiceprint(self, item: dict, meetings: dict[str, int]) -> None:
        uid = item["uid"]
        person = self.db.person_with_uid(item.get("person") or "")
        if person is None:
            return  # their person was not taken (no name, say): tried again when the library next changes them
        meeting_uid = item.get("meeting")
        meeting_id = meetings.get(meeting_uid) if meeting_uid else None
        track_type = item.get("track_type")
        has_clip = bool(item.get("has_clip"))
        sent = voiceprint_sent(person.uid, meeting_uid, track_type, has_clip)
        known = self.db.shared_row(uid)
        row = self.db.voiceprint_with_uid(uid)
        if row is None:
            voice = self._voice(item)
            if not len(voice):
                return
            same = self.db.voiceprint_with_voice(voice)
            if same is not None and self.db.shared_row(same[1]) is not None:
                return  # the library has this voice under two ids for a moment; the second goes in its next change
            if same is not None:
                if not self.db.set_uid("voiceprints", same[0], uid):
                    return
                row = self.db.voiceprint_with_uid(uid)
            else:
                if self.db.add_voiceprint_from_library(uid, person.id, voice, track_type, meeting_id, item.get("created_at")):
                    self.db.mark_shared(uid, sent, meeting_uid, clip_wanted=has_clip)
                    self.changed = True
                return
        elif known is not None and known[0] != self._voiceprint_here(row, known):
            return  # changed here since the library last agreed: this computer's change is sent instead
        local_id, person_id, local_track, local_meeting, local_clip = row
        # A meeting the library no longer ties it to (deleted) is untied here too; one that is not on this
        # computer leaves it as it is.
        wanted_meeting = (meeting_id if meeting_id is not None else local_meeting) if meeting_uid else None
        if (person_id, local_track, local_meeting) != (person.id, track_type, wanted_meeting):
            self.db.update_voiceprint_from_library(local_id, person.id, track_type, wanted_meeting)
            self.changed = True
        if self.db.voiceprint_with_uid(uid) is not None:  # not dropped to keep the person's newest ten
            self.db.mark_shared(uid, sent, meeting_uid, clip_wanted=has_clip and not local_clip)

    def _voiceprint_here(self, row: tuple, known: tuple) -> str:
        """What the library would have agreed for a voiceprint as it is here now (see voiceprint_sent)."""
        local_id, person_id, track_type, meeting_id, has_clip = row
        person = self.db.person(person_id)
        meeting = self._meeting_uids.get(meeting_id) if meeting_id is not None else None
        return voiceprint_sent(person.uid if person else "", meeting or known[1], track_type, bool(has_clip) or known[2])

    # Sending what changed here

    def _unsent_people(self) -> list:
        state = self.db.shared_state()
        return [person for person in self.db.people() if state.get(person.uid, ("",))[0] != person_sent(person.name, person.email)]

    def _unsent_voiceprints(self) -> list[tuple]:
        """(id, permanent id, the body to send, what the library will then have agreed, its meeting, whether the
        clip is sent) for each voiceprint changed here, whose person the library already has."""
        state = self.db.shared_state()
        unsent = []
        for local_id, uid, person, track_type, meeting, created_at, has_clip in self.db.library_voiceprints():
            if person not in state:
                continue  # its person is sent first
            known = state.get(uid)
            meeting = meeting or (known[1] if known else None)
            wanted = bool(known and known[2])
            sent = voiceprint_sent(person, meeting, track_type, bool(has_clip) or wanted)
            if known and known[0] == sent:
                continue
            send_clip = bool(has_clip) and not (known and json.loads(known[0])[3])
            body = {"person": person, "track_type": track_type, "meeting": meeting, "created_at": created_at}
            unsent.append((local_id, uid, body, sent, meeting, send_clip))
        return unsent

    def _send_deletions(self) -> None:
        for uid, forget in self.db.shared_deletions():
            if uid.startswith(PERSON + "_"):
                path = f"/v1/library/people/{quote(uid)}"
            elif uid.startswith(MEETING + "_"):
                path = f"/v1/library/meetings/{quote(uid)}?forget_voices={int(forget)}"
            else:
                path = f"/v1/library/voiceprints/{quote(uid)}?forget={int(forget)}"
            try:
                self.client.call("DELETE", path)
            except remote.Refused as error:
                if error.status not in (404, 410):  # gone already, or never reached the library
                    raise
            self.db.deletion_sent(uid)

    def _send_people(self) -> None:
        for person in self._unsent_people():
            try:
                self._put(f"/v1/library/people/{quote(person.uid)}", {"name": person.name, "email": person.email})
            except remote.Refused as error:
                self._person_refused(person, error)
                continue
            self.db.mark_shared(person.uid, person_sent(person.name, person.email))

    def _person_refused(self, person, error: remote.Refused) -> None:
        clash = error.answer.get("clash")
        if error.status == 410:  # forgotten on another computer while this one was away
            self._forget_person(person.uid)
        elif error.status == 409 and clash == "name":
            self._rename_aside(person)
        elif error.status == 409 and clash == "email":
            # Someone else in the library has the email: they keep it. The People page can put it back on
            # the right person, or the two can be made one by hand.
            if self.db.set_email(person.id, None):
                self.changed = True
        else:
            raise error

    def _send_voiceprints(self) -> None:
        for local_id, uid, body, sent, meeting, send_clip in self._unsent_voiceprints():
            embedding = self.db.voiceprint_embedding(local_id)
            if embedding is None:
                continue  # deleted this moment
            body = {**body, "embedding": base64.b64encode(np.asarray(embedding, dtype="<f4").tobytes()).decode("ascii")}
            if send_clip:
                clip = self.db.voice_clip(local_id)
                if clip is not None:
                    body["clip"] = base64.b64encode(clip).decode("ascii")
            try:
                self._put(f"/v1/library/voiceprints/{quote(uid)}", body)
            except remote.Refused as error:
                self._voiceprint_refused(local_id, uid, error)
                continue
            self.db.mark_shared(uid, sent, meeting)

    def _voiceprint_refused(self, local_id: int, uid: str, error: remote.Refused) -> None:
        clash = error.answer.get("clash")
        existing = error.answer.get("existing")
        if error.status == 410:
            self.db.unshare(uid)
            self.db.delete_voiceprint(local_id)
            self.changed = True
        elif error.status == 409 and clash == "voiceprint" and valid_uid(VOICEPRINT, existing):
            # Another computer sent the same voice first (the same speaker named on two computers): one voiceprint.
            if self.db.voiceprint_with_uid(existing) is not None:
                self.db.drop_voiceprint(local_id)
            else:
                self.db.set_uid("voiceprints", local_id, existing)  # and sent next pass, with this computer's details
            self.changed = True
        elif error.status == 409 and clash == "person":
            pass  # its person is not in the library yet: sent once they are
        else:
            raise error

    def _fetch_clips(self) -> None:
        wanted = [(uid, state) for uid, state in self.db.shared_state().items() if state[2]][:CLIPS_PER_PASS]
        for uid, (sent, meeting, _) in wanted:
            try:
                clip = self.client.call("GET", f"/v1/library/voiceprints/{quote(uid)}/clip", raw=True, limit=4 * 1024**2)
            except remote.Refused as error:
                if error.status != 404:
                    raise
                clip = None
            row = self.db.voiceprint_with_uid(uid)
            if row is None:
                continue
            if clip and clip[:4] == b"fLaC":
                self.db.set_voice_clip(row[0], clip)
                self.changed = True
            self.db.mark_shared(uid, sent, meeting, clip_wanted=False)


class LibrarySync(threading.Thread):
    """Keeps the database in step with the library for as long as the app runs, on a thread of its own.

    It does nothing while sharing is off in Settings, and starts again within moments of `wake()` once it is
    on. `changed` is called, on this thread, when people or voiceprints here changed because of the library;
    `status` says how it stands, in words for the user."""

    def __init__(self, db_path: Path, data_dir: Path, changed=None):
        super().__init__(name="library-sync", daemon=True)
        self._db_path = Path(db_path)
        self._data_dir = Path(data_dir)
        self._changed = changed or (lambda: None)
        self._stopping = threading.Event()
        self._wake = threading.Event()
        self._wanted: set[str] = set()  # meetings whose sound is asked for (want_sound)
        self.status = ""

    def want_sound(self, meeting_uid: str) -> None:
        """A meeting from the library was opened here: fetch its sound, if the library has it, on the next pass."""
        self._wanted.add(meeting_uid)
        self._wake.set()

    def stop(self) -> None:
        self._stopping.set()
        self._wake.set()

    def wake(self) -> None:
        """Settings changed: look at them again now, rather than after the wait."""
        self._wake.set()

    def _rest(self, seconds: float) -> None:
        self._wake.wait(seconds)
        self._wake.clear()

    def run(self) -> None:
        db = Database(self._db_path)
        try:
            self._loop(db)
        finally:
            db.close()

    def _loop(self, db: Database) -> None:
        failures, passes = 0, 0
        while not self._stopping.is_set():
            if not is_on(db):
                self.status = ""
                self._rest(3600)
                passes = 0
                continue
            try:
                client = remote.client_for(db, self._data_dir)
                if passes % HEALTH_EVERY == 0:
                    check_library(client)
                if not meetings_on(db):
                    self._wanted.clear()
                wait = 0.0 if not passes or self._wanted else WAIT
                changed = Sync(db, client, self._data_dir, self._wanted).run_once(wait=wait)
            except remote.Unreachable as error:
                passes = 0
                self.status = f"Not connected to the shared library: {error}"
                self._rest(RETRY_SECONDS[min(failures, len(RETRY_SECONDS) - 1)])
                failures += 1
                continue
            except remote.ServerError as error:
                passes, failures = 0, 0
                self.status = str(error)
                self._rest(REFUSED_SECONDS)
                continue
            except Exception as error:  # noqa: BLE001 - the app goes on with its own copies
                log.exception("library: a pass went wrong")
                passes, failures = 0, 0
                self.status = f"Keeping in step with the shared library went wrong ({type(error).__name__}: {error})."
                self._rest(REFUSED_SECONDS)
                continue
            failures = 0
            passes += 1
            self.status = f"In step with the shared library (checked at {datetime.now():%H:%M})."
            if changed:
                self._changed()
            if self._wake.is_set():
                self._wake.clear()
