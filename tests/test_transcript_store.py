import json

import numpy as np
import pytest
from docx import Document

from app.store.db import Database
from app.store.transcript import MeetingTranscript


def _turn(start, speaker, text, flags=(), suggested=None, track="system"):
    words = [{"w": w, "start": start + i, "end": start + i + 1, "conf": 0.9} for i, w in enumerate(text.split())]
    turn = {"start": start, "end": start + len(words), "speaker": speaker, "track": track, "text": text, "flags": list(flags), "words": words}
    if suggested:
        turn["suggested_speaker"] = suggested
    return turn


def _speaker(sid, track, name=None, person_id=None, auto=False, seconds=20.0):
    return {"id": sid, "track": track, "person_id": person_id, "name": name, "auto_named": auto,
            "clip": {"start": 0.0, "end": 8.0}, "voice_seconds": seconds, "flags": []}


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "app.db")
    yield database
    database.close()


@pytest.fixture
def folder(tmp_path, db):
    owner = db.set_owner("Alex")
    folder = tmp_path / "meeting"
    folder.mkdir()
    transcript = {
        "meta": {"mode": "own-laptop", "low_confidence_below": 0.7},
        "speakers": [
            _speaker("S1", "mic", "Alex", owner.id, auto=True),
            _speaker("S2", "system"),
            _speaker("S3", "system", seconds=1.0),
        ],
        "turns": [
            _turn(0, "S1", "Morning everyone.", track="mic"),
            _turn(5, "S2", "Yes loud in clear.", flags=["low-confidence"]),
            _turn(10, "S2", "All good here.", flags=["speaker-doubt"], suggested="S3"),
            _turn(15, "S3", "Which two?"),
        ],
    }
    (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
    (folder / "meeting.json").write_text(json.dumps({"mode": "own-laptop", "attendee_names": ["Priya", "Tom"]}), encoding="utf-8")
    np.savez(folder / "embeddings.npz", S1=np.full(4, 1, "float32"), S2=np.full(4, 2, "float32"), S3=np.full(4, 3, "float32"))
    return folder


def _reload(folder):
    return MeetingTranscript(folder)


def test_editing_a_line_saves_it_and_clears_its_doubtful_word_flag(folder):
    transcript = MeetingTranscript(folder)
    transcript.set_text(1, "Yes, loud and  clear.")
    saved = _reload(folder).turns[1]
    assert saved["text"] == "Yes, loud and clear."
    assert saved["flags"] == []
    assert [w["w"] for w in saved["words"]] == ["Yes,", "loud", "and", "clear."]
    assert (saved["words"][0]["start"], saved["words"][-1]["end"]) == (5, 9)


def test_accepting_a_suggestion_moves_the_line_and_clears_the_doubt(folder):
    transcript = MeetingTranscript(folder)
    assert transcript.flagged() == [1, 2]
    assert transcript.accept_suggestion(2) is True
    saved = _reload(folder).turns[2]
    assert (saved["speaker"], saved["flags"]) == ("S3", [])
    assert "suggested_speaker" not in saved
    assert transcript.accept_suggestion(0) is False


def test_keeping_the_speaker_also_clears_the_doubt(folder):
    transcript = MeetingTranscript(folder)
    transcript.keep_speaker(2)
    assert (_reload(folder).turns[2]["speaker"], _reload(folder).turns[2]["flags"]) == ("S2", [])


def test_a_line_can_go_to_a_brand_new_speaker(folder):
    transcript = MeetingTranscript(folder)
    assert transcript.add_speaker(3) == "S4"
    reloaded = _reload(folder)
    assert reloaded.turns[3]["speaker"] == "S4"
    # The new voice gets the next number; S3 keeps its own though it has no lines left.
    assert (reloaded.names()["S4"], reloaded.names()["S3"]) == ("Speaker 3", "Speaker 2")


def test_naming_a_speaker_names_every_line_and_keeps_the_voiceprint(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", " Priya ", db, meeting_id=1)
    reloaded = _reload(folder)
    assert reloaded.names() == {"S1": "Alex", "S2": "Priya", "S3": "Speaker 2"}  # S3 keeps its number
    assert reloaded.speaker("S2")["auto_named"] is False
    assert [(v.name, v.track_type, v.embedding[0]) for v in db.voiceprints()] == [("Priya", "system", 2.0)]


def test_a_voice_heard_too_briefly_is_named_but_not_kept(folder, db):
    MeetingTranscript(folder).name_speaker("S3", "Tom", db, meeting_id=1)
    assert _reload(folder).names()["S3"] == "Tom"
    assert db.voiceprints() == []


def test_renaming_moves_the_voiceprint_to_the_right_person(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", "Mei", db, meeting_id=1)
    transcript.name_speaker("S2", "Priya", db, meeting_id=1)
    assert [v.name for v in db.voiceprints()] == ["Priya"]


def test_naming_a_voice_after_someone_already_named_merges_the_two(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", "Priya", db, meeting_id=1)
    transcript.name_speaker("S3", "priya", db, meeting_id=1)
    reloaded = _reload(folder)
    assert [s["id"] for s in reloaded.speakers] == ["S1", "S2"]
    assert [t["speaker"] for t in reloaded.turns] == ["S1", "S2", "S2", "S2"]
    # The doubt on line 3 was S2 against S3, now one voice, so it is settled.
    assert ("suggested_speaker" not in reloaded.turns[2], reloaded.turns[2]["flags"]) == (True, [])
    assert reloaded.names() == {"S1": "Alex", "S2": "Priya"}
    assert [p.name for p in db.people()] == ["Alex", "Priya"]


def test_a_voice_keeps_its_number_when_others_are_named_or_lines_go(folder, db):
    transcript = MeetingTranscript(folder)
    assert transcript.names() == {"S1": "Alex", "S2": "Speaker 1", "S3": "Speaker 2"}
    transcript.name_speaker("S2", "Priya", db)
    transcript.delete(3)  # S3's only line
    reloaded = _reload(folder)
    assert reloaded.names()["S3"] == "Speaker 2"
    reloaded.set_speaker(1, "S3")
    assert _reload(folder).names()["S3"] == "Speaker 2"
    # The export says the same as the screen.
    assert "[00:00:05] Speaker 2: Yes loud in clear." in _reload(folder).text()


def test_two_voices_of_one_name_are_told_apart_in_a_list(folder, db):
    transcript = MeetingTranscript(folder)
    for speaker in transcript.speakers[1:]:
        speaker["name"] = "Priya"
    assert transcript.labels(["S1", "S2", "S3"]) == ["Alex", "Priya (voice 1)", "Priya (voice 2)"]


def _guessed(transcript, db, speaker_id, name):
    """As the app names a voice by itself, from a voiceprint."""
    transcript.speaker(speaker_id).update(person_id=db.get_or_add_person(name).id, name=name, auto_named=True, match={"score": 0.8})
    transcript.save()


def test_a_name_the_app_put_on_another_voice_is_not_merged_into_without_asking(folder, db):
    transcript = MeetingTranscript(folder)
    _guessed(transcript, db, "S3", "Priya")
    assert transcript.same_name_guess("S2", "priya", db)["id"] == "S3"
    assert transcript.same_name_guess("S2", "Tom", db) is None and db.person_named("Tom") is None  # nobody added
    # The user said they are different people: this voice has the name, and the app's guess goes.
    assert transcript.name_speaker("S2", "Priya", db) is None
    reloaded = _reload(folder)
    assert [s["id"] for s in reloaded.speakers] == ["S1", "S2", "S3"]
    assert reloaded.names() == {"S1": "Alex", "S2": "Priya", "S3": "Speaker 2"}  # back to its own number
    s3 = reloaded.speaker("S3")
    assert (s3["person_id"], s3["auto_named"], "match" in s3) == (None, False, False)


def test_a_name_the_app_put_on_another_voice_is_merged_once_the_user_agrees(folder, db):
    transcript = MeetingTranscript(folder)
    _guessed(transcript, db, "S3", "Priya")
    assert transcript.name_speaker("S2", "Priya", db, same_as_guess=True) == "S3"
    reloaded = _reload(folder)
    assert [s["id"] for s in reloaded.speakers] == ["S1", "S3"]
    assert [t["speaker"] for t in reloaded.turns] == ["S1", "S3", "S3", "S3"]
    assert reloaded.speaker("S3")["auto_named"] is False


def test_a_voice_named_from_the_people_pages_old_spelling_stays_that_person(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", "Pria", db)
    pria = db.person_named("Pria")
    assert db.rename_person(pria.id, "Priya")  # on the People page, later
    old = _reload(folder)
    assert old.names()["S2"] == "Pria"  # the transcript keeps the spelling it was saved with
    old.name_speaker("S2", "Pria", db)  # confirmed again in the old transcript
    assert [p.name for p in db.people()] == ["Alex", "Priya"]  # no second person
    assert (_reload(folder).speaker("S2")["person_id"], _reload(folder).names()["S2"]) == (pria.id, "Priya")


def test_the_same_name_on_another_track_stays_a_separate_voice(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", "Alex", db, meeting_id=1)
    assert [s["id"] for s in _reload(folder).speakers] == ["S1", "S2", "S3"]


def test_owner_voiceprint_is_kept_without_asking_in_own_laptop_mode(folder, db):
    MeetingTranscript(folder).keep_certain_voiceprints(db, meeting_id=1)
    assert [(v.name, v.track_type) for v in db.voiceprints()] == [("Alex", "mic")]


def test_export_matches_the_corrected_transcript(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", "Priya", db)
    transcript.set_text(1, "Yes, loud and clear.")
    text, word = transcript.export()
    lines = text.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "Meeting transcript"  # the heading, then a blank line, then one line per turn
    assert lines[lines.index("") + 2] == "[00:00:05] Priya: Yes, loud and clear."
    assert [p.text for p in Document(str(word)).paragraphs] == lines


# Names and emails from Microsoft 365


def _invite(folder, *people):
    meeting = json.loads((folder / "meeting.json").read_text(encoding="utf-8"))
    meeting["calendar"] = {"subject": "Budget", "people": [{"name": name, "email": email} for name, email in people]}
    (folder / "meeting.json").write_text(json.dumps(meeting), encoding="utf-8")


def test_naming_a_voice_after_an_invited_person_keeps_their_email(folder, db):
    _invite(folder, ("Priya Shah", "priya.shah@example.org"), ("Tom Reid", "tom@example.org"))
    MeetingTranscript(folder).name_speaker("S2", "priya shah", db)
    assert db.person_with_email("priya.shah@example.org").name == "priya shah"
    MeetingTranscript(folder).name_speaker("S3", "Someone Else", db)
    assert db.person_named("Someone Else").email is None  # not on the invite


def test_a_person_known_under_a_short_name_is_found_by_the_invites_email(folder, db):
    priya = db.get_or_add_person("Priya", "priya.shah@example.org")
    _invite(folder, ("Priya Shah", "priya.shah@example.org"))
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", "Priya Shah", db)
    assert (transcript.speaker("S2")["person_id"], transcript.speaker("S2")["name"]) == (priya.id, "Priya")
    assert [p.name for p in db.people()] == ["Alex", "Priya"]  # no second Priya


def _teams(speaker_id, name, seconds=30.0, share=0.95):
    from app.teams_names import TeamsName

    return TeamsName(speaker_id, name, seconds, share)


def test_teams_names_the_remote_voices_and_their_voiceprints_are_kept(folder, db):
    _invite(folder, ("Priya Shah", "priya.shah@example.org"))
    transcript = MeetingTranscript(folder)
    saved_voices = []
    given = transcript.name_from_teams([_teams("S2", "Priya Shah"), _teams("S3", "Tom Reid")], db, meeting_id=7, saved=saved_voices)
    assert given == ["Priya Shah", "Tom Reid"]
    assert saved_voices == ["Priya Shah"]  # Tom's voice is too short to keep
    saved = _reload(folder)
    priya = saved.speaker("S2")
    assert (priya["name"], priya["auto_named"], priya["named_from"]) == ("Priya Shah", True, "teams")
    assert priya["teams"] == {"name": "Priya Shah", "seconds": 30.0, "share": 0.95}
    assert db.person_with_email("priya.shah@example.org").id == priya["person_id"]
    # Priya's voice is kept; Tom's speaker has one second of sound, too little for a voiceprint.
    assert [(v.name, v.track_type) for v in db.voiceprints()] == [("Priya Shah", "system")]
    assert db.meeting_voices(7) == ["Priya Shah"]


def test_a_name_the_user_gave_is_not_changed_by_teams_and_a_guess_is(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", "Priya", db)  # typed by the user
    guessed = transcript.speaker("S3")
    guessed.update(person_id=db.get_or_add_person("Dana").id, name="Dana", auto_named=True, match={"score": 0.8, "next": 0.2})
    transcript.save()
    transcript = MeetingTranscript(folder)
    assert transcript.name_from_teams([_teams("S2", "Priya Shah"), _teams("S3", "Tom Reid"), _teams("S9", "Nobody")], db) == ["Tom Reid"]
    saved = _reload(folder)
    assert (saved.speaker("S2")["name"], saved.speaker("S2")["auto_named"]) == ("Priya", False)
    assert saved.speaker("S3")["name"] == "Tom Reid" and "match" not in saved.speaker("S3")
    # Confirming the name Teams gave makes it the user's own.
    saved.name_speaker("S3", "Tom Reid", db)
    assert "named_from" not in _reload(folder).speaker("S3") and not _reload(folder).speaker("S3")["auto_named"]


def test_two_voices_that_come_out_as_one_person_are_flagged_not_merged(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", "Priya Shah", db)
    transcript = MeetingTranscript(folder)
    assert transcript.name_from_teams([_teams("S3", "Priya Shah")], db) == ["Priya Shah"]
    saved = _reload(folder)
    assert [s["id"] for s in saved.speakers] == ["S1", "S2", "S3"]
    assert saved.speaker("S2")["flags"] == ["same-person"] and saved.speaker("S3")["flags"] == ["same-person"]
    assert saved.speaker("S1")["flags"] == []


def test_a_teams_name_cannot_plant_a_strangers_voice_under_someone_known(folder, db):
    """A participant sets their own Teams name, so calling themselves "Priya Shah" must not put their voice
    under the Priya the app knows: it would then name them as her in later meetings."""
    priya = db.get_or_add_person("Priya Shah")
    db.save_voiceprint(priya.id, np.full(4, -1, "float32"), "mic")  # Priya's real voice: nothing like S2's
    transcript = MeetingTranscript(folder)
    assert transcript.name_from_teams([_teams("S2", "Priya Shah")], db, meeting_id=7) == ["Priya Shah"]
    assert _reload(folder).speaker("S2")["name"] == "Priya Shah"  # still named, for the user to check
    assert db.meeting_voices(7) == [] and len(db.voiceprints()) == 1  # but the voice is not kept under her
    _reload(folder).name_speaker("S2", "Priya Shah", db, meeting_id=7)  # the user confirms: now it is
    assert db.meeting_voices(7) == ["Priya Shah"]


def test_a_teams_voice_that_sounds_like_the_person_is_kept(folder, db):
    priya = db.get_or_add_person("Priya Shah")
    db.save_voiceprint(priya.id, np.full(4, 0.5, "float32"), "mic")  # close to S2's voice
    MeetingTranscript(folder).name_from_teams([_teams("S2", "Priya Shah")], db, meeting_id=7)
    assert db.meeting_voices(7) == ["Priya Shah"]


def test_a_guests_teams_name_is_given_but_their_voice_is_not_kept(folder, db):
    saved = []
    MeetingTranscript(folder).name_from_teams([_teams("S2", "Priya Shah (Guest)")], db, meeting_id=7, saved=saved)
    assert _reload(folder).speaker("S2")["name"] == "Priya Shah (Guest)" and db.meeting_voices(7) == [] and saved == []


def test_the_teams_note_says_only_what_was_saved():
    from app.teams_names import Result
    from app.ui.teams_naming import message

    found = Result([], True, [])
    assert message(found, ["Priya"], ["Priya"]) == "Named from the Teams transcript: Priya. The voice is saved for later meetings."
    assert message(found, ["Priya", "Tom"], ["Priya", "Tom"]).endswith("Their voices are saved for later meetings.")
    assert message(found, ["Priya", "Tom"], ["Priya"]).endswith(
        "Saved for later meetings: Priya. Confirm the other names to save those voices too."
    )
    guest = message(found, ["Priya (Guest)"], [])
    assert "saved for later" not in guest and guest.endswith("Confirm each name to save the voice for later meetings.")


# Splitting a line and merging two voices


def test_a_line_splits_in_two_at_a_word(folder):
    transcript = MeetingTranscript(folder)
    transcript.split(1, 2)  # "Yes loud | in clear."
    first, second = _reload(folder).turns[1:3]
    assert (first["text"], first["start"], first["end"]) == ("Yes loud", 5, 7)
    assert (second["text"], second["start"], second["end"]) == ("in clear.", 7, 9)
    assert first["speaker"] == second["speaker"] == "S2" and first["track"] == second["track"] == "system"
    assert [w["w"] for w in second["words"]] == ["in", "clear."]
    assert len(_reload(folder).turns) == 5


def test_each_half_keeps_only_its_own_doubts_and_corrections(folder):
    data = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
    turn = data["turns"][1]
    turn["words"][3]["conf"] = 0.3  # "clear." was unsure
    turn["suggested_words"] = [{"wrong": "loud in", "right": "loud and"}, {"wrong": "clear", "right": "clean"}]
    turn["flags"] = ["low-confidence", "suggested-words", "crosstalk"]
    (folder / "transcript.json").write_text(json.dumps(data), encoding="utf-8")

    MeetingTranscript(folder).split(1, 2)
    first, second = _reload(folder).turns[1:3]
    assert first["flags"] == ["crosstalk"] and "suggested_words" not in first  # "loud in" is cut in two
    assert set(second["flags"]) == {"crosstalk", "suggested-words", "low-confidence"}
    assert second["suggested_words"] == [{"wrong": "clear", "right": "clean"}]


def test_a_line_whose_text_was_edited_splits_on_its_words_spread_over_its_time(folder):
    data = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
    data["turns"][2]["text"] = "All good here, thanks."  # words left as they were: three of them
    (folder / "transcript.json").write_text(json.dumps(data), encoding="utf-8")
    MeetingTranscript(folder).split(2, 2)
    first, second = _reload(folder).turns[2:4]
    assert (first["text"], second["text"]) == ("All good", "here, thanks.")
    assert first["end"] == second["start"] == 11.5


def test_a_line_cannot_split_before_its_first_word_or_after_its_last(folder):
    transcript = MeetingTranscript(folder)
    for at in (0, 4, -1):
        with pytest.raises(ValueError):
            transcript.split(1, at)
    assert len(_reload(folder).turns) == 4


def test_merging_two_unnamed_voices_keeps_the_one_with_more_speech(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.merge_speakers("S2", "S3", db)
    reloaded = _reload(folder)
    assert [s["id"] for s in reloaded.speakers] == ["S1", "S2"]  # S2 spoke for 20 s, S3 for 1 s
    assert [t["speaker"] for t in reloaded.turns] == ["S1", "S2", "S2", "S2"]
    assert reloaded.speaker("S2")["voice_seconds"] == 21.0
    assert reloaded.turns[2]["flags"] == [] and "suggested_speaker" not in reloaded.turns[2]  # the doubt was S2 or S3


def test_the_merged_voice_takes_the_chosen_ones_name(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S3", "Priya", db)
    transcript.merge_speakers("S2", "S3", db)  # S2's lines are Priya's; S2 had more speech, so it stays
    reloaded = _reload(folder)
    kept = reloaded.speaker("S2")
    assert [s["id"] for s in reloaded.speakers] == ["S1", "S2"]
    assert (kept["name"], kept["person_id"], kept["auto_named"]) == ("Priya", db.person_named("Priya").id, False)


def test_merging_a_named_voice_into_an_unnamed_one_keeps_the_name(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S3", "Tom", db)
    transcript.merge_speakers("S3", "S2", db)
    kept = _reload(folder).speaker("S2")
    assert kept["name"] == "Tom" and kept["voice_seconds"] == 21.0


def test_a_voice_merged_into_another_person_takes_its_voiceprint_with_it(folder, db):
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S2", "Priya", db)  # 20 s: Priya's voiceprint is kept
    transcript.name_speaker("S3", "Tom", db)
    assert [v.name for v in db.voiceprints()] == ["Priya"]
    transcript.merge_speakers("S2", "S3", db, None)  # it was Tom all along
    assert [v.name for v in db.voiceprints()] == ["Tom"]
    assert _reload(folder).speaker("S2")["name"] == "Tom"


def test_only_two_voices_on_one_track_can_be_merged(folder, db):
    transcript = MeetingTranscript(folder)
    for pair in (("S1", "S2"), ("S2", "S2")):
        with pytest.raises(ValueError):
            transcript.merge_speakers(*pair, db)
    assert len(_reload(folder).speakers) == 3

def test_an_old_copy_is_never_saved_over_a_newer_transcript(folder):
    """The transcript was processed again (or changed elsewhere) after this copy was read: saving the copy
    would bring the old transcript back, so it refuses and leaves the file as it is."""
    from app.store.transcript import StaleTranscriptError

    on_screen = MeetingTranscript(folder)
    on_screen.set_text(0, "Morning, everyone.")  # its own saves go on working
    on_screen.set_text(0, "Morning, everyone!")
    newer = MeetingTranscript(folder)
    newer.set_text(2, "All good here, thank you very much.")
    with pytest.raises(StaleTranscriptError):
        on_screen.set_text(1, "An edit to the old copy.")
    assert _reload(folder).turns[2]["text"] == "All good here, thank you very much."
    assert _reload(folder).turns[1]["text"] == "Yes loud in clear."


def test_a_save_that_cannot_finish_leaves_the_old_file_whole(folder, monkeypatch):
    """Through a second file: if it cannot be put in place (an antivirus program holding the file), the old
    transcript is untouched and no second file is left behind."""
    from app.store import files

    before = (folder / "transcript.json").read_text(encoding="utf-8")
    tries = []

    def held(source, target):
        tries.append(target)
        raise PermissionError(32, "The file is being used by another process")

    monkeypatch.setattr(files.os, "replace", held)
    monkeypatch.setattr(files.time, "sleep", lambda seconds: None)
    with pytest.raises(PermissionError):
        MeetingTranscript(folder).set_text(0, "Morning, everyone.")
    assert len(tries) == 5  # tried a few times first
    assert (folder / "transcript.json").read_text(encoding="utf-8") == before
    assert sorted(path.name for path in folder.iterdir()) == ["embeddings.npz", "meeting.json", "transcript.json"]