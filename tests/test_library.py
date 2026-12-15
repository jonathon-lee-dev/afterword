"""The shared library on the server (server/library.py, server/library_api.py): what it keeps for the
computers that share it, and what it refuses."""

import base64
import hashlib
import io
import json
import threading
import time

import numpy as np
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from server import library as library_module  # noqa: E402
from server import library_api  # noqa: E402
from server.__main__ import main  # noqa: E402
from server.api import create_app  # noqa: E402
from server.config import Config  # noqa: E402
from server.devices import DEFAULT_LIBRARY, Devices  # noqa: E402

FLAC = b"fLaC" + b"\x00" * 100
CLIP = b"fLaC" + b"\x07" * 300


def uid(kind: str, number: int) -> str:
    return f"{kind}_{number:032x}"


P1, P2, P3 = (uid("p", n) for n in (1, 2, 3))
V1, V2, V3 = (uid("v", n) for n in (1, 2, 3))
M1, M2 = (uid("m", n) for n in (1, 2))


@pytest.fixture
def config(tmp_path):
    return Config(tmp_path / "data", models_dir=tmp_path / "models", library=True)


@pytest.fixture
def keys(config):
    devices = Devices(config.devices_file)
    return {"a": devices.add("Laptop A")[1], "b": devices.add("Laptop B")[1], "board": devices.add("Board laptop", "Board")[1]}


@pytest.fixture
def client(config, keys):
    with TestClient(create_app(config, start_workers=False)) as client:
        yield client


def auth(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


def numbers(value: float, size: int = 256) -> np.ndarray:
    return np.full(size, value, dtype="<f4")


def voice(value: float, size: int = 256) -> str:
    return base64.b64encode(numbers(value, size).tobytes()).decode("ascii")


def changes(client, key, after=0, **params) -> dict:
    response = client.get("/v1/library/changes", params={"after": after, **params}, headers=auth(key))
    assert response.status_code == 200, response.text
    return response.json()


def put_person(client, key, person, name, email=None):
    return client.put(f"/v1/library/people/{person}", json={"name": name, "email": email}, headers=auth(key))


def put_voice(client, key, voiceprint, person, value, **more):
    body = {"person": person, "embedding": voice(value), "track_type": "system", "created_at": "2026-12-15T01:00:00+00:00", **more}
    return client.put(f"/v1/library/voiceprints/{voiceprint}", json=body, headers=auth(key))


def put_meeting(client, key, meeting):
    body = {"started_at": "2026-12-15T09:30:00+11:00", "mode": "board-room"}
    return client.put(f"/v1/library/meetings/{meeting}", json=body, headers=auth(key))


def put_file(client, key, meeting, name, content: bytes, replaces=0, sha256=None):
    headers = {**auth(key), "X-Content-SHA256": hashlib.sha256(content).hexdigest() if sha256 is None else sha256}
    return client.put(f"/v1/library/meetings/{meeting}/files/{name}", params={"replaces": replaces}, content=content, headers=headers)


def get_file(client, key, meeting, name):
    return client.get(f"/v1/library/meetings/{meeting}/files/{name}", headers=auth(key))


def npz(**voices) -> bytes:
    out = io.BytesIO()
    np.savez(out, **voices)
    return out.getvalue()


def voices_in(content: bytes) -> list[str]:
    with np.load(io.BytesIO(content)) as saved:
        return sorted(saved.files)


# ---------------------------------------------------------------- switched on, and for whom


def test_a_server_keeps_no_library_unless_it_is_switched_on(tmp_path):
    config = Config(tmp_path / "data", models_dir=tmp_path / "models")
    key = Devices(config.devices_file).add("Laptop A")[1]
    with TestClient(create_app(config, start_workers=False)) as client:
        assert client.get("/v1/health", headers=auth(key)).json()["library"] is False
        for call in (client.get("/v1/library/changes", headers=auth(key)), put_person(client, key, P1, "Priya")):
            assert call.status_code == 404 and "does not keep a shared library" in call.json()["error"]
    assert not config.library_dir.exists()


def test_every_call_needs_a_key_and_health_says_the_library_is_kept(client, keys):
    assert client.get("/v1/library/changes").status_code == 401
    assert client.put(f"/v1/library/people/{P1}", json={"name": "Priya"}, headers=auth("aw_not-a-key")).status_code == 401
    health = client.get("/v1/health", headers=auth(keys["a"])).json()
    assert health["library"] is True and health["library_free_bytes"] > 0
    assert {**changes(client, keys["a"]), "library": None} == {"people": [], "voiceprints": [], "meetings": [], "files": [], "next": 0, "more": False, "newest": 0, "library": None}


def test_the_name_of_a_summary_file_is_the_apps():
    from app.summary import SUMMARY_JSON

    assert library_module.SUMMARY_JSON == SUMMARY_JSON


# ---------------------------------------------------------------- people


def test_a_person_added_on_one_laptop_is_listed_for_the_other(client, keys):
    saved = put_person(client, keys["a"], P1, "  Priya ", "Priya@Example.org")
    assert saved.status_code == 200
    assert saved.json() == {"uid": P1, "name": "Priya", "email": "priya@example.org", "deleted": False, "change": 1}

    seen = changes(client, keys["b"])
    assert seen["people"] == [saved.json()] and (seen["next"], seen["more"]) == (1, False)
    assert changes(client, keys["b"], after=seen["next"])["people"] == []

    assert put_person(client, keys["b"], P1, "Priya", "priya@example.org").json()["change"] == 1  # the same again: no change
    renamed = put_person(client, keys["b"], P1, "Priya Shah", "priya@example.org").json()  # the later change wins
    assert (renamed["name"], renamed["change"]) == ("Priya Shah", 2)
    assert changes(client, keys["a"], after=1)["people"] == [renamed]


def test_two_people_in_a_library_cannot_share_a_name_or_an_email(client, keys):
    put_person(client, keys["a"], P1, "Jürgen Shah", "j@example.org")
    same_name = put_person(client, keys["b"], P2, "JÜRGEN SHAH")
    assert same_name.status_code == 409 and (same_name.json()["clash"], same_name.json()["existing"]) == ("name", P1)
    same_email = put_person(client, keys["b"], P2, "Tom", " J@example.org")
    assert same_email.status_code == 409 and (same_email.json()["clash"], same_email.json()["existing"]) == ("email", P1)
    assert put_person(client, keys["b"], P2, "Tom", "tom@example.org").status_code == 200
    assert put_person(client, keys["b"], P2, "Jürgen Shah").status_code == 409  # nor by a later change of name


def test_a_person_needs_a_name_and_a_proper_id(client, keys):
    assert put_person(client, keys["a"], P1, "   ").status_code == 400
    assert client.put(f"/v1/library/people/{P1}", json={"email": "a@example.org"}, headers=auth(keys["a"])).status_code == 400
    assert client.put(f"/v1/library/people/{P1}", content=b"[]", headers=auth(keys["a"])).status_code == 400
    assert put_person(client, keys["a"], P1, "x" * 501).status_code == 400
    for bad in ("p_123", V1, "P_" + "0" * 32, "p_" + "G" * 32):
        assert put_person(client, keys["a"], bad, "Priya").status_code == 400
    assert changes(client, keys["a"])["people"] == []


def test_forgetting_a_person_removes_their_name_and_voice_for_good(client, keys, config):
    put_person(client, keys["a"], P1, "Priya", "priya@example.org")
    put_person(client, keys["a"], P2, "Tom")
    put_voice(client, keys["a"], V1, P1, 0.125, clip=base64.b64encode(CLIP).decode())
    put_voice(client, keys["a"], V2, P1, 0.25)
    put_voice(client, keys["a"], V3, P2, 0.5)

    assert client.delete(f"/v1/library/people/{P1}", headers=auth(keys["b"])).status_code == 204
    assert client.delete(f"/v1/library/people/{P1}", headers=auth(keys["b"])).status_code == 204  # asked twice: still gone

    seen = changes(client, keys["a"])
    people = {person["uid"]: person for person in seen["people"]}
    assert (people[P1]["deleted"], people[P1]["name"], people[P1]["email"]) == (True, None, None)
    assert people[P2]["deleted"] is False
    prints = {item["uid"]: item for item in seen["voiceprints"]}
    for gone in (V1, V2):
        assert prints[gone] == {**prints[gone], "deleted": True, "person": None, "embedding": None, "has_clip": False, "meeting": None}
    assert prints[V3]["deleted"] is False and prints[V3]["embedding"] == voice(0.5)
    assert client.get(f"/v1/library/voiceprints/{V1}/clip", headers=auth(keys["a"])).status_code == 404

    # A laptop that was switched off cannot put them back.
    assert put_person(client, keys["a"], P1, "Priya").status_code == 410
    assert put_voice(client, keys["a"], V1, P1, 0.125).status_code == 410
    assert put_voice(client, keys["a"], uid("v", 9), P1, 0.75).status_code == 410
    # The name is free for someone new.
    assert put_person(client, keys["a"], P3, "Priya", "priya@example.org").status_code == 200

    client.app.state.library.close()
    kept = (config.library_dir / "library.db").read_bytes()
    assert numbers(0.125).tobytes() not in kept and CLIP not in kept  # overwritten, not just marked deleted
    assert numbers(0.5).tobytes() in kept


# ---------------------------------------------------------------- voiceprints


def test_a_voiceprint_is_listed_with_its_voice_and_its_clip_is_fetched_apart(client, keys):
    put_person(client, keys["a"], P1, "Priya")
    put_person(client, keys["a"], P2, "Tom")
    saved = put_voice(client, keys["a"], V1, P1, 0.25, meeting=M1)
    assert saved.status_code == 200
    assert saved.json() == {
        "uid": V1, "person": P1, "embedding": voice(0.25), "track_type": "system", "meeting": M1,
        "created_at": "2026-12-15T01:00:00+00:00", "has_clip": False, "deleted": False, "change": 3, "forgotten": False,
    }  # fmt: skip
    assert client.get(f"/v1/library/voiceprints/{V1}/clip", headers=auth(keys["b"])).status_code == 404

    with_clip = put_voice(client, keys["a"], V1, P1, 0.25, meeting=M1, clip=base64.b64encode(CLIP).decode()).json()
    assert with_clip["has_clip"] is True and with_clip["change"] == 4
    assert put_voice(client, keys["a"], V1, P1, 0.25, meeting=M1).json()["change"] == 4  # sent again without it: the clip is kept
    listed = changes(client, keys["b"])["voiceprints"]
    assert listed == [with_clip] and "clip" not in listed[0]
    clip = client.get(f"/v1/library/voiceprints/{V1}/clip", headers=auth(keys["b"]))
    assert clip.content == CLIP and clip.headers["content-type"] == "audio/flac"

    moved = put_voice(client, keys["b"], V1, P2, 0.25, meeting=M1).json()  # the automatic name was wrong
    assert (moved["person"], moved["has_clip"], moved["change"]) == (P2, True, 5)

    assert client.delete(f"/v1/library/voiceprints/{V1}", headers=auth(keys["a"])).status_code == 204
    assert client.delete(f"/v1/library/voiceprints/{V1}", headers=auth(keys["a"])).status_code == 204
    gone = changes(client, keys["b"], after=5)["voiceprints"]
    assert [(item["uid"], item["deleted"], item["embedding"]) for item in gone] == [(V1, True, None)]
    assert put_voice(client, keys["b"], V1, P2, 0.25).status_code == 410
    assert put_voice(client, keys["b"], V2, P2, 0.25).status_code == 200  # the same voice may be learned again


def test_voiceprints_the_library_cannot_take(client, keys):
    put_person(client, keys["a"], P1, "Priya")
    assert put_voice(client, keys["a"], V1, P1, 0.25).status_code == 200

    twice = put_voice(client, keys["b"], V2, P1, 0.25)  # two laptops named the same speaker of the same meeting
    assert twice.status_code == 409 and (twice.json()["clash"], twice.json()["existing"]) == ("voiceprint", V1)
    assert put_voice(client, keys["a"], V1, P1, 0.5).status_code == 409  # its voice never changes
    nobody = put_voice(client, keys["a"], V2, P2, 0.5)
    assert nobody.status_code == 409 and nobody.json()["clash"] == "person"

    def send(**changed):
        body = {"person": P1, "embedding": voice(0.75), **changed}
        return client.put(f"/v1/library/voiceprints/{V3}", json=body, headers=auth(keys["a"])).status_code

    assert send(embedding=voice(0.75, size=192)) == 400  # another voice model's
    assert send(embedding="not base64!") == 400
    assert send(embedding=base64.b64encode(np.array([np.nan] * 256, dtype="<f4").tobytes()).decode()) == 400
    assert send(person="Priya") == 400
    assert send(meeting="last Tuesday") == 400
    assert send(clip="not base64!") == 400
    assert send(clip=base64.b64encode(b"RIFF" + b"\x00" * 50).decode()) == 400  # not FLAC
    assert send(track_type=7) == 400
    assert [item["uid"] for item in changes(client, keys["a"])["voiceprints"]] == [V1]
    assert send() == 200


# ---------------------------------------------------------------- meetings and their files


def test_a_meetings_files_go_up_from_one_laptop_and_down_to_another(client, keys, config):
    made = put_meeting(client, keys["a"], M1)
    assert made.status_code == 200
    assert made.json() == {
        "uid": M1, "started_at": "2026-12-15T09:30:00+11:00", "mode": "board-room", "device": "Laptop A", "deleted": False, "change": 1,
    }  # fmt: skip
    assert put_meeting(client, keys["b"], M1).json()["device"] == "Laptop A"  # still the laptop that recorded it

    details = json.dumps({"uid": M1, "mode": "board-room"}).encode()
    first = put_file(client, keys["a"], M1, "meeting.json", details)
    assert first.status_code == 200
    assert first.json() == {
        "meeting": M1, "name": "meeting.json", "sha256": hashlib.sha256(details).hexdigest(), "size": len(details), "version": 1, "change": 2,
    }  # fmt: skip
    assert put_file(client, keys["a"], M1, "mic.flac", FLAC).json()["version"] == 1

    seen = changes(client, keys["b"])
    assert [meeting["uid"] for meeting in seen["meetings"]] == [M1]
    assert [(file["name"], file["version"]) for file in seen["files"]] == [("meeting.json", 1), ("mic.flac", 1)]
    fetched = get_file(client, keys["b"], M1, "meeting.json")
    assert fetched.content == details
    assert (fetched.headers["x-content-sha256"], fetched.headers["x-file-version"]) == (hashlib.sha256(details).hexdigest(), "1")
    assert get_file(client, keys["b"], M1, "mic.flac").content == FLAC
    assert get_file(client, keys["b"], M1, "system.flac").status_code == 404  # not sent
    assert get_file(client, keys["b"], M2, "mic.flac").status_code == 404  # no such meeting
    assert sorted(path.name for path in (config.library_dir / "meetings" / M1).iterdir()) == ["meeting.json", "mic.flac"]


def test_a_file_is_replaced_only_by_a_laptop_that_has_seen_the_one_it_replaces(client, keys, config):
    put_meeting(client, keys["a"], M1)
    one, two, three = (json.dumps({"turns": [n]}).encode() for n in (1, 2, 3))
    assert put_file(client, keys["a"], M1, "transcript.json", one).json()["version"] == 1

    # The same bytes again, as after a dropped connection: accepted, and nothing changes.
    again = put_file(client, keys["a"], M1, "transcript.json", one)
    assert (again.status_code, again.json()["version"], again.json()["change"]) == (200, 1, 2)

    assert put_file(client, keys["a"], M1, "transcript.json", two, replaces=1).json()["version"] == 2
    late = put_file(client, keys["b"], M1, "transcript.json", three, replaces=1)  # B corrected the transcript A had replaced
    assert late.status_code == 409 and (late.json()["clash"], late.json()["version"]) == ("version", 2)
    assert get_file(client, keys["b"], M1, "transcript.json").content == two
    assert put_file(client, keys["b"], M1, "transcript.json", three, replaces=2).json()["version"] == 3
    assert put_file(client, keys["b"], M1, "summary.json", one, replaces=4).status_code == 409  # there is none to replace
    assert sorted(path.name for path in (config.library_dir / "meetings" / M1).iterdir()) == ["transcript.json"]


def test_files_the_library_cannot_take(client, keys, config):
    put_meeting(client, keys["a"], M1)
    assert put_file(client, keys["a"], M1, "notes.txt", b"hello").status_code == 404
    assert put_file(client, keys["a"], M1, "export", b"hello").status_code == 404
    assert put_file(client, keys["a"], M2, "mic.flac", FLAC).status_code == 404  # no such meeting
    assert put_file(client, keys["a"], "m_1", "mic.flac", FLAC).status_code == 400
    assert put_file(client, keys["a"], M1, "mic.flac", b"RIFF" + b"\x00" * 50).status_code == 400
    assert put_file(client, keys["a"], M1, "transcript.json", b"{ not json").status_code == 400
    assert put_file(client, keys["a"], M1, "transcript.json", b"[1, 2]").status_code == 400
    assert put_file(client, keys["a"], M1, "summary.json", b"\xff\xfe").status_code == 400
    assert put_file(client, keys["a"], M1, "embeddings.npz", b"not a zip").status_code == 400
    assert put_file(client, keys["a"], M1, "embeddings.npz", b"PK\x03\x04 and then nothing a zip has").status_code == 400
    assert put_file(client, keys["a"], M1, "mic.flac", FLAC, sha256="0" * 64).status_code == 400  # did not arrive whole
    assert put_file(client, keys["a"], M1, "mic.flac", FLAC, sha256="").status_code == 400
    # Voices that are small to send and large once opened: refused as sent, since forgetting a voice opens them here.
    packed = io.BytesIO()
    np.savez_compressed(packed, S1=np.zeros(200_000, dtype="<f4"))
    config.max_file_bytes = 100_000
    assert len(packed.getvalue()) < 10_000 and put_file(client, keys["a"], M1, "embeddings.npz", packed.getvalue()).status_code == 413
    config.max_file_bytes = 10
    assert put_file(client, keys["a"], M1, "transcript.json", json.dumps({"turns": list(range(50))}).encode()).status_code == 413
    assert changes(client, keys["a"])["files"] == []
    assert list((config.library_dir / "meetings" / M1).iterdir()) == []  # nothing half sent is left


def test_a_file_is_refused_when_the_disk_is_nearly_full(client, keys, config, monkeypatch):
    from collections import namedtuple

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(library_api.shutil, "disk_usage", lambda _: usage(10**12, 10**12 - config.min_free_bytes - 50, config.min_free_bytes + 50))
    put_meeting(client, keys["a"], M1)
    full = put_file(client, keys["a"], M1, "mic.flac", FLAC)
    assert full.status_code == 507 and "nearly full" in full.json()["error"]
    assert put_file(client, keys["a"], M1, "meeting.json", b"{}").status_code == 200  # 2 bytes still fit
    assert [path.name for path in (config.library_dir / "meetings" / M1).iterdir()] == ["meeting.json"]


def test_deleting_a_meeting_removes_its_files_for_everyone(client, keys, config):
    put_person(client, keys["a"], P1, "Priya")
    for meeting in (M1, M2):
        put_meeting(client, keys["a"], meeting)
        put_file(client, keys["a"], meeting, "mic.flac", FLAC)
    put_voice(client, keys["a"], V1, P1, 0.25, meeting=M1)
    put_voice(client, keys["a"], V2, P1, 0.5, meeting=M2)
    before = changes(client, keys["b"])["next"]

    assert client.delete(f"/v1/library/meetings/{M1}", headers=auth(keys["b"])).status_code == 204
    assert client.delete(f"/v1/library/meetings/{M1}", headers=auth(keys["b"])).status_code == 204
    assert client.delete(f"/v1/library/meetings/{M2}", params={"forget_voices": 1}, headers=auth(keys["b"])).status_code == 204

    assert [path.name for path in (config.library_dir / "meetings").iterdir()] == []
    later = changes(client, keys["a"], after=before)
    assert [(meeting["uid"], meeting["deleted"], meeting["started_at"], meeting["device"]) for meeting in later["meetings"]] == [
        (M1, True, None, None),
        (M2, True, None, None),
    ]
    prints = {item["uid"]: item for item in later["voiceprints"]}
    assert (prints[V1]["deleted"], prints[V1]["meeting"], prints[V1]["embedding"]) == (False, None, voice(0.25))  # kept, tied to nothing
    assert (prints[V2]["deleted"], prints[V2]["embedding"]) == (True, None)  # forgotten with the meeting
    assert changes(client, keys["a"])["files"] == []

    # A laptop that was switched off cannot put it back.
    assert put_meeting(client, keys["a"], M1).status_code == 410
    assert put_file(client, keys["a"], M1, "mic.flac", FLAC).status_code == 410
    assert get_file(client, keys["a"], M1, "mic.flac").status_code == 410
    assert [path.name for path in (config.library_dir / "meetings").iterdir()] == []
    assert client.delete(f"/v1/library/meetings/{uid('m', 9)}", headers=auth(keys["a"])).status_code == 404


def test_a_file_still_arriving_when_its_meeting_is_deleted_is_not_kept(client, keys, config):
    library = client.app.state.library
    put_meeting(client, keys["a"], M1)
    partial = library.partial_file(DEFAULT_LIBRARY, M1, "mic.flac")
    partial.write_bytes(FLAC)  # laptop A is part way through sending it
    assert client.delete(f"/v1/library/meetings/{M1}", headers=auth(keys["b"])).status_code == 204
    with pytest.raises(library_module.LibraryError) as refused:
        library.accept_file(DEFAULT_LIBRARY, M1, "mic.flac", partial, hashlib.sha256(FLAC).hexdigest(), len(FLAC), 0)
    assert refused.value.status == 410
    assert [path.name for path in (config.library_dir / "meetings").iterdir()] == [] and changes(client, keys["a"])["files"] == []


def test_forgetting_a_voice_takes_it_out_of_the_kept_meetings_too(client, keys):
    put_person(client, keys["a"], P1, "Priya")
    put_person(client, keys["a"], P2, "Tom")
    put_meeting(client, keys["a"], M1)
    transcript = {
        "speakers": [{"id": "S1", "person_uid": P1}, {"id": "S2", "person_uid": P2}, {"id": "S3", "person_uid": None}],
        "turns": [{"speaker": "S1", "text": "Good morning."}],
    }
    put_file(client, keys["a"], M1, "transcript.json", json.dumps(transcript).encode())
    # S4 was named as Priya and then merged into S1: no longer in the transcript, but its voice is her voiceprint.
    put_file(client, keys["a"], M1, "embeddings.npz", npz(S1=numbers(0.1), S2=numbers(0.2), S3=numbers(0.3), S4=numbers(0.4)))
    put_voice(client, keys["a"], V1, P1, 0.4, meeting=M1)
    put_voice(client, keys["a"], V2, P2, 0.2, meeting=M1)

    assert client.delete(f"/v1/library/people/{P1}", headers=auth(keys["b"])).status_code == 204
    kept = get_file(client, keys["a"], M1, "embeddings.npz")
    assert voices_in(kept.content) == ["S2", "S3"]
    assert kept.headers["x-file-version"] == "2" and kept.headers["x-content-sha256"] == hashlib.sha256(kept.content).hexdigest()
    assert json.loads(get_file(client, keys["a"], M1, "transcript.json").content) == transcript  # the lines and names stay

    assert client.delete(f"/v1/library/voiceprints/{V2}", headers=auth(keys["b"])).status_code == 204  # one voiceprint: its own meeting
    kept = get_file(client, keys["a"], M1, "embeddings.npz")
    assert voices_in(kept.content) == ["S3"] and kept.headers["x-file-version"] == "3"
    listed = [file for file in changes(client, keys["a"])["files"] if file["name"] == "embeddings.npz"]
    assert [(file["version"], file["sha256"]) for file in listed] == [(3, hashlib.sha256(kept.content).hexdigest())]


def test_a_voiceprint_dropped_only_to_make_room_leaves_its_voice_in_the_meeting(client, keys):
    put_person(client, keys["a"], P1, "Priya")
    put_meeting(client, keys["a"], M1)
    put_file(client, keys["a"], M1, "embeddings.npz", npz(S1=numbers(0.1), S2=numbers(0.2)))
    put_voice(client, keys["a"], V1, P1, 0.1, meeting=M1)
    put_voice(client, keys["a"], V2, P1, 0.2, meeting=M1)

    assert client.delete(f"/v1/library/voiceprints/{V1}", params={"forget": 0}, headers=auth(keys["a"])).status_code == 204
    kept = get_file(client, keys["a"], M1, "embeddings.npz")
    assert voices_in(kept.content) == ["S1", "S2"] and kept.headers["x-file-version"] == "1"
    assert client.delete(f"/v1/library/voiceprints/{V2}", headers=auth(keys["a"])).status_code == 204
    assert voices_in(get_file(client, keys["a"], M1, "embeddings.npz").content) == ["S1"]
    gone = {item["uid"]: item["forgotten"] for item in changes(client, keys["b"])["voiceprints"]}
    assert gone == {V1: False, V2: True}


def test_each_library_has_an_id_of_its_own_that_stays(config, keys):
    with TestClient(create_app(config, start_workers=False)) as client:
        first = changes(client, keys["a"])
        assert first["library"].startswith("l_") and first["newest"] == 0
        assert changes(client, keys["b"])["library"] == first["library"]
        assert changes(client, keys["board"])["library"] != first["library"]
        put_person(client, keys["a"], P1, "Priya")
        assert changes(client, keys["a"], after=5)["newest"] == 1  # lower than what was asked after: put back from a backup
    with TestClient(create_app(config, start_workers=False)) as client:
        assert changes(client, keys["a"])["library"] == first["library"]


def test_a_library_from_the_first_server_with_one_is_brought_up_to_date(config, keys):
    import sqlite3

    config.library_dir.mkdir(parents=True)
    with sqlite3.connect(config.library_dir / "library.db") as old:
        old.executescript(library_module._SCHEMA + "PRAGMA user_version = 1;")
        old.execute("INSERT INTO people (uid, library, name, name_key, change) VALUES (?, ?, 'Priya', 'priya', 1)", (P1, DEFAULT_LIBRARY))
        old.execute("UPDATE state SET value = 1")
    with TestClient(create_app(config, start_workers=False)) as client:
        listed = changes(client, keys["a"])
        assert [person["name"] for person in listed["people"]] == ["Priya"] and listed["library"].startswith("l_")
    with sqlite3.connect(config.library_dir / "library.db") as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == library_module.LAYOUT == 3


# ---------------------------------------------------------------- libraries are apart


def test_a_laptop_in_another_library_sees_and_changes_nothing_of_this_one(client, keys):
    put_person(client, keys["a"], P1, "Priya", "priya@example.org")
    put_voice(client, keys["a"], V1, P1, 0.25, clip=base64.b64encode(CLIP).decode())
    put_meeting(client, keys["a"], M1)
    put_file(client, keys["a"], M1, "mic.flac", FLAC)
    ours = changes(client, keys["a"])

    board = keys["board"]
    theirs = changes(client, board)
    assert (theirs["people"], theirs["voiceprints"], theirs["meetings"], theirs["files"]) == ([], [], [], [])
    assert get_file(client, board, M1, "mic.flac").status_code == 404
    assert client.get(f"/v1/library/voiceprints/{V1}/clip", headers=auth(board)).status_code == 404
    assert put_file(client, board, M1, "system.flac", FLAC).status_code == 404
    for call in (f"people/{P1}", f"voiceprints/{V1}", f"meetings/{M1}"):
        assert client.delete(f"/v1/library/{call}", headers=auth(board)).status_code == 404
    # The ids are not theirs to take over either.
    assert put_person(client, board, P1, "Mallory").status_code == 409
    assert put_meeting(client, board, M1).status_code == 409
    assert put_person(client, board, P2, "Priya", "priya@example.org").status_code == 200  # the same name, in their own library
    assert put_voice(client, board, V1, P2, 0.5).status_code == 409
    # A voiceprint that names this library's meeting cannot reach its files, even when the voice is the same.
    put_file(client, keys["a"], M1, "embeddings.npz", npz(S1=numbers(0.25)))
    assert put_voice(client, board, V2, P2, 0.25, meeting=M1).status_code == 200
    assert client.delete(f"/v1/library/voiceprints/{V2}", headers=auth(board)).status_code == 204
    assert client.delete(f"/v1/library/meetings/{M1}", headers=auth(board)).status_code == 404
    assert voices_in(get_file(client, keys["a"], M1, "embeddings.npz").content) == ["S1"]

    after = changes(client, keys["a"])
    assert (after["people"], after["voiceprints"], after["meetings"]) == (ours["people"], ours["voiceprints"], ours["meetings"])
    assert [person["name"] for person in changes(client, board)["people"]] == ["Priya"]


# ---------------------------------------------------------------- asking what changed


def test_a_long_list_of_changes_comes_in_pages_with_nothing_missed_or_repeated(client, keys):
    for n in range(1, 8):
        put_person(client, keys["a"], uid("p", n), f"Person {n}")
    put_meeting(client, keys["a"], M1)
    put_file(client, keys["a"], M1, "mic.flac", FLAC)
    put_person(client, keys["a"], uid("p", 2), "Person two")  # changed again: listed once, where it now stands

    seen, after, pages = [], 0, 0
    while True:
        page = changes(client, keys["b"], after=after, limit=3)
        seen += [("people", item["uid"]) for item in page["people"]]
        seen += [("meetings", item["uid"]) for item in page["meetings"]] + [("files", item["name"]) for item in page["files"]]
        after, pages = page["next"], pages + 1
        if not page["more"]:
            break
    assert pages == 3 and after == 10
    assert sorted(seen) == sorted([("people", uid("p", n)) for n in range(1, 8)] + [("meetings", M1), ("files", "mic.flac")])
    assert {**changes(client, keys["b"], after=after), "library": None} == {"people": [], "voiceprints": [], "meetings": [], "files": [], "next": 10, "more": False, "newest": 10, "library": None}


def test_a_laptop_waiting_for_changes_hears_of_one_at_once(client, keys):
    put_person(client, keys["a"], P1, "Priya")
    started = time.monotonic()
    assert changes(client, keys["b"], after=1, wait=0.4)["people"] == []  # nothing new: it waits, then says so
    assert 0.3 < time.monotonic() - started < 5

    library = client.app.state.library
    timer = threading.Timer(0.3, lambda: library.put_person(DEFAULT_LIBRARY, P2, "Tom", None))
    timer.start()
    started = time.monotonic()
    heard = changes(client, keys["b"], after=1, wait=20)
    timer.join()
    assert [person["name"] for person in heard["people"]] == ["Tom"] and time.monotonic() - started < 10
    # A change in another library does not wake it.
    put_person(client, keys["board"], P3, "Kim")
    started = time.monotonic()
    assert changes(client, keys["b"], after=heard["next"], wait=0.4)["people"] == []
    assert time.monotonic() - started > 0.3


def test_the_library_is_still_there_after_the_server_restarts(config, keys):
    with TestClient(create_app(config, start_workers=False)) as client:
        put_person(client, keys["a"], P1, "Priya")
        put_meeting(client, keys["a"], M1)
        put_file(client, keys["a"], M1, "mic.flac", FLAC)
        put_meeting(client, keys["a"], M2)
        client.delete(f"/v1/library/meetings/{M2}", headers=auth(keys["a"]))
        before = changes(client, keys["a"])
    # What a stop part way leaves: half an upload, and the folder of a meeting already deleted.
    meetings = config.library_dir / "meetings"
    (meetings / M1 / "system.flac.1a2b3c4d.partial").write_bytes(b"half")
    (meetings / M2).mkdir()
    (meetings / M2 / "mic.flac").write_bytes(FLAC)

    with TestClient(create_app(config, start_workers=False)) as client:
        assert changes(client, keys["b"]) == before
        assert changes(client, keys["b"], after=0, wait=20) == before  # it knows there is something to tell: no waiting
        assert get_file(client, keys["b"], M1, "mic.flac").content == FLAC
        assert put_person(client, keys["b"], P2, "Tom").json()["change"] == before["next"] + 1
    assert [path.name for path in meetings.iterdir()] == [M1]
    assert [path.name for path in (meetings / M1).iterdir()] == ["mic.flac"]


# ---------------------------------------------------------------- the laptops of a library


def test_a_laptop_is_put_in_a_library_when_it_is_given_its_key(tmp_path):
    devices = Devices(tmp_path / "devices.json")
    assert devices.add("Reception laptop")[0].library == DEFAULT_LIBRARY == "Everyone"
    assert devices.add("Board laptop", "Board")[0].library == "Board"
    assert devices.add("Chair's laptop", " board ")[0].library == "Board"  # the library already there, however it is typed
    assert devices.add("Spare", "everyone")[0].library == "Everyone"
    for bad in ("", " ", "a/b", "../x", "x" * 65, "-board"):
        with pytest.raises(ValueError):
            devices.add(f"Laptop {bad!r}", bad or " ")
    assert [(device.name, device.library) for device in devices.all()][:2] == [("Reception laptop", "Everyone"), ("Board laptop", "Board")]


def test_laptops_added_before_libraries_are_in_the_one_for_everyone(tmp_path):
    devices = Devices(tmp_path / "devices.json")
    _, key = devices.add("Old laptop")
    entries = json.loads((tmp_path / "devices.json").read_text(encoding="utf-8"))
    del entries[0]["library"]  # as a server before libraries wrote it
    (tmp_path / "devices.json").write_text(json.dumps(entries), encoding="utf-8")
    again = Devices(tmp_path / "devices.json")
    assert again.find(key).library == DEFAULT_LIBRARY and again.all()[0].library == DEFAULT_LIBRARY


def test_the_command_line_adds_a_laptop_to_a_library_and_lists_what_each_holds(config, keys, monkeypatch, capsys):
    monkeypatch.setenv("AFTERWORD_SERVER_DATA", str(config.data_dir))
    monkeypatch.setenv("AFTERWORD_SERVER_LIBRARY", "on")
    with TestClient(create_app(config, start_workers=False)) as client:
        put_person(client, keys["a"], P1, "Priya")
        put_voice(client, keys["a"], V1, P1, 0.25)
        put_meeting(client, keys["a"], M1)
        put_file(client, keys["a"], M1, "mic.flac", b"fLaC" + b"\x00" * (3 * 1024**2))
        put_person(client, keys["a"], P2, "Tom")
        client.delete(f"/v1/library/people/{P2}", headers=auth(keys["a"]))

        assert main(["add-device", "Chair's laptop", "--library", "board"]) == 0
        assert "to the library Board." in capsys.readouterr().out
        assert main(["add-device", "Bad", "--library", "a/b"]) == 1
        capsys.readouterr()
        assert main(["list-devices"]) == 0
        assert [line.split("  ")[2:] for line in capsys.readouterr().out.splitlines()] == [
            ["Everyone", "Laptop A"], ["Everyone", "Laptop B"], ["Board", "Board laptop"], ["Board", "Chair's laptop"],
        ]  # fmt: skip
        assert main(["list-libraries"]) == 0  # asked while the server runs
        listed = capsys.readouterr().out.splitlines()
        assert listed[:2] == [
            "Board: 0 meetings (0 MB, of which sound 0 MB), 0 people, 0 voiceprints. Laptops: Board laptop, Chair's laptop.",
            "Everyone: 1 meetings (3 MB, of which sound 3 MB), 1 people, 1 voiceprints. Laptops: Laptop A, Laptop B.",
        ]
        assert listed[2].startswith("Free on the disk: ") and listed[3:] == ["Sound is kept until its meeting is deleted."]
    monkeypatch.setenv("AFTERWORD_SERVER_LIBRARY", "off")
    assert main(["list-libraries"]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "This server keeps no shared library (AFTERWORD_SERVER_LIBRARY is off)."
    monkeypatch.setenv("AFTERWORD_SERVER_LIBRARY", "perhaps")
    with pytest.raises(SystemExit, match="must be on or off"):
        main(["list-devices"])
