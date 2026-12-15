"""Meetings kept in step with the shared library (app/library_meetings.py), with two laptops' data folders
and a real server on this computer."""

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

pytest.importorskip("fastapi")

from app import library_meetings, library_sync, remote  # noqa: E402
from app.store.ids import MEETING, new_uid  # noqa: E402
from app.store.paths import EMBEDDINGS_NPZ, MEETING_JSON, MEETINGS_DIR, TRANSCRIPT_JSON, new_meeting_folder  # noqa: E402
from tests.test_shared_library import Laptop, config, keys, server, voice  # noqa: E402,F401


class Sharing(Laptop):
    def __init__(self, *args):
        super().__init__(*args)
        self.db.set_setting(library_meetings.MEETINGS_SETTING, "1")
        self.wanted: set[str] = set()

    def sync(self) -> bool:
        return library_sync.Sync(self.db, remote.client_for(self.db, self.data), self.data, self.wanted).run_once()

    def record(self, speakers: dict[str, str], started="2026-12-15T09:30:00+11:00", status="done"):
        """A processed meeting: who spoke, by speaker id, named as people here."""
        uid = new_uid(MEETING)
        folder = new_meeting_folder(self.data / MEETINGS_DIR, datetime.fromisoformat(started))
        (folder / MEETING_JSON).write_text(json.dumps({"uid": uid, "started_at": started, "mode": "board-room"}), encoding="utf-8")
        listed = []
        for speaker, name in speakers.items():
            person = self.db.get_or_add_person(name)
            listed.append({"id": speaker, "name": name, "person_id": person.id, "track": "mic"})
        transcript = {"speakers": listed, "turns": [{"speaker": s, "start": 0.0, "end": 1.0, "text": "Hello.", "track": "mic"} for s in speakers]}
        (folder / TRANSCRIPT_JSON).write_text(json.dumps(transcript), encoding="utf-8")
        np.savez(folder / EMBEDDINGS_NPZ, **{speaker: voice(index) for index, speaker in enumerate(speakers)})
        sf.write(str(folder / "mic.flac"), np.zeros(1600, dtype=np.float32), 16_000, format="FLAC")
        self.db.add_meeting(folder, started, "board-room", status, uid=uid)
        return uid, folder

    def folder_of(self, uid: str):
        meeting = next((m for m in self.db.meetings() if m.uid == uid), None)
        return None if meeting is None else meeting.folder


@pytest.fixture
def a(tmp_path, server, keys):
    laptop = Sharing(tmp_path, "a", server.address, keys[0])
    yield laptop
    laptop.db.close()


@pytest.fixture
def b(tmp_path, server, keys):
    laptop = Sharing(tmp_path, "b", server.address, keys[1])
    yield laptop
    laptop.db.close()


def _transcript(folder) -> dict:
    return json.loads((folder / TRANSCRIPT_JSON).read_text(encoding="utf-8"))


def test_a_meeting_reaches_the_other_computer_and_its_sound_comes_when_asked(a, b):
    uid, folder = a.record({"S1": "Priya", "S2": "Tom"})
    a.sync()
    a.sync()  # the sound goes after the small files, one track a pass
    assert b.sync()
    assert b.folder_of(uid) is not None
    there = Path(b.folder_of(uid))
    speakers = {s["id"]: s for s in _transcript(there)["speakers"]}
    assert speakers["S1"]["person_id"] == b.person("Priya").id and speakers["S2"]["person_id"] == b.person("Tom").id
    assert (there / EMBEDDINGS_NPZ).is_file() and (there / MEETING_JSON).is_file()
    assert not (there / "mic.flac").exists()  # the sound waits until the meeting is opened here
    assert next(m for m in b.db.meetings() if m.uid == uid).status == "done"
    assert b.db.library_meeting(uid)[1] == "Laptop A" and not b.db.library_meeting(uid)[2]
    assert not (b.data / library_meetings.INCOMING_DIR / uid).exists()

    b.wanted.add(uid)
    b.sync()
    assert (there / "mic.flac").read_bytes() == (folder / "mic.flac").read_bytes()
    assert b.wanted == set()
    assert not b.sync()  # nothing more to do: nothing is sent back


def test_a_meeting_not_yet_processed_waits(a, b):
    uid, _ = a.record({"S1": "Priya"}, status="processing")
    a.sync()
    b.sync()
    assert b.folder_of(uid) is None


def test_a_correction_on_one_computer_reaches_the_other(a, b):
    uid, folder = a.record({"S1": "Priya"})
    a.sync()
    b.sync()
    there = Path(b.folder_of(uid))
    transcript = _transcript(there)
    transcript["turns"][0]["text"] = "Good morning."
    (there / TRANSCRIPT_JSON).write_text(json.dumps(transcript), encoding="utf-8")
    b.sync()
    assert a.sync()
    mine = _transcript(folder)
    assert mine["turns"][0]["text"] == "Good morning."
    assert mine["speakers"][0]["person_id"] == a.person("Priya").id  # this computer's own number again
    assert list(folder.glob("transcript.conflict-*")) == []


def test_a_transcript_changed_on_both_keeps_this_computers_copy_beside(a, b):
    uid, folder = a.record({"S1": "Priya"})
    a.sync()
    b.sync()
    there = Path(b.folder_of(uid))
    theirs = _transcript(there)
    theirs["turns"][0]["text"] = "From B."
    (there / TRANSCRIPT_JSON).write_text(json.dumps(theirs), encoding="utf-8")
    b.sync()
    mine = _transcript(folder)
    mine["turns"][0]["text"] = "From A."
    (folder / TRANSCRIPT_JSON).write_text(json.dumps(mine), encoding="utf-8")
    a.sync()  # B's reached the library first, so it wins; A's is kept beside it
    assert _transcript(folder)["turns"][0]["text"] == "From B."
    kept = list(folder.glob("transcript.conflict-*.json"))
    assert len(kept) == 1 and json.loads(kept[0].read_text(encoding="utf-8"))["turns"][0]["text"] == "From A."
    b.sync()
    assert _transcript(there)["turns"][0]["text"] == "From B."


def test_a_meeting_deleted_on_one_computer_is_removed_from_the_other(a, b):
    uid, folder = a.record({"S1": "Priya"})
    priya = a.person("Priya")
    meeting_id = next(m.id for m in a.db.meetings() if m.uid == uid)
    a.db.save_voiceprint(priya.id, voice(0), "mic", meeting_id=meeting_id)
    a.sync()
    b.sync()
    there = Path(b.folder_of(uid))
    assert len(b.db.voiceprints()) == 1
    a.db.delete_meeting(meeting_id, forget_voices=True)
    a.sync()
    assert b.sync()
    assert b.folder_of(uid) is None and not there.exists()
    assert b.db.voiceprints() == []  # its voices were forgotten with it
    assert not a.sync() and not b.sync()


def test_a_meeting_deleted_here_without_its_voices_keeps_them_everywhere(a, b):
    uid, _ = a.record({"S1": "Priya"})
    meeting_id = next(m.id for m in a.db.meetings() if m.uid == uid)
    a.db.save_voiceprint(a.person("Priya").id, voice(0), "mic", meeting_id=meeting_id)
    a.sync()
    b.sync()
    a.db.delete_meeting(meeting_id)
    a.sync()
    b.sync()
    assert b.folder_of(uid) is None and len(b.db.voiceprints()) == 1


def test_meetings_stay_here_until_sharing_them_is_ticked(a, b):
    a.db.set_setting(library_meetings.MEETINGS_SETTING, "0")
    uid, _ = a.record({"S1": "Priya"})
    assert library_meetings.upload_size(a.db)[0] == 1
    a.sync()
    b.sync()
    assert b.folder_of(uid) is None and b.names() == ["Priya"]  # people are shared all the same
    a.db.set_setting(library_meetings.MEETINGS_SETTING, "1")
    a.sync()
    b.sync()
    assert b.folder_of(uid) is not None


def test_a_computer_not_sharing_meetings_takes_them_once_it_does(a, b):
    uid, _ = a.record({"S1": "Priya"})
    a.sync()
    b.db.set_setting(library_meetings.MEETINGS_SETTING, "0")
    b.sync()
    assert b.folder_of(uid) is None
    b.db.set_setting(library_meetings.MEETINGS_SETTING, "1")
    b.sync()  # what the library listed meanwhile was noted, so nothing was missed
    assert b.folder_of(uid) is not None


def test_two_computers_with_a_meeting_of_the_same_second_keep_both(a, b):
    first, _ = a.record({"S1": "Priya"})
    second, _ = b.record({"S1": "Tom"})
    a.sync()
    b.sync()
    a.sync()
    folders = {a.folder_of(first), a.folder_of(second)}
    assert None not in folders and len(folders) == 2
    assert sorted(Path(f).name for f in folders) == ["2026-12-15_093000", "2026-12-15_093000-2"]


def test_the_transcript_names_people_by_their_permanent_ids_in_the_library(a):
    uid, folder = a.record({"S1": "Priya"})
    data = library_meetings.transcript_to_library((folder / TRANSCRIPT_JSON).read_bytes(), a.db)
    assert json.loads(data)["speakers"][0]["person_uid"] == a.person("Priya").uid
    back = json.loads(library_meetings.transcript_from_library(data.replace(a.person("Priya").uid.encode(), b"p_" + b"0" * 32), a.db))
    assert back["speakers"][0]["person_id"] is None  # someone this computer does not know

