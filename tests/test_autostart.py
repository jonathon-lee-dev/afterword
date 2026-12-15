import os
import subprocess
import sys

import pytest

from app import autostart
from app.store.paths import REPO_ROOT


class _Settings:
    def __init__(self):
        self.values = {}

    def get_setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


@pytest.fixture
def startup(tmp_path, monkeypatch):
    """A Startup folder of the test's own, and Task Manager's notes kept in a dict, not the registry."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    notes = {"off": False, "forgotten": 0}
    monkeypatch.setattr(autostart, "_turned_off_in_task_manager", lambda: notes["off"])
    monkeypatch.setattr(autostart, "_forget_task_manager_note", lambda: notes.update(forgotten=notes["forgotten"] + 1))
    return notes


def test_the_shortcut_starts_the_app_without_a_console(tmp_path):
    (tmp_path / "python.exe").write_bytes(b"")
    (tmp_path / "pythonw.exe").write_bytes(b"")
    assert autostart.windowed_python(str(tmp_path / "python.exe")) == str(tmp_path / "pythonw.exe")
    assert autostart.windowed_python(str(tmp_path / "pythonw.exe")) == str(tmp_path / "pythonw.exe")
    assert autostart.windowed_python(str(tmp_path / "elsewhere" / "Afterword.exe")) == str(tmp_path / "elsewhere" / "Afterword.exe")
    # Afterword.exe, Python under Afterword's own name, is preferred where it has been made.
    (tmp_path / "Afterword.exe").write_bytes(b"")
    for started_with in ("python.exe", "pythonw.exe", "Afterword.exe"):
        assert autostart.windowed_python(str(tmp_path / started_with)) == str(tmp_path / "Afterword.exe")
    assert autostart.command()[1] == "-X utf8 -m app.main --tray"


@pytest.mark.skipif(sys.platform != "win32", reason="the switch is a Windows Startup shortcut")
def test_turning_it_on_makes_a_startup_shortcut_and_off_removes_it(startup):
    settings = _Settings()
    assert not autostart.is_on()
    autostart.turn_on(settings)
    link = autostart.shortcut_path()
    assert link.is_file() and autostart.is_on()
    assert startup["forgotten"] == 1  # on here, so on in Task Manager too

    # Read it back through Windows' shell: it starts the app hidden, from the Afterword folder.
    read = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); "
        "$s.TargetPath; $s.Arguments; $s.WorkingDirectory"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", read],
        env={**os.environ, "LINK": str(link)}, capture_output=True, text=True, check=True,
    )
    target, arguments, folder = result.stdout.splitlines()
    program, expected_arguments = autostart.command()
    assert target.lower() == program.lower()
    assert arguments == expected_arguments
    assert folder.lower() == str(REPO_ROOT).lower()

    startup["off"] = True  # turned off in Task Manager: the shortcut stays, but it is off
    assert not autostart.is_on()
    startup["off"] = False

    autostart.turn_off(settings)
    assert not link.exists() and not autostart.is_on()
    autostart.turn_off(settings)  # already off: nothing to do


@pytest.mark.skipif(sys.platform != "win32", reason="the switch is a Windows Startup shortcut")
def test_the_shortcut_is_remade_only_when_the_folder_has_moved(startup, monkeypatch):
    settings = _Settings()
    remade = []
    monkeypatch.setattr(autostart, "turn_on", lambda db: remade.append(1))
    autostart.keep_current(settings)
    assert remade == []  # switched off: nothing to keep

    autostart.startup_folder().mkdir(parents=True)
    autostart.shortcut_path().write_bytes(b"")
    settings.values[autostart.COMMAND_SETTING] = autostart._command_text()
    autostart.keep_current(settings)
    assert remade == []  # up to date

    settings.values[autostart.COMMAND_SETTING] = '"C:\\Old\\pythonw.exe" -X utf8 -m app.main --tray in "C:\\Old"'
    startup["off"] = True
    autostart.keep_current(settings)
    assert remade == []  # turned off in Task Manager: remaking it would turn it back on
    startup["off"] = False
    autostart.keep_current(settings)
    assert remade == [1]


@pytest.fixture
def installed(tmp_path, startup, monkeypatch):
    """An installed copy (no .git), whose shortcut-making is recorded rather than done."""
    made = []
    monkeypatch.setattr(autostart, "available", lambda: True)
    monkeypatch.setattr(autostart, "turn_on", lambda db: made.append(1))
    root = tmp_path / "Afterword"
    root.mkdir()
    return root, made


def test_starting_at_login_is_switched_on_once_and_a_later_off_is_kept(installed):
    root, made = installed
    settings = _Settings()
    assert autostart.switch_on_once(settings, root)
    assert made == [1] and settings.values[autostart.SWITCHED_ON_ONCE_SETTING] == "1"
    # Switched off in Settings since (no shortcut): the next start, setup or update leaves it off.
    assert not autostart.switch_on_once(settings, root)
    assert made == [1]


def test_a_shortcut_already_there_is_left_as_it_is(installed):
    root, made = installed
    autostart.startup_folder().mkdir(parents=True)
    autostart.shortcut_path().write_bytes(b"")  # made before, perhaps turned off in Task Manager since
    settings = _Settings()
    assert not autostart.switch_on_once(settings, root)
    assert made == [] and settings.values[autostart.SWITCHED_ON_ONCE_SETTING] == "1"


def test_a_developer_checkout_is_never_switched_on(installed):
    root, made = installed
    (root / ".git").mkdir()
    settings = _Settings()
    assert not autostart.switch_on_once(settings, root)
    assert made == [] and autostart.SWITCHED_ON_ONCE_SETTING not in settings.values


def test_a_shortcut_that_could_not_be_made_is_tried_again_next_time(installed, monkeypatch):
    root, _ = installed

    def fail(db):
        raise autostart.AutostartError("The shortcut could not be made.")

    monkeypatch.setattr(autostart, "turn_on", fail)
    settings = _Settings()
    with pytest.raises(autostart.AutostartError):
        autostart.switch_on_once(settings, root)
    assert autostart.SWITCHED_ON_ONCE_SETTING not in settings.values
