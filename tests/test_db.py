import numpy as np
import pytest

from app.store.db import FROM_SAMPLE, MAX_VOICEPRINTS_PER_PERSON, Database


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "data" / "app.db")
    yield database
    database.close()


def _print(value):
    return np.full(4, value, dtype="float32")


def test_owner_is_one_person_and_can_be_renamed(db):
    assert db.owner() is None
    first = db.set_owner("Alex")
    renamed = db.set_owner("Alexandra")
    assert (renamed.id, renamed.name, renamed.is_owner) == (first.id, "Alexandra", True)
    assert len(db.people()) == 1


def test_an_existing_person_can_become_the_owner(db):
    priya = db.get_or_add_person("Priya")
    db.set_owner("Alex")
    assert db.set_owner("priya").id == priya.id
    assert [p.name for p in db.people() if p.is_owner] == ["Priya"]


def test_people_are_found_whatever_the_capitals(db):
    assert db.get_or_add_person("Priya").id == db.get_or_add_person("priya ").id


def test_voiceprints_come_back_with_their_person(db):
    priya = db.get_or_add_person("Priya")
    db.save_voiceprint(priya.id, _print(0.5), "system", meeting_id=1)
    (saved,) = db.voiceprints()
    assert (saved.person_id, saved.name, saved.track_type) == (priya.id, "Priya", "system")
    assert np.array_equal(saved.embedding, _print(0.5))


def test_a_wrongly_named_voiceprint_moves_to_the_right_person(db):
    priya, mei = db.get_or_add_person("Priya"), db.get_or_add_person("Mei")
    db.save_voiceprint(priya.id, _print(0.5), "system", meeting_id=1)
    db.save_voiceprint(mei.id, _print(0.5), "system", meeting_id=1)
    assert [(v.person_id) for v in db.voiceprints()] == [mei.id]


def test_only_the_newest_voiceprints_are_kept(db):
    priya = db.get_or_add_person("Priya")
    for i in range(MAX_VOICEPRINTS_PER_PERSON + 3):
        db.save_voiceprint(priya.id, _print(i), "mic", meeting_id=i)
    prints = db.voiceprints()
    assert len(prints) == MAX_VOICEPRINTS_PER_PERSON
    assert prints[0].embedding[0] == 3


def test_a_persons_voice_can_be_forgotten(db):
    priya, tom = db.get_or_add_person("Priya"), db.get_or_add_person("Tom")
    db.save_voiceprint(priya.id, _print(1), "mic")
    db.save_voiceprint(tom.id, _print(2), "mic")
    assert db.delete_voiceprints(priya.id) == 1
    assert [v.name for v in db.voiceprints()] == ["Tom"]


def test_a_person_can_be_renamed_but_not_to_a_name_someone_else_has(db):
    priya, tom = db.get_or_add_person("Priya"), db.get_or_add_person("Tom")
    assert db.rename_person(priya.id, " Priya Nair ") and db.person(priya.id).name == "Priya Nair"
    assert db.rename_person(priya.id, "priya nair")  # their own name, with other capitals
    assert not db.rename_person(priya.id, "tom") and not db.rename_person(priya.id, "  ")
    assert [p.name for p in db.people()] == ["priya nair", "Tom"]
    assert tom.id != priya.id


def test_a_deleted_person_takes_their_voice_and_their_id_is_never_used_again(db):
    alex = db.set_owner("Alex")
    priya = db.get_or_add_person("Priya")
    db.save_voiceprint(priya.id, _print(1), "system", meeting_id=1)
    db.save_voiceprint(alex.id, _print(2), "mic", meeting_id=1)
    assert db.delete_person(priya.id) == 1
    assert [p.name for p in db.people()] == ["Alex"] and [v.name for v in db.voiceprints()] == ["Alex"]
    # A transcript already made still says "person 2 is Priya", so nobody new may become person 2.
    tom = db.get_or_add_person("Tom")
    assert tom.id > priya.id
    db.delete_person(tom.id)
    db.delete_person(alex.id)
    assert db.set_owner("Mei").id > tom.id


def test_a_persons_voices_say_where_each_came_from(db, tmp_path):
    priya = db.get_or_add_person("Priya")
    meeting = db.add_meeting(tmp_path / "m1", "2026-12-01T09:00:00", "own-laptop", "done")
    db.save_voiceprint(priya.id, _print(1), "system", meeting_id=meeting)
    db.save_voiceprint(priya.id, _print(2), FROM_SAMPLE)
    newest, oldest = db.person_voices(priya.id)
    assert (newest.source, newest.meeting_started_at) == (FROM_SAMPLE, None)
    assert (oldest.source, oldest.meeting_started_at) == ("system", "2026-12-01T09:00:00")
    db.delete_voiceprint(newest.id)
    assert [voice.id for voice in db.person_voices(priya.id)] == [oldest.id]
    db.delete_meeting(meeting)  # its voices are kept, no longer tied to it
    assert db.person_voices(priya.id)[0].meeting_started_at is None


def test_meetings_vocabulary_and_settings(db, tmp_path):
    first = db.add_meeting(tmp_path / "m1", "2026-12-01T09:00:00", "own-laptop", "recorded")
    db.add_meeting(tmp_path / "m2", "2026-12-01T11:00:00", "board-room", "done")
    assert db.add_meeting(tmp_path / "m1", "2026-12-01T09:00:00", "own-laptop", "processing") == first
    db.set_meeting_status(first, "done")
    assert [(m.mode, m.status) for m in db.meetings()] == [("board-room", "done"), ("own-laptop", "done")]

    db.replace_vocabulary([("harbor line", "Harbourline"), ("  ", "ignored")])
    assert db.vocabulary() == [("harbor line", "Harbourline")]

    assert db.get_setting("match_threshold", "0.7") == "0.7"
    db.set_setting("match_threshold", 0.75)
    assert db.get_setting("match_threshold") == "0.75"
