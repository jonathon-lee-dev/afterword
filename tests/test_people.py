import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
import soundfile as sf
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QBoxLayout, QInputDialog, QLabel, QMessageBox

from app.capture import CaptureError, Device
from app.capture.sample import VoiceSample, louder, write_sample
from app.pipeline import enroll
from app.pipeline.enroll import MIN_SAMPLE_SECONDS, SampleError, sample_print, voiceprint_of
from app.store import voice_clips
from app.store.db import FROM_FILE, FROM_SAMPLE, Database, SavedVoice
from app.store.transcript import MeetingTranscript
from app.ui import people_view as people_module
from app.ui.people_view import PeopleView, kept_caption, last_heard, person_label, read_result, tile_text, voice_label


def _print(*values):
    return np.array(values, dtype="float32")


def _tone(seconds, rate=16_000):
    return (0.3 * np.sin(2 * np.pi * 220 * np.arange(int(seconds * rate)) / rate)).astype("float32")


# The voiceprint step (app/pipeline/enroll.py)


class _FakeEmbedder:
    def __init__(self):
        self.heard = []

    def embed(self, samples):
        self.heard.append(len(samples))
        return _print(1, 0)


def test_a_sample_voiceprint_comes_from_the_speech_only():
    embedder = _FakeEmbedder()
    samples = np.zeros(16_000 * 20, dtype="float32")
    found = sample_print(embedder, samples, [(1.0, 4.0), (6.0, 10.0)])
    assert found.seconds == 7.0 and embedder.heard == [16_000 * 7]  # the pauses are left out


def test_a_sample_with_too_little_speech_is_refused():
    samples = np.zeros(16_000 * 20, dtype="float32")
    with pytest.raises(SampleError, match="Only 2 seconds of speech"):
        sample_print(_FakeEmbedder(), samples, [(1.0, 3.0)])
    with pytest.raises(SampleError, match="Only 0 seconds"):
        sample_print(_FakeEmbedder(), samples, [])
    assert MIN_SAMPLE_SECONDS > 3  # stricter than a meeting's speaker, which has a transcript to check it against


def test_a_file_that_is_not_sound_or_is_silent_is_refused_before_any_model_loads(tmp_path, monkeypatch):
    def no_models(*args):
        raise AssertionError("no model should be loaded")

    monkeypatch.setattr(enroll, "SpeechDetector", no_models)
    monkeypatch.setattr(enroll, "Embedder", no_models)
    notes = tmp_path / "notes.txt"
    notes.write_text("not sound", encoding="utf-8")
    with pytest.raises(SampleError, match="notes.txt could not be read as a sound file"):
        voiceprint_of(notes, tmp_path)
    silent = tmp_path / "silent.flac"
    write_sample(silent, np.zeros(48_000, dtype="float32"), 48_000)
    with pytest.raises(SampleError, match="silent"):
        voiceprint_of(silent, tmp_path)


def test_the_voiceprint_steps_output_is_read_back():
    embedding, seconds, error = read_result('{"stage": "load"}\n{"stage": "done", "seconds": 18.4, "embedding": [0.6, 0.8]}\n')
    assert np.allclose(embedding, [0.6, 0.8]) and embedding.dtype == np.float32 and (seconds, error) == (18.4, "")
    assert read_result('{"stage": "error", "message": "Only 2 seconds of speech were found."}\n')[1:] == (0.0, "Only 2 seconds of speech were found.")
    assert read_result("a warning from a library\n") == (None, 0.0, "")


def test_the_voiceprint_step_writes_the_clip_of_its_speech(tmp_path):
    samples = _tone(20)
    enroll.write_clip(tmp_path / "clip.flac", samples, [(2.0, 6.0), (7.0, 9.0)])
    assert abs(voice_clips.duration((tmp_path / "clip.flac").read_bytes()) - 7.0) < 0.01
    enroll.write_clip(tmp_path / "none.flac", samples, [])
    assert not (tmp_path / "none.flac").exists()


# The clip kept with a voiceprint (app/store/voice_clips.py)


def test_a_clip_is_at_most_eight_seconds_of_16_khz_mono(tmp_path):
    clip = voice_clips.encode(np.stack([_tone(12, 48_000)] * 2, axis=1), 48_000)
    samples, rate = voice_clips.decode(clip)
    assert rate == 16_000 and samples.ndim == 1 and abs(voice_clips.duration(clip) - 8.0) < 0.01
    assert len(clip) < 200_000 and voice_clips.encode(np.zeros(0, "float32"), 16_000) is None
    levels = voice_clips.levels(clip, 20)
    assert len(levels) == 20 and all(0.5 < level <= 1.0 for level in levels)
    assert voice_clips.as_wav(clip)[:4] == b"RIFF"

    track = tmp_path / "system.flac"
    sf.write(track, _tone(20, 48_000), 48_000)
    assert abs(voice_clips.duration(voice_clips.cut(track, 5.0, 30.0)) - 8.0) < 0.01  # never more than eight seconds
    assert abs(voice_clips.duration(voice_clips.cut(track, 5.0, 7.5)) - 2.5) < 0.01
    assert voice_clips.cut(tmp_path / "gone.flac", 0, 8) is None


def test_the_clip_is_the_stretch_with_the_most_speech():
    assert voice_clips.best_stretch([]) is None
    # Two seconds at the start, then a long run of speech: the clip starts where the run does, and ends at its last word.
    assert voice_clips.best_stretch([(0.0, 2.0), (5.0, 9.0), (9.5, 12.0), (20.0, 30.0)]) == (20.0, 28.0)
    assert voice_clips.best_stretch([(1.0, 3.0), (4.0, 6.0)]) == (1.0, 6.0)


def test_naming_a_voice_in_a_meeting_keeps_its_clip(tmp_path):
    db = Database(tmp_path / "data" / "app.db")
    folder = tmp_path / "meeting"
    folder.mkdir()
    sf.write(folder / "system.flac", _tone(30, 48_000), 48_000)
    speaker = {"id": "S1", "track": "system", "person_id": None, "name": None, "clip": {"start": 4.0, "end": 9.0},
               "voice_seconds": 20.0, "flags": []}
    (folder / "transcript.json").write_text(json.dumps({"meta": {}, "speakers": [speaker], "turns": []}), encoding="utf-8")
    np.savez(folder / "embeddings.npz", S1=_print(1, 2, 3, 4))
    transcript = MeetingTranscript(folder)
    transcript.name_speaker("S1", "Priya", db, meeting_id=None)
    (voice,) = db.person_voices(db.person_named("Priya").id)
    assert voice.has_clip and abs(voice_clips.duration(db.voice_clip(voice.id)) - 5.0) < 0.01
    # For one saved before clips were kept, the meeting's speaker is found by the voiceprint itself.
    assert transcript.clip_for_voiceprint(_print(1, 2, 3, 4)) is not None
    assert transcript.clip_for_voiceprint(_print(9, 9, 9, 9)) is None
    db.close()


# Recording a sample (app/capture/sample.py)


class _FakeSource:
    """A microphone that delivers one second of a steady tone, in stereo, when started."""

    device_name, sample_rate = "Laptop mic", 48_000
    level = 0.1

    def __init__(self, device_name=None):
        self.stopped = False

    def start(self, on_audio):
        on_audio(np.full((48_000, 2), self.level, dtype=np.float32))

    def stop(self):
        self.stopped = True


def test_a_voice_sample_is_kept_in_memory_as_mono_and_written_losslessly(tmp_path):
    ticks = iter([10.0, 22.5])
    source = _FakeSource()
    sample = VoiceSample(source, clock=lambda: next(ticks))
    sample.start()
    assert sample.elapsed() == 12.5
    assert round(sample.level_dbfs()) == -20 and sample.level_dbfs() == -120.0  # the loudest since the last look
    samples = sample.stop()
    assert source.stopped and samples.shape == (48_000,) and samples.dtype == np.float32
    write_sample(tmp_path / "sample.flac", samples, sample.sample_rate)
    back, rate = sf.read(tmp_path / "sample.flac", dtype="float32")
    assert rate == 48_000 and np.allclose(back, 0.1, atol=1e-4)


# The People page (app/ui/people_view.py)


class _FakeJob(QObject):
    """Stands in for the voiceprint process: answers at once with `result`, and writes a clip as the real one does."""

    done = Signal(object, float, str)
    result = (_print(1, 0, 0, 0), 12.0, "")
    files: list[tuple[Path, bool]] = []  # each file it was given, and whether it existed then

    def __init__(self, path, parent=None, clip=None):
        super().__init__(parent)
        _FakeJob.files.append((Path(path), Path(path).is_file()))
        self._clip = clip

    def start(self):
        if self._clip is not None and self.result[0] is not None:
            Path(self._clip).write_bytes(voice_clips.encode(_tone(3.0), 16_000))
        self.done.emit(*self.result)

    def cancel(self):
        pass


class _FakePlayer:
    """Stands in for the page's player: remembers what it was asked to play, and stops at once."""

    def __init__(self, page):
        self.page, self.playing, self.played = page, None, []

    def play(self, voice_id, clip):
        self.playing = voice_id
        self.played.append((voice_id, len(clip)))

    def stop(self):
        playing, self.playing = self.playing, None
        if playing is not None:
            self.page._mark_playing(playing, False)


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "data" / "app.db")
    database.set_owner("Alex")
    yield database
    database.close()


@pytest.fixture
def page(qapp, db, tmp_path, monkeypatch):
    monkeypatch.setattr(people_module, "input_devices", lambda: [Device("Laptop mic", True), Device("Table mic", False)])
    monkeypatch.setattr(people_module, "MicSource", _FakeSource)
    monkeypatch.setattr(people_module, "VoiceprintJob", _FakeJob)
    monkeypatch.setattr(people_module, "SAMPLE_MIN_SECONDS", 0.0)  # the tests do not wait
    monkeypatch.setattr(_FakeJob, "result", (_print(1, 0, 0, 0), 12.0, ""))
    monkeypatch.setattr(_FakeJob, "files", [])
    monkeypatch.setattr(_FakeSource, "level", 0.1)
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes))
    view = PeopleView(db, tmp_path / "data")
    view.resize(1000, 700)
    view.show()
    yield view
    view.shut_down()
    view.close()


def _add(page, monkeypatch, name):
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *args, **kwargs: (name, True)))
    page.add_person()
    return page.current_person()


def test_labels_say_who_and_where_a_voice_came_from(db):
    assert person_label(db.owner(), 0) == "Alex (you)\nNo voiceprint yet"
    assert person_label(db.get_or_add_person("Priya"), 2) == "Priya\n2 voiceprints"
    made = "2026-12-09T01:30:00+00:00"
    assert voice_label(SavedVoice(1, FROM_SAMPLE, made, None)).startswith("Voice sample recorded here, ")
    assert voice_label(SavedVoice(2, FROM_FILE, made, None)).startswith("Imported recording, ")
    assert voice_label(SavedVoice(3, "system", made, "2026-12-08T14:00:00+11:00")) == (
        "Named in the meeting on Tue 08 Dec 2026, 14:00 (heard in the computer sound)"
    )
    assert voice_label(SavedVoice(4, "mic", made, None)).startswith("Named in a meeting, ")  # the meeting was deleted


def test_a_voiceprint_tile_says_what_it_is_and_how_long_its_clip_is():
    made = "2026-12-09T01:30:00+00:00"
    assert tile_text(SavedVoice(1, FROM_SAMPLE, made, None), 8.2)[:2] == ("Voice sample", "Recorded here")
    assert tile_text(SavedVoice(1, FROM_SAMPLE, made, None), 8.2)[2].endswith(" · 8 s")
    assert tile_text(SavedVoice(2, FROM_FILE, made, None), None)[2].endswith(" · No clip kept")
    assert tile_text(SavedVoice(3, "system", made, "2026-12-08T14:00:00+11:00"), 6.0) == (
        "Meeting", "Tue 08 Dec 2026, 14:00", "Computer sound · 6 s"
    )
    assert tile_text(SavedVoice(4, "mic", made, None), 6.0)[1] == "A meeting since deleted"
    # Last named in a meeting: the newest meeting's date; samples and recordings do not count.
    assert last_heard([SavedVoice(1, FROM_SAMPLE, made, None)]) == ""
    voices = [SavedVoice(3, "system", made, "2026-12-08T14:00:00+11:00"), SavedVoice(4, "mic", "2026-12-01T01:00:00+00:00", None)]
    assert last_heard(voices) == "08 Dec 2026"
    assert kept_caption([]) == "None yet"
    assert kept_caption(voices) == "2 of the 10 it keeps · last named in a meeting 08 Dec 2026"
    assert kept_caption([SavedVoice(1, FROM_SAMPLE, made, None)]) == "1 of the 10 it keeps"


def test_the_page_lists_people_and_adds_one(page, db, monkeypatch):
    assert [page._list.item(i).text() for i in range(page._list.count())] == ["Alex (you)\nNo voiceprint yet"]
    assert page.current_person().name == "Alex" and not page._delete_person.isEnabled()  # the owner stays
    assert "No voiceprint yet" in page._voice_status.text() and page._voices.isHidden()
    assert page._profile.name.text() == "Alex" and page._profile.you.isVisibleTo(page)
    assert page._profile.status.text() == "Not recognised yet" and page._profile.strip.filled() == 0
    assert page._voices_card.title.text() == "Your voiceprints" and page._sample_card.title.text() == "Teach Afterword your voice"
    assert page._sample_card.subtitle.text().startswith("Read this aloud") and page._delete_voices.text() == "Delete all your voiceprints"
    assert page._faces_card.isHidden()  # nobody else to hear yet

    priya = _add(page, monkeypatch, " Priya ")
    assert priya.name == "Priya" and page._name.text() == "Priya" and page._delete_person.isEnabled()
    assert not page._profile.you.isVisibleTo(page) and page._voices_card.title.text() == "Priya's voiceprints"
    assert page._sample_card.subtitle.text().startswith("Ask them to read") and page._delete_voices.text() == "Delete all their voiceprints"
    assert _add(page, monkeypatch, "priya").id == priya.id and len(db.people()) == 2  # picked, not added twice
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *args, **kwargs: ("Tom", False)))
    page.add_person()
    assert len(db.people()) == 2  # cancelled


def test_with_nobody_known_the_page_says_how_to_start(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(people_module, "input_devices", lambda: [])
    database = Database(tmp_path / "data" / "app.db")
    view = PeopleView(database, tmp_path / "data")
    view.show()
    assert not view._empty.isHidden() and view._details.isHidden() and not view._record.isEnabled()
    database.close()


def test_a_voice_sample_becomes_a_voiceprint_and_only_a_clip_of_the_recording_is_kept(page, db, monkeypatch, tmp_path):
    priya = _add(page, monkeypatch, "Priya")
    page._mic.setCurrentIndex(1)
    page.toggle_sample()
    assert page._record.text() == "Stop" and not page._trace.isHidden()
    assert not page._list.isEnabled() and not page._import.isEnabled()  # nothing else until it is done
    page.toggle_sample()

    ((file, existed),) = _FakeJob.files
    assert existed and file.parent == tmp_path / "data" and not file.exists()  # written for the job, deleted after it
    (saved,) = db.voiceprints()
    assert (saved.person_id, saved.track_type) == (priya.id, FROM_SAMPLE) and np.array_equal(saved.embedding, _print(1, 0, 0, 0))
    assert page._record.text() == "Record a sample" and page._trace.isHidden() and page._list.isEnabled()
    assert page._sample_status.text() == "Saved a voiceprint from 12 seconds of speech."
    assert [tile.title() for tile in page._voice_rows] == ["Recorded here"] and page._voice_rows[0].playable
    assert page._voice_rows[0].accessibleName().startswith("Voice sample recorded here")
    assert abs(voice_clips.duration(db.voice_clip(saved.id)) - 3.0) < 0.01  # the clip the job wrote, kept with it
    assert list((tmp_path / "data").glob("voice-*")) == []  # the sample and the clip file are both gone
    assert page._list.currentItem().text() == "Priya\n1 voiceprint"
    assert page._profile.status.text() == "Recognised by voice" and page._profile.strip.filled() == 1
    assert db.get_setting("sample_device") == "Table mic"  # remembered for the next sample


def test_a_silent_or_short_sample_saves_nothing(page, db, monkeypatch):
    _add(page, monkeypatch, "Priya")
    monkeypatch.setattr(_FakeSource, "level", 0.0)
    page.toggle_sample()
    page.toggle_sample()
    assert "no sound" in page._sample_status.text() and page._sample_status.text().endswith("Nothing was saved.")
    monkeypatch.setattr(_FakeSource, "level", 0.1)
    monkeypatch.setattr(people_module, "SAMPLE_MIN_SECONDS", 8.0)
    page.toggle_sample()
    page.toggle_sample()
    assert page._sample_status.text().startswith("That was too short.")
    assert _FakeJob.files == [] and db.voiceprints() == []


def test_a_quiet_but_clean_sample_is_used_and_only_a_faint_one_refused(page, db, monkeypatch):
    """A Jabra headset at Windows' default level records speech near -45 dBFS: quieter than a meeting's
    check wants, but clean, so it is made louder and used."""
    _add(page, monkeypatch, "Priya")
    monkeypatch.setattr(_FakeSource, "level", 0.0005)  # about -66 dBFS
    page.toggle_sample()
    page.toggle_sample()
    assert page._sample_status.text().startswith("Too quiet.") and _FakeJob.files == []
    monkeypatch.setattr(_FakeSource, "level", 0.005)  # about -46 dBFS
    page.toggle_sample()
    page.toggle_sample()
    assert len(_FakeJob.files) == 1 and len(db.voiceprints()) == 1


def test_a_quiet_sample_is_made_louder_but_never_quieter():
    quiet = np.array([0.0, 0.01, -0.005], dtype=np.float32)
    raised = louder(quiet)
    assert raised.dtype == np.float32 and abs(float(np.abs(raised).max()) - 10 ** (-3 / 20)) < 1e-6
    assert np.allclose(raised / raised[1], quiet / quiet[1])  # the same shape, only louder
    loud = np.array([0.9, -0.95], dtype=np.float32)
    assert louder(loud) is loud
    silent = np.zeros(4, dtype=np.float32)
    assert louder(silent) is silent and len(louder(np.zeros(0, dtype=np.float32))) == 0


def test_a_sample_is_not_recorded_over_a_meeting_or_a_broken_microphone(qapp, db, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(people_module, "input_devices", lambda: [Device("Laptop mic", True)])
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text, *_: shown.append(title)))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda parent, title, text, *_: shown.append(text)))
    busy = {"recording": True}
    view = PeopleView(db, tmp_path / "data", lambda: busy["recording"])
    view.show()
    view.toggle_sample()
    assert shown == ["A meeting is being recorded"] and view._record.text() == "Record a sample"

    def broken(device_name=None):
        raise CaptureError("Could not open the microphone.")

    busy["recording"] = False
    monkeypatch.setattr(people_module, "MicSource", broken)
    view.toggle_sample()
    assert shown[-1] == "Could not open the microphone." and view._record.text() == "Record a sample"


def test_a_recording_can_be_used_and_a_failure_is_reported(page, db, monkeypatch, tmp_path):
    priya = _add(page, monkeypatch, "Priya")
    recording = tmp_path / "priya.wav"
    recording.write_bytes(b"")
    page.import_recording(str(recording))
    assert [(v.person_id, v.track_type) for v in db.voiceprints()] == [(priya.id, FROM_FILE)]
    assert recording.exists()  # the user's own file is only read

    monkeypatch.setattr(_FakeJob, "result", (None, 0.0, "Only 2 seconds of speech were found."))
    page.import_recording(str(recording))
    assert page._sample_status.text() == "Only 2 seconds of speech were found. Nothing was saved."
    assert len(db.voiceprints()) == 1 and page._record.isEnabled()

    monkeypatch.setattr(people_module.QFileDialog, "getOpenFileName", staticmethod(lambda *args, **kwargs: ("", "")))
    page.import_recording()  # the file window was cancelled
    assert len(_FakeJob.files) == 2


def test_a_sample_that_sounds_like_someone_else_says_so(page, db, monkeypatch):
    tom = db.get_or_add_person("Tom")
    db.save_voiceprint(tom.id, _print(1, 0, 0, 0), "system", meeting_id=1)
    _add(page, monkeypatch, "Thomas")
    page.toggle_sample()
    page.toggle_sample()
    assert "It also sounds like Tom." in page._sample_status.text()
    assert len(db.voiceprints()) == 2  # saved all the same: the user decides which to keep


def test_the_edit_button_turns_the_profile_into_the_form(page, db, monkeypatch):
    priya = _add(page, monkeypatch, "Priya")
    card = page._profile
    assert not card.editing and not page._edit.isHidden() and card.name.text() == "Priya"
    page._edit.click()
    assert card.editing and page._edit.isHidden() and page._name.text() == "Priya"
    page._name.setText("Priya Nair")
    card.cancel.click()  # nothing is saved, and the card reads as a profile again
    assert not card.editing and db.person(priya.id).name == "Priya" and page._name.text() == "Priya"

    page._edit.click()
    page._name.setText("Priya Nair")
    page._save_name.click()
    assert db.person(priya.id).name == "Priya Nair" and not card.editing and card.name.text() == "Priya Nair"

    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text, *_: None))
    page._edit.click()
    page._name.setText("Alex")  # already taken: the form stays open to fix it
    page._save_name.click()
    assert card.editing and db.person(priya.id).name == "Priya Nair"
    page.select_person(db.owner().id)
    assert not card.editing  # picking someone else closes it


def test_names_change_voices_are_deleted_and_people_removed(page, db, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text, *_: shown.append(title)))
    priya = _add(page, monkeypatch, "Priya")
    db.save_voiceprint(priya.id, _print(1, 0), "system", meeting_id=1)
    db.save_voiceprint(priya.id, _print(0, 1), FROM_SAMPLE)
    page.refresh()

    page._name.setText("Alex")
    page.save_name()
    assert shown == ["Name already used"] and db.person(priya.id).name == "Priya"
    page._name.setText("Priya Nair")
    page.save_name()
    assert db.person(priya.id).name == "Priya Nair" and page._list.currentItem().text() == "Priya Nair\n2 voiceprints"

    newest = page._voice_rows[0]  # the sample
    assert newest.title() == "Recorded here" and newest.delete_button.isEnabled()
    newest.delete_button.click()
    assert [v.track_type for v in db.voiceprints()] == ["system"]
    page.delete_all_voices()
    assert db.voiceprints() == [] and not page._delete_voices.isEnabled()

    page.delete_person()
    assert [p.name for p in db.people()] == ["Alex"] and page.current_person().name == "Alex"
    page.delete_person()  # the owner cannot be deleted
    assert [p.name for p in db.people()] == ["Alex"]


def test_each_delete_question_has_no_as_its_default(page, db, monkeypatch):
    priya = _add(page, monkeypatch, "Priya")
    db.save_voiceprint(priya.id, _print(1, 0), "system", meeting_id=1)
    page.refresh()
    defaults = []

    def question(parent, title, text, buttons, default):
        defaults.append(default)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    page._voice_rows[0].delete_button.click()
    page.delete_all_voices()
    page.delete_person()
    assert defaults == [QMessageBox.StandardButton.No] * 3
    assert len(db.voiceprints()) == 1 and db.person(priya.id) is not None  # No deletes nothing


def test_while_people_are_shared_each_delete_question_says_it_is_for_every_computer(page, db, monkeypatch):
    from app import library_sync

    priya = _add(page, monkeypatch, "Priya")
    db.save_voiceprint(priya.id, _print(1, 0), "system", meeting_id=1)
    page.refresh()
    texts = []

    def question(parent, title, text, buttons, default):
        texts.append(text)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    page.delete_person()
    db.set_setting(library_sync.ON_SETTING, "1")
    page._voice_rows[0].delete_button.click()
    page.delete_all_voices()
    page.delete_person()
    assert "every computer" not in texts[0]
    assert all("so this happens on every computer that uses it" in text for text in texts[1:]) and len(texts) == 4


def test_a_voiceprint_plays_its_clip_and_stops(page, db, monkeypatch):
    player = _FakePlayer(page)
    monkeypatch.setattr(page, "_player", player)
    priya = _add(page, monkeypatch, "Priya")
    db.save_voiceprint(priya.id, _print(1, 0), FROM_SAMPLE, clip=voice_clips.encode(_tone(2.0), 16_000))
    db.save_voiceprint(priya.id, _print(0, 1), FROM_SAMPLE)  # an old one, saved before clips were kept
    page.refresh()
    old, new = page._voice_rows  # newest first: the old one was saved second here
    assert new.playable and new.play_button.isEnabled() and new.wave._levels
    assert not old.playable and not old.play_button.isEnabled() and "before Afterword kept one" in old.play_button.toolTip()

    new.play_button.click()
    assert player.played == [(new.voice.id, len(db.voice_clip(new.voice.id)))] and new.playing
    assert new.play_button.accessibleName() == "Stop" and new.wave._played == 0.0
    page._played(new.voice.id, 0.5)
    assert new.wave._played == 0.5
    new.play_button.click()  # pressed again: it stops
    assert not new.playing and new.wave._played is None and len(player.played) == 1


def test_the_row_of_faces_plays_each_persons_newest_clip(page, db, monkeypatch):
    player = _FakePlayer(page)
    monkeypatch.setattr(page, "_player", player)
    priya = db.get_or_add_person("Priya")
    db.save_voiceprint(priya.id, _print(1, 0), FROM_SAMPLE, clip=voice_clips.encode(_tone(2.0), 16_000))
    db.save_voiceprint(priya.id, _print(0, 1), "mic", clip=voice_clips.encode(_tone(3.0), 16_000))
    db.get_or_add_person("Tom")
    page.refresh()
    assert [(face.person.name, face.playable) for face in page._faces] == [("Priya", True), ("Alex", False), ("Tom", False)]
    face = page._faces[0]
    face.click()
    newest = db.person_voices(priya.id)[0]
    assert player.played == [(newest.id, len(db.voice_clip(newest.id)))] and face.playing
    face.click()  # pressed again: it stops
    assert not face.playing and player.playing is None
    assert not page._faces[1].isEnabled()  # nothing to play for Alex


def test_everyone_with_an_older_meeting_voiceprint_can_be_heard_from_the_faces(page, db, tmp_path):
    folder = tmp_path / "meeting"
    folder.mkdir()
    sf.write(folder / "mic.flac", _tone(20, 48_000), 48_000)
    speakers = [{"id": sid, "track": "mic", "clip": {"start": start, "end": start + 5}, "voice_seconds": 20.0}
                for sid, start in (("S1", 1.0), ("S2", 9.0))]
    (folder / "transcript.json").write_text(json.dumps({"meta": {}, "speakers": speakers, "turns": []}), encoding="utf-8")
    np.savez(folder / "embeddings.npz", S1=_print(1, 2, 3, 4), S2=_print(5, 6, 7, 8))
    meeting = db.add_meeting(folder, "2026-12-08T14:00:00+11:00", "own-laptop", "done")
    priya, tom = db.get_or_add_person("Priya"), db.get_or_add_person("Tom")
    db.save_voiceprint(priya.id, _print(1, 2, 3, 4), "mic", meeting)  # as an older version saved them: no clips
    db.save_voiceprint(tom.id, _print(5, 6, 7, 8), "mic", meeting)
    page.refresh()  # the owner's profile is the one shown, not Priya's or Tom's
    assert page.current_person().is_owner
    assert {face.person.name: face.playable for face in page._faces} == {"Priya": True, "Tom": True, "Alex": False}
    assert all(voice.has_clip for person in (priya, tom) for voice in db.person_voices(person.id))  # kept for next time


def test_an_older_meeting_voiceprint_gets_its_clip_from_the_meeting(page, db, monkeypatch, tmp_path):
    folder = tmp_path / "meeting"
    folder.mkdir()
    sf.write(folder / "mic.flac", _tone(20, 48_000), 48_000)
    speaker = {"id": "S1", "track": "mic", "clip": {"start": 1.0, "end": 7.0}, "voice_seconds": 20.0}
    (folder / "transcript.json").write_text(json.dumps({"meta": {}, "speakers": [speaker], "turns": []}), encoding="utf-8")
    np.savez(folder / "embeddings.npz", S1=_print(1, 2, 3, 4))
    meeting = db.add_meeting(folder, "2026-12-08T14:00:00+11:00", "own-laptop", "done")
    priya = db.get_or_add_person("Priya")
    db.save_voiceprint(priya.id, _print(1, 2, 3, 4), "mic", meeting)  # as an older version saved it: no clip
    db.save_voiceprint(priya.id, _print(5, 5, 5, 5), "mic", meeting)  # not a speaker of that meeting
    page.refresh(select=priya.id)
    unknown, known = page._voice_rows
    assert known.playable and abs(voice_clips.duration(db.voice_clip(known.voice.id)) - 6.0) < 0.01
    assert db.voice_clip(unknown.voice.id) is None and unknown.voice.id in page._no_clip_found
    assert page._profile.kept.text() == "2 of the 10 it keeps · last named in a meeting 08 Dec 2026"


def test_the_faces_are_laid_out_in_a_row_after_a_refresh_while_the_page_was_hidden(page, db):
    for name in ("Priya", "Tom", "David"):
        db.get_or_add_person(name)
    page.resize(1100, 900)
    page.show()
    page.refresh()
    page.hide()
    page.refresh()  # as when a meeting finishes while another page is open
    page.show()
    QApplication.processEvents()
    spots = {(face.x(), face.y()) for face in page._faces}
    assert len(spots) == len(page._faces) == 4  # each face in its own place, not piled in the corner
    page.hide()


def test_the_list_can_be_searched_by_name_or_email(page, db, monkeypatch):
    _add(page, monkeypatch, "Priya")
    tom = _add(page, monkeypatch, "Tom")
    db.set_email(tom.id, "tom.lee@example.org")
    page.refresh()
    rows = range(page._list.count())
    shown = lambda: [page._list.item(i).data(people_module._NAME_ROLE) for i in rows if not page._list.item(i).isHidden()]  # noqa: E731
    assert shown() == ["Alex", "Priya", "Tom"] and page._known.text() == "3 people"
    page._search.setText("PRI")
    assert shown() == ["Priya"]
    page._search.setText("example.org")
    assert shown() == ["Tom"]
    page._search.clear()
    assert len(shown()) == 3


def test_tiles_sit_up_to_three_a_row(page, db, monkeypatch, qapp):
    priya = _add(page, monkeypatch, "Priya")
    for i in range(4):
        db.save_voiceprint(priya.id, _print(i, 1), FROM_SAMPLE, clip=voice_clips.encode(_tone(1.0), 16_000))
    page.resize(1400, 800)
    page.refresh()
    qapp.processEvents()
    places = [page._tiles.getItemPosition(page._tiles.indexOf(tile))[:2] for tile in page._voice_rows]
    assert places == [(0, 0), (0, 1), (0, 2), (1, 0)]


def test_in_a_narrow_window_the_cards_stack(page):
    page.resize(1200, 700)
    assert page._columns.direction() == QBoxLayout.Direction.LeftToRight
    assert page._side_layout.indexOf(page._manage_card) == 1  # under the profile
    page.resize(760, 700)
    assert page._columns.direction() == QBoxLayout.Direction.TopToBottom
    assert page._side_layout.indexOf(page._manage_card) == -1  # last, after the voices
    assert page._main_layout.indexOf(page._manage_card) == page._main_layout.count() - 2
    page.resize(360, 700)
    assert page.minimumSizeHint().width() <= 360  # nothing in it forces the window wide
    page.resize(1200, 700)
    assert page._side_layout.indexOf(page._manage_card) == 1


def test_the_list_of_people_is_a_panel_for_the_sidebar_never_over_the_page(page):
    # The main window shows it in the sidebar's column; on its own the page keeps it hidden.
    assert page.side_panel.parent() is page and page.side_panel.isHidden()
    assert page._list.parent() is page.side_panel and page._add.parent() is page.side_panel
    assert not any(isinstance(child, QLabel) and child.text() == "People" and child.isVisible() for child in page.findChildren(QLabel))


def _meeting_with(tmp_path, name, speakers, turns, started="2026-12-01T10:00:00", info=None):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "transcript.json").write_text(json.dumps({"speakers": speakers, "turns": turns}), encoding="utf-8")
    (folder / "meeting.json").write_text(json.dumps(info or {}), encoding="utf-8")
    return folder


def test_the_time_a_person_spoke_is_read_from_a_meetings_transcript(tmp_path):
    folder = _meeting_with(
        tmp_path,
        "m",
        [{"id": "S1", "person_id": 1}, {"id": "S2", "person_id": 2}, {"id": "S3", "person_id": None}, {"id": "S4", "person_id": 4}],
        [{"speaker": "S1", "start": 0, "end": 90}, {"speaker": "S2", "start": 90, "end": 95},
         {"speaker": "S1", "start": 95, "end": 125}, {"speaker": "S3", "start": 125, "end": 200}, {"speaker": "S2"}],
    )
    assert people_module.time_spoken(str(folder)) == {1: 120.0, 2: 5.0, 4: 0.0}  # S4 has no lines left, but was named
    assert people_module.time_spoken(str(tmp_path / "gone")) == {}
    (folder / "transcript.json").write_text("not json", encoding="utf-8")
    assert people_module.time_spoken(str(folder)) == {}  # read again once the file changes


def test_a_meeting_in_the_profile_says_when_what_and_how_long_they_spoke(db, tmp_path):
    plain = _meeting_with(tmp_path, "a", [], [])
    named = _meeting_with(tmp_path, "b", [], [], info={"duration": 1500, "calendar": {"subject": "Budget review"}})
    db.add_meeting(plain, "2026-12-01T10:00:00", "board-room", "done")
    db.add_meeting(named, "2025-11-03T09:30:00", "own-laptop", "done")
    plain_meeting, named_meeting = sorted(db.meetings(), key=lambda m: m.folder)
    assert people_module.meeting_row_text(plain_meeting, 130, 2026) == ("Tue 01 Dec, 10:00", "Board room · spoke 2 min")
    assert people_module.meeting_row_text(named_meeting, 20, 2026) == ("Budget review", "Mon 03 Nov 2025, 09:30 · 25 min · spoke under 1 min")
    assert people_module.meeting_row_text(plain_meeting, 0, 2026)[1] == "Board room"


def test_the_profile_lists_the_meetings_the_person_was_in_and_opens_one(page, db, tmp_path, monkeypatch):
    priya = _add(page, monkeypatch, "Priya")
    owner = db.owner()
    folders = []
    for day in range(1, 11):  # ten meetings with Priya, newest first in the list; one without her
        folders.append(_meeting_with(tmp_path, f"m{day}", [{"id": "S1", "person_id": priya.id}], [{"speaker": "S1", "start": 0, "end": 60}]))
        db.add_meeting(folders[-1], f"2026-12-{day:02d}T10:00:00", "board-room", "done")
    db.add_meeting(_meeting_with(tmp_path, "other", [{"id": "S1", "person_id": owner.id}], []), "2026-12-11T10:00:00", "board-room", "done")
    page.refresh(select=priya.id)
    rows = page._meeting_rows
    assert len(rows) == 8 and rows[0].text().startswith("Thu 10 Dec") and rows[0].detail() == "Board room · spoke 1 min"
    assert page._meetings_more.text() == "And 2 earlier meetings: search the Meetings page for them."
    assert page._meetings_card.title.text() == "Meetings they were in"
    opened = []
    page.open_meeting.connect(opened.append)
    rows[0].click()
    assert opened == [str(folders[-1])]

    page.select_person(owner.id)
    assert page._meetings_card.title.text() == "Meetings you were in" and len(page._meeting_rows) == 1
    assert page._meeting_rows[0].detail() == "Board room"  # named, but no lines left: no time to give
    page.refresh(select=db.get_or_add_person("Tom").id)
    assert page.current_person().name == "Tom" and page._meeting_rows == [] and page._meetings_note.text().startswith("None yet")


def test_a_meeting_cannot_be_opened_while_a_voice_sample_is_recorded(page, db, tmp_path, monkeypatch):
    priya = _add(page, monkeypatch, "Priya")
    folder = _meeting_with(tmp_path, "m", [{"id": "S1", "person_id": priya.id}], [])
    db.add_meeting(folder, "2026-12-01T10:00:00", "board-room", "done")
    page.refresh(select=priya.id)
    page.start_sample()
    assert not page._meeting_rows[0].isEnabled()  # it would leave the page with the sample going
    page.stop_sample()
    assert page._meeting_rows[0].isEnabled()


def test_a_persons_email_is_shown_saved_checked_and_cleared(page, db, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text, *_: shown.append((title, text))))
    priya = _add(page, monkeypatch, "Priya")
    assert page._email.text() == "" and page._profile.email.text() == "No work email yet"
    page._email.setText(" Priya.Shah@Example.org ")
    page.save_name()
    assert db.person(priya.id).email == "priya.shah@example.org" and page._email.text() == "priya.shah@example.org"
    assert page._profile.email.text() == "priya.shah@example.org"

    page._email.setText("not an address")
    page.save_name()
    assert shown[-1][0] == "Email" and db.person(priya.id).email == "priya.shah@example.org"

    tom = _add(page, monkeypatch, "Tom")
    page._email.setText("priya.shah@example.org")
    page.save_name()
    assert shown[-1] == ("Email already used", "Priya already has the email priya.shah@example.org. Two people cannot share one.")
    assert db.person(tom.id).email is None

    page.select_person(priya.id)
    page._email.setText("")
    page._name.setText("Priya Shah")  # the name and the email are saved together
    page.save_name()
    assert (db.person(priya.id).name, db.person(priya.id).email) == ("Priya Shah", None)
