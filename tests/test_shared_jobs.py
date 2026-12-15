"""A meeting processed on the server for a laptop that shares its meetings: its tracks are filed in the
shared library rather than deleted, so the laptop never sends them twice (docs/shared-library-design.md,
section 7)."""

import hashlib
import json
import sys

import numpy as np
import pytest
import soundfile as sf

pytest.importorskip("fastapi")

from app import library_meetings, library_sync, remote  # noqa: E402
from app.store.db import Database  # noqa: E402
from app.store.ids import MEETING, new_uid  # noqa: E402
from app.store.paths import MEETINGS_DIR  # noqa: E402
from server.config import Config  # noqa: E402
from server.devices import Devices  # noqa: E402
from tests.test_remote import Running, run, use_server  # noqa: E402
from tests.test_server import FAKE_PIPELINE  # noqa: E402


def _config(tmp_path, library=True) -> Config:
    script = tmp_path / "fake_pipeline.py"
    script.write_text(FAKE_PIPELINE, encoding="utf-8")
    return Config(
        tmp_path / "server", models_dir=tmp_path / "models", pipeline=[sys.executable, str(script)], pipeline_cwd=tmp_path, library=library
    )


def _laptop(tmp_path, address, key, meetings=True):
    data = tmp_path / "laptop"
    db = Database(data / "app.db")
    owner = db.set_owner("Sam Owner")
    db.save_voiceprint(owner.id, np.ones(4, dtype=np.float32), "mic")
    use_server(db, data, address, key)
    db.set_setting(library_sync.ON_SETTING, "1")
    db.set_setting(library_meetings.MEETINGS_SETTING, "1" if meetings else "0")
    return data, db


def _recorded(data, db, with_uid=True):
    uid = new_uid(MEETING)
    folder = data / MEETINGS_DIR / "2026-12-15_093000"
    folder.mkdir(parents=True)
    details = {"mode": "own-laptop", "attendee_names": ["Priya"], "duration": 2.0, "started_at": "2026-12-15T09:30:00+11:00"}
    if with_uid:
        details["uid"] = uid
    (folder / "meeting.json").write_text(json.dumps(details), encoding="utf-8")
    for name in ("mic.flac", "system.flac"):
        sf.write(str(folder / name), np.zeros(16_000, dtype=np.float32), 16_000, format="FLAC")
    db.add_meeting(folder, "2026-12-15T09:30:00+11:00", "own-laptop", "processing", uid=uid)
    return uid, folder


def _library(client) -> dict:
    return client.call("GET", "/v1/library/changes?after=0", limit=library_sync.MAX_CHANGES)


@pytest.mark.parametrize("with_uid", [True, False])
def test_the_tracks_of_a_meeting_processed_on_the_server_are_filed_in_the_library(tmp_path, with_uid):
    config = _config(tmp_path)
    key = Devices(config.devices_file).add("Laptop A")[1]
    with Running(config) as server:
        data, db = _laptop(tmp_path, server.address, key)
        try:
            uid, folder = _recorded(data, db, with_uid=with_uid)
            job = run(folder, data)
            assert job.outcome == remote.DONE, job.message
            client = remote.client_for(db, data)
            listed = _library(client)
            assert [(m["uid"], m["device"]) for m in listed["meetings"]] == [(uid, "Laptop A")]
            files = {f["name"]: f for f in listed["files"]}
            assert set(files) == {"mic.flac", "system.flac"}
            assert files["mic.flac"]["sha256"] == hashlib.sha256((folder / "mic.flac").read_bytes()).hexdigest()
            assert list(config.jobs_dir.iterdir()) == []  # the job itself is gone, as ever

            # The laptop then shares the rest, and finds its tracks already there: nothing is sent twice.
            meeting = next(m for m in db.meetings() if m.uid == uid)
            db.set_meeting_status(meeting.id, "done")
            library_sync.Sync(db, client, data).run_once()
            library_sync.Sync(db, client, data).run_once()
            files = {f["name"]: f for f in _library(client)["files"]}
            assert files["mic.flac"]["version"] == files["system.flac"]["version"] == 1
            assert "transcript.json" in files and "meeting.json" in files
            here = {row[1]: row for row in db.library_files(uid)}
            assert here["mic.flac"][5] == here["mic.flac"][2] == 1  # this computer has the library's version
            assert not db.library_meeting(uid) or db.library_meeting(uid)[2]  # recorded here: no "recorded on"
        finally:
            db.close()


def test_a_laptop_not_sharing_meetings_has_nothing_filed(tmp_path):
    config = _config(tmp_path)
    key = Devices(config.devices_file).add("Laptop A")[1]
    with Running(config) as server:
        data, db = _laptop(tmp_path, server.address, key, meetings=False)
        try:
            _, folder = _recorded(data, db)
            assert run(folder, data).outcome == remote.DONE
            listed = _library(remote.client_for(db, data))
            assert listed["meetings"] == [] and listed["files"] == []
        finally:
            db.close()


def test_a_server_without_a_library_processes_as_before(tmp_path):
    config = _config(tmp_path, library=False)
    key = Devices(config.devices_file).add("Laptop A")[1]
    with Running(config) as server:
        data, db = _laptop(tmp_path, server.address, key)
        try:
            _, folder = _recorded(data, db)
            assert run(folder, data).outcome == remote.DONE
            assert not (config.data_dir / "library").exists()
        finally:
            db.close()


def test_a_meeting_deleted_elsewhere_while_it_was_processed_is_not_filed(tmp_path):
    from server.library import Library

    config = _config(tmp_path)
    library = Library(config)
    try:
        uid = new_uid(MEETING)
        library.put_meeting("Everyone", uid, None, None, "Laptop B")
        library.delete_meeting("Everyone", uid)
        folder = tmp_path / "job"
        folder.mkdir()
        sf.write(str(folder / "mic.flac"), np.zeros(1600, dtype=np.float32), 16_000, format="FLAC")
        assert library.file_tracks("Everyone", uid, None, None, "Laptop A", folder) == 0
        assert (folder / "mic.flac").is_file()  # left for the job to delete, as ever
    finally:
        library.close()
