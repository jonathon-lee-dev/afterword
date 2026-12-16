"""Meetings an earlier run of the app left unfinished are processed at the next start, without a click
(MainWindow.process_unfinished)."""

import json
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from app.ui import main_window as main_module
from app.ui.main_window import LEFT_AT_CLOSE_SETTING, TRIED_AT_START_SETTING, MainWindow

from test_ui import qapp, window  # noqa: F401 - the main window, as the UI tests make it


def _meeting(window, tmp_path, name, status, sound=True, transcript=False):  # noqa: F811
    folder = tmp_path / name
    folder.mkdir()
    (folder / "meeting.json").write_text(json.dumps({"mode": "own-laptop", "duration": None}), encoding="utf-8")
    if sound:
        (folder / "mic.flac").write_bytes(b"fLaC")
    if transcript:
        (folder / "transcript.json").write_text(json.dumps({"turns": [], "speakers": []}), encoding="utf-8")
    window.db.add_meeting(folder, f"2026-12-0{len(window.db.meetings()) + 1}T09:30:00+11:00", "own-laptop", status)
    return str(folder)


def _processed(window, monkeypatch):  # noqa: F811
    started = []
    monkeypatch.setattr(window, "process", started.append)
    return started


def test_a_recording_cut_short_and_a_run_cut_short_are_processed_at_the_next_start(window, tmp_path, monkeypatch):  # noqa: F811
    crashed = _meeting(window, tmp_path, "crashed", "recording")  # a crash or a power cut mid-meeting
    half_done = _meeting(window, tmp_path, "half-done", "processing")  # the app closed while processing it
    started = _processed(window, monkeypatch)
    assert window.process_unfinished() == [crashed, half_done]  # the oldest first
    assert started == [crashed, half_done]


def test_meetings_the_user_left_alone_are_not_started(window, tmp_path, monkeypatch):  # noqa: F811
    _meeting(window, tmp_path, "stopped-by-hand", "recorded")  # processing stopped, or never asked for
    _meeting(window, tmp_path, "failed", "failed")  # needs a look, not another go
    _meeting(window, tmp_path, "done", "done", transcript=True)
    _meeting(window, tmp_path, "again-cut-short", "processing", transcript=True)  # it has a transcript to read
    _meeting(window, tmp_path, "no-sound", "recording", sound=False)
    _meeting(window, tmp_path, "waiting-for-server", "server-wait")
    started = _processed(window, monkeypatch)
    assert window.process_unfinished() == [] and started == []


def test_each_meeting_is_started_by_itself_only_once(window, tmp_path, monkeypatch):  # noqa: F811
    """One that cuts the app short every time (it runs the computer out of memory, say) must not start
    again at every start: after one go it waits for a click, as it did before."""
    crashed = _meeting(window, tmp_path, "crashed", "recording")
    started = _processed(window, monkeypatch)
    assert window.process_unfinished() == [crashed]
    assert window.process_unfinished() == []  # still "recording" in the list, as after another crash
    assert started == [crashed]
    assert json.loads(window.db.get_setting(TRIED_AT_START_SETTING)) == [crashed]


def test_a_recording_stopped_by_the_app_closing_is_processed_at_the_next_start(window, tmp_path, monkeypatch):  # noqa: F811
    """Windows restarting for updates in the middle of a meeting: the recording is stopped properly as the
    app closes, and the next start processes it."""
    monkeypatch.setattr(window, "process", lambda folder: None)
    window.record_view.start()
    folder = window.db.meetings()[0].folder
    Path(folder, "mic.flac").touch()
    window.shut_down()

    again = MainWindow()  # the next start, on the same data
    started = _processed(again, monkeypatch)
    assert again.db.meetings()[0].status == "recorded"
    assert again.process_unfinished() == [folder] and started == [folder]
    assert json.loads(again.db.get_setting(LEFT_AT_CLOSE_SETTING)) == []
    assert again.process_unfinished() == []
    again.db.close()


def test_a_recording_stopped_to_quit_and_meetings_still_waiting_are_processed_at_the_next_start(window, tmp_path, monkeypatch):  # noqa: F811
    waiting = _meeting(window, tmp_path, "waiting", "recorded")
    monkeypatch.setattr(main_module.QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(window, "process", lambda folder: None)
    window.record_view.start()
    recording = window.db.meetings()[0].folder
    Path(recording, "mic.flac").touch()
    window._queue.append(waiting)  # behind the meeting being processed when Quit was chosen
    assert window._confirm_quit()
    window.shut_down()

    again = MainWindow()
    started = _processed(again, monkeypatch)
    assert sorted(again.process_unfinished()) == sorted([waiting, recording])
    assert len(started) == 2
    again.db.close()


def test_nothing_is_started_while_it_is_being_recorded_processed_or_queued(window, tmp_path, monkeypatch):  # noqa: F811
    recording = _meeting(window, tmp_path, "recording-now", "recording")
    processing = _meeting(window, tmp_path, "processing-now", "processing")
    queued = _meeting(window, tmp_path, "queued", "processing")
    window._recording_folder, window._processing_folder = recording, processing
    window._queue.append(queued)
    started = _processed(window, monkeypatch)
    assert window.process_unfinished() == [] and started == []
    window._recording_folder = window._processing_folder = None
    window._queue.clear()


def test_a_list_that_cannot_be_read_is_taken_as_empty(window, tmp_path, monkeypatch):  # noqa: F811
    window.db.set_setting(LEFT_AT_CLOSE_SETTING, "not json")
    window.db.set_setting(TRIED_AT_START_SETTING, '{"a": 1}')
    crashed = _meeting(window, tmp_path, "crashed", "recording")
    started = _processed(window, monkeypatch)
    assert window.process_unfinished() == [crashed] and started == [crashed]
