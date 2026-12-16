"""This computer's people and voiceprints kept in step with the shared library (app/library_sync.py), with
two laptops' databases and a real server on this computer."""

import json
import time

import numpy as np
import pytest

pytest.importorskip("fastapi")

from app import library_sync, remote  # noqa: E402
from app.store.db import MAX_VOICEPRINTS_PER_PERSON, Database  # noqa: E402
from app.store.paths import EMBEDDINGS_NPZ, TRANSCRIPT_JSON  # noqa: E402
from server.config import Config  # noqa: E402
from server.devices import Devices  # noqa: E402
from tests.test_remote import Running, free_port, use_server  # noqa: E402

CLIP = b"fLaC" + b"\x05" * 200


def voice(seed: int) -> np.ndarray:
    """A voice of its own: two different seeds are two different people."""
    return np.random.default_rng(seed).normal(size=16).astype(np.float32)


def near(seed: int) -> np.ndarray:
    """The same person as voice(seed), heard in another meeting."""
    return (voice(seed) + np.random.default_rng(seed + 1000).normal(scale=0.05, size=16)).astype(np.float32)


@pytest.fixture
def config(tmp_path):
    return Config(tmp_path / "server", models_dir=tmp_path / "models", library=True)


@pytest.fixture
def server(config):
    with Running(config) as running:
        yield running


@pytest.fixture
def keys(config):
    devices = Devices(config.devices_file)
    return [devices.add("Laptop A")[1], devices.add("Laptop B")[1]]


class Laptop:
    def __init__(self, tmp_path, name: str, address: str, key: str):
        self.data = tmp_path / name
        self.db = Database(self.data / "app.db")
        use_server(self.db, self.data, address, key)
        self.db.set_setting(library_sync.ON_SETTING, "1")

    def sync(self) -> bool:
        return library_sync.Sync(self.db, remote.client_for(self.db, self.data)).run_once()

    def names(self) -> list[str]:
        return [person.name for person in self.db.people()]

    def person(self, name: str):
        return self.db.person_named(name)


@pytest.fixture
def a(tmp_path, server, keys):
    laptop = Laptop(tmp_path, "a", server.address, keys[0])
    yield laptop
    laptop.db.close()


@pytest.fixture
def b(tmp_path, server, keys):
    laptop = Laptop(tmp_path, "b", server.address, keys[1])
    yield laptop
    laptop.db.close()


def test_sharing_is_off_until_ticked(tmp_path):
    db = Database(tmp_path / "app.db")
    try:
        assert not library_sync.is_on(db)
    finally:
        db.close()


def test_people_and_voices_reach_the_other_computer(a, b):
    sam = a.db.set_owner("Sam Owner")
    a.db.save_voiceprint(sam.id, voice(1), "mic")
    priya = a.db.get_or_add_person("Priya Shah", "Priya@Example.org")
    a.db.save_voiceprint(priya.id, voice(2), "system", clip=CLIP)
    assert not a.sync()  # nothing here changed: it was all sent
    assert b.sync()
    assert b.names() == ["Priya Shah", "Sam Owner"]
    assert b.db.owner() is None  # whose computer it is stays each computer's own
    assert b.person("Priya Shah").uid == priya.uid
    assert b.person("Priya Shah").email == "priya@example.org"
    prints = {print_.name: print_ for print_ in b.db.voiceprints()}
    assert np.array_equal(prints["Priya Shah"].embedding, voice(2))
    assert prints["Sam Owner"].track_type == "mic"
    assert b.db.voice_clip(prints["Priya Shah"].id) == CLIP  # fetched in the same pass
    assert b.db.voice_clip(prints["Sam Owner"].id) is None
    # And back: a voice named on B reaches A.
    b.db.save_voiceprint(b.person("Priya Shah").id, near(2), "mic")
    b.sync()
    assert a.sync()
    assert a.db.voiceprint_counts()[priya.id] == 2


def test_a_change_on_one_computer_reaches_the_other(a, b):
    priya = a.db.get_or_add_person("Priya")
    a.sync()
    b.sync()
    a.db.rename_person(priya.id, "Priya Shah")
    a.db.set_email(priya.id, "priya@example.org")
    a.sync()
    assert b.sync()
    assert b.person("Priya Shah").email == "priya@example.org"
    assert b.person("Priya") is None or b.person("Priya").name == "Priya Shah"


def test_a_change_not_yet_sent_is_kept_and_wins(a, b):
    priya = a.db.get_or_add_person("Priya")
    a.sync()
    b.sync()
    a.db.rename_person(priya.id, "Priya S")
    a.sync()
    b.db.rename_person(b.person("Priya").id, "Priya Shah")  # made on B before it heard of A's
    b.sync()
    assert b.names() == ["Priya Shah"]
    a.sync()
    assert a.names() == ["Priya Shah"]  # the later change


def test_joining_matches_the_same_people_and_keeps_different_ones_apart(a, b):
    a_priya = a.db.get_or_add_person("Priya Shah", "priya@example.org")
    a.db.save_voiceprint(a_priya.id, voice(2), "mic")
    a_li = a.db.get_or_add_person("Li Wei")
    a.db.save_voiceprint(a_li.id, voice(3), "mic")
    a_jo = a.db.get_or_add_person("Jo")
    a.db.save_voiceprint(a_jo.id, voice(4), "mic")
    a.sync()
    # B met the same Priya (another spelling, same email), the same Li (same voice), and a different Jo.
    b_priya = b.db.get_or_add_person("Priya", "priya@example.org")
    b_li = b.db.get_or_add_person("Li Wei")
    b.db.save_voiceprint(b_li.id, near(3), "system")
    b_jo = b.db.get_or_add_person("Jo")
    b.db.save_voiceprint(b_jo.id, voice(5), "mic")
    b.sync()
    assert b.db.person(b_priya.id).uid == a_priya.uid and b.db.person(b_priya.id).name == "Priya Shah"
    assert b.db.person(b_li.id).uid == a_li.uid
    assert b.db.voiceprint_counts()[b_li.id] == 2  # both of Li's voices, one from each computer
    assert b.db.person(b_jo.id).name == "Jo (2)"  # B's own Jo makes way for the library's
    assert b.person("Jo").uid == a_jo.uid
    a.sync()
    assert sorted(a.names()) == ["Jo", "Jo (2)", "Li Wei", "Priya Shah"]
    assert a.db.voiceprint_counts()[a_li.id] == 2


def test_forgetting_a_person_reaches_every_computer(a, b, tmp_path):
    priya = a.db.get_or_add_person("Priya")
    a.db.save_voiceprint(priya.id, voice(2), "mic")
    a.sync()
    b.sync()
    # B has a meeting of its own in which Priya spoke: her voice is in its embeddings.npz.
    b_priya = b.person("Priya")
    folder = b.data / "meetings" / "2026-12-15_10-00-00"
    folder.mkdir(parents=True)
    np.savez(folder / EMBEDDINGS_NPZ, SPEAKER_00=voice(2), SPEAKER_01=voice(9))
    (folder / TRANSCRIPT_JSON).write_text(
        json.dumps({"speakers": [{"id": "SPEAKER_00", "name": "Priya", "person_id": b_priya.id}], "segments": []}), encoding="utf-8"
    )
    b.db.add_meeting(folder, "2026-12-15T10:00:00", "own-laptop", "processed")

    a.db.delete_person(priya.id)
    a.sync()
    assert b.sync()
    assert b.names() == []
    assert b.db.voiceprints() == []
    with np.load(folder / EMBEDDINGS_NPZ) as kept:
        assert list(kept.files) == ["SPEAKER_01"]
    # Nothing on either computer brings her back.
    assert not a.sync() and not b.sync()
    assert a.names() == [] and b.names() == []


def test_a_person_forgotten_while_away_cannot_come_back(a, b):
    priya = a.db.get_or_add_person("Priya")
    a.sync()
    b.sync()
    b.db.rename_person(b.person("Priya").id, "Priya Shah")  # B is away, and changes her
    a.db.delete_person(priya.id)
    a.sync()
    b.sync()  # B comes back: the deletion wins over its change
    assert b.names() == []
    a.sync()
    assert a.names() == []


def test_the_owner_forgotten_elsewhere_keeps_their_name_here(a, b):
    sam = b.db.set_owner("Sam Owner")
    b.db.save_voiceprint(sam.id, voice(1), "mic")
    b.sync()
    a.sync()
    a.db.delete_person(a.person("Sam Owner").id)
    a.sync()
    b.sync()
    assert b.db.owner().name == "Sam Owner"
    assert b.db.owner().uid != sam.uid
    assert b.db.voiceprints() == []


def test_a_new_laptops_owner_is_not_someone_else_of_the_same_name(a, b):
    alex = a.db.set_owner("Alex")
    a.db.save_voiceprint(alex.id, voice(1), "mic")
    a.sync()
    b.db.set_owner("Alex")  # a new laptop: its owner has no voice yet
    b.sync()
    a.sync()
    assert b.db.owner().uid != alex.uid
    assert b.db.owner().name == "Alex (2)"
    assert b.db.get_setting(library_sync.OWNER_RENAMED_SETTING) == "Alex (2)"
    assert a.db.owner().name == "Alex" and a.db.get_setting(library_sync.OWNER_RENAMED_SETTING) is None
    # B's own voice and name stay B's.
    b.db.save_voiceprint(b.db.owner().id, voice(2), "mic")
    b.db.set_owner("Alex Brown")
    b.sync()
    a.sync()
    assert a.db.owner().name == "Alex"
    assert a.db.voiceprint_counts()[alex.id] == 1
    assert sorted(a.names()) == ["Alex", "Alex Brown"]


def test_the_owner_is_not_a_colleague_of_the_same_name(a, b):
    priya = a.db.get_or_add_person("Priya")
    a.db.save_voiceprint(priya.id, voice(3), "system")
    a.sync()
    b.db.set_owner("Priya")
    b.sync()
    assert b.db.owner().uid != priya.uid
    assert b.person("Priya").uid == priya.uid and not b.person("Priya").is_owner


def test_the_library_person_brought_before_the_name_is_answered_stays_theirs(a, b):
    alex = a.db.set_owner("Alex")
    a.db.save_voiceprint(alex.id, voice(1), "mic")
    a.sync()
    b.sync()  # the library's Alex arrives while B's welcome box is still open
    owner = b.db.set_owner("Alex")
    assert owner.uid != alex.uid
    assert b.person("Alex").uid == alex.uid and not b.person("Alex").is_owner
    b.sync()
    assert b.db.owner().name == "Alex (2)"


def test_the_same_owner_is_found_by_email(a, b):
    # A met Sam through a calendar invite, so A has their email; Sam's own laptop has it from Windows.
    sam = a.db.get_or_add_person("Sam", "sam@example.org")
    a.db.save_voiceprint(sam.id, voice(6), "system")
    a.sync()
    b.db.set_owner("Sam Lee", "Sam@Example.org")
    b.sync()
    assert b.db.owner().uid == sam.uid
    assert b.db.get_setting(library_sync.OWNER_RENAMED_SETTING) is None


def test_the_library_person_with_the_owners_email_becomes_the_owner(a, b):
    sam = a.db.get_or_add_person("Sam", "sam@example.org")
    a.sync()
    b.sync()
    owner = b.db.set_owner("Sam", "sam@example.org")
    assert owner.uid == sam.uid


def test_two_owners_of_one_name_with_different_emails_stay_two(a, b):
    a.db.set_owner("Alex", "alex.a@example.org")
    a.sync()
    b.db.set_owner("Alex", "alex.b@example.org")
    b.sync()
    a.sync()
    assert b.db.owner().name == "Alex (2)" and b.db.owner().email == "alex.b@example.org"
    assert a.db.owner().name == "Alex" and a.db.owner().email == "alex.a@example.org"


def test_the_same_owner_is_found_by_voice(a, b):
    sam = a.db.get_or_add_person("Sam")
    a.db.save_voiceprint(sam.id, voice(6), "system")
    a.sync()
    owner = b.db.set_owner("Sam")
    b.db.save_voiceprint(owner.id, near(6), "mic")
    b.sync()
    assert b.db.owner().uid == sam.uid and b.db.owner().name == "Sam"


def test_deleting_one_voiceprint_reaches_the_other_computer(a, b):
    priya = a.db.get_or_add_person("Priya")
    a.db.save_voiceprint(priya.id, voice(2), "mic")
    a.db.save_voiceprint(priya.id, near(2), "system")
    a.sync()
    b.sync()
    first = next(voice_ for voice_ in a.db.person_voices(priya.id) if voice_.source == "mic")
    a.db.delete_voiceprint(first.id)
    a.sync()
    assert b.sync()
    assert [print_.track_type for print_ in b.db.voiceprints()] == ["system"]


def test_only_the_newest_ten_are_kept_and_the_dropped_voice_is_not_forgotten(a, b, server):
    priya = a.db.get_or_add_person("Priya")
    for number in range(MAX_VOICEPRINTS_PER_PERSON):
        a.db.save_voiceprint(priya.id, voice(100 + number), "mic")
    a.sync()
    b.sync()
    oldest = b.db.library_voiceprints()[0][1]
    time.sleep(1.1)  # newer by the clock, as voiceprints are ordered by when they were made
    a.db.save_voiceprint(priya.id, voice(200), "mic")
    a.sync()
    b.sync()
    assert b.db.voiceprint_counts()[b.person("Priya").id] == MAX_VOICEPRINTS_PER_PERSON
    assert oldest not in [row[1] for row in b.db.library_voiceprints()]
    client = remote.client_for(a.db, a.data)
    gone = [item for item in client.call("GET", "/v1/library/changes?after=0", limit=library_sync.MAX_CHANGES)["voiceprints"] if item["deleted"]]
    assert [(item["uid"], item["forgotten"]) for item in gone] == [(oldest, False)]


def test_the_same_voice_named_on_two_computers_is_one_voiceprint(a, b):
    a_priya = a.db.get_or_add_person("Priya")
    a.db.save_voiceprint(a_priya.id, voice(2), "mic")
    b_priya = b.db.get_or_add_person("Priya")
    b.db.save_voiceprint(b_priya.id, voice(2), "mic")  # the same speaker of the same meeting, say
    a.sync()
    b.sync()
    a.sync()
    assert len(a.db.voiceprints()) == len(b.db.voiceprints()) == 1
    assert a.db.voiceprints()[0].uid == b.db.voiceprints()[0].uid


def test_a_library_set_up_again_is_joined_again(a, b):
    priya = a.db.get_or_add_person("Priya")
    a.db.save_voiceprint(priya.id, voice(2), "mic")
    a.sync()
    a.db.set_setting(library_sync.ID_SETTING, "l_" + "0" * 32)  # as if the server had been set up again
    a.sync()
    assert a.names() == ["Priya"] and len(a.db.voiceprints()) == 1  # nothing here is lost
    assert a.db.shared_row(priya.uid) is not None
    b.sync()
    assert b.names() == ["Priya"]


def test_another_server_starts_afresh(a, server, keys, config, tmp_path):
    priya = a.db.get_or_add_person("Priya")
    a.sync()
    assert a.db.shared_row(priya.uid) is not None
    other_config = Config(tmp_path / "other", models_dir=tmp_path / "models", library=True)
    key = Devices(other_config.devices_file).add("Laptop A")[1]
    with Running(other_config) as other:
        use_server(a.db, a.data, other.address, key)
        a.sync()
        client = remote.client_for(a.db, a.data)
        people = client.call("GET", "/v1/library/changes?after=0")["people"]
    assert [person["name"] for person in people] == ["Priya"]


def test_nothing_changes_here_when_the_server_cannot_be_reached(a):
    priya = a.db.get_or_add_person("Priya")
    use_server(a.db, a.data, f"http://127.0.0.1:{free_port()}", "aw_nobody")
    with pytest.raises(remote.Unreachable):
        a.sync()
    assert a.names() == ["Priya"]
    a.db.delete_person(priya.id)
    assert a.names() == []


def test_a_server_without_a_library_is_refused(tmp_path):
    config = Config(tmp_path / "server", models_dir=tmp_path / "models")
    key = Devices(config.devices_file).add("Laptop")[1]
    with Running(config) as running:
        laptop = Laptop(tmp_path, "laptop", running.address, key)
        try:
            with pytest.raises(remote.ServerError, match="does not keep a shared library"):
                library_sync.check_library(remote.client_for(laptop.db, laptop.data))
            with pytest.raises(remote.Refused) as refused:
                laptop.sync()
            assert refused.value.status == 404
        finally:
            laptop.db.close()


def test_the_thread_keeps_in_step_and_says_so(a, b):
    priya = a.db.get_or_add_person("Priya")
    a.db.save_voiceprint(priya.id, voice(2), "mic")
    a.sync()
    heard = []
    thread = library_sync.LibrarySync(b.data / "app.db", b.data, changed=lambda: heard.append(True))
    thread.start()
    try:
        deadline = time.monotonic() + 20
        while not heard and time.monotonic() < deadline:
            time.sleep(0.05)
        assert heard
        assert thread.status.startswith("In step with the shared library")
        a.db.rename_person(priya.id, "Priya Shah")
        a.sync()
        deadline = time.monotonic() + 20
        while b.person("Priya Shah") is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert b.person("Priya Shah") is not None  # heard of at once, through the waiting request
    finally:
        thread.stop()
        thread.join(30)
    assert not thread.is_alive()


def test_the_thread_rests_while_sharing_is_off(tmp_path):
    data = tmp_path / "laptop"
    db = Database(data / "app.db")
    db.close()
    thread = library_sync.LibrarySync(data / "app.db", data)
    thread.start()
    time.sleep(0.3)
    assert thread.status == ""
    thread.stop()
    thread.join(10)
    assert not thread.is_alive()
