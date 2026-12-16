"""Settings that act on a click (removing a key, signing out, signing in) and the plainer choices: how sure the
app must be to name a voice, your own name, and adding a vocabulary row."""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QApplication, QMessageBox  # noqa: E402

from app import remote  # noqa: E402
from app.store.db import Database  # noqa: E402
from app.ui import settings_dialog as settings_module  # noqa: E402
from app.ui.settings_dialog import NAMING_CHOICES, SettingsDialog  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def delete_windows(qapp):
    """Delete the windows a test made, before the application goes (see test_summary.py)."""
    before = set(QApplication.topLevelWidgets())
    yield
    for widget in QApplication.topLevelWidgets():
        if widget not in before:
            widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    monkeypatch.setenv("AFTERWORD_DATA", str(folder))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    return folder


@pytest.fixture
def db(data):
    database = Database(data / "app.db")
    database.set_owner("Alex")
    yield database
    database.close()


def _answer(monkeypatch, reply, asked=None):
    def question(parent, title, text, buttons=None, default=None):
        if asked is not None:
            asked.append((text, default))
        return reply

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))


# How sure the app must be to name a voice


def test_naming_is_a_plain_choice_with_normal_the_apps_own_thresholds(qapp, db):
    dialog = SettingsDialog(db)
    assert [dialog._naming.itemText(i).split(":")[0] for i in range(dialog._naming.count())] == ["Stricter", "Normal", "Looser"]
    assert dialog._naming.currentText() == "Normal"
    stricter, normal, looser = (choice[1:] for choice in NAMING_CHOICES)
    assert stricter[0] > normal[0] > looser[0] and stricter[1] > normal[1] > looser[1]
    dialog._naming.setCurrentIndex(2)
    dialog.accept()
    assert (db.get_setting("match_threshold"), db.get_setting("match_margin")) == ("0.6", "0.1")
    assert SettingsDialog(db)._naming.currentText().startswith("Looser")


def test_a_saved_value_that_is_no_choice_is_shown_and_kept(qapp, db):
    db.set_setting("match_threshold", "0.75")
    dialog = SettingsDialog(db)
    assert dialog._naming.currentText() == "Custom (a match of at least 0.75, ahead of the next person by 0.15)"
    dialog.accept()
    assert (db.get_setting("match_threshold"), db.get_setting("match_margin")) == ("0.75", "0.15")


# Your own name


def test_your_name_cannot_become_someone_elses(qapp, db, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: warnings.append(text)))
    priya = db.get_or_add_person("Priya")
    dialog = SettingsDialog(db)
    dialog._owner.setText("priya")
    dialog.accept()
    assert warnings and warnings[0].startswith("Someone on the People page is already called Priya.")
    assert db.owner().name == "Alex" and not db.person(priya.id).is_owner and dialog.result() == 0
    dialog._owner.setText("Alexandra")
    dialog.accept()
    assert db.owner().name == "Alexandra"


# The vocabulary


def test_adding_a_vocabulary_row_starts_typing_in_it(qapp, db):
    dialog = SettingsDialog(db)
    dialog._add_blank_vocabulary_row()
    table = dialog._vocabulary
    assert table.rowCount() == 1 and (table.currentRow(), table.currentColumn()) == (0, 0)
    assert table.state() == QAbstractItemView.State.EditingState


# Acting on a click asks first


def test_removing_the_processing_servers_key_asks_first(qapp, db, data, monkeypatch):
    remote.save_key(db, data, "aw_key", "https://server.example.org")
    dialog = SettingsDialog(db)
    asked = []
    _answer(monkeypatch, QMessageBox.StandardButton.No, asked)
    dialog._remove_server_key.click()
    assert remote.has_key(data) and asked[0][1] == QMessageBox.StandardButton.No
    _answer(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._remove_server_key.click()
    assert not remote.has_key(data)


# Signing in to Microsoft 365


class _Calendar:
    def sign_in(self):
        return "me@example.org"


def test_cancel_after_signing_in_keeps_the_microsoft_365_settings_as_they_were(qapp, db, monkeypatch):
    monkeypatch.setattr(settings_module, "open_calendar", lambda client_id, tenant, transcripts=False: _Calendar())
    dialog = SettingsDialog(db)
    dialog._client_id.setText("0000-app-id")
    dialog._start_sign_in()
    dialog._sign_in_worker.wait(5000)
    QApplication.processEvents()
    assert dialog._sign_out.isEnabled()
    dialog.reject()
    assert db.get_setting("graph_client_id", "") == "" and db.get_setting("graph_account", "") == ""


def test_a_sign_in_still_waiting_when_settings_closes_is_not_heard_from(qapp, db, monkeypatch):
    import threading

    release = threading.Event()

    class Slow:
        def sign_in(self):
            release.wait(10)
            return "me@example.org"

    monkeypatch.setattr(settings_module, "open_calendar", lambda client_id, tenant, transcripts=False: Slow())
    dialog = SettingsDialog(db)
    dialog._client_id.setText("0000-app-id")
    dialog._start_sign_in()
    worker = dialog._sign_in_worker
    dialog.reject()
    dialog.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    release.set()  # the browser is finished with after all, once Settings has gone
    assert worker.wait(5000)
    QApplication.processEvents()
    assert db.get_setting("graph_account", "") == ""


def test_a_sign_in_never_finished_does_not_stop_the_app_ending_cleanly(tmp_path):
    """The browser is left open for ever: Settings closes and is deleted, and the app quits and ends without
    a crash (a QThread deleted while it ran would stop it)."""
    script = textwrap.dedent(
        """
        import threading
        import shiboken6
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication
        from app.store.db import Database
        from app.ui import settings_dialog

        never = threading.Event()

        class Calendar:
            def sign_in(self):
                never.wait()  # the browser is never finished with

        settings_dialog.open_calendar = lambda client_id, tenant, transcripts=False: Calendar()
        app = QApplication([])
        db = Database(DATA + "/app.db")
        dialog = settings_dialog.SettingsDialog(db)
        dialog._client_id.setText("0000-app-id")
        dialog._start_sign_in()
        assert dialog._sign_in_worker.isRunning()
        dialog.reject()
        dialog.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not shiboken6.isValid(dialog)
        db.close()
        app.quit()
        del app
        print("ended cleanly")
        """
    ).replace("DATA", repr(str(tmp_path)))
    environment = dict(
        os.environ, AFTERWORD_DATA=str(tmp_path), APPDATA=str(tmp_path / "roaming"), QT_QPA_PLATFORM="offscreen",
        PYTHONPATH=str(Path(__file__).resolve().parents[1]), PYTHONUTF8="1",
    )
    ended = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120, env=environment)
    assert ended.returncode == 0, ended.stderr
    assert "ended cleanly" in ended.stdout

# Sharing people and voices through the processing server (app/library_sync.py)


def test_sharing_people_is_off_until_ticked_and_confirmed_once(qapp, db, data, monkeypatch):
    from app import library_sync

    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: warnings.append(text)))
    dialog = SettingsDialog(db)
    assert not dialog._library.isChecked() and dialog._library_status.isHidden()
    dialog._library.setChecked(True)
    dialog.accept()  # no server set up yet
    assert warnings and warnings[0].startswith("To use the processing server:") and dialog.result() == 0
    assert not library_sync.is_on(db)

    dialog._server_address.setText("https://afterword.example.org")
    dialog._server_key.setText("aw_test")
    asked = []
    _answer(monkeypatch, QMessageBox.StandardButton.No, asked)
    dialog.accept()
    assert asked[0][0].startswith("Share the 1 person and 0 voiceprints on this laptop")
    assert "delete it on every computer" in asked[0][0] and asked[0][1] == QMessageBox.StandardButton.No
    assert not dialog._library.isChecked() and dialog.result() == 0 and not library_sync.is_on(db)

    dialog._library.setChecked(True)
    _answer(monkeypatch, QMessageBox.StandardButton.Yes, asked)
    dialog.accept()
    assert library_sync.is_on(db) and remote.address(db) == "https://afterword.example.org"
    assert not remote.use_server(db)  # sharing does not send meetings to the server to be processed

    asked.clear()
    again = SettingsDialog(db, library_status="In step with the shared library (checked at 10:00).")
    assert again._library.isChecked() and again._library_status.text().startswith("In step")
    again.accept()
    assert asked == [] and library_sync.is_on(db)  # asked only when first ticked
    again = SettingsDialog(db)
    again._library.setChecked(False)
    again.accept()
    assert not library_sync.is_on(db)

def test_sharing_meetings_needs_people_shared_and_is_confirmed_once_with_what_it_sends(qapp, db, data, monkeypatch):
    from app import library_meetings, library_sync

    dialog = SettingsDialog(db)
    assert not dialog._library_meetings.isChecked() and not dialog._library_meetings.isEnabled()
    dialog._library.setChecked(True)
    assert dialog._library_meetings.isEnabled()
    dialog._library_meetings.setChecked(True)
    dialog._server_address.setText("https://afterword.example.org")
    dialog._server_key.setText("aw_test")
    monkeypatch.setattr(library_meetings, "upload_size", lambda db: (3, 250 * 1024**2))
    asked = []
    replies = iter([QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No])

    def question(parent, title, text, buttons=None, default=None):
        asked.append(text)
        return next(replies)

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    dialog.accept()  # yes to people, no to meetings
    assert asked[1].startswith("Send the 3 processed meetings on this laptop (250 MB, recordings included)")
    assert not dialog._library_meetings.isChecked() and dialog.result() == 0
    _answer(monkeypatch, QMessageBox.StandardButton.Yes, asked)
    dialog._library_meetings.setChecked(True)
    dialog.accept()
    assert library_sync.meetings_on(db)
    asked.clear()
    again = SettingsDialog(db)
    again._library.setChecked(False)  # no sharing of people: no sharing of meetings either
    again.accept()
    assert asked == [] and not library_sync.is_on(db) and not library_sync.meetings_on(db)
