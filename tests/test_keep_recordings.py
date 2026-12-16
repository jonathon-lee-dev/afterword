"""How long this computer keeps meetings' recordings (app/keep_recordings.py): for good unless a time is chosen
in Settings; then a processed meeting's sound goes after that many days and everything else stays."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

pytest.importorskip("fastapi")

from app import keep_recordings, library_meetings, library_sync  # noqa: E402
from app.store.db import Database  # noqa: E402
from app.store.ids import MEETING, new_uid  # noqa: E402
from app.store.paths import MEETINGS_DIR, TRANSCRIPT_JSON, new_meeting_folder  # noqa: E402
from app.ui.settings_dialog import SettingsDialog  # noqa: E402
from tests.test_shared_library import config, keys, server  # noqa: E402,F401
from tests.test_shared_meetings import Sharing  # noqa: E402
from tests.test_ui import qapp, window  # noqa: E402,F401

NOW = datetime(2026, 12, 16, 9, 0).astimezone()


def _meeting(db: Database, data: Path, days_old: float, status="done", uid=None, transcript=True, started_at=True):
    started = NOW - timedelta(days=days_old)
    folder = new_meeting_folder(data / MEETINGS_DIR, started)
    if transcript:
        (folder / TRANSCRIPT_JSON).write_text('{"speakers": [], "turns": []}', encoding="utf-8")
    for name in ("mic.flac", "system.flac"):
        sf.write(str(folder / name), np.zeros(1600, dtype=np.float32), 16_000, format="FLAC")
    db.add_meeting(folder, started.isoformat() if started_at else None, "board-room", status, uid=uid)
    return folder


def _sound(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.glob("*.flac"))


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("AFTERWORD_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))  # Settings reads the Startup folder from here
    database = Database(tmp_path / "data" / "app.db")
    yield database
    database.close()


def test_recordings_are_kept_for_good_unless_a_time_is_chosen(db, tmp_path):
    old = _meeting(db, tmp_path / "data", 400)
    assert keep_recordings.days(db) == 0
    assert keep_recordings.delete_old_recordings(db, now=NOW) == 0
    assert _sound(old) == ["mic.flac", "system.flac"]

    db.set_setting(keep_recordings.DAYS_SETTING, "30")
    assert keep_recordings.delete_old_recordings(db, now=NOW) == 1
    assert _sound(old) == [] and (old / TRANSCRIPT_JSON).is_file()  # only the sound goes
    assert keep_recordings.delete_old_recordings(db, now=NOW) == 0  # nothing left to do

    # Said to be deleted here only when the time chosen explains it: not a newer meeting that has no sound.
    newer = _meeting(db, tmp_path / "data", 5)
    for path in newer.glob("*.flac"):
        path.unlink()
    meetings = {m.folder: m for m in db.meetings()}
    assert keep_recordings.deleted_here(db, meetings[str(old)], NOW)
    assert not keep_recordings.deleted_here(db, meetings[str(newer)], NOW)
    db.set_setting(keep_recordings.DAYS_SETTING, "0")
    assert not keep_recordings.deleted_here(db, meetings[str(old)], NOW)


def test_only_old_processed_meetings_lose_their_recording(db, tmp_path):
    data = tmp_path / "data"
    db.set_setting(keep_recordings.DAYS_SETTING, "30")
    recent = _meeting(db, data, 29)
    unprocessed = _meeting(db, data, 40, status="recorded")
    failed = _meeting(db, data, 41, status="failed")
    no_transcript = _meeting(db, data, 42, transcript=False)
    open_here = _meeting(db, data, 43)
    from_its_folder = _meeting(db, data, 44, started_at=False)  # no start saved: its folder's name says
    old = _meeting(db, data, 45)
    assert keep_recordings.delete_old_recordings(db, keep={str(open_here)}, now=NOW) == 2
    assert _sound(old) == [] and _sound(from_its_folder) == []
    for folder in (recent, unprocessed, failed, no_transcript, open_here):
        assert _sound(folder) == ["mic.flac", "system.flac"], folder.name


def test_a_recording_in_use_stays_and_goes_at_a_later_look(db, tmp_path, monkeypatch):
    db.set_setting(keep_recordings.DAYS_SETTING, "7")
    folder = _meeting(db, tmp_path / "data", 10)
    real_unlink = Path.unlink

    def in_use(path, missing_ok=False):
        if path.name == "mic.flac":
            raise PermissionError(32, "The file is being used by another process")
        return real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", in_use)
    assert keep_recordings.delete_old_recordings(db, now=NOW) == 1
    assert _sound(folder) == ["mic.flac"]
    monkeypatch.setattr(Path, "unlink", real_unlink)
    keep_recordings.delete_old_recordings(db, now=NOW)
    assert _sound(folder) == []


@pytest.fixture
def a(tmp_path, server, keys):  # noqa: F811
    laptop = Sharing(tmp_path, "a", server.address, keys[0])
    yield laptop
    laptop.db.close()


def test_a_shared_meeting_keeps_its_recording_until_the_server_has_it_and_fetches_it_again_when_opened(a):
    a.db.set_setting(keep_recordings.DAYS_SETTING, "30")
    uid = new_uid(MEETING)
    folder = _meeting(a.db, a.data, 60, uid=uid)
    (folder / "meeting.json").write_text(json.dumps({"uid": uid, "mode": "board-room"}), encoding="utf-8")
    assert library_sync.meetings_on(a.db)
    assert keep_recordings.delete_old_recordings(a.db, now=NOW) == 0  # not sent yet: kept
    assert _sound(folder) == ["mic.flac", "system.flac"]
    a.sync()
    a.sync()
    a.sync()  # one track a pass, after the small files
    assert {row[1] for row in a.db.library_files(uid)} >= {"mic.flac", "system.flac"}
    original = (folder / "mic.flac").read_bytes()

    assert keep_recordings.delete_old_recordings(a.db, now=NOW) == 1
    assert _sound(folder) == []
    assert uid in a.db.sound_in_library()
    assert not a.sync()  # nothing sent back, and nothing fetched while the meeting is not opened
    assert _sound(folder) == []
    a.wanted.add(uid)  # opened here
    a.sync()
    assert (folder / "mic.flac").read_bytes() == original and _sound(folder) == ["mic.flac", "system.flac"]


def test_settings_offer_the_times_and_ask_before_deleting_recordings(qapp, db, tmp_path, monkeypatch):  # noqa: F811
    _meeting(db, tmp_path / "data", 100)
    _meeting(db, tmp_path / "data", 10)
    db.set_owner("Alex")
    dialog = SettingsDialog(db)
    assert [dialog._keep.itemText(i) for i in range(dialog._keep.count())] == [label for _, label, _ in keep_recordings.CHOICES]
    assert dialog._keep.currentText() == "For good"

    asked = []

    def answer(reply):
        def question(parent, title, text, buttons=None, default=None):
            asked.append(text)
            return reply

        monkeypatch.setattr(QMessageBox, "question", staticmethod(question))

    answer(QMessageBox.StandardButton.No)
    dialog._keep.setCurrentIndex(dialog._keep.findData(90))
    dialog.accept()
    assert "the 1 meeting more than 90 days old" in asked[-1] and "transcripts" in asked[-1]
    assert keep_recordings.days(db) == 0 and dialog._keep.currentData() == 0  # still open, put back
    answer(QMessageBox.StandardButton.Yes)
    dialog._keep.setCurrentIndex(dialog._keep.findData(90))
    dialog.accept()
    assert keep_recordings.days(db) == 90

    asked.clear()
    dialog = SettingsDialog(db)
    assert dialog._keep.currentText() == "For 90 days"
    dialog._keep.setCurrentIndex(dialog._keep.findData(365))  # longer: nothing goes, nothing asked
    dialog.accept()
    assert keep_recordings.days(db) == 365 and asked == []

    db.set_setting(keep_recordings.DAYS_SETTING, "45")  # set some other way: shown, and kept unless changed
    assert SettingsDialog(db)._keep.currentText() == "For 45 days"


def test_the_window_deletes_old_recordings_but_not_the_open_meetings_and_says_so(window, tmp_path, monkeypatch):  # noqa: F811
    from app.ui.main_window import _DETAILS

    data = tmp_path / "data"
    days_old = (datetime.now().astimezone() - NOW).days + 60  # 60 days before the real today
    open_one = _meeting(window.db, data, days_old)
    old = _meeting(window.db, data, days_old + 1)
    window.open_transcript(str(open_one))
    assert window.drop_old_recordings() == 0  # kept for good: nothing to do
    window.db.set_setting(keep_recordings.DAYS_SETTING, "30")
    assert window.drop_old_recordings() == 1
    assert _sound(old) == [] and _sound(open_one) == ["mic.flac", "system.flac"]

    meeting = next(m for m in window.db.meetings() if m.folder == str(old))
    rows = [window._list.item(i) for i in range(window._list.count())]
    row = next(item for item in rows if item.data(Qt.ItemDataRole.UserRole) == meeting.id)
    assert "sound no longer kept" in row.data(_DETAILS)[1]

    told = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text, *_: told.append(text)))
    processed = []
    monkeypatch.setattr(window, "process", lambda folder, *args, **kwargs: processed.append(folder))
    window.reprocess(str(old))
    assert processed == [] and "no longer kept" in told[-1]

    window.open_transcript(str(old))
    assert not window.transcript_view.sound_on_server
    said = []
    monkeypatch.setattr(window.transcript_view, "_say", said.append)
    window.transcript_view._say_if_no_sound("mic")
    assert "no longer kept" in said[-1]
