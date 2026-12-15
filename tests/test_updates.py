"""Checking GitHub for a newer version, downloading and starting to install it, and upgrading a database
written by an older one. The installing itself is in test_update_runner.py."""

import hashlib
import http.client
import io
import json
import sqlite3
import urllib.error
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox
from test_ui import qapp, window  # noqa: F401 - the main window, as the UI tests make it

from app import updates
from app.store import db as db_module
from app.store.db import Database, NewerDatabaseError
from app.ui import settings_dialog as settings_module


def test_versions_compare_as_numbers():
    assert updates.version_key("v0.2.10") > updates.version_key("0.2.9")
    assert updates.UpdateCheck("0.2.6", "0.2.7").newer_available
    assert not updates.UpdateCheck("0.2.7", "0.2.7").newer_available
    assert not updates.UpdateCheck("0.3.0", "0.2.7").newer_available  # a developer's own newer copy
    assert not updates.UpdateCheck("0.2.6").newer_available  # nothing published yet


ZIP_BYTES = b"the new version"
ZIP_SHA = hashlib.sha256(ZIP_BYTES).hexdigest()
DOWNLOAD = updates.Download("https://example.org/Afterword-0.2.7.zip", len(ZIP_BYTES), ZIP_SHA)
NEWER = updates.UpdateCheck("0.2.6", "0.2.7", "https://example.org/v0.2.7", DOWNLOAD)


def _release(**asset) -> dict:
    return {
        "tag_name": "v0.2.7",
        "html_url": "https://github.com/jonathon-lee-dev/afterword/releases/tag/v0.2.7",
        "assets": [{
            "name": "Afterword-0.2.7.zip",
            "size": 33488294,
            "digest": "sha256:" + "ab" * 32,
            "browser_download_url": "https://github.com/jonathon-lee-dev/afterword/releases/download/v0.2.7/Afterword-0.2.7.zip",
        } | asset],
    }


def test_check_reads_the_latest_release():
    release = _release()
    found = updates.check("0.2.6", fetch=lambda: release)
    assert (found.latest, found.page, found.newer_available) == ("0.2.7", release["html_url"], True)
    assert found.download == updates.Download(release["assets"][0]["browser_download_url"], 33488294, "ab" * 32)
    assert updates.check("0.2.6", fetch=lambda: None) == updates.UpdateCheck("0.2.6")


def test_a_release_without_its_zip_or_checksum_has_nothing_to_install():
    assert updates.check("0.2.6", fetch=lambda: _release(digest=None)).download is None
    assert updates.check("0.2.6", fetch=lambda: _release(digest="sha256:short")).download is None
    assert updates.check("0.2.6", fetch=lambda: _release(name="Afterword-0.2.6.zip")).download is None
    assert updates.check("0.2.6", fetch=lambda: {"tag_name": "v0.2.7"}).download is None
    assert updates.check("0.2.6", fetch=lambda: {"tag_name": "v0.2.7", "assets": "not a list"}).download is None
    assert updates.check("0.2.6", fetch=lambda: _release(size="big")).download.size == 0


def test_only_a_zip_of_this_repository_is_ever_downloaded():
    for url in (
        "http://github.com/jonathon-lee-dev/afterword/releases/download/v0.2.7/Afterword-0.2.7.zip",
        "https://evil.example/Afterword-0.2.7.zip",
        "https://github.com/someone-else/afterword/releases/download/v0.2.7/Afterword-0.2.7.zip",
    ):
        assert updates.check("0.2.6", fetch=lambda: _release(browser_download_url=url)).download is None


def test_a_version_that_is_not_plain_is_never_downloaded():
    # The version names the downloaded file and the folder in the zip.
    for tag in ("v../../../evil", "v0.2.7/../x", "v0.2.7 x", "v" + "9" * 50):
        release = _release(name=f"Afterword-{tag[1:]}.zip") | {"tag_name": tag}
        assert updates.check("0.2.6", fetch=lambda: release).download is None


def test_only_a_page_of_this_repository_is_ever_opened():
    elsewhere = {"tag_name": "v0.2.7", "html_url": "https://evil.example/download"}
    assert updates.check("0.2.6", fetch=lambda: elsewhere).page == updates.RELEASES_PAGE
    sneaky = {"tag_name": "v0.2.7", "html_url": "file:///C:/Windows/System32/calc.exe"}
    assert updates.check("0.2.6", fetch=lambda: sneaky).page == updates.RELEASES_PAGE
    assert updates.release_page(None) == updates.RELEASES_PAGE


def test_a_strange_answer_cannot_stop_the_check():
    huge = {"tag_name": "v" + "9" * 5000, "html_url": updates.RELEASES_PAGE}  # past Python's limit on digits
    assert updates.check("0.2.6", fetch=lambda: huge).newer_available
    with pytest.raises(updates.UpdateCheckError):
        updates.check("0.2.6", fetch=lambda: ["not", "a", "release"])
    assert updates.check("0.2.6", fetch=lambda: {"tag_name": 7}).latest is None


def test_messages_for_each_outcome():
    assert "0.2.7 is available" in settings_module.update_message(updates.UpdateCheck("0.2.6", "0.2.7"))
    assert settings_module.update_message(NEWER).endswith("Downloading it…")
    assert settings_module.update_message(NEWER, "Not here.") == "Afterword 0.2.7 is available. Not here."
    assert settings_module.update_message(updates.UpdateCheck("0.2.7", "0.2.7")) == "This is the latest version."
    assert "published" in settings_module.update_message(updates.UpdateCheck("0.2.6"))
    error = updates.UpdateCheckError("Could not reach GitHub.")
    assert settings_module.update_message(error) == "Could not reach GitHub."


# Download


class _Response(io.BytesIO):
    def __init__(self, data: bytes):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


def _opener(data: bytes, asked: list | None = None):
    def opener(request, timeout):
        if asked is not None:
            asked.append(request.full_url)
        return _Response(data)
    return opener


def test_download_checks_the_checksum_and_reports_progress(tmp_path):
    (tmp_path / "Afterword-0.2.5.zip").write_bytes(b"an older download")
    seen = []
    path = updates.download(NEWER, tmp_path, progress=lambda done, total: seen.append((done, total)), opener=_opener(ZIP_BYTES))
    assert path == tmp_path / "Afterword-0.2.7.zip" and path.read_bytes() == ZIP_BYTES
    assert seen[-1] == (len(ZIP_BYTES), len(ZIP_BYTES))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Afterword-0.2.7.zip"]  # the older one is deleted
    asked = []
    assert updates.download(NEWER, tmp_path, opener=_opener(b"x", asked)) == path  # already here: not fetched again
    assert asked == []


def test_a_download_that_does_not_match_is_deleted(tmp_path):
    with pytest.raises(updates.UpdateError, match="checksum"):
        updates.download(NEWER, tmp_path, opener=_opener(b"something else"))
    assert list(tmp_path.iterdir()) == []


def test_a_cancelled_or_failed_download_leaves_nothing(tmp_path):
    with pytest.raises(updates.DownloadCancelled):
        updates.download(NEWER, tmp_path, cancelled=lambda: True, opener=_opener(ZIP_BYTES))

    def offline(request, timeout):
        raise urllib.error.URLError("no network")

    with pytest.raises(updates.UpdateError, match="internet"):
        updates.download(NEWER, tmp_path, opener=offline)
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(updates.UpdateError):
        updates.download(updates.UpdateCheck("0.2.6", "0.2.7"), tmp_path)


class _CutOff(_Response):
    """An answer whose connection closes part-way, as http.client reports it."""

    def read(self, *args):
        raise http.client.IncompleteRead(b"half", 100)


def test_a_connection_cut_part_way_is_reported_not_raised(tmp_path, monkeypatch):
    with pytest.raises(updates.UpdateError, match="internet"):
        updates.download(NEWER, tmp_path, opener=lambda request, timeout: _CutOff(b""))
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setattr(updates.urllib.request, "urlopen", lambda request, timeout: _CutOff(b""))
    with pytest.raises(updates.UpdateCheckError, match="Could not reach GitHub"):
        updates.check("0.2.6")


def test_the_update_workers_always_finish(qapp, monkeypatch):  # noqa: F811 - the fixture
    """Whatever goes wrong, Settings hears back, so it never stays on "Checking…" or "Downloading…"."""

    def broken(*args, **kwargs):
        raise RuntimeError("something nobody expected")

    monkeypatch.setattr(updates, "check", broken)
    monkeypatch.setattr(updates, "download", broken)
    heard = []
    check = settings_module._UpdateCheckWorker()
    check.done.connect(heard.append, Qt.ConnectionType.DirectConnection)
    check.run()
    download = settings_module._DownloadWorker(NEWER)
    download.done.connect(heard.append, Qt.ConnectionType.DirectConnection)
    download.run()
    assert [type(answer) for answer in heard] == [updates.UpdateCheckError, updates.UpdateError]
    assert "did not finish" in str(heard[0]) and "did not finish" in str(heard[1])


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


def test_settings_offers_the_download_page_when_it_cannot_install(dialog, monkeypatch):
    dialog._update_check_done(updates.UpdateCheck("0.2.6", "0.2.7", "https://example.org/v0.2.7"))  # no zip to install
    assert not dialog._open_download.isHidden() and dialog._update_page == "https://example.org/v0.2.7"
    assert dialog._restart.isHidden()
    assert dialog._update_result.text() == f"Afterword 0.2.7 is available. {settings_module.MANUAL_UPDATE}"
    monkeypatch.setattr(updates, "install_problem", lambda: "This is a developer's copy.")
    dialog._update_check_done(NEWER)
    assert dialog._update_result.text() == "Afterword 0.2.7 is available. This is a developer's copy."
    dialog._update_check_done(updates.UpdateCheckError("Could not reach GitHub."))
    assert dialog._update_result.text() == "Could not reach GitHub."


def test_settings_downloads_a_newer_version_then_offers_restart(dialog, monkeypatch, tmp_path):
    zip_path = tmp_path / "Afterword-0.2.7.zip"
    monkeypatch.setattr(updates, "install_problem", lambda: None)

    def download(found, progress, cancelled):
        progress(2**20, 2 * 2**20)
        return zip_path

    monkeypatch.setattr(updates, "download", download)
    dialog._update_check_done(NEWER)
    assert not dialog._check_updates.isEnabled()
    dialog._download_worker.wait(5000)
    QApplication.processEvents()
    assert dialog._check_updates.isEnabled() and not dialog._restart.isHidden()
    assert "0.2.7 is downloaded" in dialog._update_result.text()

    dialog.busy.append("A meeting is being recorded. Restart to update after it ends.")
    dialog._restart_to_update()
    assert dialog.update_to_install is None and dialog.result() == 0
    assert "being recorded" in dialog._update_result.text()

    dialog.busy.clear()
    dialog._restart_to_update()
    assert dialog.update_to_install == (zip_path, "0.2.7") and dialog.result() == 1


def test_settings_shows_a_failed_download(dialog):
    dialog._downloading = "0.2.7"
    dialog._download_progress(5 * 2**20, 33 * 2**20)
    assert dialog._update_result.text() == "Downloading Afterword 0.2.7… 5 of 33 MB"
    dialog._download_done(updates.UpdateError("The download stopped."))
    assert dialog._update_result.text() == "The download stopped."
    assert not dialog._open_download.isHidden() and dialog._restart.isHidden()


# The main window


def test_no_update_while_recording_or_processing(window, monkeypatch, tmp_path):
    assert window.update_blocker() is None
    monkeypatch.setattr(type(window.processing_view), "is_running", property(lambda view: True))
    assert "processed" in window.update_blocker()
    started, shown = [], []
    monkeypatch.setattr(updates, "start_install", lambda *args: started.append(args))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text: shown.append(text)))
    window.install_update(tmp_path / "Afterword-0.2.7.zip", "0.2.7")
    assert started == [] and "processed" in shown[0]


def test_a_failed_start_keeps_the_app_open(window, monkeypatch, tmp_path):
    def refuse(*args):
        raise updates.UpdateError("The update could not be started.")

    shown = []
    monkeypatch.setattr(updates, "start_install", refuse)
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda parent, title, text: shown.append(text)))
    window.install_update(tmp_path / "Afterword-0.2.7.zip", "0.2.7")
    assert shown == ["The update could not be started."] and not window._shut


def test_the_next_start_says_how_the_update_went(window, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda parent, title, text: shown.append(text)))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda parent, title, text: shown.append(text)))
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
