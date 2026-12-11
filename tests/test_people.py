import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
import soundfile as sf
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QBoxLayout, QInputDialog, QMessageBox

from app.capture import CaptureError, Device
from app.capture.sample import VoiceSample, write_sample
from app.pipeline import enroll
from app.pipeline.enroll import MIN_SAMPLE_SECONDS, SampleError, sample_print, voiceprint_of
from app.store.db import FROM_FILE, FROM_SAMPLE, Database, SavedVoice
from app.ui import people_view as people_module
from app.ui.people_view import PeopleView, person_label, read_result, voice_label


def _print(*values):
    return np.array(values, dtype="float32")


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
    """Stands in for the voiceprint process: answers at once with `result`."""

    done = Signal(object, float, str)
    result = (_print(1, 0, 0, 0), 12.0, "")
    files: list[tuple[Path, bool]] = []  # each file it was given, and whether it existed then

    def __init__(self, path, parent=None):
        super().__init__(parent)
        _FakeJob.files.append((Path(path), Path(path).is_file()))

    def start(self):
        self.done.emit(*self.result)

    def cancel(self):
        pass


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


def test_the_page_lists_people_and_adds_one(page, db, monkeypatch):
    assert [page._list.item(i).text() for i in range(page._list.count())] == ["Alex (you)\nNo voiceprint yet"]
    assert page.current_person().name == "Alex" and not page._delete_person.isEnabled()  # the owner stays
    assert "No voiceprint yet" in page._voice_status.text() and page._voices.isHidden()

    priya = _add(page, monkeypatch, " Priya ")
    assert priya.name == "Priya" and page._name.text() == "Priya" and page._delete_person.isEnabled()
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


def test_a_voice_sample_becomes_a_voiceprint_and_the_recording_is_not_kept(page, db, monkeypatch, tmp_path):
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
    assert page._voices.count() == 1 and page._voices.item(0).text().startswith("Voice sample recorded here")
    assert page._list.currentItem().text() == "Priya\n1 voiceprint"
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


def test_a_sample_is_not_recorded_over_a_meeting_or_a_broken_microphone(qapp, db, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(people_module, "input_devices", lambda: [Device("Laptop mic", True)])
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text: shown.append(title)))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda parent, title, text: shown.append(text)))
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


def test_names_change_voices_are_deleted_and_people_removed(page, db, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text: shown.append(title)))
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

    assert not page._delete_voice.isEnabled()  # nothing picked yet
    page._voices.setCurrentRow(0)  # the newest: the sample
    page.delete_selected_voice()
    assert [v.track_type for v in db.voiceprints()] == ["system"]
    page.delete_all_voices()
    assert db.voiceprints() == [] and not page._delete_voices.isEnabled()

    page.delete_person()
    assert [p.name for p in db.people()] == ["Alex"] and page.current_person().name == "Alex"
    page.delete_person()  # the owner cannot be deleted
    assert [p.name for p in db.people()] == ["Alex"]


def test_in_a_narrow_window_the_list_sits_above_the_person(page):
    assert page._body.direction() == QBoxLayout.Direction.LeftToRight
    page.resize(480, 700)
    assert page._body.direction() == QBoxLayout.Direction.TopToBottom
    assert page.minimumSizeHint().width() <= 480  # nothing in it forces the window wide


def test_a_persons_email_is_shown_saved_checked_and_cleared(page, db, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text: shown.append((title, text))))
    priya = _add(page, monkeypatch, "Priya")
    assert page._email.text() == ""
    page._email.setText(" Priya.Shah@Example.org ")
    page.save_name()
    assert db.person(priya.id).email == "priya.shah@example.org" and page._email.text() == "priya.shah@example.org"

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
