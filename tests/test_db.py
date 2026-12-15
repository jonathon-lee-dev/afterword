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


def test_an_existing_person_can_become_the_first_owner(db):
    priya = db.get_or_add_person("Priya")
    assert db.set_owner("priya").id == priya.id
    assert [p.name for p in db.people() if p.is_owner] == ["Priya"]


def test_the_owner_never_takes_over_someone_elses_name_or_leaves_their_voice_behind(db):
    priya = db.get_or_add_person("Priya")
    alex = db.set_owner("Alex")
    db.save_voiceprint(alex.id, _print(0.5), "mic")
    assert db.owner_name_taken("priya") == priya and db.owner_name_taken("Alexandra") is None
    assert db.set_owner("priya") is None  # someone else's name: nothing changes
    assert (db.owner().id, db.owner().name) == (alex.id, "Alex")
    assert db.set_owner("Alexandra").id == alex.id  # renamed, and the voiceprint is still the owner's
    assert [v.name for v in db.voiceprints()] == ["Alexandra"]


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


# A person's email (layout 2)


def test_a_person_is_found_by_email_whatever_the_invite_calls_them(db):
    priya = db.get_or_add_person("Priya", " Priya.Shah@Example.org ")
    assert priya.email == "priya.shah@example.org"
    assert db.get_or_add_person("Priya Shah", "PRIYA.SHAH@example.org").id == priya.id  # same person, fuller name
    assert db.person_with_email("priya.shah@example.org").name == "Priya"
    assert db.person_with_email("") is None and db.person_with_email(None) is None
    assert [p.name for p in db.people()] == ["Priya"]


def test_someone_known_by_name_is_given_the_email_the_first_time_an_invite_has_it(db):
    tom = db.get_or_add_person("Tom Reid")
    assert tom.email is None
    assert db.get_or_add_person("tom reid", "tom@example.org").email == "tom@example.org"
    # An email they already have is not replaced by another invite's.
    assert db.get_or_add_person("Tom Reid", "other@example.org").email == "tom@example.org"
    assert db.voiceprints() == []
    db.save_voiceprint(tom.id, _print(1), "system")
    assert db.voiceprints()[0].email == "tom@example.org"


def test_two_people_cannot_share_an_email_and_it_can_be_cleared(db):
    priya = db.get_or_add_person("Priya", "p@example.org")
    tom = db.get_or_add_person("Tom")
    assert db.set_email(tom.id, "P@example.org") is False
    assert db.person(tom.id).email is None
    assert db.set_email(priya.id, "p@example.org") is True  # her own, again
    assert db.set_email(priya.id, None) is True
    assert db.set_email(tom.id, "p@example.org") is True


def test_a_database_from_before_emails_is_upgraded_with_a_copy_kept(tmp_path):
    import sqlite3

    from app.store import db as db_module

    path = tmp_path / "old" / "app.db"
    path.parent.mkdir()
    with sqlite3.connect(path) as old:  # as Afterword 0.2.9 left it: layout 1
        old.executescript(db_module._SCHEMA + "PRAGMA user_version = 1;")
        old.execute("INSERT INTO people (id, name, is_owner) VALUES (1, 'Alex', 1)")
        old.execute("INSERT INTO people (id, name) VALUES (2, 'Priya')")
    database = Database(path)
    assert [(p.name, p.email) for p in database.people()] == [("Alex", None), ("Priya", None)]
    assert database.set_email(2, "priya@example.org")
    database.close()
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == db_module.LAYOUT == 5
    assert (path.parent / "app-layout-1.db").is_file()  # the data as it was, in case the upgrade went wrong


# ---------------------------------------------------------------- permanent ids (layout 4)


def test_every_person_voiceprint_and_meeting_gets_a_permanent_id_of_its_own(db, tmp_path):
    from app.store.ids import MEETING, PERSON, VOICEPRINT, valid_uid

    alex, priya = db.set_owner("Alex"), db.get_or_add_person("Priya")
    db.save_voiceprint(priya.id, _print(1), "system")
    db.save_voiceprint(priya.id, _print(2), "system")
    first = db.add_meeting(tmp_path / "a", "2026-12-15T09:00:00+11:00", "own-laptop", "done")
    db.add_meeting(tmp_path / "b", "2026-12-15T10:00:00+11:00", "own-laptop", "done")

    people, prints, meetings = db.people(), db.voiceprints(), db.meetings()
    assert all(valid_uid(PERSON, person.uid) for person in people) and len({person.uid for person in people}) == 2
    assert all(valid_uid(VOICEPRINT, voice.uid) for voice in prints) and len({voice.uid for voice in prints}) == 2
    assert all(valid_uid(MEETING, meeting.uid) for meeting in meetings) and len({meeting.uid for meeting in meetings}) == 2
    assert (alex.uid, priya.uid) == (db.owner().uid, db.person(priya.id).uid)  # as handed back when they were made

    # Nothing that changes them later changes the id: a new name, a new status, the same folder added again.
    ids = {person.id: person.uid for person in people}, {meeting.id: meeting.uid for meeting in meetings}
    db.rename_person(priya.id, "Priya Shah")
    db.set_meeting_status(first, "failed")
    db.add_meeting(tmp_path / "a", "2026-12-15T09:00:05+11:00", "board-room", "done", uid="m_" + "0" * 32)
    assert ids == ({person.id: person.uid for person in db.people()}, {meeting.id: meeting.uid for meeting in db.meetings()})


def test_a_voiceprint_moved_to_the_right_person_keeps_its_id(db):
    priya, tom = db.get_or_add_person("Priya"), db.get_or_add_person("Tom")
    db.save_voiceprint(priya.id, _print(1), "system")
    before = db.voiceprints()[0].uid
    db.save_voiceprint(tom.id, _print(1), "system")  # the automatic name was wrong
    assert [(voice.person_id, voice.uid) for voice in db.voiceprints()] == [(tom.id, before)]


def test_a_meeting_takes_the_id_in_its_own_file_unless_another_meeting_has_it(db, tmp_path):
    def uid_of(meeting_id):
        return next(meeting.uid for meeting in db.meetings() if meeting.id == meeting_id)

    written = "m_" + "ab" * 16
    original = db.add_meeting(tmp_path / "a", None, None, "done", uid=written)
    copy = db.add_meeting(tmp_path / "a - Copy", None, None, "done", uid=written)  # a copied folder carries the same file
    assert uid_of(original) == written and uid_of(copy) not in (None, written)
    for unusable in ("m_short", "p_" + "ab" * 16, "M_" + "AB" * 16, 7, None):
        made = uid_of(db.add_meeting(tmp_path / f"b{unusable}", None, None, "done", uid=unusable))
        assert made != unusable and made.startswith("m_") and len(made) == 34

    db.delete_meeting(original)
    assert uid_of(db.add_meeting(tmp_path / "a", None, None, "done", uid=written)) == written  # back from the Recycle Bin


def test_a_database_from_before_permanent_ids_is_given_them_once(tmp_path):
    import sqlite3

    from app.store import db as db_module
    from app.store.ids import MEETING, PERSON, VOICEPRINT, valid_uid

    path = tmp_path / "old" / "app.db"
    path.parent.mkdir()
    with sqlite3.connect(path) as old:  # as Afterword 0.2.39 left it: layout 3
        old.executescript(db_module._SCHEMA + "".join(db_module._UPGRADES[:2]) + "PRAGMA user_version = 3;")
        old.execute("INSERT INTO people (id, name, is_owner) VALUES (1, 'Alex', 1)")
        old.execute("INSERT INTO people (id, name) VALUES (2, 'Priya')")
        old.executemany(
            "INSERT INTO voiceprints (person_id, embedding, created_at) VALUES (2, ?, '')", [(_print(1).tobytes(),), (_print(2).tobytes(),)]
        )
        old.execute("INSERT INTO meetings (folder, status) VALUES ('C:/meetings/a', 'done')")
        old.execute("INSERT INTO meetings (folder, status) VALUES ('C:/meetings/b', 'done')")

    def ids():
        database = Database(path)
        try:
            return [p.uid for p in database.people()], [v.uid for v in database.voiceprints()], [m.uid for m in database.meetings()]
        finally:
            database.close()

    people, prints, meetings = first = ids()
    for kind, found in ((PERSON, people), (VOICEPRINT, prints), (MEETING, meetings)):
        assert len(set(found)) == 2 and all(valid_uid(kind, uid) for uid in found)
    assert ids() == first  # made once: opening again gives the same ids
    assert (path.parent / "app-layout-3.db").is_file()


def test_a_row_saved_without_an_id_is_given_one(db, tmp_path):
    """The server's copy of the people for a job (job_context.py) and older code write rows their own way."""
    import sqlite3

    db.close()
    with sqlite3.connect(tmp_path / "data" / "app.db") as raw:
        raw.execute("INSERT INTO people (id, name, is_owner, email) VALUES (7, 'Sam', 0, NULL)")
        raw.execute("INSERT INTO voiceprints (person_id, embedding, track_type, created_at) VALUES (7, ?, 'mic', '')", (_print(3).tobytes(),))
        raw.execute("INSERT INTO people (id, name, uid) VALUES (8, 'Kim', ?)", ("p_12" + "0" * 28 + "ff",))
    again = Database(tmp_path / "data" / "app.db")
    try:
        assert again.person(7).uid.startswith("p_") and len(again.person(7).uid) == 34
        assert again.voiceprints()[0].uid.startswith("v_") and len(again.voiceprints()[0].uid) == 34
        assert again.person(8).uid == "p_12" + "0" * 28 + "ff"  # one given is kept
    finally:
        again.close()


def test_a_new_database_starts_at_the_current_layout_with_no_copy(tmp_path):
    from app.store import db as db_module

    path = tmp_path / "new" / "app.db"
    Database(path).close()
    import sqlite3

    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == db_module.LAYOUT
    assert [p.name for p in path.parent.iterdir()] == ["app.db"]


# ---------------------------------------------------------------- forgetting a voice everywhere


def _meeting_with_voices(db, root, name, speakers):
    """A meeting folder whose transcript gives each speaker id a person, with every speaker's voice kept
    in embeddings.npz and a live print file, as the pipeline leaves them."""
    import json

    folder = root / "meetings" / name
    (folder / "live").mkdir(parents=True)
    transcript = {"speakers": [{"id": sid, "track": "system", "person_id": pid} for sid, pid in speakers.items()], "turns": []}
    (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
    np.savez(folder / "embeddings.npz", **{sid: _print(index + 1) for index, sid in enumerate(speakers)})
    np.savez(folder / "live" / "system.prints.npz", P0=_print(9))
    (folder / "live" / "hints.json").write_text("{}", encoding="utf-8")
    return folder, db.add_meeting(folder, "2026-12-11T09:30:00+10:00", "own-laptop", "done")


def _kept(folder):
    with np.load(folder / "embeddings.npz") as saved:
        return sorted(saved.files)


def test_deleting_a_person_removes_their_voice_from_the_meetings_files(db, tmp_path):
    priya, tom = db.get_or_add_person("Priya"), db.get_or_add_person("Tom")
    folder, meeting_id = _meeting_with_voices(db, tmp_path, "a", {"S1": priya.id, "S2": tom.id})
    db.save_voiceprint(priya.id, _print(1), "system", meeting_id)

    db.delete_person(priya.id)

    assert _kept(folder) == ["S2"]  # Tom's voice stays; renaming S1 later cannot learn Priya's voice again
    assert not (folder / "live" / "system.prints.npz").exists() and (folder / "live" / "hints.json").exists()
    assert json_speakers(folder) == {"S1": priya.id, "S2": tom.id}  # the transcript keeps its names


def json_speakers(folder):
    import json

    data = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
    return {speaker["id"]: speaker["person_id"] for speaker in data["speakers"]}


def test_deleting_one_voiceprint_removes_that_voice_from_its_meeting(db, tmp_path):
    priya = db.get_or_add_person("Priya")
    folder, meeting_id = _meeting_with_voices(db, tmp_path, "a", {"S1": priya.id, "S2": None})
    db.save_voiceprint(priya.id, _print(1), "system", meeting_id)
    other, _ = _meeting_with_voices(db, tmp_path, "b", {"S1": priya.id})

    db.delete_voiceprint(db.person_voices(priya.id)[0].id)

    assert _kept(folder) == ["S2"] and _kept(other) == ["S1"]  # only the meeting it was learned from


def test_deleting_voiceprints_also_drops_the_copy_saved_before_an_upgrade(db, tmp_path):
    data = tmp_path / "data"
    copy = data / "app-layout-2.db"
    copy.write_bytes(b"an old copy, voiceprints and all")
    priya = db.get_or_add_person("Priya")
    db.save_voiceprint(priya.id, _print(1), "system")
    db.delete_voiceprints(priya.id)
    assert not copy.exists()


def test_old_upgrade_copies_go_after_thirty_days_and_new_ones_stay(tmp_path):
    import os
    import time

    data = tmp_path / "data"
    data.mkdir()
    old, new = data / "app-layout-1.db", data / "app-layout-2.db"
    old.write_bytes(b"old")
    new.write_bytes(b"new")
    month_ago = time.time() - 31 * 86_400
    os.utime(old, (month_ago, month_ago))
    Database(data / "app.db").close()
    assert not old.exists() and new.exists()


def test_deleted_rows_are_overwritten_in_the_file(db):
    assert db._db.execute("PRAGMA secure_delete").fetchone()[0] == 1
    priya = db.get_or_add_person("Priya")
    marker = np.frombuffer(b"VOICE-MARK-1234!" * 4, dtype="float32")
    db.save_voiceprint(priya.id, marker, "system")
    db.delete_person(priya.id)
    db._db.execute("PRAGMA wal_checkpoint")
    assert b"VOICE-MARK-1234!" not in db._path.read_bytes()


def test_forgetting_a_person_also_removes_a_voice_of_theirs_merged_into_another(db, tmp_path):
    priya, tom = db.get_or_add_person("Priya"), db.get_or_add_person("Tom")
    folder, meeting_id = _meeting_with_voices(db, tmp_path, "a", {"S1": priya.id, "S2": tom.id})
    # S4 was named Priya, which kept its voiceprint, and then merged into S1: the transcript no longer lists it.
    np.savez(folder / "embeddings.npz", S1=_print(1), S2=_print(2), S4=_print(4))
    db.save_voiceprint(priya.id, _print(4), "system", meeting_id)

    db.delete_voiceprints(priya.id)

    assert _kept(folder) == ["S2"]
    assert not (folder / "live" / "system.prints.npz").exists()


def test_a_merged_away_voice_goes_when_the_person_is_deleted_too(db, tmp_path):
    priya = db.get_or_add_person("Priya")
    folder, meeting_id = _meeting_with_voices(db, tmp_path, "a", {"S2": None})
    np.savez(folder / "embeddings.npz", S2=_print(2), S4=_print(4))  # nobody in the transcript is Priya any more
    db.save_voiceprint(priya.id, _print(4), "system", meeting_id)

    db.delete_person(priya.id)

    assert _kept(folder) == ["S2"]


def test_deleting_a_meeting_with_its_voices_forgotten_empties_its_voice_files(db, tmp_path):
    from app.store.forget import forget_meeting

    tom = db.get_or_add_person("Tom")
    folder, _ = _meeting_with_voices(db, tmp_path, "a", {"S1": tom.id, "S2": None})

    forget_meeting(folder)

    assert _kept(folder) == []
    assert not (folder / "live" / "system.prints.npz").exists() and (folder / "live" / "hints.json").exists()
    forget_meeting(tmp_path / "gone")  # a folder that is not there: nothing to do


def test_names_are_the_same_person_whatever_the_capitals_in_any_alphabet(db):
    jurgen = db.get_or_add_person("Jürgen")
    assert db.get_or_add_person("JÜRGEN").id == jurgen.id
    assert db.person_named(" jürgen ").id == jurgen.id
    assert not db.rename_person(db.get_or_add_person("Tom").id, "JÜRGEN")  # someone else has that name


def test_a_database_another_program_is_writing_is_waited_for(db, tmp_path):
    import sqlite3
    import threading

    assert db._db.execute("PRAGMA busy_timeout").fetchone()[0] == 10_000
    other = sqlite3.connect(tmp_path / "data" / "app.db", check_same_thread=False, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")  # the pipeline, say, part way through writing
    threading.Timer(0.5, lambda: other.execute("COMMIT")).start()

    db.set_setting("match_threshold", 0.75)  # waits, rather than failing with "database is locked"

    assert db.get_setting("match_threshold") == "0.75"
    other.close()


# ---------------------------------------------------------------- the shared library (layout 5)


def test_deleting_what_the_library_has_queues_its_deletion_there(db):
    priya, tom = db.get_or_add_person("Priya"), db.get_or_add_person("Tom")
    db.save_voiceprint(priya.id, np.ones(4, dtype=np.float32), "mic")
    db.save_voiceprint(tom.id, np.full(4, 2, dtype=np.float32), "mic")
    prints = {print_.name: print_ for print_ in db.voiceprints()}
    for uid in (priya.uid, prints["Priya"].uid, prints["Tom"].uid):
        assert db.mark_shared(uid, "agreed")
    db.delete_voiceprint(prints["Tom"].id)
    db.delete_person(tom.id)  # never in the library: nothing to send
    db.delete_person(priya.id)
    assert db.shared_deletions() == [(prints["Tom"].uid, True), (prints["Priya"].uid, True), (priya.uid, True)]
    assert db.shared_state() == {}
    db.deletion_sent(priya.uid)
    assert [uid for uid, _ in db.shared_deletions()] == [prints["Tom"].uid, prints["Priya"].uid]


def test_a_voiceprint_dropped_to_keep_the_newest_ten_is_deleted_there_without_forgetting(db):
    priya = db.get_or_add_person("Priya")
    for number in range(MAX_VOICEPRINTS_PER_PERSON):
        db.save_voiceprint(priya.id, np.full(4, number + 1, dtype=np.float32), "mic")
    oldest = db.library_voiceprints()[0][1]
    db.mark_shared(oldest, "agreed")
    db.save_voiceprint(priya.id, np.full(4, 99, dtype=np.float32), "mic")
    assert db.shared_deletions() == [(oldest, False)]
    # One from the library older than all ten is not kept, and is deleted there the same way.
    assert not db.add_voiceprint_from_library("v_" + "1" * 32, priya.id, np.full(4, 50, dtype=np.float32), "mic", None, "2020-01-01T00:00:00+00:00")
    assert db.shared_deletions() == [(oldest, False), ("v_" + "1" * 32, False)]


def test_marking_something_deleted_meanwhile_queues_its_deletion_instead(db):
    priya = db.get_or_add_person("Priya")
    db.delete_person(priya.id)
    assert not db.mark_shared(priya.uid, "agreed")
    assert db.shared_deletions() == [(priya.uid, True)]


def test_what_the_library_deleted_is_not_sent_back(db):
    priya = db.get_or_add_person("Priya")
    db.mark_shared(priya.uid, "agreed")
    db.unshare(priya.uid)
    db.delete_person(priya.id)
    assert db.shared_deletions() == []


def test_leaving_the_library_keeps_everything_here(db):
    priya = db.get_or_add_person("Priya")
    db.mark_shared(priya.uid, "agreed")
    db.leave_library()
    assert db.shared_state() == {} and db.people() == [priya]
    db.delete_person(priya.id)
    assert db.shared_deletions() == []


def test_a_person_or_voiceprint_takes_the_librarys_id_only_when_nobody_here_has_it(db):
    priya, tom = db.get_or_add_person("Priya"), db.get_or_add_person("Tom")
    uid = "p_" + "a" * 32
    assert db.set_uid("people", priya.id, uid) and db.person_with_uid(uid).id == priya.id
    assert not db.set_uid("people", tom.id, uid)
    with pytest.raises(ValueError):
        db.set_uid("meetings", 1, uid)
