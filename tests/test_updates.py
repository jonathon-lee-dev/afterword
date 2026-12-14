"""Checking GitHub for a newer version, and upgrading a database written by an older one."""

import sqlite3

import pytest
from PySide6.QtWidgets import QApplication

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


def test_check_reads_the_latest_release():
    release = {"tag_name": "v0.2.7", "html_url": "https://github.com/jonathon-lee-dev/afterword/releases/tag/v0.2.7"}
    found = updates.check("0.2.6", fetch=lambda: release)
    assert (found.latest, found.page, found.newer_available) == ("0.2.7", release["html_url"], True)
    assert updates.check("0.2.6", fetch=lambda: None) == updates.UpdateCheck("0.2.6")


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
    assert settings_module.update_message(updates.UpdateCheck("0.2.7", "0.2.7")) == "This is the latest version."
    assert "published" in settings_module.update_message(updates.UpdateCheck("0.2.6"))
    error = updates.UpdateCheckError("Could not reach GitHub.")
    assert settings_module.update_message(error) == "Could not reach GitHub."


def test_settings_offers_the_download_page_only_for_a_newer_version(tmp_path):
    QApplication.instance() or QApplication([])
    database = Database(tmp_path / "app.db")
    dialog = settings_module.SettingsDialog(database)
    try:
        dialog._update_check_done(updates.UpdateCheck("0.2.6", "0.2.7", "https://example.org/v0.2.7"))
        assert not dialog._open_download.isHidden() and dialog._update_page == "https://example.org/v0.2.7"
        assert not dialog._update_result.isHidden() and "0.2.7 is available" in dialog._update_result.text()
        dialog._update_check_done(updates.UpdateCheckError("Could not reach GitHub."))
        assert dialog._update_result.text() == "Could not reach GitHub."
    finally:
        dialog.reject()
        database.close()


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
