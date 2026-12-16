"""Installing a newer version from the zip file the user is sent: checking the chosen zip, starting the
install, and upgrading a database written by an older version. The installing itself is in
test_update_runner.py."""

import hashlib
import json
import sqlite3
import time
import zipfile
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox
from test_ui import qapp, window  # noqa: F401 - the main window, as the UI tests make it

from app import updates
from app.store import db as db_module
from app.store.db import Database, NewerDatabaseError
from app.ui import settings_dialog as settings_module


def test_versions_compare_as_numbers():
    assert updates.version_key("v0.2.10") > updates.version_key("0.2.9")
    assert updates.version_key("9" * 5000) > updates.version_key("0.2.9")  # past Python's limit on digits


# The chosen zip


def _zip(path: Path, version: str = "0.2.7", folder: str | None = None, leave_out: str = "", project_version: str | None = None) -> Path:
    """A zip shaped as scripts/package.ps1 makes it."""
    folder = folder or f"Afterword-{version}"
    files = {
        "app/__init__.py": f'__version__ = "{version}"\n',
        "pyproject.toml": f'[project]\nname = "afterword"\nversion = "{project_version or version}"\n',
        ".afterword-files": "app/__init__.py\npyproject.toml\n.afterword-files\n",
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{folder}/", "")
        for name, text in files.items():
            if name != leave_out:
                archive.writestr(f"{folder}/{name}", text)
    return path


def test_a_newer_zip_is_checked_and_copied(tmp_path):
    source = _zip(tmp_path / "Afterword-0.2.7.zip")
    folder = tmp_path / "update"
    folder.mkdir()
    (folder / "Afterword-0.2.5.zip").write_bytes(b"an older one")
    copy, version = updates.prepare(source, "0.2.6", folder)
    assert (copy, version) == (folder / "Afterword-0.2.7.zip", "0.2.7")
    assert copy.read_bytes() == source.read_bytes()
    assert source.is_file()  # the runner deletes the copy once installed, never the user's own file
    assert sorted(p.name for p in folder.iterdir()) == ["Afterword-0.2.7.zip"]


def test_the_version_comes_from_inside_the_zip_not_its_name(tmp_path):
    source = _zip(tmp_path / "Afterword-0.2.7 (1).zip", "0.2.8")  # a browser renamed it
    assert updates.prepare(source, "0.2.6", tmp_path / "update")[1] == "0.2.8"


def test_the_same_or_an_older_version_is_refused(tmp_path):
    source = _zip(tmp_path / "Afterword-0.2.7.zip")
    with pytest.raises(updates.UpdateError, match="already installed"):
        updates.prepare(source, "0.2.7", tmp_path / "update")
    with pytest.raises(updates.UpdateError, match="older than this one"):
        updates.prepare(source, "0.2.10", tmp_path / "update")
    assert list((tmp_path / "update").iterdir()) == []


@pytest.mark.parametrize("make", [
    lambda path: path.write_bytes(b"not a zip at all"),
    lambda path: _zip(path, leave_out=".afterword-files"),
    lambda path: _zip(path, leave_out="app/__init__.py"),
    lambda path: _zip(path, project_version="0.2.9"),
    lambda path: _zip(path, folder="Something-0.2.7"),
    lambda path: _zip(path, folder="Afterword-0.2.7 x"),
])
def test_a_zip_that_is_not_an_afterword_update_is_refused(tmp_path, make):
    source = tmp_path / "Afterword-0.2.7.zip"
    make(source)
    with pytest.raises(updates.UpdateError, match="not an Afterword update"):
        updates.prepare(source, "0.2.6", tmp_path / "update")
    assert list((tmp_path / "update").iterdir()) == []


def test_a_zip_with_two_folders_is_refused(tmp_path):
    source = _zip(tmp_path / "Afterword-0.2.7.zip")
    with zipfile.ZipFile(source, "a") as archive:
        archive.writestr("elsewhere/evil.txt", "x")
    with pytest.raises(updates.UpdateError, match="not an Afterword update"):
        updates.prepare(source, "0.2.6", tmp_path / "update")


def test_the_checksum_file_beside_it_must_match(tmp_path):
    source = _zip(tmp_path / "Afterword-0.2.7.zip")
    checksum = tmp_path / "Afterword-0.2.7.zip.sha256"
    checksum.write_text(f"{hashlib.sha256(source.read_bytes()).hexdigest().upper()}  Afterword-0.2.7.zip\n", encoding="utf-8")
    assert updates.prepare(source, "0.2.6", tmp_path / "update")[1] == "0.2.7"
    checksum.write_text("ab" * 32 + "  Afterword-0.2.7.zip\n", encoding="utf-8")
    with pytest.raises(updates.UpdateError, match="does not match its checksum file"):
        updates.prepare(source, "0.2.6", tmp_path / "refused")
    checksum.write_text("not a checksum", encoding="utf-8")
    with pytest.raises(updates.UpdateError, match="does not match its checksum file"):
        updates.prepare(source, "0.2.6", tmp_path / "refused")
    assert list((tmp_path / "refused").iterdir()) == []


MODEL = "speaker-diarization-community-1/config.yaml"


def _update_only_zip(path: Path, model: bytes) -> Path:
    """An update-only zip as scripts/package.ps1 makes it: the model is listed and hashed, but left out."""
    with zipfile.ZipFile(path, "w") as archive:
        folder = "Afterword-0.2.7"
        archive.writestr(f"{folder}/app/__init__.py", '__version__ = "0.2.7"\n')
        archive.writestr(f"{folder}/pyproject.toml", 'version = "0.2.7"\n')
        archive.writestr(f"{folder}/.afterword-files", f"app/__init__.py\npyproject.toml\n.afterword-files\nmodels/{MODEL}\nscripts/model_hashes.json\n")
        archive.writestr(f"{folder}/scripts/model_hashes.json", json.dumps({MODEL: hashlib.sha256(model).hexdigest()}))
    return path


def test_an_update_only_zip_needs_the_installed_model_it_was_tested_with(tmp_path):
    source = _update_only_zip(tmp_path / "Afterword-0.2.7-update.zip", b"the model")
    root = tmp_path / "Afterword"
    with pytest.raises(updates.UpdateError, match="needs models/speaker-diarization-community-1/config.yaml"):
        updates.prepare(source, "0.2.6", tmp_path / "update", root)  # no model installed
    (root / "models" / "speaker-diarization-community-1").mkdir(parents=True)
    (root / "models" / MODEL).write_bytes(b"an older model")
    with pytest.raises(updates.UpdateError, match="needs a different speaker-separation model"):
        updates.prepare(source, "0.2.6", tmp_path / "update", root)
    (root / "models" / MODEL).write_bytes(b"the model")
    assert updates.prepare(source, "0.2.6", tmp_path / "update", root) == (tmp_path / "update" / "Afterword-0.2.7.zip", "0.2.7")


def test_a_file_that_cannot_be_read_is_refused(tmp_path):
    with pytest.raises(updates.UpdateError, match="could not be read"):
        updates.prepare(tmp_path / "gone.zip", "0.2.6", tmp_path / "update")


# Installing


def _installed_copy(tmp_path) -> Path:
    """A folder as scripts/install.bat leaves it, with the Python .venv is built on."""
    root, home = tmp_path / "Afterword", tmp_path / "Python312"
    (root / ".venv" / "Scripts").mkdir(parents=True)
    (root / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    (root / ".venv" / "pyvenv.cfg").write_text(f"home = {home}\nversion_info = 3.12.10\n", encoding="utf-8")
    home.mkdir()
    (home / "pythonw.exe").write_bytes(b"")
    return root


def test_only_an_installed_copy_on_windows_updates_itself(tmp_path):
    root = _installed_copy(tmp_path)
    uv = lambda: ["uv"]  # noqa: E731
    assert updates.install_problem(root, "win32", uv) is None
    assert updates.venv_home(root) == tmp_path / "Python312"
    assert updates.install_problem(root, "darwin", uv)
    assert "uv" in updates.install_problem(root, "win32", lambda: None)
    (root / ".git").mkdir()
    assert "developer" in updates.install_problem(root, "win32", uv)
    assert "install" in updates.install_problem(tmp_path / "elsewhere", "win32", uv)


def test_start_install_hands_a_plan_to_a_copy_of_the_runner(tmp_path, monkeypatch):
    root = _installed_copy(tmp_path)
    data = tmp_path / "data"
    monkeypatch.setattr(updates, "install_problem", lambda root=None: None)
    monkeypatch.setattr(updates, "find_uv", lambda: [r"C:\uv\uv.exe"])
    started = []
    updates.start_install(tmp_path / "Afterword-0.2.7.zip", "0.2.7", 4321, root, data, launch=lambda *a, **k: started.append((a, k)))
    (command,), options = started[0]
    runner, plan_file = data / "update" / "update_runner.py", data / "update" / "plan.json"
    assert command == [str(tmp_path / "Python312" / "pythonw.exe"), "-I", str(runner), str(plan_file)]
    assert runner.read_text(encoding="utf-8") == updates.RUNNER.read_text(encoding="utf-8")
    assert "VIRTUAL_ENV" not in options["env"] and options["env"]["PYTHONUTF8"] == "1"
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    assert (plan["root"], plan["version"], plan["pid"], plan["installed"]) == (str(root), "0.2.7", 4321, updates.__version__)
    assert plan["install"][0]["command"] == [r"C:\uv\uv.exe", "sync", "--frozen", "--no-dev"]
    assert [step["command"][-1] for step in plan["install"][1:]] == ["scripts/setup_models.py", "scripts/make_exe.py"]
    assert plan["start"]["programs"][0].endswith("Afterword.exe")

    monkeypatch.setattr(updates, "install_problem", lambda root=None: "Not here.")
    with pytest.raises(updates.UpdateError, match="Not here"):
        updates.start_install(tmp_path / "Afterword-0.2.7.zip", "0.2.7", 4321, root, data, launch=lambda *a, **k: None)


def test_the_result_is_read_once(tmp_path):
    assert updates.take_result(tmp_path) is None
    (tmp_path / updates.RESULT_FILE).write_text('{"ok": true, "version": "0.2.7"}', encoding="utf-8")
    assert updates.take_result(tmp_path) == {"ok": True, "version": "0.2.7"}
    assert updates.take_result(tmp_path) is None




# Settings


@pytest.fixture
def dialog(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setenv("AFTERWORD_DATA", str(tmp_path / "data"))
    database = Database(tmp_path / "app.db")
    busy = []
    shown = settings_module.SettingsDialog(database, busy=lambda: busy[0] if busy else None)
    shown.busy = busy
    yield shown
    shown.reject()
    database.close()


def _choose(dialog) -> None:
    """Choose a file, and wait until the window has shown what the check found. It re-enables the button
    once it has (_prepare_done). Waiting for the thread alone, then handling events once, could look too
    soon on a busy computer: the full test run once saw "Checking the file…"."""
    dialog._choose_update()
    if dialog._prepare_worker is None:
        return
    deadline = time.monotonic() + 30
    while not dialog._install_file.isEnabled() and time.monotonic() < deadline:
        dialog._prepare_worker.wait(50)
        QApplication.processEvents()


def test_settings_says_why_this_copy_cannot_update_itself(dialog, monkeypatch):
    monkeypatch.setattr(updates, "install_problem", lambda: "This is a developer's copy.")
    monkeypatch.setattr(settings_module, "choose_update_file", lambda parent: pytest.fail("no file is asked for"))
    dialog._choose_update()
    assert dialog._update_result.text() == "This is a developer's copy." and dialog._restart.isHidden()


def test_settings_does_nothing_when_no_file_is_chosen(dialog, monkeypatch):
    monkeypatch.setattr(updates, "install_problem", lambda: None)
    monkeypatch.setattr(settings_module, "choose_update_file", lambda parent: "")
    _choose(dialog)
    assert dialog._prepare_worker is None and dialog._update_result.isHidden()


def test_settings_installs_a_chosen_zip_after_restart(dialog, monkeypatch, tmp_path):
    source = _zip(tmp_path / "Afterword-99.0.0.zip", "99.0.0")
    monkeypatch.setattr(updates, "install_problem", lambda: None)
    monkeypatch.setattr(settings_module, "choose_update_file", lambda parent: str(source))
    _choose(dialog)
    copy = tmp_path / "data" / "update" / "Afterword-99.0.0.zip"
    assert copy.is_file() and dialog._install_file.isEnabled() and not dialog._restart.isHidden()
    assert "99.0.0 is ready to install" in dialog._update_result.text()

    dialog.busy.append("A meeting is being recorded. Restart to update after it ends.")
    dialog._restart_to_update()
    assert dialog.update_to_install is None and dialog.result() == 0
    assert "being recorded" in dialog._update_result.text()

    dialog.busy.clear()
    dialog._restart_to_update()
    assert dialog.update_to_install == (copy, "99.0.0") and dialog.result() == 1


def test_settings_shows_why_a_zip_was_refused(dialog, monkeypatch, tmp_path):
    source = _zip(tmp_path / "Afterword-0.0.1.zip", "0.0.1")
    monkeypatch.setattr(updates, "install_problem", lambda: None)
    monkeypatch.setattr(settings_module, "choose_update_file", lambda parent: str(source))
    _choose(dialog)
    assert "older than this one" in dialog._update_result.text()
    assert dialog._restart.isHidden() and dialog._install_file.isEnabled() and dialog._ready is None


# The main window


def test_no_update_while_recording_or_processing(window, monkeypatch, tmp_path):
    assert window.update_blocker() is None
    monkeypatch.setattr(type(window.processing_view), "is_running", property(lambda view: True))
    assert "processed" in window.update_blocker()
    started, shown = [], []
    monkeypatch.setattr(updates, "start_install", lambda *args: started.append(args))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text, *_: shown.append(text)))
    window.install_update(tmp_path / "Afterword-0.2.7.zip", "0.2.7")
    assert started == [] and "processed" in shown[0]


def test_a_failed_start_keeps_the_app_open(window, monkeypatch, tmp_path):
    def refuse(*args):
        raise updates.UpdateError("The update could not be started.")

    shown = []
    monkeypatch.setattr(updates, "start_install", refuse)
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: shown.append(text)))
    window.install_update(tmp_path / "Afterword-0.2.7.zip", "0.2.7")
    assert shown == ["The update could not be started."] and not window._shut


def test_the_next_start_says_how_the_update_went(window, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text, *_: shown.append(text)))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda parent, title, text, *_: shown.append(text)))
    window.report_update(None)
    window.report_update({"ok": True, "version": "0.2.7"})
    window.report_update({"ok": False, "version": "0.2.7", "message": "uv did not finish. Afterword 0.2.6 was put back.", "log": "C:\\update.log"})
    assert shown[0] == "Afterword is updated to 0.2.7."
    assert "could not be updated to 0.2.7. uv did not finish. Afterword 0.2.6 was put back." in shown[1]
    assert shown[1].endswith("C:\\update.log")


# Database layout


def _layout(path) -> int:
    with sqlite3.connect(path) as connection:
        return connection.execute("PRAGMA user_version").fetchone()[0]


def test_a_database_from_before_layouts_were_numbered_is_brought_up_to_date(tmp_path):
    path = tmp_path / "app.db"
    with sqlite3.connect(path) as old:  # as Afterword 0.2.6 left it
        old.executescript(db_module._SCHEMA)
        old.execute("INSERT INTO people (name, is_owner) VALUES ('Alex', 1)")
    database = Database(path)
    assert database.owner().name == "Alex"
    database.close()
    assert _layout(path) == db_module.LAYOUT
    assert _layout(tmp_path / "app-layout-1.db") == 1  # the data as it was


def test_an_older_layout_is_upgraded_once_with_a_copy_kept(tmp_path, monkeypatch):
    path = tmp_path / "app.db"
    first = Database(path)  # today's layout
    first.set_owner("Alex")
    first.close()
    today = db_module.LAYOUT
    monkeypatch.setattr(db_module, "_UPGRADES", [*db_module._UPGRADES, "ALTER TABLE meetings ADD COLUMN title TEXT;"])
    monkeypatch.setattr(db_module, "LAYOUT", today + 1)

    database = Database(path)
    database.close()
    database = Database(path)  # opening again changes nothing
    database.close()

    assert _layout(path) == today + 1
    with sqlite3.connect(path) as connection:
        assert "title" in [row[1] for row in connection.execute("PRAGMA table_info(meetings)")]
    copy = tmp_path / f"app-layout-{today}.db"
    assert _layout(copy) == today
    with sqlite3.connect(copy) as connection:
        assert connection.execute("SELECT name FROM people").fetchone() == ("Alex",)


def test_a_failed_upgrade_leaves_the_database_as_it_was(tmp_path, monkeypatch):
    path = tmp_path / "app.db"
    Database(path).close()
    today = db_module.LAYOUT
    broken = "ALTER TABLE meetings ADD COLUMN title TEXT; ALTER TABLE nowhere ADD x;"
    monkeypatch.setattr(db_module, "_UPGRADES", [*db_module._UPGRADES, broken])
    monkeypatch.setattr(db_module, "LAYOUT", today + 1)
    with pytest.raises(sqlite3.Error):
        Database(path)
    assert _layout(path) == today
    with sqlite3.connect(path) as connection:
        assert "title" not in [row[1] for row in connection.execute("PRAGMA table_info(meetings)")]


def test_a_database_from_a_newer_version_is_refused(tmp_path):
    path = tmp_path / "app.db"
    Database(path).close()
    with sqlite3.connect(path) as newer:
        newer.execute(f"PRAGMA user_version = {db_module.LAYOUT + 1}")
    with pytest.raises(NewerDatabaseError, match="newer version"):
        Database(path)
