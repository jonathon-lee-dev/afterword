"""Putting the icon by the clock: tried against a throwaway copy of Windows' record of icons."""

import sys
import uuid

import pytest

from app import tray_setting

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows keeps this record")

APP = r"C:\Users\someone\Afterword\.venv\Scripts\Afterword.exe"


@pytest.fixture
def icons():
    """A key laid out like Control Panel\\NotifyIconSettings. `add` makes one icon's record."""
    import winreg

    key = rf"Software\Afterword-tests\{uuid.uuid4().hex}"
    root = winreg.CreateKey(winreg.HKEY_CURRENT_USER, key)

    def add(path, shown=None):
        name = str(uuid.uuid4().int % 10**20)
        with winreg.CreateKey(root, name) as icon:
            winreg.SetValueEx(icon, "ExecutablePath", 0, winreg.REG_SZ, path)
            if shown is not None:
                winreg.SetValueEx(icon, tray_setting.SHOWN, 0, winreg.REG_DWORD, shown)
        return name

    def shown(name):
        with winreg.OpenKey(root, name) as icon:
            try:
                return winreg.QueryValueEx(icon, tray_setting.SHOWN)[0]
            except FileNotFoundError:
                return None

    yield key, add, shown
    for index in reversed(range(winreg.QueryInfoKey(root)[0])):
        winreg.DeleteKey(root, winreg.EnumKey(root, index))
    root.Close()
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Afterword-tests")
    except OSError:
        pass  # another test's key is still there


def test_a_new_icon_is_put_by_the_clock(icons):
    key, add, shown = icons
    other = add(r"C:\Program Files\Other\other.exe")
    ours = add(APP)
    assert tray_setting.show_by_clock(APP, key) is True
    assert shown(ours) == 1
    assert shown(other) is None  # another program's icon is left where it is


def test_a_choice_already_made_is_kept(icons):
    key, add, shown = icons
    ours = add(APP, shown=0)  # hidden by the user in Settings
    assert tray_setting.show_by_clock(APP, key) is False
    assert shown(ours) == 0


def test_the_path_is_matched_whatever_its_case(icons):
    key, add, shown = icons
    ours = add(APP.lower())
    assert tray_setting.show_by_clock(APP, key) is True
    assert shown(ours) == 1


def test_no_record_yet_says_so(icons):
    key, add, shown = icons
    add(r"C:\Program Files\Other\other.exe")
    assert tray_setting.show_by_clock(APP, key) is None
    assert tray_setting.show_by_clock(APP, key + r"\missing") is None


def test_a_path_written_with_a_known_folder_is_matched(icons):
    import os

    key, add, shown = icons
    windows = os.environ.get("SystemRoot", r"C:\Windows")
    ours = add(r"{F38BF404-1D43-42F2-9305-67DE0B28FC23}\Afterword\Afterword.exe")  # FOLDERID_Windows
    assert tray_setting.show_by_clock(windows + r"\Afterword\Afterword.exe", key) is True
    assert shown(ours) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' known folders")
def test_finding_a_known_folder_leaves_the_shared_shell32_as_it_was():
    import ctypes

    from app import tray_setting

    shared = ctypes.windll.shell32.SHGetKnownFolderPath
    before = shared.argtypes
    assert tray_setting._known_folder("{6D809377-6AF0-444B-8957-A3773F02200E}")  # Program Files
    assert shared.argtypes == before  # its own copy of shell32 had the types set, not everyone's