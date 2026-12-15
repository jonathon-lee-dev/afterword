"""Keeping a shared meeting's sound on the server for a set time (AFTERWORD_SERVER_KEEP_SOUND_DAYS): the sound
goes, the transcript stays, and the computers are told (docs/shared-library-design.md, section 8.3)."""

import hashlib
import time
from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from server.__main__ import main  # noqa: E402
from server.api import create_app  # noqa: E402
from server.config import Config  # noqa: E402
from server.library import Library  # noqa: E402
from tests.test_library import FLAC, M1, M2, auth, changes, get_file, keys, put_file, put_meeting  # noqa: E402,F401
from tests.test_shared_library import Running  # noqa: E402
from tests.test_shared_meetings import Sharing  # noqa: E402
from server.devices import Devices  # noqa: E402,I001

DAY = 86_400


@pytest.fixture
def config(tmp_path):
    return Config(tmp_path / "data", models_dir=tmp_path / "models", library=True, keep_sound_days=30)


def _meeting(client, key, uid, started_at):
    response = client.put(f"/v1/library/meetings/{uid}", json={"started_at": started_at, "mode": "board-room"}, headers=auth(key))
    assert response.status_code == 200, response.text


def test_sound_older_than_the_days_kept_goes_and_the_transcript_stays(config, keys):
    with TestClient(create_app(config, start_workers=False)) as client:
        _meeting(client, keys["a"], M1, "2026-10-01T09:00:00+10:00")  # long ago
        _meeting(client, keys["a"], M2, datetime.now().astimezone().isoformat(timespec="seconds"))  # today
        for uid in (M1, M2):
            put_file(client, keys["a"], uid, "mic.flac", FLAC)
            put_file(client, keys["a"], uid, "transcript.json", b'{"turns": []}')
        library: Library = client.app.state.library
        assert library.drop_old_sound() == 1
        assert library.drop_old_sound() == 0  # once only
        assert not (config.library_dir / "meetings" / M1 / "mic.flac").exists()
        assert (config.library_dir / "meetings" / M2 / "mic.flac").is_file()
        response = client.get(f"/v1/library/meetings/{M1}/files/mic.flac", headers=auth(keys["b"]))
        assert response.status_code == 404 and "no longer keeps" in response.json()["error"]
        assert get_file(client, keys["b"], M1, "transcript.json").content == b'{"turns": []}'
        listed = {(f["meeting"], f["name"]): f for f in changes(client, keys["b"])["files"]}
        gone = listed[(M1, "mic.flac")]
        assert gone["removed"] is True and gone["version"] == 2 and gone["sha256"] == "" and gone["size"] == 0
        assert "removed" not in listed[(M2, "mic.flac")]
        # A computer that still has the sound cannot put it back.
        response = client.put(
            f"/v1/library/meetings/{M1}/files/mic.flac",
            params={"replaces": 2},
            content=FLAC,
            headers={**auth(keys["a"]), "X-Content-SHA256": hashlib.sha256(FLAC).hexdigest()},
        )
        assert response.status_code == 409 and response.json()["clash"] == "removed"


def test_sound_is_kept_for_good_unless_a_number_of_days_is_set(tmp_path, keys):
    config = Config(tmp_path / "data", models_dir=tmp_path / "models", library=True)
    with TestClient(create_app(config, start_workers=False)) as client:
        _meeting(client, keys["a"], M1, "2020-01-01T09:00:00+10:00")
        put_file(client, keys["a"], M1, "mic.flac", FLAC)
        assert client.app.state.library.drop_old_sound(now=time.time() + 3650 * DAY) == 0


def test_a_meeting_without_a_start_goes_by_when_its_sound_arrived(config, keys):
    with TestClient(create_app(config, start_workers=False)) as client:
        _meeting(client, keys["a"], M1, None)
        put_file(client, keys["a"], M1, "mic.flac", FLAC)
        library = client.app.state.library
        assert library.drop_old_sound() == 0
        assert library.drop_old_sound(now=time.time() + 31 * DAY) == 1


def test_the_settings_and_the_disk_report(tmp_path, config, keys, monkeypatch, capsys):
    monkeypatch.setenv("AFTERWORD_SERVER_DATA", str(config.data_dir))
    monkeypatch.setenv("AFTERWORD_SERVER_LIBRARY", "on")
    monkeypatch.setenv("AFTERWORD_SERVER_KEEP_SOUND_DAYS", "90")
    assert Config.from_environment().keep_sound_days == 90
    with TestClient(create_app(config, start_workers=False)) as client:
        _meeting(client, keys["a"], M1, "2026-12-15T09:00:00+11:00")
        put_file(client, keys["a"], M1, "mic.flac", b"fLaC" + b"\x00" * (3 * 1024**2))
        put_file(client, keys["a"], M1, "transcript.json", b'{"turns": []}')
    assert main(["list-libraries"]) == 0
    out = capsys.readouterr().out
    assert "Everyone: 1 meetings (3 MB, of which sound 3 MB)" in out
    assert "Free on the disk:" in out and "Sound is kept for 90 days after each meeting." in out


def test_a_computer_is_told_the_sound_is_gone_and_stops_asking_for_it(tmp_path):
    config = Config(tmp_path / "server", models_dir=tmp_path / "models", library=True, keep_sound_days=1)
    devices = Devices(config.devices_file)
    key_a, key_b = devices.add("Laptop A")[1], devices.add("Laptop B")[1]
    with Running(config) as server:
        a = Sharing(tmp_path, "a", server.address, key_a)
        b = Sharing(tmp_path, "b", server.address, key_b)
        try:
            uid, folder = a.record({"S1": "Priya"}, started="2026-01-05T09:30:00+11:00")
            a.sync()
            a.sync()
            a.sync()  # both tracks up, one a pass
            dropped = server.server.config.app.state.library.drop_old_sound()  # the running server's own
            assert dropped >= 1
            b.sync()
            b.wanted.add(uid)
            b.sync()
            there = Path(b.folder_of(uid))
            assert not (there / "mic.flac").exists() and b.wanted == set()  # nothing to fetch: not asked again
            assert uid in b.db.sound_gone_from_library()
            a.sync()  # A keeps its own copy, and does not send it back
            assert (folder / "mic.flac").is_file()
            assert not a.sync()
        finally:
            a.db.close()
            b.db.close()


def test_the_meetings_list_says_the_sound_is_no_longer_kept(tmp_path):
    from app.store.db import Database

    db = Database(tmp_path / "app.db")
    try:
        db.set_library_meeting("m_" + "1" * 32, sent="[]", device="Laptop B", ours=False)
        db.library_file_listed("m_" + "1" * 32, "mic.flac", 2, "", 0)
        db.library_file_listed("m_" + "1" * 32, "transcript.json", 1, "abc", 10)
        assert db.sound_gone_from_library() == {"m_" + "1" * 32}
    finally:
        db.close()
