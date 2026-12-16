import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
import soundfile as sf
from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QFont, QFontMetricsF
from shiboken6 import isValid
from PySide6.QtWidgets import QApplication, QBoxLayout, QInputDialog, QLabel, QMessageBox, QPushButton, QStyleOptionViewItem, QWidget

from app.capture import Device
from app.main import use_own_icon
from app.pipeline import transcribe as transcribe_module
from app.store.db import Meeting
from app.ui import people_view as people_module
from app.ui import record_view as record_module
from app.ui import theme
from app.ui.main_window import MainWindow, meeting_label
from app.ui.message_box import MessageBox
from app.store.transcript import MeetingTranscript
from app.ui import export_dialog as export_module
from app.ui import main_window as main_module
from app.ui.process_dialog import ProcessDialog, length_text
from app.ui.processing import ProcessingView, describe, estimate_text, pipeline_python, recording_seconds
from app.ui.record_view import parse_names, parse_speaker_count
from app.ui.record_view import live_feed as _real_live_feed
from app.ui import transcript_view as transcript_module
from app.ui import recording_notice
from app.ui import settings_dialog as settings_module
from app.ui.settings_dialog import SettingsDialog
from app.ui import tray as tray_module
from app.ui.tray import IDLE, PROCESSING, RECORDING, Tray
from app.ui.transcript_view import (
    AVATAR_ROLE,
    BADGES_ROLE,
    CHECK,
    SPEAKER,
    STRIPE_ROLE,
    TEXT,
    TIME,
    TRACE_BARS,
    check_badges,
    check_text,
    clip_levels,
    initials,
    turn_html,
)
from app.ui.widgets import FlowLayout, fit_to_screen


class _FakeSource:
    def __init__(self, device_name=None):
        self.device_name, self.sample_rate = device_name or "Default device", 48_000
        self.on_audio = None

    def start(self, on_audio):
        self.on_audio = on_audio
        on_audio(np.full(4800, 0.1, dtype=np.float32))

    def stop(self):
        self.on_audio = None


class _FakeSystem:
    SystemSource = _FakeSource

    @staticmethod
    def output_devices():
        return [Device("Speakers", True), Device("Headset", False)]


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("AFTERWORD_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))  # Settings reads the Startup folder from here
    monkeypatch.setattr(record_module, "input_devices", lambda: [Device("Laptop mic", True), Device("Table mic", False)])
    monkeypatch.setattr(record_module, "system_capture", _FakeSystem)
    monkeypatch.setattr(record_module, "MicSource", _FakeSource)
    monkeypatch.setattr(record_module, "rescan_microphones", lambda: True)  # no real sound system restarted
    monkeypatch.setattr(record_module, "live_standby", lambda db: None)  # no live worker started ahead
    monkeypatch.setattr(record_module, "live_feed", lambda db, folder, mode, engine="parakeet": None)  # no live worker in these tests
    monkeypatch.setattr(people_module, "input_devices", lambda: [Device("Laptop mic", True), Device("Table mic", False)])
    monkeypatch.setattr(people_module, "MicSource", _FakeSource)
    # Any question asking for text (the first-run name, say) is answered with 1.
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *args, **kwargs: ("1", True)))
    main = MainWindow()
    main.db.set_owner("Alex")
    yield main
    # The window is left as it is, on purpose: not closed, not deleted. Every test's window is then still
    # there when Python closes, as the app's own window is, and a fault in how the windows are torn down
    # shows as a crash on closing (scripts/run_tests.py reports it). Closing and deleting each window here
    # was tried on 15 Dec 2026: the file ran in one minute, not ten, and a known crash on closing
    # (FlowLayout.takeAt calling invalidate()) was no longer caught, in 39 runs.
    main.db.close()


def _meeting_folder(tmp_path, owner_id):
    def turn(start, speaker, text, flags=(), suggested=None, track="system", conf=0.9):
        words = [{"w": w, "start": start + i, "end": start + i + 1, "conf": conf} for i, w in enumerate(text.split())]
        row = {"start": start, "end": start + len(words), "speaker": speaker, "track": track, "text": text,
               "flags": list(flags), "words": words}
        if suggested:
            row["suggested_speaker"] = suggested
        return row

    def speaker(sid, track, name=None, person_id=None, auto=False):
        return {"id": sid, "track": track, "person_id": person_id, "name": name, "auto_named": auto,
                "clip": {"start": 0.0, "end": 8.0}, "voice_seconds": 20.0, "flags": []}

    folder = tmp_path / "meeting"
    folder.mkdir()
    transcript = {
        "meta": {"mode": "own-laptop", "low_confidence_below": 0.7},
        "speakers": [speaker("S1", "mic", "Alex", owner_id, auto=True), speaker("S2", "system"), speaker("S3", "system")],
        "turns": [
            turn(0, "S1", "Morning everyone.", track="mic"),
            turn(5, "S2", "Yes loud <and> clear.", flags=["low-confidence"], conf=0.4),
            turn(10, "S2", "All good here.", flags=["speaker-doubt", "crosstalk"], suggested="S3"),
            turn(15, "S3", "Which two?"),
        ],
    }
    (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
    (folder / "meeting.json").write_text(json.dumps({"mode": "own-laptop", "attendee_names": ["Priya", "Tom"]}), encoding="utf-8")
    np.savez(folder / "embeddings.npz", S1=np.full(4, 1, "float32"), S2=np.full(4, 2, "float32"), S3=np.full(4, 3, "float32"))
    return folder


def test_small_parsers():
    assert parse_names(" Priya \n\nTom\n") == ["Priya", "Tom"]
    assert (parse_speaker_count(" 5 "), parse_speaker_count(""), parse_speaker_count("five"), parse_speaker_count("0")) == (5, None, None, None)
    assert describe('{"stage": "diarize", "track": "mic"}') == ("Working out who spoke when (the longest step)", None)
    assert describe('{"stage": "error", "message": "No recording found"}') == (None, "No recording found")
    assert describe("a warning from a library") == (None, None)


def test_pipeline_runs_with_the_console_python_beside_the_windowed_one(tmp_path):
    (tmp_path / "python.exe").write_bytes(b"")
    assert pipeline_python(str(tmp_path / "pythonw.exe")) == str(tmp_path / "python.exe")
    assert pipeline_python(str(tmp_path / "python.exe")) == str(tmp_path / "python.exe")
    assert pipeline_python(str(tmp_path / "elsewhere" / "pythonw.exe")) == str(tmp_path / "elsewhere" / "pythonw.exe")


def test_pipeline_runs_as_afterword_processing_beside_afterword_exe(tmp_path):
    (tmp_path / "python.exe").write_bytes(b"")
    assert pipeline_python(str(tmp_path / "Afterword.exe")) == str(tmp_path / "python.exe")  # not made yet
    (tmp_path / "AfterwordProcessing.exe").write_bytes(b"")
    assert pipeline_python(str(tmp_path / "Afterword.exe")) == str(tmp_path / "AfterwordProcessing.exe")


def test_the_app_shows_its_own_icon_at_every_size_windows_asks_for(qapp):
    use_own_icon(qapp)
    sizes = {size.width() for size in qapp.windowIcon().availableSizes()}
    assert {16, 24, 32, 48, 256} <= sizes


def test_meeting_label_reads_like_a_diary_entry(tmp_path):
    meeting = Meeting(1, str(tmp_path), "2026-12-01T09:30:00+11:00", "board-room", "recorded")
    assert meeting_label(meeting) == "Tue 01 Dec 2026, 09:30\nBoard room · not processed yet"


def test_doubtful_words_are_highlighted_and_text_is_escaped():
    turn = {"text": "Yes <and> clear.", "flags": ["low-confidence"],
            "words": [{"w": "Yes", "conf": 0.9}, {"w": "<and>", "conf": 0.4}, {"w": "clear.", "conf": None}]}
    assert turn_html(turn, 0.7, "#ffee99") == 'Yes <span style="background-color:#ffee99">&lt;and&gt;</span> clear.'
    assert check_text({"flags": ["speaker-doubt", "crosstalk"], "suggested_speaker": "S3"}, {"S3": "Tom"}) == "Sounds like Tom?\nTalked over"
    assert check_badges({"flags": ["low-confidence", "speaker-doubt"]}, {}) == [("Speaker unsure", "doubt_ink"), ("Unsure words", "unsure_ink")]


def test_record_view_lists_devices_and_remembers_the_microphone_per_mode(window):
    view = window.record_view
    assert [view._mic.itemText(i) for i in range(view._mic.count())] == ["Laptop mic (default)", "Table mic"]
    assert view._output.currentData() == "Speakers"
    window.db.set_setting("mic_device.board-room", "Table mic")
    view._modes["board-room"].setChecked(True)
    assert view._mic.currentData() == "Table mic"
    view._modes["own-laptop"].setChecked(True)
    assert view._mic.currentData() == "Laptop mic"


def test_record_starts_at_once_without_a_question_or_a_note(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    asked = []
    monkeypatch.setattr(MessageBox, "exec", lambda box: asked.append(box.text()))
    window.record_view.start()
    assert window.record_view.is_recording and asked == []
    assert recording_notice._notice is None  # the user pressed Record, so there is nothing to say
    window.record_view.stop()


def test_record_then_stop_writes_the_meeting_folder_and_starts_processing(window, monkeypatch):
    processed, asked = [], []
    monkeypatch.setattr(window, "process", processed.append)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: asked.append(a) or ("1", True)))
    view = window.record_view
    view._names.setPlainText("Priya\nTom")

    view.start()
    assert view.is_recording and view._button.text() == "Stop"
    assert [m.status for m in window.db.meetings()] == ["recording"]
    view.stop()

    (folder,) = processed
    assert folder == window.db.meetings()[0].folder
    meeting = json.loads(Path(folder, "meeting.json").read_text(encoding="utf-8"))
    assert meeting["mode"] == "own-laptop"
    assert meeting["speaker_count"] is None and asked == []  # nothing is asked on Stop
    assert meeting["attendee_names"] == ["Priya", "Tom"]
    assert meeting["owner"] == "Alex"
    assert meeting["devices"] == {"mic": "Laptop mic", "system": "Speakers"}
    assert meeting["duration"] is not None
    assert meeting["uid"] == window.db.meetings()[0].uid and meeting["uid"].startswith("m_")  # one permanent id, in both
    assert sf.info(os.path.join(folder, "mic.flac")).duration == pytest.approx(sf.info(os.path.join(folder, "system.flac")).duration, abs=0.05)
    assert [m.status for m in window.db.meetings()] == ["recorded"]
    assert not view.is_recording and view._button.text() == "Record"


def test_stop_asks_nothing_even_in_the_board_room_with_no_names(window, monkeypatch):
    asked, processed = [], []
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: asked.append(a) or ("1", True)))
    monkeypatch.setattr(window, "process", processed.append)
    view = window.record_view
    view._modes["board-room"].setChecked(True)
    view._names.setPlainText("")
    view.start()
    view.stop()
    assert asked == []
    meeting = json.loads(Path(processed[0], "meeting.json").read_text(encoding="utf-8"))
    assert meeting["mode"] == "board-room" and meeting["speaker_count"] is None


def _watch(window, monkeypatch):
    """Meeting detection driven by hand: set `teams["in_meeting"]`, then call the returned `poll`."""
    state = {"in_meeting": False}
    window.watch_meetings(lambda: state["in_meeting"])
    window._meeting_timer.stop()
    monkeypatch.setattr(window, "_bring_forward", lambda: None)

    def poll(times=60):  # more readings than a change needs to count (an end needs 50: five seconds)
        for _ in range(times):
            window._poll_meeting()

    return state, poll


def test_a_teams_meeting_is_recorded_without_a_question_and_stopped_when_it_ends(window, monkeypatch):
    processed, asked, forward = [], [], []
    monkeypatch.setattr(window, "process", processed.append)
    monkeypatch.setattr(MessageBox, "exec", lambda box: asked.append(box.text()))
    teams, poll = _watch(window, monkeypatch)
    monkeypatch.setattr(window, "_bring_forward", lambda: forward.append(1))

    poll()
    assert not window.record_view.is_recording  # no meeting, nothing recorded

    teams["in_meeting"] = True
    poll()
    assert window.record_view.is_recording and window.record_view.detected
    assert asked == [] and forward == []  # no question, and Teams keeps the focus
    notice = recording_notice._notice
    assert notice is not None and notice.isVisible()  # a note says it has started

    teams["in_meeting"] = False
    poll()
    assert not window.record_view.is_recording and recording_notice._notice is None
    assert processed == [window.db.meetings()[0].folder]
    assert asked == []


def test_a_meeting_stopped_from_the_note_is_not_recorded_again(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    teams, poll = _watch(window, monkeypatch)
    teams["in_meeting"] = True
    poll()
    recording_notice._notice.stop_button.click()  # the note's Stop stops the recording
    assert not window.record_view.is_recording and recording_notice._notice is None
    poll(80)  # the same meeting carries on
    assert not window.record_view.is_recording and len(window.db.meetings()) == 1


def test_a_recording_started_by_hand_is_not_stopped_when_a_meeting_ends(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    teams, poll = _watch(window, monkeypatch)
    window.record_view.start()
    teams["in_meeting"] = True
    poll()
    teams["in_meeting"] = False
    poll()
    assert window.record_view.is_recording and not window.record_view.detected
    window.record_view.stop()


def test_meeting_detection_can_be_switched_off_in_settings(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    dialog = SettingsDialog(window.db)
    assert dialog._detect.isChecked()  # on unless switched off
    dialog._detect.setChecked(False)
    dialog.accept()
    teams, poll = _watch(window, monkeypatch)
    teams["in_meeting"] = True
    poll()
    assert not window.record_view.is_recording

    # Switched back on while the meeting is still running, the meeting is recorded.
    window.db.set_setting("detect_teams", "1")
    poll()
    assert window.record_view.is_recording and window.record_view.detected
    window.record_view.stop()


def test_processing_during_the_meeting_can_be_switched_off_in_settings(window, monkeypatch, tmp_path):
    monkeypatch.setattr(record_module, "models_ready", lambda: True)
    assert _real_live_feed(window.db, tmp_path, "own-laptop") is not None  # on unless switched off
    dialog = SettingsDialog(window.db)
    assert dialog._live.isChecked()
    dialog._live.setChecked(False)
    dialog.accept()
    assert _real_live_feed(window.db, tmp_path, "own-laptop") is None

    # Switched on, but the speech model is not installed: recording goes ahead without it.
    window.db.set_setting("live_processing", "1")
    monkeypatch.setattr(record_module, "models_ready", lambda: False)
    assert _real_live_feed(window.db, tmp_path, "own-laptop") is None


def test_the_speaker_model_and_the_faster_voiceprint_check_are_chosen_in_settings(window, monkeypatch, tmp_path):
    monkeypatch.setattr(record_module, "models_ready", lambda: True)
    dialog = SettingsDialog(window.db)
    assert dialog._nemotron.isChecked() and dialog._fast_prints.isChecked()  # both on unless switched off
    dialog.accept()
    assert _real_live_feed(window.db, tmp_path, "board-room")._command({"mic": 48_000})[-2:] == ["--diarizer", "auto"]

    dialog = SettingsDialog(window.db)
    dialog._nemotron.setChecked(False)
    dialog._fast_prints.setChecked(False)
    dialog.accept()
    assert window.db.get_setting("speaker_separation") == "pyannote"
    assert window.db.get_setting("fast_voiceprints") == "0"
    # The worker started with the next recording is told both.
    command = _real_live_feed(window.db, tmp_path, "board-room")._command({"mic": 48_000})
    assert command[-3:] == ["--diarizer", "pyannote", "--no-voiceprints"]

    again = SettingsDialog(window.db)
    assert not again._nemotron.isChecked() and not again._fast_prints.isChecked()


class _Live:
    """Stands in for the live worker's feed (LiveFeed)."""

    def __init__(self, folder=None, finishes=True):
        self.events, self.blocks, self.finishes, self.running = [], 0, finishes, True
        self.log_path = Path(folder) / "worker.log" if folder else None

    def start(self, rates):
        self.events.append(("start", rates))
        return True

    def tap(self, track):
        return lambda frames: setattr(self, "blocks", self.blocks + 1)

    def recording_stopped(self):
        self.events.append("stopped")

    def finish(self, db_path):
        self.events.append(("finish", db_path))
        return self.finishes

    def close(self):
        self.events.append("close")

    def wait(self):
        self.events.append("wait")

    def kill(self):
        self.events.append("kill")
        self.running = False

    def says(self, *lines):
        with open(self.log_path, "a", encoding="utf-8") as log:
            log.writelines(line + "\n" for line in lines)


def test_recording_hands_its_sound_to_the_live_worker_and_lets_it_go_when_the_meeting_must_wait(window, monkeypatch):
    made = []
    monkeypatch.setattr(
        record_module, "live_feed", lambda db, folder, mode, engine: made.append((_Live(), mode, engine)) or made[-1][0]
    )
    monkeypatch.setattr(window, "process", lambda folder: None)  # as when another meeting is being processed
    window.record_view.start()
    window.record_view.stop()

    (live, mode, engine), = made
    assert (mode, engine) == ("own-laptop", "parakeet")
    assert live.events == [("start", {"mic": 48_000, "system": 48_000}), "stopped", "close", "wait"]
    assert live.blocks >= 2  # each fake device delivers one block when it starts
    assert window.record_view.take_worker(window.record_view._folder) is None


def test_the_live_worker_is_handed_on_to_finish_the_meeting_it_recorded(window, monkeypatch):
    made, started = [], []
    monkeypatch.setattr(record_module, "live_feed", lambda db, folder, mode, engine: made.append(_Live()) or made[-1])
    monkeypatch.setattr(window.processing_view, "start", lambda *given, **options: started.append(given))
    window.record_view.start()
    folder = str(window.record_view._folder)
    window.record_view.stop()

    (live,) = made
    ((processed, db_path, _, worker),) = started
    assert processed == folder and worker is live
    assert live.events[1:] == ["stopped"]  # not closed: it is the processing panel's now
    assert window.record_view.take_worker(folder) is None  # and it is handed on once


class _Standby:
    """Stands in for a live worker started ahead of the recording (live_feed.Standby)."""

    def __init__(self):
        self.started = self.closed = 0
        self.usable = False

    def start(self):
        self.started += 1
        self.usable = True
        return True

    def close(self):
        self.closed += 1
        self.usable = False


def _standbys(monkeypatch):
    made = []
    monkeypatch.setattr(record_module, "live_standby", lambda db: made.append(_Standby()) or made[-1])
    return made


def test_showing_the_record_page_starts_a_live_worker_ahead_and_the_recording_takes_it(window, monkeypatch):
    from app.capture.live_feed import LiveFeed

    standbys = _standbys(monkeypatch)
    given = []

    class Feed(LiveFeed):
        def start(self, rates):
            given.append(self._standby)
            return False  # no worker after all: the recording goes ahead without live notes

    monkeypatch.setattr(record_module, "live_feed", lambda db, folder, mode, engine: Feed(folder, mode))
    monkeypatch.setattr(window, "process", lambda folder: None)
    window.show()
    window.show_record()
    QApplication.processEvents()
    assert len(standbys) == 1 and standbys[0].started == 1
    window.record_view.prepare_live()  # shown again, or Teams' join screen: the one waiting is kept
    assert len(standbys) == 1

    window.record_view.start()
    assert given == [standbys[0]] and standbys[0].closed == 0  # handed to the recording's feed, not let go
    window.record_view.prepare_live()
    assert len(standbys) == 1  # not while recording
    window.record_view.stop()
    window.hide()


def test_a_live_worker_waiting_is_let_go_when_the_recording_gets_none_or_the_app_quits(window, monkeypatch):
    standbys = _standbys(monkeypatch)
    monkeypatch.setattr(window, "process", lambda folder: None)  # live_feed gives None in these tests
    view = window.record_view
    view.prepare_live()
    view.start()
    view.stop()
    assert standbys[0].closed == 1

    view.prepare_live()
    standbys[1].usable = False  # it went by itself: a new one is started
    view.prepare_live()
    assert standbys[1].closed == 1 and standbys[2].started == 1
    window.shut_down()
    assert standbys[2].closed == 1


def test_teams_join_screen_starts_a_live_worker_ahead_of_the_meeting(window, monkeypatch):
    standbys = _standbys(monkeypatch)
    teams, poll = _watch(window, monkeypatch)
    joining = {"now": False}
    window._about_to_join = lambda: joining["now"]

    poll(30)
    assert standbys == []
    joining["now"] = True
    poll(30)
    assert len(standbys) == 1 and standbys[0].started == 1

    window._about_to_join = lambda: 1 / 0  # a failed look costs only the head start
    standbys[0].usable = False
    poll(30)
    assert len(standbys) == 1


def test_live_notes_show_the_workers_draft_while_recording(window, monkeypatch):
    from app.pipeline import pieces
    from app.pipeline.types import Turn, Word

    made = []
    monkeypatch.setattr(record_module, "live_feed", lambda db, folder, mode, engine: made.append(_Live()) or made[-1])
    monkeypatch.setattr(window, "process", lambda folder: None)
    view = window.record_view
    view.start()
    assert not view._notes_box.isHidden() and view.notes.toPlainText() == ""
    assert view._notes_state.text() == record_module._NOTES_WAITING
    view._refresh_notes()  # no draft yet
    assert view._notes_state.text() == record_module._NOTES_WAITING
    assert view._notes_busy(59.0) is None  # the models are still loading, maybe
    assert view._notes_busy(61.0) == record_module._NOTES_BUSY_NONE_YET  # a minute and still nothing

    pieces.save_draft(view._folder, [
        Turn(5.0, 7.0, "SPEAKER_02", "system", [Word("Morning", 5.0, 6.0), Word("all.", 6.0, 7.0)]),
        Turn(3.0, 4.0, "OWNER", "mic", [Word("Hello.", 3.0, 4.0)]),
    ])  # fmt: skip
    monkeypatch.setattr(view._recorder, "elapsed", lambda: 47.0)
    view._refresh_notes()
    owner = window.db.owner()
    me = owner.name if owner else "You"
    assert view.notes.toPlainText().split("\n\n") == [f"0:03  {me}: Hello.", "0:05  Speaker 1: Morning all."]
    assert view._notes_state.text().startswith("A draft, up to 0:07: about 40 s behind.")

    # The notes are written again only from the first character that differs: new words at the end, or a
    # change a little further back, such as a speaker's number or a full stop the last words gained.
    view.notes.setFocus()
    cursor = view.notes.textCursor()
    cursor.setPosition(2)
    view.notes.setTextCursor(cursor)  # the reader's place in the notes
    morning = [Word("Morning", 5.0, 6.0), Word("all.", 6.0, 7.0)]
    hello = Turn(3.0, 4.0, "OWNER", "mic", [Word("Hello.", 3.0, 4.0)])
    pieces.save_draft(view._folder, [hello, Turn(5.0, 7.5, "SPEAKER_02", "system", [*morning, Word("So", 7.2, 7.5)])])
    view._refresh_notes()
    assert view.notes.toPlainText().split("\n\n") == [f"0:03  {me}: Hello.", "0:05  Speaker 1: Morning all. So"]
    assert view.notes.textCursor().position() == 2  # adding words left the reader's place alone
    pieces.save_draft(view._folder, [hello, Turn(5.0, 7.5, "", "system", [*morning, Word("So", 7.2, 7.5)])])
    view._refresh_notes()
    assert view.notes.toPlainText().split("\n\n") == [f"0:03  {me}: Hello.", "0:05  Speaker ?: Morning all. So"]
    assert view.notes.textCursor().position() == 2  # and so did a change further on than their place
    assert [record_module.same_start(a, b) for a, b in (("", "x"), ("abc", "abd"), ("ab", "abc"), ("abc", "abc"))] == [
        0, 2, 2, 3,
    ]  # fmt: skip

    # A busy computer holds the worker back: the draft says how far the notes have got, and the note says so.
    pieces.save_draft(view._folder, [hello], heard=20.0)
    monkeypatch.setattr(view._recorder, "elapsed", lambda: 39.0)
    view._refresh_notes()
    assert view._notes_state.text().startswith("A draft, up to 0:04")  # 19 s late: nothing said yet
    monkeypatch.setattr(view._recorder, "elapsed", lambda: 70.0)
    view._refresh_notes()
    assert view._notes_state.text() == record_module._NOTES_BUSY.format(behind="about 50 s")

    made[0].running = False  # the worker gave up: too far behind
    view._refresh_notes()
    assert view._notes_state.text() == record_module._NOTES_STOPPED

    view.stop()
    assert view._notes_box.isHidden() and view.notes.toPlainText() == ""


def test_there_are_no_live_notes_without_a_live_worker(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    window.record_view.start()  # the fixture gives no live worker
    assert window.record_view._notes_box.isHidden()
    window.record_view.stop()


def test_how_far_behind_the_live_notes_are_reads_like_speech():
    assert [record_module.behind_text(s) for s in (3, 12, 47, 56, 100, 400)] == [
        "a few seconds", "about 10 s", "about 50 s", "about 1 min", "about 2 min", "about 7 min",
    ]  # fmt: skip


def test_the_steps_of_processing_follow_the_pipelines_reports():
    from app.ui.processing import Steps

    now = [100.0]
    steps = Steps(clock=lambda: now[0])
    assert [steps.state(i) for i in range(5)] == ["to do"] * 5
    steps.take({"stage": "load", "track": "mic"})
    now[0] += 4
    steps.take({"stage": "voiceprints", "status": "loading model"})  # one person on each track: nobody to separate
    assert [steps.state(i) for i in range(5)] == ["done", "skipped", "now", "to do", "to do"]
    assert steps.seconds(0) == 4 and steps.seconds(1) is None
    steps.take({"stage": "voiceprints", "track": "system"})
    assert steps.fraction() is None  # no count yet: the bar slides
    steps.take({"stage": "voiceprints", "track": "system", "done": 30, "of": 120})
    assert steps.fraction() == 0.25 and steps.count == ("system", 30, 120)
    now[0] += 6
    assert steps.seconds(2) == 6
    steps.take({"stage": "transcribe", "track": "mic"})
    assert steps.count is None and steps.seconds(2) == 6
    steps.take({"stage": "transcribe", "track": "mic", "done": 10, "of": 10})
    steps.take({"stage": "transcribe", "track": "system"})
    assert steps.count is None  # the next track's count starts again
    steps.take({"stage": "load"})  # an earlier stage changes nothing
    assert steps.state(3) == "now"
    steps.take({"stage": "bleed"})
    steps.take({"stage": "merge"})
    assert steps.state(4) == "now"
    steps.take({"stage": "done", "transcript": "transcript.json"})
    assert [steps.state(i) for i in range(5)] == ["done", "skipped", "done", "done", "done"]
    steps.reset()
    assert [steps.state(i) for i in range(5)] == ["to do"] * 5


def test_the_processing_panel_starts_its_steps_again_for_each_meeting(panel, tmp_path, monkeypatch):
    monkeypatch.setattr(panel, "_start_process", lambda: None)
    folder = tmp_path / "meeting"
    folder.mkdir()
    panel.start(str(folder), tmp_path / "db.sqlite")
    panel._take(b'{"stage": "diarize", "track": "system"}\n{"stage": "voiceprints", "track": "sys')
    assert panel.steps.state(1) == "now"  # the half line waits for the rest
    panel._take(b'tem"}\n')
    assert panel.steps.state(1) == "done" and panel.steps.state(2) == "now"
    panel.start(str(folder), tmp_path / "db.sqlite")
    assert panel.steps.state(1) == "to do"


@pytest.fixture
def panel(qapp):
    """A processing panel of its own, and what it reports when a meeting is finished."""
    view = ProcessingView()
    view.results = []
    view.finished.connect(lambda *result: view.results.append(result))
    yield view
    view._timer.stop()
    view._worker_timer.stop()
    view.deleteLater()


def test_the_processing_panel_follows_a_live_worker_that_finishes_the_meeting(panel, tmp_path, monkeypatch):
    monkeypatch.setattr(panel, "_start_process", lambda: pytest.fail("a second program was started"))
    results = panel.results
    live = _Live(tmp_path)
    live.says('{"stage": "saved"}', '{"stage": "error", "message": "from during the meeting"}')

    panel.start(str(tmp_path), tmp_path / "app.db", "Board meeting", live)
    assert panel.is_running and live.events == [("finish", tmp_path / "app.db")]
    panel._poll_worker()
    assert panel.stage == "Starting…" and not results  # what it said during the meeting is not progress

    live.says('{"stage": "stopped"}', '{"stage": "diarize", "track": "mic"}', "a warning from a library")
    panel._poll_worker()
    assert panel.stage == "Working out who spoke when (the longest step)…"
    with open(live.log_path, "a", encoding="utf-8") as log:
        log.write('{"stage": "transcr')  # a line caught half written
    panel._poll_worker()
    live.says('ibe", "track": "mic"}')
    panel._poll_worker()
    assert panel.stage == "Turning speech into text…" and not results

    live.says('{"stage": "done", "transcript": "transcript.json"}')
    panel._poll_worker()
    assert results == [(str(tmp_path), True, "")]
    assert not panel.is_running and not panel.isVisible()
    assert "kill" not in live.events  # it exits by itself


def test_the_processing_panel_reports_what_a_live_worker_could_not_do(panel, tmp_path):
    live, results = _Live(tmp_path), panel.results
    live.says('{"stage": "ready"}')
    panel.start(str(tmp_path), tmp_path / "app.db", "", live)
    live.says('{"stage": "load", "track": "mic"}', '{"stage": "error", "message": "No recording found"}')
    panel._poll_worker()
    assert results == [(str(tmp_path), False, "No recording found")] and not panel.is_running


def test_the_pipeline_takes_over_when_the_live_worker_is_not_there_or_goes_part_way(panel, tmp_path, monkeypatch):
    started, results = [], panel.results
    monkeypatch.setattr(panel, "_start_process", lambda: started.append(list(live.events)))

    # Not there to ask: it is let go, and waited for, before the pipeline starts.
    live = _Live(tmp_path, finishes=False)
    panel.start(str(tmp_path), tmp_path / "app.db", "", live)
    assert started == [[("finish", tmp_path / "app.db"), "close", "wait"]]
    assert panel._worker is None

    # Asked, and then gone without saying it was done.
    live = _Live(tmp_path)
    panel.start(str(tmp_path), tmp_path / "app.db", "", live)
    live.says('{"stage": "diarize", "track": "mic"}')
    panel._poll_worker()
    assert len(started) == 1 and panel.is_running
    live.running = False
    panel._poll_worker()
    assert len(started) == 2 and panel._worker is None and not results


def test_quitting_stops_a_live_worker_that_is_finishing_a_meeting(panel, tmp_path):
    live, results = _Live(tmp_path), panel.results
    live.says('{"stage": "ready"}')
    panel.start(str(tmp_path), tmp_path / "app.db", "", live)
    panel.cancel()
    assert live.events[-1] == "kill" and not panel.is_running and not results


def test_the_smaller_speech_model_is_chosen_in_settings_and_kept_with_each_meeting(window, monkeypatch):
    made = []
    monkeypatch.setattr(record_module, "live_feed", lambda db, folder, mode, engine: made.append(engine))
    monkeypatch.setattr(window, "process", lambda folder: None)
    dialog = SettingsDialog(window.db)
    assert not dialog._int8.isChecked()
    dialog._int8.setChecked(True)
    dialog.accept()
    assert window.db.get_setting("speech_engine") == "parakeet-int8"

    # Used when installed; the full model otherwise, so recording never fails for want of it.
    for installed, expected in ((True, "parakeet-int8"), (False, "parakeet")):
        monkeypatch.setattr(transcribe_module, "int8_installed", lambda models_dir, installed=installed: installed)
        window.record_view.start()
        folder = window.record_view._folder
        window.record_view.stop()
        assert made[-1] == expected
        assert json.loads((folder / "meeting.json").read_text(encoding="utf-8"))["speech_engine"] == expected


def test_the_calendar_fills_in_the_attendees_and_tells_the_worker_about_a_one_to_one_call(window, monkeypatch):
    from datetime import datetime, timezone

    from app.graph_calendar import CalendarMeeting, Invitee
    from app.pipeline import pieces

    meeting = CalendarMeeting(
        "Budget catch-up",
        datetime(2026, 12, 10, 1, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 10, 1, 30, tzinfo=timezone.utc),
        True,
        [Invitee("Me", "me@example.org", organizer=True), Invitee("Sam Wu", "sam@example.org")],
    )

    class Calendar:
        def meeting_now(self, online=None):
            assert online is True  # a Teams call: an online meeting is looked for
            return meeting

        def account(self):
            return "me@example.org"

    monkeypatch.setattr(record_module, "calendar_lookup", lambda db: Calendar)
    monkeypatch.setattr(window, "process", lambda folder: None)
    view = window.record_view
    view.start()
    folder = view._folder
    assert pieces.load_hints(folder) == []  # no names yet: the call track may hold several people
    view._calendar_worker.wait(5000)
    QApplication.processEvents()
    assert view._names.toPlainText() == "Sam Wu"
    assert pieces.load_hints(folder) == ["system"]  # one other person: no speaker separation needed
    view._tick()  # the status is rewritten ten times a second: where the names came from stays in it
    assert view._status.text() == "Attendees from the calendar: Budget catch-up."
    view.stop()
    saved = json.loads((folder / "meeting.json").read_text(encoding="utf-8"))
    assert saved["attendee_names"] == ["Sam Wu"]
    assert saved["calendar"]["subject"] == "Budget catch-up" and saved["calendar"]["invitees"] == ["Sam Wu"]


def test_names_typed_before_recording_win_over_the_calendar_and_a_failed_lookup_is_only_mentioned(window, monkeypatch):
    from app.graph_calendar import CalendarError

    def failing():
        raise CalendarError("Could not reach Microsoft 365.")

    monkeypatch.setattr(record_module, "calendar_lookup", lambda db: failing)
    monkeypatch.setattr(window, "process", lambda folder: None)
    view = window.record_view
    view._names.setPlainText("Ana\nBo")
    view.start()
    view._calendar_worker.wait(5000)
    QApplication.processEvents()
    assert view._names.toPlainText() == "Ana\nBo"
    assert "Could not reach Microsoft 365." in view._status.text()
    view._tick()  # the next rewrite of the status once wiped this, a tenth of a second after it appeared
    assert view._status.text() == "Calendar: Could not reach Microsoft 365."
    assert view.is_recording
    view.stop()
    assert view._status.text() == "Ready."


def test_signing_in_to_microsoft_365_from_settings(window, monkeypatch):
    signed = []

    class Calendar:
        def sign_in(self):
            return "me@example.org"

    monkeypatch.setattr(
        settings_module, "open_calendar", lambda client_id, tenant, transcripts=False: signed.append((client_id, tenant)) or Calendar()
    )
    dialog = SettingsDialog(window.db)
    assert dialog._calendar_status.text() == "Not signed in." and not dialog._sign_out.isEnabled()
    dialog._start_sign_in()
    assert "application ID" in dialog._calendar_status.text()  # nothing to sign in with yet
    dialog._client_id.setText("0000-app-id")
    dialog._start_sign_in()
    dialog._sign_in_worker.wait(5000)
    QApplication.processEvents()
    assert signed == [("0000-app-id", "organizations")]
    assert dialog._calendar_status.text() == "Signed in as me@example.org. Click Save to keep it."
    assert window.db.get_setting("graph_client_id", "") == ""  # nothing is kept until Save
    dialog.accept()
    assert window.db.get_setting("graph_account") == "me@example.org"
    assert window.db.get_setting("graph_client_id") == "0000-app-id"
    dialog = SettingsDialog(window.db)
    assert dialog._calendar_status.text() == "Signed in as me@example.org."
    monkeypatch.setattr(settings_module.QMessageBox, "question", staticmethod(lambda *a: QMessageBox.StandardButton.No))
    dialog._do_sign_out()
    assert window.db.get_setting("graph_account") == "me@example.org"  # No: still signed in
    monkeypatch.setattr(settings_module.QMessageBox, "question", staticmethod(lambda *a: QMessageBox.StandardButton.Yes))
    dialog._do_sign_out()
    assert dialog._calendar_status.text() == "Not signed in."
    assert window.db.get_setting("graph_account") == ""


@pytest.fixture
def tray(window, monkeypatch):
    """The window with its icon in the notification area. `tray.notes` collects the notifications' titles."""
    icon = Tray(window)
    icon.notes = []
    monkeypatch.setattr(icon, "notify", lambda title, text: icon.notes.append(title))
    monkeypatch.setattr(window, "process", lambda folder: window.refresh_meetings())  # as processing does, without the models
    window.use_tray(icon)
    yield icon
    icon.hide()


def test_the_icon_is_put_by_the_clock_once_windows_has_a_record_of_it(window, monkeypatch):
    from app.ui import tray as tray_module

    answers = [None, None, True]  # Windows writes its record a moment after the icon appears
    asked = []

    def show_by_clock(executable):
        asked.append(executable)
        return answers.pop(0)

    monkeypatch.setattr(tray_module, "BY_CLOCK_TRIES_MS", (0, 0, 0, 0))
    monkeypatch.setattr(tray_module.tray_setting, "show_by_clock", show_by_clock)
    app_exe = r"C:\Afterword\.venv\Scripts\Afterword.exe"
    icon = Tray(window, executable=app_exe)
    icon.show()
    for _ in range(50):
        QApplication.processEvents()
    icon.hide()
    assert asked == [app_exe] * 3  # it stops once the record is there

    asked.clear()
    plain = Tray(window, executable=r"C:\Python\python.exe")  # shared with other programs' icons
    plain.show()
    for _ in range(20):
        QApplication.processEvents()
    plain.hide()
    assert asked == []


def test_closing_the_window_hides_it_and_a_recording_carries_on(window, tray):
    window.show()
    window.record_view.start()
    assert tray.state == RECORDING and tray.record_action.text() == "Stop recording"
    assert tray.icon.toolTip() == "Afterword: recording"

    assert not window.close()  # refused: the window hides instead
    assert not window.isVisible() and window.record_view.is_recording
    assert tray.notes == ["Afterword is still running"]  # how to quit, said once
    window.show()
    window.close()
    assert tray.notes == ["Afterword is still running"]

    tray.record_requested.emit()  # "Stop recording" on the icon's menu
    assert window.isVisible() and not window.record_view.is_recording
    assert tray.state == IDLE and tray.record_action.text() == "Start recording"  # it starts at once: no "…"
    assert [m.status for m in window.db.meetings()] == ["recorded"]
    window.hide()


def test_the_icon_and_a_second_copy_of_the_app_bring_the_hidden_window_back(window, tray):
    window.hide()
    tray.open_requested.emit()
    assert window.isVisible()
    window.hide()
    window.handle_request(b"tray")  # a copy started at login asks for nothing
    assert not window.isVisible()
    window.handle_request(b"show")  # one started from a shortcut
    assert window.isVisible()
    window.hide()


def test_asked_to_make_way_for_newer_code_the_app_quits_only_when_idle(window, monkeypatch):
    quits = []
    monkeypatch.setattr(window, "quit_app", lambda: quits.append(True))
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: None))
    window.hide()

    window._queue.append("a meeting waiting to be processed")
    window.handle_request(b"quit-if-idle")  # scripts/follow_main.ps1
    assert not quits
    window._queue.clear()

    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: window))
    window.handle_request(b"quit-if-idle")
    assert not quits  # in use

    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: None))
    window.handle_request(b"quit-if-idle")
    assert quits == [True]

    quits.clear()
    window.record_view.start()
    window.handle_request(b"quit-if-idle")
    assert not quits and window.record_view.is_recording  # a recording is never cut short
    window.record_view.stop()


def test_a_teams_meeting_is_recorded_while_the_window_stays_hidden(window, tray):
    state = {"in_meeting": False}
    window.watch_meetings(lambda: state["in_meeting"])
    window._meeting_timer.stop()
    window.hide()
    state["in_meeting"] = True
    for _ in range(10):
        window._poll_meeting()
    assert window.record_view.is_recording and tray.state == RECORDING
    assert not window.isVisible() and recording_notice._notice is not None  # only the note says so
    window.record_view.stop()
    window.hide()


def test_a_transcript_finished_while_hidden_is_announced_and_opened_from_the_note(window, tray, tmp_path):
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.db.add_meeting(folder, "2026-12-01T09:30:00+11:00", "own-laptop", "processing")
    window.hide()
    window._processing_finished(str(folder), True, "")
    assert tray.notes == ["Transcript ready"]
    window.show_record()
    tray.message_clicked.emit()
    assert window.isVisible() and window._stack.currentWidget() is window.transcript_view
    window.hide()

    window.show()  # in view, the transcript just opens: no note
    window._processing_finished(str(folder), True, "")
    assert tray.notes == ["Transcript ready"]
    window.hide()


def test_quit_asks_while_a_meeting_is_processing_then_stops_everything(window, tray, monkeypatch):
    stopped, ended, answers = [], [], [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(type(window.processing_view), "is_running", property(lambda view: True))
    monkeypatch.setattr(window.processing_view, "cancel", lambda: stopped.append(1))
    monkeypatch.setattr(main_module.QMessageBox, "question", staticmethod(lambda *a, **k: answers.pop(0)))
    monkeypatch.setattr(main_module.QApplication, "quit", staticmethod(lambda: ended.append(1)))
    window._update_tray()
    assert tray.state == PROCESSING

    window.quit_app()  # "No": nothing stops
    assert stopped == [] and ended == []
    window.db.meetings()  # the database is still open

    window.quit_app()
    assert stopped == [1] and ended == [1] and not tray.icon.isVisible()
    with pytest.raises(Exception):
        window.db.meetings()  # closed
    window.shut_down()  # once only, also when the app's own quit signal follows
    assert stopped == [1]


def test_quitting_while_recording_finishes_the_recording_without_calling_it_interrupted(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    monkeypatch.setattr(main_module.QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    window.record_view.start()
    folder = window.db.meetings()[0].folder
    assert window._confirm_quit()
    assert not window.record_view.is_recording
    meeting = window.db.meetings()[0]
    assert meeting.status == "recorded" and main_module.meeting_status(meeting) != "interrupted"
    assert json.loads(Path(folder, "meeting.json").read_text(encoding="utf-8"))["duration"] is not None


def test_windows_ending_the_session_stops_the_recording_properly(window, monkeypatch):
    """A restart for Windows updates mid-meeting: shut_down (the app's quit signal) stops the recording, so
    its files are finished and its length written, instead of the writers dying with the sound still queued."""
    processed = []
    monkeypatch.setattr(window, "process", processed.append)
    window.record_view.start()
    folder = window.db.meetings()[0].folder
    window.shut_down()
    assert not window.record_view.is_recording and processed == []  # not processed while the app closes
    assert json.loads(Path(folder, "meeting.json").read_text(encoding="utf-8"))["duration"] is not None


def test_a_double_click_on_record_or_stop_counts_once(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    view = window.record_view
    view._toggle()
    view._toggle()  # the second click of a double-click
    assert view.is_recording and len(window.db.meetings()) == 1
    view._last_press -= 2  # a moment later: a real second press
    view._toggle()
    view._toggle()
    assert not view.is_recording and len(window.db.meetings()) == 1


def test_recording_uses_the_windows_default_unless_a_device_was_picked(window, monkeypatch):
    """A headset plugged in for a call, and made the Windows default, is what a recording uses: the device
    used last time no longer wins over it. A device the user picks is remembered."""
    monkeypatch.setattr(window, "process", lambda folder: None)
    view = window.record_view
    window.db.set_setting("mic_device.own-laptop", "Table mic")  # saved by an older version: not a choice
    window.db.set_setting("output_device", "Headset")
    plugged = [Device("Laptop mic", False), Device("Table mic", False), Device("USB headset", True)]
    monkeypatch.setattr(record_module, "input_devices", lambda: plugged)
    monkeypatch.setattr(_FakeSystem, "output_devices", staticmethod(lambda: [Device("Speakers", False), Device("USB headset", True)]))
    view.start()
    folder = window.db.meetings()[0].folder
    view.stop()
    assert json.loads(Path(folder, "meeting.json").read_text(encoding="utf-8"))["devices"] == {"mic": "USB headset", "system": "USB headset"}

    view._mic.activated.emit(1)  # the user picks the table microphone
    assert window.db.get_setting("mic_choice.own-laptop") == "Table mic"
    view._last_press -= 2
    view.start()
    assert view._recorder.devices["mic"] == "Table mic"
    view._last_press -= 2
    view.stop()
    view._mic.activated.emit(2)  # picking the one marked "(default)" means "follow the default"
    assert window.db.get_setting("mic_choice.own-laptop") == ""


def test_a_calendar_note_stays_in_view_while_recording(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    view = window.record_view
    view.start()
    view._calendar_answered(record_module.CalendarError("Sign in to Microsoft 365 again in Settings."))
    view._tick()
    view._tick()
    assert "Sign in to Microsoft 365 again" in view._status.text()
    view.stop()


def test_a_meeting_whose_details_cannot_be_written_at_stop_still_stops(window, monkeypatch):
    processed = []
    monkeypatch.setattr(window, "process", processed.append)
    view = window.record_view
    view.start()

    def disk_full(**details):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(view, "_write_meeting", disk_full)
    view.stop()
    assert not view.is_recording and view._button.text() == "Record" and len(processed) == 1
    assert "No space left" in view._status.text()


def test_no_computer_sound_in_a_call_is_also_said_by_the_clock(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    said = []
    window.record_view.recording_problem.connect(said.append)
    view = window.record_view
    view.start()
    monkeypatch.setattr(view._recorder, "silent_seconds", lambda track: 45.0)
    view._tick()
    view._tick()
    assert len(said) == 1 and "No sound from" in said[0]
    view.stop()

def test_without_an_icon_closing_the_window_still_asks_and_ends_the_app(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    window.show()
    window.record_view.start()
    monkeypatch.setattr(main_module.QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.No))
    assert not window.close() and window.record_view.is_recording
    monkeypatch.setattr(main_module.QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    assert window.close() and not window.record_view.is_recording


def test_the_recording_icon_carries_a_red_light(qapp):
    image = tray_module.recording_icon(32).pixmap(32, 32).toImage()
    corner = image.pixelColor(image.width() - 8, image.height() - 8)
    assert corner.red() > 200 and corner.green() < 120 and corner.blue() < 120


def test_transcript_view_shows_lines_flags_and_names(window, tmp_path):
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    table = window.transcript_view._table
    assert table.rowCount() == 4
    assert [table.item(i, SPEAKER).text() for i in range(4)] == ["Alex", "Speaker 1", "Speaker 1", "Speaker 2"]
    assert table.item(2, CHECK).text() == "Sounds like Speaker 2?\nTalked over"
    assert "background-color" in table.item(1, TEXT).data(256)


def test_flagged_lines_have_a_stripe_and_badges_and_names_a_dot(window, qapp, tmp_path):
    window.show()
    window.resize(1400, 760)  # wide enough for the check column
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    for _ in range(4):
        qapp.processEvents()
    table = window.transcript_view._table
    # No line is tinted: a flagged one has a stripe in the colour of its most pressing flag.
    for row in range(table.rowCount()):
        for column in range(table.columnCount()):
            assert table.item(row, column).background().style() == Qt.BrushStyle.NoBrush
    assert [table.item(row, TIME).data(STRIPE_ROLE) for row in range(4)] == [
        None, theme.colour("unsure_ink"), theme.colour("doubt_ink"), None,
    ]
    # Each flag is a badge, in words and in its own colour.
    assert table.item(2, CHECK).data(BADGES_ROLE) == [("Sounds like Speaker 2?", "doubt_ink"), ("Talked over", "cross_ink")]
    assert table.item(1, CHECK).data(BADGES_ROLE) == [("Unsure words", "unsure_ink")]
    assert table.item(0, CHECK).data(BADGES_ROLE) == []
    # A named voice has an avatar in its own colour; one still to be named has an empty ring (no colour).
    # The name itself is in the plain text colour, whoever speaks.
    alex = table.item(0, SPEAKER)
    assert alex.data(AVATAR_ROLE) == theme.avatar_colour(0)
    assert table.item(3, SPEAKER).data(AVATAR_ROLE) is None
    assert {table.item(row, SPEAKER).foreground().color().name() for row in range(4)} == {theme.colour("ink").name()}
    # The columns leave room for the avatar and the badges with their icons, as well as the words.
    words = table.fontMetrics().horizontalAdvance(table.item(0, SPEAKER).text())
    assert table.columnWidth(SPEAKER) >= words + 2 * 10 + 24 + 8
    badge_words = QFontMetricsF(table.font()).horizontalAdvance("Sounds like Speaker 2?") * 0.9
    assert table.columnWidth(CHECK) >= badge_words + 2 * 8 + 10 + 16
    table.grab()  # draws every cell, stripes, avatars and badges included, without an error
    window.hide()


def test_the_table_is_one_typeface_with_initials_icons_and_one_yellow_for_unsure_words(window, tmp_path):
    assert [initials(name) for name in ("Priya Nair", "Alex", "Mary Anne O'Brien", "  ", "3 people")] == ["PN", "A", "MO", "?", "P"]
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    table = window.transcript_view._table
    # The time is in the table's own typeface, not a second fixed-width one.
    assert table.item(0, TIME).font().family() == table.font().family()
    assert [table.horizontalHeaderItem(column).text() for column in range(4)] == ["Time", "Speaker", "What was said", "Check"]
    assert all(not table.horizontalHeaderItem(column).icon().isNull() for column in range(4))
    # The unsure words are marked in the "Unsure words" badge's own yellow.
    assert theme.colour("unsure_bg").name() in table.item(1, TEXT).data(256)


def test_a_line_with_one_flag_is_no_taller_than_one_with_none(window, qapp, tmp_path):
    window.show()
    window.resize(1400, 760)
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    for _ in range(4):
        qapp.processEvents()
    table = window.transcript_view._table
    assert table.rowHeight(1) == table.rowHeight(0)  # one badge sits inside the padding
    assert table.rowHeight(2) > table.rowHeight(0)  # two badges stack, under the line's own two buttons
    window.hide()


def test_a_one_line_row_is_evenly_padded_and_the_table_keeps_to_the_views_edge(window, qapp, tmp_path):
    window.show()
    window.resize(1200, 760)
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    for _ in range(4):
        qapp.processEvents()
    view, table = window.transcript_view, window.transcript_view._table
    # Exactly the words and the same space above and below them: no spare room under the words.
    line = round(QFontMetricsF(table.font()).height())
    assert table.rowHeight(0) == line + 2 * transcript_module._PAD_Y
    # The first column starts where the toolbar's first button does, and the footer's words too.
    edge = transcript_module._EDGE
    assert view._buttons["play"].x() == edge
    assert table.columnWidth(TIME) >= table.fontMetrics().horizontalAdvance("00:00:00") + edge
    assert view._summary.indent() == 0
    window.hide()


def test_the_transcript_says_which_meeting_it_is_and_every_bar_fits_on_one_row(window, qapp, tmp_path):
    assert transcript_module.meeting_title({"mode": "board-room", "started_at": "2026-12-01T09:30:00+11:00"}, tmp_path) == (
        "Tue 01 Dec 2026, 09:30", "Board room")
    # With no start time written down, the folder's own name says when; failing that, the name is shown as it is.
    assert transcript_module.meeting_title({}, tmp_path / "2026-12-01_093000")[0] == "Tue 01 Dec 2026, 09:30"
    assert transcript_module.meeting_title({}, tmp_path / "meeting") == ("meeting", "")

    window.show()
    window.resize(1280, 800)  # the size the window opens at
    window.open_transcript(str(_meeting_folder(tmp_path, window.db.owner().id)))
    for _ in range(4):
        qapp.processEvents()
    view = window.transcript_view
    assert (view._title.text(), view._kind.text()) == ("meeting", "Own device")
    # What acts on the whole meeting sits beside its title; the line's tools have a bar to themselves.
    buttons = view._buttons
    assert buttons["again"].parent() is buttons["export"].parent() is view._title.parent().parent()
    assert buttons["play"].parent() is not buttons["export"].parent()
    assert buttons["again"].y() == buttons["export"].y()
    assert len({buttons[key].y() for key in ("play", "stop", "speaker", "delete")}) == 1
    assert buttons["next"].y() == buttons["accept_all"].y()
    window.hide()


def test_a_naming_clip_draws_its_sound_as_it_plays(window, tmp_path):
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    rate = 16_000
    sound = np.zeros(8 * rate, "float32")
    sound[:rate] = 0.5 * np.sin(np.linspace(0, 440 * 2 * np.pi, rate))  # a second of tone, then quiet
    sf.write(folder / "system.flac", sound, rate)
    # Each tenth of a second on the record view's scale: about 54 for half of full scale, 0 for silence.
    levels = clip_levels(folder / "system.flac", 0.0, 2.0)
    assert len(levels) == 20
    assert all(53 <= level <= 54 for level in levels[:10]) and levels[10:] == [0] * 10
    assert clip_levels(folder / "missing.flac", 0.0, 2.0) == []

    window.open_transcript(str(folder))
    view = window.transcript_view
    traces = view._clip_traces
    assert not any(trace.isVisibleTo(view) for trace in traces.values())
    view.play_clip("S2")
    assert traces["S2"].isVisibleTo(view) and not traces["S3"].isVisibleTo(view)

    # Stand in for the sound system: move the clock by hand and let the player catch the trace up.
    player, at = view._player, {"ms": 450}
    sound_system, player._player = player._player, SimpleNamespace(position=lambda: at["ms"], pause=lambda: None)
    player._stop_at = 8000
    player._watch()
    assert list(traces["S2"]._values) == levels[:5]
    at["ms"] = 8000
    player._watch()  # the end: every bar is in, and the trace stays in view
    assert len(traces["S2"]._values) == TRACE_BARS and traces["S2"].isVisibleTo(view)
    player._player = sound_system

    view.play_clip("S3")  # another clip takes over
    assert traces["S3"].isVisibleTo(view) and not traces["S2"].isVisibleTo(view)


def test_leaving_a_transcript_stops_its_line_or_clip(window, tmp_path, monkeypatch):
    window.open_transcript(str(_meeting_folder(tmp_path, window.db.owner().id)))
    stopped = []
    monkeypatch.setattr(window.transcript_view, "stop_playback", lambda: stopped.append("transcript"))
    monkeypatch.setattr(window.people_view, "stop_playback", lambda: stopped.append("people"))
    window.show_people()
    assert stopped == ["transcript"]
    window.show_record()
    assert stopped == ["transcript", "transcript", "people"]


def test_review_actions_update_the_table_and_the_file(window, tmp_path):
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    view = window.transcript_view

    view.next_flagged()
    assert view.current_row() == 1
    view.next_flagged()
    assert view.current_row() == 2
    view.accept_suggestion()
    assert view._table.item(2, SPEAKER).text() == "Speaker 2"
    assert view._table.item(2, CHECK).text() == "Talked over"

    view.name_speaker("S2", "Priya")
    assert view._table.item(1, SPEAKER).text() == "Priya"
    assert [(v.name, v.track_type) for v in window.db.voiceprints()] == [("Priya", "system")]

    lines = view.export_dialog().box.toPlainText().splitlines()  # the export shows the corrections
    assert lines[lines.index("") + 2].startswith("[00:00:05] Priya:")  # under the heading and its blank line
    saved = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
    assert saved["turns"][2]["speaker"] == "S3"


def test_delete_line_removes_a_line_that_is_not_speech(window, tmp_path):
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    view = window.transcript_view
    view.select_row(3)
    view.delete_line()
    assert view._table.rowCount() == 3
    assert [t["text"] for t in json.loads((folder / "transcript.json").read_text(encoding="utf-8"))["turns"]][-1] == "All good here."
    assert view.current_row() == 2


def test_process_again_asks_first_then_saves_the_count_and_starts_processing(window, tmp_path, monkeypatch):
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    processed, asked = [], []

    def answer(parent, at, **options):
        asked.append((at, options))
        return True, "1"

    monkeypatch.setattr(main_module, "ask_to_process", answer)
    monkeypatch.setattr(window, "process", processed.append)
    window.transcript_view.process_again()
    assert processed == [str(folder)]
    assert asked[0][1]["again"] and asked[0][1]["count_prompt"] == record_module.COUNT_PROMPTS["own-laptop"]
    assert json.loads((folder / "meeting.json").read_text(encoding="utf-8"))["speaker_count"] == 1
    # The transcript about to be replaced is not left open to edit: its progress is shown instead.
    assert window._stack.currentWidget() is window.pending_view and window.pending_view.folder == str(folder)
    window._queue.append(str(folder))
    window.open_transcript(str(folder))  # while it waits its turn, opening it shows the progress too
    assert window._stack.currentWidget() is window.pending_view
    window._queue.clear()
    window.open_transcript(str(folder))

    # Cancelling changes nothing.
    monkeypatch.setattr(main_module, "ask_to_process", lambda *a, **k: (False, "3"))
    window.transcript_view.process_again()
    assert processed == [str(folder)]
    assert json.loads((folder / "meeting.json").read_text(encoding="utf-8"))["speaker_count"] == 1
    # A damaged meeting.json is said, not a crash.
    (folder / "meeting.json").write_text("{ not json", encoding="utf-8")
    warned = []
    monkeypatch.setattr(main_module.QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: warned.append(text)))
    window.transcript_view.process_again()
    assert processed == [str(folder)] and "could not be read" in warned[0]


def test_an_unprocessed_meeting_asks_before_processing(window, tmp_path, monkeypatch):
    folder = tmp_path / "unprocessed"
    folder.mkdir()
    (folder / "meeting.json").write_text(json.dumps({"mode": "board-room", "duration": 600}), encoding="utf-8")
    meeting_id = window.db.add_meeting(folder, "2026-12-01T09:30:00+11:00", "board-room", "recorded")
    window.refresh_meetings()
    processed, asked = [], []
    monkeypatch.setattr(window, "process", processed.append)
    monkeypatch.setattr(main_module, "ask_to_process", lambda parent, at, **options: (asked.append(options), (False, ""))[1])
    item = next(window._list.item(i) for i in range(window._list.count()) if window._list.item(i).data(Qt.ItemDataRole.UserRole) == meeting_id)
    window._meeting_clicked(item)
    assert asked == [{"busy": False, "server": False}] and processed == []  # asked, and "Cancel" leaves it alone

    monkeypatch.setattr(main_module, "ask_to_process", lambda *a, **k: (True, ""))
    window._meeting_clicked(item)
    assert processed == [str(folder)]


def test_a_meeting_still_processing_or_waiting_opens_its_own_page(window, tmp_path, monkeypatch):
    folders, ids = [], []
    for name in ("first", "second"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "meeting.json").write_text(json.dumps({"mode": "own-laptop", "duration": 600}), encoding="utf-8")
        folders.append(str(folder))
        ids.append(window.db.add_meeting(folder, "2026-12-01T09:30:00+11:00", "own-laptop", "recorded"))
    started, running = [], []
    monkeypatch.setattr(window.processing_view, "start", lambda folder, *a, **k: (started.append(folder), running.append(folder)))
    monkeypatch.setattr(type(window.processing_view), "is_running", property(lambda view: bool(running)))
    monkeypatch.setattr(main_module, "ask_to_process", lambda *a, **k: pytest.fail("a meeting on its way must not ask"))
    window.process(folders[0])
    window.process(folders[1])  # in line behind the first

    def click(meeting_id):
        item = next(window._list.item(i) for i in range(window._list.count()) if window._list.item(i).data(Qt.ItemDataRole.UserRole) == meeting_id)
        window._meeting_clicked(item)

    click(ids[1])
    page = window.pending_view
    assert window._stack.currentWidget() is page and page.folder == folders[1]
    assert page.heading.text() == "Waiting to be processed" and window._selected_id == ids[1]
    assert page.steps.isHidden()  # nothing to tick off yet

    click(ids[0])
    assert page.folder == folders[0] and page.heading.text() == "Being processed"
    assert not page.steps.isHidden()
    window.processing_view._take(b'{"stage": "transcribe", "track": "system", "done": 3, "of": 12}\n')
    rows = page.steps.rows
    assert [row["mark"].state for row in rows] == ["skipped", "skipped", "skipped", "now", "to do"]
    assert rows[0]["took"].text() == "Not needed"
    assert rows[3]["count"].text() == "Computer sound: 3 of 12" and rows[3]["fill"].fraction == 0.25
    assert rows[3]["busy"].isHidden() and not rows[3]["fill"].isHidden()
    assert rows[2]["under"].isHidden() and not rows[3]["under"].isHidden()

    # Done: its transcript replaces the page, though the next meeting is now being processed.
    (Path(folders[0]) / "transcript.json").write_text(json.dumps({"turns": [], "speakers": []}), encoding="utf-8")
    running.clear()  # as the panel does before it reports
    window._processing_finished(folders[0], True, "")
    assert window._stack.currentWidget() is window.transcript_view
    assert started == folders


def _unprocessed(window, tmp_path, name, status="recorded"):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "meeting.json").write_text(json.dumps({"mode": "own-laptop", "duration": 600}), encoding="utf-8")
    meeting_id = window.db.add_meeting(folder, "2026-12-01T09:30:00+11:00", "own-laptop", status)
    window.refresh_meetings()
    return meeting_id, str(folder)


def _finish(folder):
    (Path(folder) / "transcript.json").write_text(json.dumps({"turns": [], "speakers": []}), encoding="utf-8")


def test_a_finished_transcript_opens_only_where_the_user_was_waiting_for_it(window, tmp_path, monkeypatch):
    monkeypatch.setattr(window, "name_from_teams", lambda folder: None)
    _, folder = _unprocessed(window, tmp_path, "first")
    other = _meeting_folder(tmp_path, window.db.owner().id)
    window.db.add_meeting(other, "2026-11-30T09:30:00+11:00", "own-laptop", "done")

    window.open_transcript(str(other))  # correcting another transcript: it stays in front
    _finish(folder)
    window._processing_finished(folder, True, "")
    assert window._stack.currentWidget() is window.transcript_view and window._showing(str(other))
    window.show_people()  # the People page too
    window._processing_finished(folder, True, "")
    assert window._stack.currentWidget() is window.people_view

    window.show_record()  # the Record page, where the meeting was just stopped: it opens there
    window._processing_finished(folder, True, "")
    assert window._stack.currentWidget() is window.transcript_view and window._showing(folder)


def test_stopping_processing_keeps_the_recording_and_moves_on_to_the_next(window, tmp_path, monkeypatch):
    first_id, first = _unprocessed(window, tmp_path, "first")
    _, second = _unprocessed(window, tmp_path, "second")
    started, running, stopped, asked = [], [], [], []
    monkeypatch.setattr(window.processing_view, "start", lambda folder, *a, **k: (started.append(folder), running.append(folder)))
    monkeypatch.setattr(type(window.processing_view), "is_running", property(lambda view: bool(running)))
    monkeypatch.setattr(window.processing_view, "cancel", lambda: (stopped.append(1), running.clear()))
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(main_module.QMessageBox, "question", staticmethod(lambda parent, title, text, *_: (asked.append(text), answers.pop(0))[1]))
    window.process(first)
    window.process(second)
    window.open_pending(first)
    page = window.pending_view
    assert page.button.text() == "Stop processing" and not page.button.isHidden()

    page.button.click()  # "No": it carries on
    assert stopped == [] and window._processing_folder == first
    assert asked == ["Stop processing this meeting? The recording is kept, and you can process it later."]
    window.processing_view.stop_button.click()  # the sidebar's panel asks the same, then stops
    assert stopped == [1] and window._meeting_for(first).status == "recorded"
    assert page.heading.text() == "Not processed yet" and page.button.text() == "Process…"
    assert started == [first, second] and window._processing_folder == second and window._queue == []

    # A meeting only waiting in the queue leaves it from its own page, with nothing to ask.
    _, third = _unprocessed(window, tmp_path, "third")
    window.process(third)
    window.open_pending(third)
    assert page.heading.text() == "Waiting to be processed" and page.button.text() == "Remove from the queue"
    page.button.click()
    assert window._queue == [] and page.heading.text() == "Not processed yet" and len(asked) == 2
    assert window._meeting_for(third).status == "recorded" and first_id


def test_a_failure_is_kept_with_the_meeting_and_its_page_offers_try_again(window, tmp_path, monkeypatch):
    from app.ui.processing import last_error

    warnings = []
    monkeypatch.setattr(main_module.QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: warnings.append(text)))
    meeting_id, folder = _unprocessed(window, tmp_path, "first", status="processing")
    window._processing_folder = folder
    window._processing_finished(folder, False, "No recording found.")
    assert window._meeting_for(folder).status == "failed" and last_error(folder) == "No recording found."
    assert warnings and "No recording found." in warnings[0] and "recording is kept" in warnings[0]

    # Later, its page says why, with a button to try again: no hunting for the meeting in the list.
    item = next(window._list.item(i) for i in range(window._list.count()) if window._list.item(i).data(Qt.ItemDataRole.UserRole) == meeting_id)
    monkeypatch.setattr(main_module, "ask_to_process", lambda *a, **k: pytest.fail("Try again is the question answered"))
    window._meeting_clicked(item)
    page = window.pending_view
    assert window._stack.currentWidget() is page and page.heading.text() == "Processing failed"
    assert page.reason.text() == "No recording found." and not page.reason.isHidden()
    sent = []
    monkeypatch.setattr(window, "process", sent.append)
    assert page.button.text() == "Try again"
    page.button.click()
    assert sent == [folder]

    # Once it works, the reason goes.
    _finish(folder)
    window._processing_finished(folder, True, "")
    assert last_error(folder) == ""


def test_a_failure_while_the_window_is_hidden_is_a_note_by_the_clock(window, tray, tmp_path, monkeypatch):
    monkeypatch.setattr(main_module.QMessageBox, "warning", staticmethod(lambda *a, **k: pytest.fail("no box on a hidden window")))
    _, folder = _unprocessed(window, tmp_path, "first", status="processing")
    window.hide()
    window._processing_finished(folder, False, "No recording found.")
    assert tray.notes == ["Processing failed"]
    tray.message_clicked.emit()  # the note opens the meeting's page, which says why
    assert window.isVisible() and window._stack.currentWidget() is window.pending_view
    assert window.pending_view.reason.text() == "No recording found."
    window.hide()


def test_processing_errors_read_as_plain_words():
    from app.ui.processing import readable_error

    trace = 'Traceback (most recent call last):\n  File "x.py", line 3, in <module>\n    run()\nRuntimeError: The sound file is damaged'
    assert readable_error(trace) == "Processing stopped unexpectedly: The sound file is damaged"
    assert readable_error("Traceback...\nMemoryError") == (
        "The laptop ran out of memory while processing. Close other programs and try again."
    )
    assert readable_error("some library warning: be careful") == "Processing stopped unexpectedly."
    assert readable_error("  File \"x.py\", line 3") == "Processing stopped unexpectedly."
    assert readable_error("") == "Processing stopped unexpectedly."
    long = readable_error("onnxruntime.capi.onnxruntime_pybind11_state.RuntimeException: " + "x" * 1000)
    assert long.startswith("Processing stopped unexpectedly: xxx") and long.endswith("…") and len(long) < 400


def test_a_processing_program_that_cannot_start_leaves_its_page_saying_so(window, tmp_path, monkeypatch, qapp):
    from app.ui import processing as processing_module

    warnings = []
    monkeypatch.setattr(main_module.QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: warnings.append(text)))
    monkeypatch.setattr(processing_module, "pipeline_python", lambda: str(tmp_path / "missing" / "python.exe"))
    _, folder = _unprocessed(window, tmp_path, "first")
    window.open_pending(folder)
    window.process(folder)
    _wait_for(qapp, lambda: not window.processing_view.is_running, seconds=10)
    assert window.pending_view.heading.text() == "Processing failed"  # not "Waiting", set after it had failed
    assert window._meeting_for(folder).status == "failed" and "could not be started" in warnings[0]


def test_an_interrupted_meeting_can_be_processed_while_another_is_recorded(window, tmp_path, monkeypatch):
    meeting_id, folder = _unprocessed(window, tmp_path, "interrupted", status="recording")  # the app closed mid-meeting
    monkeypatch.setattr(window, "process", lambda folder: None)
    window.record_view.start()
    asked = []
    monkeypatch.setattr(main_module, "ask_to_process", lambda parent, at, **k: (asked.append(at), (False, ""))[1])
    item = next(window._list.item(i) for i in range(window._list.count()) if window._list.item(i).data(Qt.ItemDataRole.UserRole) == meeting_id)
    window._meeting_clicked(item)
    assert asked == [folder]  # not taken for the meeting being recorded
    window.record_view.stop()


def test_a_failed_check_for_a_teams_meeting_is_logged_not_shown(window, tray, monkeypatch):
    def probe():
        raise OSError("the registry could not be read")

    import sys

    monkeypatch.setattr(sys, "excepthook", lambda *a: pytest.fail("no crash box in the middle of a call"))
    monkeypatch.setattr(MessageBox, "exec", lambda box: pytest.fail("no message box from the timer"))
    window.watch_meetings(probe)
    window._meeting_timer.stop()
    for _ in range(3):
        window._poll_meeting()
    log = (window._data_dir / main_module.LOG_FILE).read_text(encoding="utf-8")
    assert log.count("Could not check for a Teams meeting") == 1 and "the registry could not be read" in log
    assert tray.notes == []  # nothing is recording, so there is nothing to check


def test_the_process_dialog_says_where_the_meeting_is_processed(qapp, tmp_path):
    folder = tmp_path / "meeting"
    folder.mkdir()
    here, there = ProcessDialog(folder), ProcessDialog(folder, server=True)  # kept, so their labels last while read
    assert "on this laptop" in here.explanation.text()
    assert "processing server" in there.explanation.text() and "on this laptop." not in there.explanation.text()


def test_the_new_recording_button_says_recording_now_while_recording(window, monkeypatch):
    monkeypatch.setattr(window, "process", lambda folder: None)
    assert window._new.text() == "New recording"
    window.record_view.start()
    assert window._new.text() == "Recording now"
    window.record_view.stop()
    assert window._new.text() == "New recording"


def test_settings_and_questions_are_deleted_once_closed(window, monkeypatch, tmp_path):
    made = []
    monkeypatch.setattr(SettingsDialog, "exec", lambda dialog: (made.append(dialog), 0)[1])
    window.open_settings()
    asked = []
    monkeypatch.setattr(ProcessDialog, "exec", lambda dialog: (asked.append(dialog), 0)[1])
    _, folder = _unprocessed(window, tmp_path, "first")
    window._ask_to_process(folder)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert made and asked and not isValid(made[0]) and not isValid(asked[0])


def test_the_page_of_a_meeting_being_processed_shows_the_draft_made_during_it(qapp, tmp_path):
    import time

    from app.pipeline import pieces
    from app.pipeline.types import Turn, Word
    from app.ui.pending_view import PendingView

    folder = tmp_path / "meeting"
    folder.mkdir()
    (folder / "meeting.json").write_text(json.dumps({"mode": "own-laptop", "owner": "Priya"}), encoding="utf-8")
    page = PendingView()
    page.open(str(folder), "processing", time.monotonic())
    assert page.draft.isHidden()  # no draft yet: just the card

    pieces.save_draft(folder, [
        Turn(65.0, 67.0, "SPEAKER_03", "system", [Word("Morning", 65.0, 66.0), Word("all.", 66.0, 67.0)]),
        Turn(3.0, 4.0, "OWNER", "mic", [Word("Hello.", 3.0, 4.0)]),
        Turn(70.0, 71.0, "SPEAKER_01", "system", [Word("Hi.", 70.0, 71.0)]),
        Turn(3700.0, 3701.0, "SPEAKER_03", "system", [Word("Bye.", 3700.0, 3701.0)]),
        Turn(3702.0, 3703.0, pieces.UNKNOWN_SPEAKER, "system", [Word("Cheers.", 3702.0, 3703.0)]),
    ])  # fmt: skip
    page._tick()
    assert not page.draft.isHidden()
    assert page.draft.toPlainText().split("\n\n") == [
        "0:03  Priya: Hello.",
        "1:05  Speaker 1: Morning all.",
        "1:10  Speaker 2: Hi.",
        "1:01:40  Speaker 1: Bye.",
        "1:01:42  Speaker ?: Cheers.",  # the speaker pass had not reached it
    ]


def test_the_process_dialog_gives_an_estimate_from_the_recording(qapp, tmp_path):
    folder = tmp_path / "meeting"
    folder.mkdir()
    (folder / "meeting.json").write_text(json.dumps({"duration": 62 * 60}), encoding="utf-8")
    dialog = ProcessDialog(folder)
    assert dialog.timing.text().startswith("The recording is 1 hour 2 minutes long, so processing takes about 30 minutes.")
    assert dialog.count is None and dialog.count_text() == ""

    again = ProcessDialog(folder, again=True, busy=True, count_prompt=record_module.COUNT_PROMPTS["board-room"], count=4)
    assert "replaces this transcript" in again.explanation.text()
    assert "Another meeting is being processed now" in again.timing.text()
    assert again.count_text() == "4"


def test_processing_estimates_read_like_speech(tmp_path):
    assert [estimate_text(s) for s in (None, 30, 5 * 60, 20 * 60, 62 * 60, 3 * 3600)] == [
        "about half as long as the meeting lasted",
        "about 1 minute",
        "about 2 minutes",
        "about 10 minutes",
        "about 30 minutes",
        "about 1 hour 30 minutes",
    ]
    assert [length_text(s) for s in (20, 60, 28 * 60, 3600, 3660)] == [
        "under a minute", "1 minute", "28 minutes", "1 hour", "1 hour 1 minute"]
    # A recording cut short by a crash has no length in meeting.json: the sound file has it.
    (tmp_path / "meeting.json").write_text(json.dumps({"duration": None}), encoding="utf-8")
    sf.write(tmp_path / "mic.flac", np.zeros(16_000 * 3, dtype="float32"), 16_000)
    assert recording_seconds(tmp_path) == pytest.approx(3.0)
    assert recording_seconds(tmp_path / "missing") is None
    # One the crash left without its length is not taken at its word (libsndfile says thousands of
    # years) but left unknown, until processing repairs it.
    data = bytearray((tmp_path / "mic.flac").read_bytes())
    data[18:26] = (int.from_bytes(data[18:26], "big") & ~((1 << 36) - 1)).to_bytes(8, "big")
    (tmp_path / "mic.flac").write_bytes(bytes(data))
    assert recording_seconds(tmp_path) is None


def test_the_export_dialog_copies_on_a_click_and_saves_both_kinds(window, tmp_path, monkeypatch, qapp):
    from PySide6.QtTest import QTest

    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    dialog = window.transcript_view.export_dialog()
    assert dialog.box.isReadOnly()
    # A heading first (this meeting has no start time written down, and its length runs to the last line), then the lines.
    assert dialog.box.toPlainText().splitlines()[:5] == [
        "Meeting transcript", "Length: under a minute", "Speakers: Alex, Speaker 1, Speaker 2", "",
        "[00:00:00] Alex: Morning everyone."]

    qapp.clipboard().clear()
    dialog.resize(600, 400)
    dialog.show()
    QTest.mouseClick(dialog.box.viewport(), Qt.MouseButton.LeftButton, pos=dialog.box.viewport().rect().center())
    assert qapp.clipboard().text() == dialog.box.toPlainText()
    assert dialog.status.text().startswith("Copied")

    saved = tmp_path / "out"
    saved.mkdir()
    monkeypatch.setattr(dialog, "choose_file", lambda kind: str(saved / "minutes"))  # no ending typed
    assert dialog.save("text") == saved / "minutes.txt"
    assert (saved / "minutes.txt").read_text(encoding="utf-8") == dialog.box.toPlainText()
    assert dialog.save("word") == saved / "minutes.docx"
    from docx import Document

    assert [p.text for p in Document(str(saved / "minutes.docx")).paragraphs] == dialog.box.toPlainText().splitlines()
    assert window.db.get_setting(export_module.FOLDER_SETTING) == str(saved)  # the next save starts here
    assert "Show in folder" in dialog.status.text()

    monkeypatch.setattr(dialog, "choose_file", lambda kind: "")  # cancelled
    assert dialog.save("word") is None
    dialog.hide()


def test_export_file_names_say_which_meeting(tmp_path):
    folder = _meeting_folder(tmp_path, None)
    transcript = MeetingTranscript(folder)
    assert export_module.file_stem(transcript) == "Transcript meeting"
    transcript.meeting["started_at"] = "2026-12-01T09:30:00+11:00"
    assert export_module.file_stem(transcript) == "Transcript 2026-12-01 0930"


def test_a_doubted_line_carries_its_own_answers(window, tmp_path):
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    view = window.transcript_view
    answers = {button.text(): button for button in view._table.cellWidget(2, TEXT).findChildren(QPushButton)}
    assert sorted(answers) == ["Accept suggestion", "Speaker is right"]  # under the line's own words
    assert all(view._table.cellWidget(row, TEXT) is None for row in (0, 1, 3))  # only where the speaker is in doubt
    plain_line, doubted_line = view._table.rowHeight(3), view._table.rowHeight(2)
    assert doubted_line > plain_line  # the line is taller, so the buttons do not cover the words

    answers["Accept suggestion"].click()
    assert view.current_row() == 2
    assert view._table.item(2, SPEAKER).text() == "Speaker 2"
    assert view._table.cellWidget(2, TEXT) is None  # answered, so the buttons are gone


def test_the_whole_app_is_set_in_one_typeface(window, qapp):
    from PySide6.QtGui import QFontDatabase

    installed = set(QFontDatabase.families())
    # Windows' own Segoe UI where it is installed, as in Outlook and Teams; Inter, from app/assets/fonts, where not.
    assert theme.font_family() == next(family for family in theme.FONT_FAMILIES if family in installed)
    assert qapp.font().family() == theme.font_family()
    times = theme.mono(9)  # the clock and the times: the same typeface, its digits one width
    assert times.family() == theme.font_family() and times.isFeatureSet(QFont.Tag("tnum"))
    clock = window.record_view._clock.font()  # the record page's timer
    assert clock.family() == theme.font_family() and clock.isFeatureSet(QFont.Tag("tnum"))
    # No page sets a typeface of its own: every widget shows the app's.
    for widget in qapp.allWidgets():
        assert widget.font().family() == theme.font_family(), type(widget).__name__


def test_the_look_is_picked_in_settings_shown_at_once_and_kept_with_save(window, qapp, monkeypatch):
    assert window.db.get_setting(theme.THEME_SETTING) is None  # follows the computer until one is picked
    assert not hasattr(window._rail, "look")  # no button of its own in the rail: it is a page of Settings
    window.set_theme(theme.DARK)

    def pick(words, then):
        def run(dialog):  # stands in for the user picking a look, then clicking Save or Cancel
            page = [dialog._nav.item(r).text() for r in range(dialog._nav.count())].index("Look")
            dialog._show_page(page)  # each page is put together the first time it is shown
            assert dialog._stack.widget(page).isAncestorOf(dialog._look)
            assert dialog._look.currentText() == shown[0]  # the saved choice
            dialog._look.setCurrentIndex(dialog._look.findText(words))
            seen.append(theme.current())  # the look while Settings is still open
            if then == "save":
                dialog.accept()
                return 1
            dialog.reject()
            return 0
        return run

    seen, shown = [], ["Dark"]
    monkeypatch.setattr(SettingsDialog, "exec", pick("Light", "save"))
    window.open_settings()
    assert seen[-1] == theme.LIGHT  # shown at once, before Save
    assert theme.current() == theme.LIGHT and theme.THEMES[theme.LIGHT]["bg"] in qapp.styleSheet()
    assert window.db.get_setting(theme.THEME_SETTING) == theme.LIGHT

    shown[0] = "Light"
    monkeypatch.setattr(SettingsDialog, "exec", pick("Dark", "cancel"))
    window.open_settings()
    assert seen[-1] == theme.DARK  # tried
    assert theme.current() == theme.LIGHT and theme.THEMES[theme.LIGHT]["bg"] in qapp.styleSheet()  # Cancel put it back
    assert window.db.get_setting(theme.THEME_SETTING) == theme.LIGHT


def test_a_narrow_window_shows_the_sidebar_and_the_view_in_turn(window, qapp, tmp_path):
    window.show()
    window.resize(1000, 700)
    qapp.processEvents()
    assert window._side.isVisible() and window._content.isVisible() and window._rail.isVisible()
    assert window._rail.meetings.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon

    window.resize(400, 700)
    qapp.processEvents()
    assert window._content.isVisible() and not window._side.isVisible()
    assert window._rail.isVisible() and window._rail.compact  # pictures only: the room is the view's
    window._rail.meetings.click()
    assert window._side.isVisible() and not window._content.isVisible()
    window.open_transcript(str(_meeting_folder(tmp_path, window.db.owner().id)))
    assert window._content.isVisible() and not window._side.isVisible()
    window._rail.people.click()  # the list of people first, in the sidebar's place
    assert window._stack.currentWidget() is window.people_view
    assert window._side.isVisible() and not window._content.isVisible()
    assert window.people_view.side_panel.isVisible() and window._rail.people.isChecked()
    page = window.people_view
    page._list.itemClicked.emit(page._list.item(0))  # picking someone brings their profile in front
    assert window._content.isVisible() and not window._side.isVisible()
    window._rail.people.click()
    assert window._side.isVisible() and window.people_view.side_panel.isVisible()
    window._rail.meetings.click()
    assert window._side.isVisible() and window._list.isVisible() and not window.people_view.side_panel.isVisible()
    window.resize(1000, 700)
    qapp.processEvents()
    assert not window._rail.compact
    window.hide()


def test_on_people_the_sidebar_lists_the_people_and_a_meeting_they_were_in_opens(window, qapp, tmp_path):
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.db.add_meeting(folder, "2026-12-01T10:00:00", "own-laptop", "done")
    window.refresh_meetings()
    window.show()
    window.resize(1280, 800)
    qapp.processEvents()
    window._people.click()
    page = window.people_view
    # The same column, where the meetings were, with processing still at its foot.
    assert window._side.isVisible() and page.side_panel.isVisible() and not window._list.isVisible()
    assert page.side_panel.parent() is window._side_pages and window.processing_view.parent() is window._side
    assert page._add.parent() is page.side_panel  # Add person is in the column, by the heading
    page.select_person(window.db.owner().id)
    rows = page._meeting_rows
    assert len(rows) == 1 and rows[0].detail() == "Own device · spoke under 1 min"
    rows[0].click()
    assert window._stack.currentWidget() is window.meeting_preview and window._meeting(window._selected_id).folder == str(folder)
    assert window._list.isVisible() and not page.side_panel.isVisible() and window._rail.meetings.isChecked()
    window.hide()


def test_the_record_view_stacks_and_the_toolbars_wrap_in_a_narrow_window(window, tmp_path):
    view = window.record_view
    view.resize(1000, 700)
    view._arrange()
    assert view._body.direction() == QBoxLayout.Direction.LeftToRight
    view.resize(420, 700)
    view._arrange()
    assert view._body.direction() == QBoxLayout.Direction.TopToBottom
    assert view._body.itemAt(0).widget() is view._stage  # the clock and Record come first

    toolbar = FlowLayout()
    holder = QWidget()
    holder.setLayout(toolbar)
    for text in ("Play line", "Stop", "Change speaker", "Delete line"):
        toolbar.addWidget(QPushButton(text, holder))
    assert toolbar.heightForWidth(200) > toolbar.heightForWidth(2000)


def test_the_record_view_never_cuts_off_the_stage_side_by_side(window):
    # A fixed width once kept the form and the stage side by side in a view too narrow for both,
    # so the Record button was cut off behind a sideways scroll bar.
    view = window.record_view
    for width in range(500, 1400, 10):
        view.resize(width, 700)
        view._arrange()
        if view._body.direction() == QBoxLayout.Direction.LeftToRight:
            needed = view._form_side.minimumSizeHint().width() + view._stage.minimumWidth()
            assert needed <= width, f"side by side at {width} px needs {needed} px"
    view.resize(1000, 700)
    view._arrange()


def _settle(qapp, times: int = 6) -> None:
    for _ in range(times):  # column widths, then row heights, then the stacked split
        qapp.processEvents()


@pytest.fixture
def large_text(qapp):
    """Windows' Text size setting at 200%, as the app sees it: every font twice as big.
    Name it before `window`: fonts are taken when the widgets are made."""
    if not theme._prepared:  # the typeface is set once per run, and would undo this
        theme._prepare(qapp)
        theme._prepared = True
    normal = qapp.font()
    large = qapp.font()
    large.setPointSizeF(normal.pointSizeF() * 2)
    qapp.setFont(large)
    yield
    qapp.setFont(normal)


def test_people_never_cuts_off_a_card_with_large_text(large_text, window, qapp, tmp_path):
    window.open_transcript(str(_meeting_folder(tmp_path, window.db.owner().id)))
    window.transcript_view.name_speaker("S2", "Priya")
    window.show()
    window._people.click()
    page = window.people_view
    page.select_person(window.db.person_named("Priya").id)
    columns = set()
    for width in range(600, 2000, 40):
        window.resize(width, 800)
        _settle(qapp, 3)
        columns.add(page._two_columns)
        room, needed = page._scroll.viewport().width(), page._scroll.widget().minimumSizeHint().width()
        if needed > room:  # one column, with nothing narrower to change to: what does not fit scrolls into view
            assert not page._two_columns, f"at {width} px two columns need {needed} px of {room}"
            assert page._scroll.horizontalScrollBar().maximum() >= needed - room
    assert columns == {False, True}  # it still uses both arrangements
    window.hide()


def test_the_transcript_never_scrolls_its_words_sideways_beside_the_naming_panel(large_text, window, qapp, tmp_path):
    window.show()
    window.open_transcript(str(_meeting_folder(tmp_path, window.db.owner().id)))
    view = window.transcript_view
    side_by_side = False
    for width in range(600, 2000, 40):
        window.resize(width, 800)
        _settle(qapp, 3)
        if view._splitter.orientation() == Qt.Orientation.Horizontal:
            side_by_side = True
            assert view._table.horizontalScrollBar().maximum() == 0, f"the words scroll sideways at {width} px"
    assert side_by_side
    window.hide()


def test_a_narrow_table_puts_each_lines_badges_under_its_words(window, qapp, tmp_path):
    window.show()
    window.resize(1400, 760)
    window.open_transcript(str(_meeting_folder(tmp_path, window.db.owner().id)))
    _settle(qapp)
    view, table = window.transcript_view, window.transcript_view._table
    assert not table.isColumnHidden(CHECK) and not view._text_delegate.badges_inline

    # Too narrow for four readable columns: the check column goes, its badges follow the words, nothing scrolls sideways.
    window.resize(480, 800)
    _settle(qapp)
    assert table.isColumnHidden(CHECK) and view._text_delegate.badges_inline
    assert table.horizontalScrollBar().maximum() == 0
    index = table.model().index(1, TEXT)  # a line with one badge
    with_badge = view._text_delegate.sizeHint(QStyleOptionViewItem(), index).height()
    view._text_delegate.badges_inline = False
    assert with_badge > view._text_delegate.sizeHint(QStyleOptionViewItem(), index).height()
    view._text_delegate.badges_inline = True
    table.grab()  # draws the badges under the words without an error

    window.resize(1400, 760)
    _settle(qapp)
    assert not table.isColumnHidden(CHECK) and not view._text_delegate.badges_inline
    window.hide()


def test_a_short_or_narrow_window_keeps_the_transcripts_bars_whole_and_room_for_lines(window, qapp, tmp_path):
    window.show()
    window.open_transcript(str(_meeting_folder(tmp_path, window.db.owner().id)))
    view = window.transcript_view
    # A small laptop with large text, a window snapped to a third of the screen, the smallest window.
    for size in ((853, 470), (480, 800), (360, 480)):
        window.resize(*size)
        _settle(qapp)
        assert view._splitter.orientation() == Qt.Orientation.Vertical
        for bar in view._bars:
            assert bar.height() >= bar.heightForWidth(bar.width())  # every wrapped row of buttons shows whole
        assert view._table.height() >= transcript_module._TABLE_MIN_HEIGHT - 2
    # Too short to hold both at their smallest: the page scrolls rather than squeezing them.
    assert view._page.verticalScrollBar().maximum() > 0
    window.resize(480, 1000)
    _settle(qapp)
    assert view._page.verticalScrollBar().maximum() == 0
    window.hide()


def test_a_short_window_keeps_the_processing_panel_brief(window, qapp):
    panel = window.processing_view
    panel.set_waiting(["Thu 26 Nov 2026, 16:15"])
    panel.show()
    window.show()
    window.resize(1000, 800)
    _settle(qapp, 2)
    assert not panel._elapsed.isHidden() and not panel._waiting.isHidden()

    # Short: the time taken and the queue move to the tooltip.
    window.resize(1000, 500)
    _settle(qapp, 2)
    assert panel._elapsed.isHidden() and panel._waiting.isHidden()
    assert "Waiting: Thu 26 Nov 2026, 16:15" in panel.toolTip()
    # The smallest window still shows every button in the rail whole.
    window.resize(360, 480)
    _settle(qapp, 2)
    rail = window._rail
    for button in (rail.meetings, rail.people, rail.settings):
        assert button.isVisible() and button.geometry().bottom() <= rail.height()
    assert rail.people.geometry().bottom() < rail.settings.geometry().top()
    window.hide()


def test_a_dialog_opens_no_bigger_than_the_screen(qapp, monkeypatch):
    class Screen:
        def __init__(self, width, height):
            self.room = QRect(0, 0, width, height)

        def availableGeometry(self):
            return self.room

    dialog = QWidget()
    dialog.setMinimumSize(420, 460)
    monkeypatch.setattr(dialog, "screen", lambda: Screen(1920, 1040))
    fit_to_screen(dialog, 720, 620)
    assert (dialog.width(), dialog.height()) == (720, 620)
    # A 1280 x 800 laptop at 150%: shorter, and its smallest size gives way too.
    monkeypatch.setattr(dialog, "screen", lambda: Screen(853, 493))
    fit_to_screen(dialog, 720, 620)
    assert (dialog.width(), dialog.height()) == (720, 413) and dialog.minimumHeight() == 413


def test_processing_shows_in_the_sidebar_only_while_it_runs(window):
    panel = window.processing_view
    assert panel.isHidden() and not panel.is_running
    panel.set_waiting(["Thu 26 Nov 2026, 16:15"])
    assert panel._waiting.text() == "Waiting: Thu 26 Nov 2026, 16:15" and not panel._waiting.isHidden()
    panel.set_waiting([])
    assert panel._waiting.isHidden()


def test_people_opens_the_people_page_with_a_voice_named_in_a_transcript(window, tmp_path, monkeypatch):
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    window.open_transcript(str(folder))
    window.transcript_view.name_speaker("S2", "Priya")
    window._people.click()
    page = window.people_view
    assert window._stack.currentWidget() is page and window._list.currentRow() == -1
    assert [page._list.item(i).text() for i in range(page._list.count())] == ["Alex (you)\nNo voiceprint yet", "Priya\n1 voiceprint"]
    page.select_person(window.db.person_named("Priya").id)
    assert page._voice_rows[0].accessibleName().startswith("Named in a meeting")  # this test's meeting is not in the list

    # A voice sample is not recorded while a meeting is.
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text, *_: shown.append(title)))
    monkeypatch.setattr(window, "process", lambda folder: None)
    window.record_view.start()
    page.toggle_sample()
    assert shown == ["A meeting is being recorded"] and page._record.text() == "Record a sample"
    window.record_view.stop()

    # Settings no longer lists the voices, and renaming the owner there shows on the page.
    settings = SettingsDialog(window.db)  # kept, so its labels last while they are read
    assert not any(label.text().casefold() == "saved voices" for label in settings.findChildren(QLabel))

    def rename_owner(dialog):  # stands in for the user typing a new name and clicking Save
        dialog._owner.setText("Alexandra")
        dialog.accept()
        return 1

    monkeypatch.setattr(SettingsDialog, "exec", rename_owner)
    window.open_settings()
    assert page._list.item(0).text().startswith("Alexandra (you)")


def test_settings_fit_a_narrow_window_and_the_teams_wording_ticks_its_box(window, qapp):
    dialog = SettingsDialog(window.db)
    assert dialog.minimumWidth() <= 360  # nothing in it forces the window wide; long wording wraps
    wording = next(label for label in dialog.findChildren(QLabel) if label.text().startswith("When a Teams meeting starts"))
    assert wording.wordWrap() and dialog._detect.isChecked()
    wording.mousePressEvent(None)  # clicking the words is clicking the box
    assert not dialog._detect.isChecked()


def test_settings_are_on_pages_chosen_from_a_list_or_a_drop_down_when_narrow(window):
    dialog = SettingsDialog(window.db)
    names = [dialog._nav.item(row).text() for row in range(dialog._nav.count())]
    assert names == ["General", "Look", "Recording", "Names and vocabulary", "Processing server", "Microsoft 365", "AI service"]
    dialog._nav.setCurrentRow(3)
    assert dialog.page() == 3 and dialog._picker.currentIndex() == 3
    assert dialog._stack.currentWidget().isAncestorOf(dialog._vocabulary)

    dialog.show()  # a window is told of its new size only once it is shown
    dialog.resize(400, 600)  # narrow: the drop-down stands in for the list, and the two agree
    assert dialog._nav.isHidden() and not dialog._picker_bar.isHidden()
    dialog._picker.setCurrentIndex(4)
    assert dialog.page() == 4 and dialog._nav.currentRow() == 4
    dialog.resize(760, 600)
    assert not dialog._nav.isHidden() and dialog._picker_bar.isHidden()
    dialog.close()

    assert SettingsDialog(window.db).page() == 4  # opens again on the page last shown
    SettingsDialog._last_page = 0


def test_settings_show_the_ai_page_when_it_stops_them_saving(window, monkeypatch):
    monkeypatch.setattr(settings_module.QMessageBox, "warning", staticmethod(lambda *args: None))
    dialog = SettingsDialog(window.db)
    dialog._show_page(0)
    dialog._ai_on.setChecked(True)  # on, with no key
    dialog.accept()
    assert dialog.page() == dialog._ai_page and dialog.result() == 0
    SettingsDialog._last_page = 0


def test_settings_turn_starting_at_login_on_and_off(window, monkeypatch):
    from app import autostart

    state, calls, warnings = {"on": False}, [], []
    monkeypatch.setattr(autostart, "available", lambda: True)
    monkeypatch.setattr(autostart, "is_on", lambda: state["on"])
    monkeypatch.setattr(autostart, "turn_on", lambda db: (calls.append("on"), state.update(on=True)))
    monkeypatch.setattr(autostart, "turn_off", lambda db: (calls.append("off"), state.update(on=False)))
    monkeypatch.setattr(settings_module.QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: warnings.append(text)))

    dialog = SettingsDialog(window.db)
    assert not dialog._at_login.isChecked()
    assert next(label for label in dialog.findChildren(QLabel) if label.text().startswith("Start Afterword when I log in"))
    dialog.accept()
    assert calls == []  # unchanged, so left alone
    dialog = SettingsDialog(window.db)
    dialog._at_login.setChecked(True)
    dialog.accept()
    dialog = SettingsDialog(window.db)
    assert dialog._at_login.isChecked()
    dialog._at_login.setChecked(False)
    dialog.accept()
    assert calls == ["on", "off"] and warnings == []

    def fail(db):
        raise autostart.AutostartError("The shortcut could not be made.")

    monkeypatch.setattr(autostart, "turn_on", fail)
    dialog = SettingsDialog(window.db)
    dialog._at_login.setChecked(True)
    dialog._owner.setText("Alexandra")
    dialog.accept()
    assert warnings and warnings[0].startswith("The shortcut could not be made.")
    assert window.db.owner().name == "Alexandra"  # the other settings are saved


def test_settings_save_owner_vocabulary_and_thresholds(window):
    dialog = SettingsDialog(window.db)
    dialog._owner.setText("Alexandra")
    dialog._add_vocabulary_row("harbor line", "Harbourline")
    dialog._naming.setCurrentIndex(0)  # Stricter
    dialog.accept()
    assert window.db.owner().name == "Alexandra"
    assert window.db.vocabulary() == [("harbor line", "Harbourline")]
    assert (window.db.get_setting("match_threshold"), window.db.get_setting("match_margin")) == ("0.8", "0.2")


# Microsoft 365 is optional: the Teams-transcript choice, and names from Teams


def test_the_teams_transcript_choice_is_off_until_ticked_and_is_asked_for_at_sign_in(window, monkeypatch):
    asked = []

    class Calendar:
        def sign_in(self):
            return "me@example.org"

    monkeypatch.setattr(
        settings_module, "open_calendar", lambda client_id, tenant, transcripts=False: asked.append(transcripts) or Calendar()
    )
    dialog = SettingsDialog(window.db)
    assert not dialog._transcripts.isChecked() and window.db.get_setting("graph_transcripts", "0") == "0"
    dialog._client_id.setText("0000-app-id")
    dialog._start_sign_in()
    dialog._sign_in_worker.wait(5000)
    QApplication.processEvents()
    dialog._transcripts.setChecked(True)
    dialog._start_sign_in()
    dialog._sign_in_worker.wait(5000)
    QApplication.processEvents()
    assert asked == [False, True]
    dialog.accept()
    assert window.db.get_setting("graph_transcripts") == "1"
    again = SettingsDialog(window.db)
    assert again._transcripts.isChecked()


def _teams_meeting(window, tmp_path, invite=True):
    """A processed Teams call in the meetings list, recorded under a calendar event with a Teams link."""
    folder = _meeting_folder(tmp_path, window.db.owner().id)
    meeting = json.loads((folder / "meeting.json").read_text(encoding="utf-8"))
    meeting.update(started_at="2026-12-10T12:00:00+11:00", duration=1800.0)
    if invite:
        meeting["calendar"] = {
            "subject": "Budget",
            "join_url": "https://teams.microsoft.com/l/meetup-join/abc",
            "people": [{"name": "Priya Shah", "email": "priya.shah@example.org"}],
        }
    (folder / "meeting.json").write_text(json.dumps(meeting), encoding="utf-8")
    window.db.add_meeting(folder, meeting["started_at"], "own-laptop", "done")
    return folder


def _sign_in_with_transcripts(window):
    window.db.set_setting("graph_client_id", "0000-app-id")
    window.db.set_setting("graph_account", "me@example.org")
    window.db.set_setting("graph_transcripts", "1")


def _wait_for_teams(window):
    window._teams_worker.wait(5000)
    QApplication.processEvents()


def test_the_people_on_a_teams_call_are_named_from_teams_transcript(window, tmp_path, monkeypatch):
    from app.teams_names import Result, TeamsName
    from app.ui import teams_naming

    folder = _teams_meeting(window, tmp_path)
    window.open_transcript(str(folder))
    view = window.transcript_view
    assert view._teams_button.isHidden()  # not signed in, or not chosen: the app does not offer it

    _sign_in_with_transcripts(window)
    window.open_transcript(str(folder))
    assert not view._teams_button.isHidden() and view._teams_note.isHidden()

    asked = []

    def find_names(meeting_folder, calendar, owner):
        asked.append((meeting_folder.name, calendar, owner))
        return Result([TeamsName("S2", "Priya Shah", 30.0, 0.95)], True, ["Board Room 2"])

    monkeypatch.setattr(teams_naming, "calendar_lookup", lambda db: lambda: "the calendar")
    monkeypatch.setattr(teams_naming, "find_names", find_names)
    view._teams_button.click()
    assert "Asking Microsoft 365" in view._teams_note.text() and not view._teams_button.isEnabled()
    _wait_for_teams(window)

    assert asked == [("meeting", "the calendar", "Alex")]
    speaker = view.transcript.speaker("S2")
    assert (speaker["name"], speaker["named_from"]) == ("Priya Shah", "teams")
    assert window.db.person_with_email("priya.shah@example.org").id == speaker["person_id"]
    assert [v.name for v in window.db.voiceprints()] == ["Priya Shah"]
    note = view._teams_note.text()
    assert note.startswith("Named from the Teams transcript: Priya Shah.") and "Board Room 2" in note
    assert view._teams_button.isEnabled()
    labels = [label.text() for label in view.findChildren(QLabel)]
    assert "(named from the Teams transcript)" in labels


def test_no_teams_transcript_or_a_refusal_is_only_mentioned(window, tmp_path, monkeypatch):
    from app.graph_calendar import CalendarError
    from app.ui import teams_naming

    folder = _teams_meeting(window, tmp_path)
    _sign_in_with_transcripts(window)
    window.open_transcript(str(folder))
    view = window.transcript_view
    monkeypatch.setattr(teams_naming, "calendar_lookup", lambda db: lambda: "the calendar")

    monkeypatch.setattr(teams_naming, "find_names", lambda folder, calendar, owner: None)
    window.name_from_teams(str(folder), asked=True)
    _wait_for_teams(window)
    assert view._teams_note.text() == teams_naming.NO_TRANSCRIPT and view.transcript.speaker("S2")["name"] is None

    def refused(folder, calendar, owner):
        raise CalendarError("This sign-in does not allow reading Teams transcripts.")

    monkeypatch.setattr(teams_naming, "find_names", refused)
    window.name_from_teams(str(folder), asked=True)
    _wait_for_teams(window)
    assert view._teams_note.text() == "This sign-in does not allow reading Teams transcripts."
    assert window.db.voiceprints() == []


def test_a_meeting_with_no_teams_link_is_never_asked_about(window, tmp_path, monkeypatch):
    from app.ui import teams_naming

    folder = _teams_meeting(window, tmp_path, invite=False)
    _sign_in_with_transcripts(window)
    monkeypatch.setattr(teams_naming, "find_names", lambda *args: pytest.fail("Microsoft 365 must not be asked"))
    window.open_transcript(str(folder))
    assert window.transcript_view._teams_button.isHidden()
    window.name_from_teams(str(folder))
    assert window._teams_worker is None


def test_a_voice_matched_to_someone_not_invited_says_so(window, tmp_path):
    from app.ui.transcript_view import how_named

    assert how_named({"match": {"score": 0.9, "invited": False}}) == "(named automatically; not on the invite)"
    assert how_named({"match": {"score": 0.9, "invited": True}}) == "(named automatically)"
    assert how_named({"match": {"score": 0.9}}) == "(named automatically)"
    assert how_named({"named_from": "teams"}) == "(named from the Teams transcript)"


# The processing server (app/remote.py)


def _recorded_meeting(window, tmp_path) -> str:
    folder = tmp_path / "data" / "meetings" / "2026-12-14_09-00-00"
    folder.mkdir(parents=True)
    (folder / "meeting.json").write_text(json.dumps({"mode": "own-laptop", "duration": 1.0}), encoding="utf-8")
    sf.write(str(folder / "mic.flac"), np.zeros(16_000, dtype=np.float32), 16_000, format="FLAC")
    window.db.add_meeting(folder, "2026-12-14T09:00:00+10:00", "own-laptop", "recorded")
    return str(folder)


def _no_server_there(window, fallback: str) -> None:
    import socket

    from app import remote

    with socket.socket() as probe:  # a port with nothing listening on it
        probe.bind(("127.0.0.1", 0))
        address = f"http://127.0.0.1:{probe.getsockname()[1]}"
    window.db.set_setting(remote.WHERE_SETTING, remote.SERVER)
    window.db.set_setting(remote.ADDRESS_SETTING, address)
    window.db.set_setting(remote.FALLBACK_SETTING, fallback)
    remote.save_key(window.db, window._data_dir, "aw_key", address)


def _wait_for(qapp, condition, seconds: float = 30) -> None:
    import time

    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.02)
    assert condition()


def test_a_meeting_waits_for_the_processing_server_when_settings_say_so(window, qapp, tmp_path):
    from app import remote

    _no_server_there(window, remote.WAIT)
    folder = _recorded_meeting(window, tmp_path)
    window.process(folder)
    _wait_for(qapp, lambda: not window.processing_view.is_running)
    assert window._meeting_for(folder).status == "server-wait"
    row = next(window._list.item(i) for i in range(window._list.count()) if window._list.item(i).data(Qt.ItemDataRole.UserRole) is not None)
    assert row.text().endswith("waiting for server")  # the first row is its group's heading
    assert window._server_timer.isActive()  # it is sent once the server answers again

    sent = []
    window.process = sent.append
    window._server_checked(True)
    assert sent == [folder]


def test_this_laptop_takes_over_when_the_processing_server_cannot_be_reached(window, qapp, tmp_path, monkeypatch):
    from app import remote
    from app.ui import processing as processing_module

    _no_server_there(window, remote.LAPTOP)
    monkeypatch.setattr(processing_module, "models_ready", lambda: True)
    started = []
    monkeypatch.setattr(ProcessingView, "_start_process", lambda self: started.append((self._folder, self.steps.current)))
    folder = _recorded_meeting(window, tmp_path)
    window.process(folder)
    window.processing_view.steps.take({"stage": "transcribe"})  # as if the server had got that far
    _wait_for(qapp, lambda: started)
    assert started == [(folder, -1)]  # the laptop's steps start again from the first
    assert "Processed on this laptop instead" in window.processing_view.toolTip()


def test_no_live_worker_while_recording_for_the_processing_server(window, tmp_path, monkeypatch):
    from app import remote

    monkeypatch.setattr(record_module, "models_ready", lambda: True)
    window.db.set_setting(remote.WHERE_SETTING, remote.SERVER)
    assert _real_live_feed(window.db, tmp_path, "own-laptop") is None


def test_the_panel_says_how_many_are_ahead_on_the_server():
    assert describe('{"stage": "queued", "ahead": 2}') == ("Waiting its turn on the processing server (2 ahead)", None)
    assert describe('{"stage": "queued", "ahead": 0}') == ("Waiting its turn on the processing server", None)
    assert describe('{"stage": "upload"}') == ("Sending the recording to the processing server", None)


def test_settings_need_an_https_address_and_a_key_for_the_processing_server(window, monkeypatch):
    from app import remote

    warnings = []
    monkeypatch.setattr(settings_module.QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: warnings.append(text)))
    dialog = SettingsDialog(window.db)
    dialog._show_page(0)
    dialog._where.setCurrentIndex(dialog._where.findData(remote.SERVER))
    dialog._server_address.setText("http://afterword.example.org")
    dialog.accept()
    assert dialog.result() == 0 and dialog.page() == dialog._server_page and "https://" in warnings[-1]
    dialog._server_address.setText("https://afterword.example.org:8443")
    dialog.accept()
    assert dialog.result() == 0 and "key" in warnings[-1]
    dialog._server_fingerprint.setText("not a fingerprint")
    dialog._server_key.setText("aw_the-key")
    dialog.accept()
    assert dialog.result() == 0 and "fingerprint" in warnings[-1]
    dialog._server_fingerprint.setText("")
    dialog._server_fallback.setCurrentIndex(dialog._server_fallback.findData(remote.WAIT))
    dialog.accept()
    assert dialog.result() == 1
    assert remote.use_server(window.db) and remote.fallback(window.db) == remote.WAIT
    assert remote.saved_key(window.db, window._data_dir, "https://afterword.example.org:8443") == "aw_the-key"

    dialog = SettingsDialog(window.db)  # back to this laptop: the server's settings are kept for next time
    dialog._where.setCurrentIndex(dialog._where.findData(remote.LAPTOP))
    dialog.accept()
    assert not remote.use_server(window.db) and remote.address(window.db) == "https://afterword.example.org:8443"
    SettingsDialog._last_page = 0


def test_the_processing_server_test_says_what_it_found():
    from app import remote

    assert settings_module.server_message({"version": "0.2.23", "queued": 1, "running": 1}) == (
        "Connected to the processing server (Afterword 0.2.23): 2 meetings being processed or waiting."
    )
    assert settings_module.server_message(remote.ServerError("No answer.")) == "No answer."

def test_a_server_that_refuses_is_not_waited_for(window, qapp, tmp_path, monkeypatch):
    from app import remote

    warnings = []
    monkeypatch.setattr(main_module.QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: warnings.append(text)))
    window.db.set_setting(remote.WHERE_SETTING, remote.SERVER)
    window.db.set_setting(remote.ADDRESS_SETTING, "https://afterword.example.org:8443")  # no key saved for it
    window.db.set_setting(remote.FALLBACK_SETTING, remote.WAIT)
    folder = _recorded_meeting(window, tmp_path)
    window.process(folder)
    _wait_for(qapp, lambda: not window.processing_view.is_running)
    assert window._meeting_for(folder).status == "failed"  # says why, rather than waiting for ever
    assert "No key is saved" in warnings[-1] and "recording is kept" in warnings[-1]


def test_meetings_waiting_for_the_server_go_once_waiting_cannot_help(window, tmp_path):
    from app import remote

    folder = _recorded_meeting(window, tmp_path)
    window.db.set_meeting_status(window._meeting_for(folder).id, "server-wait")
    window.db.set_setting(remote.WHERE_SETTING, remote.LAPTOP)  # switched back to this laptop
    sent = []
    window.process = sent.append
    window._check_server()
    assert sent == [folder]

def test_sharing_people_runs_in_step_from_the_window_and_stops_with_it(window, qapp):
    from app import library_sync

    assert window._library_sync is None  # off by default: no thread at all
    window.db.set_setting(library_sync.ON_SETTING, "1")
    window._start_library_sync()
    thread = window._library_sync
    assert thread is not None and thread.is_alive()
    deadline = time.monotonic() + 10
    while not thread.status and time.monotonic() < deadline:
        time.sleep(0.02)
    assert thread.status.startswith("The processing server is not set up")  # and the app goes on without it
    window._start_library_sync()  # Settings saved again: the same thread, woken
    assert window._library_sync is thread
    window.show_people()
    window._library_relay.changed.emit()  # from the thread: the People page reads the people again
    qapp.processEvents()
    window.shut_down()
    thread.join(10)
    assert not thread.is_alive()

def test_a_meeting_from_another_computer_says_where_it_was_recorded_and_where_its_sound_is(window, tmp_path):
    from app.store.ids import MEETING, new_uid
    from app.ui.main_window import _DETAILS, has_sound, library_origin

    folder = tmp_path / "meetings" / "2026-12-15_093000"
    folder.mkdir(parents=True)
    (folder / "transcript.json").write_text('{"speakers": [], "turns": []}', encoding="utf-8")
    uid = new_uid(MEETING)
    window.db.add_meeting(folder, "2026-12-15T09:30:00+11:00", "board-room", "done", uid=uid)
    meeting = next(m for m in window.db.meetings() if m.uid == uid)
    assert library_origin(meeting, window.db.library_meetings()) is None  # this computer's own
    window.db.set_library_meeting(uid, sent="[]", device="Laptop B", ours=False)
    assert library_origin(meeting, window.db.library_meetings()) == "Laptop B" and not has_sound(meeting)
    window.refresh_meetings()
    rows = [window._list.item(i) for i in range(window._list.count())]
    row = next(item for item in rows if item.data(Qt.ItemDataRole.UserRole) == meeting.id)
    assert "sound on the server" in row.data(_DETAILS)[1] and "Recorded on Laptop B" in row.toolTip()
    window.db.set_library_meeting(uid, ours=True)
    assert library_origin(meeting, window.db.library_meetings()) is None
