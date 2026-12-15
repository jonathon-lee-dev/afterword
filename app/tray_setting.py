"""Putting Afterword's icon by the clock the first time it appears, on Windows 11.

Windows 11 puts every new icon in the hidden area behind the ^ arrow, where people miss it,
and closing the window then seems to quit the app. Windows keeps a record of each icon under
Control Panel\\NotifyIconSettings: the program's path and, once someone has chosen in
Settings, IsPromoted (1 shown by the clock, 0 hidden). Until then IsPromoted is missing.

Afterword sets IsPromoted to 1 only while it is missing, so a choice to hide the icon holds.
Windows writes the record a moment after the icon first appears, so the caller may need to
try again.
"""

import ctypes
import os
import re
import sys

KEY = r"Control Panel\NotifyIconSettings"
SHOWN = "IsPromoted"

# Windows writes some paths with the id of a known folder in place of the folder,
# such as {6D809377-6AF0-444B-8957-A3773F02200E}\Afterword\Afterword.exe for Program Files.
_KNOWN_FOLDER = re.compile(r"^(\{[0-9A-Fa-f-]{36}\})(\\.*)?$")


def show_by_clock(executable: str, key: str = KEY) -> bool | None:
    """Mark the icon of the program at `executable` to be shown by the clock, unless someone chose already.

    True: marked now. False: already marked shown or hidden, left alone.
    None: Windows has no record of the icon yet, or this isn't Windows.
    """
    if sys.platform != "win32":
        return None
    import winreg

    wanted = _same_path(executable)
    found = False
    try:
        icons = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key)
    except OSError:
        return None
    with icons:
        for index in range(winreg.QueryInfoKey(icons)[0]):
            name = winreg.EnumKey(icons, index)
            with winreg.OpenKey(icons, name, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as icon:
                try:
                    path = winreg.QueryValueEx(icon, "ExecutablePath")[0]
                except OSError:
                    continue
                if _same_path(_expand(path)) != wanted:
                    continue
                found = True
                try:
                    winreg.QueryValueEx(icon, SHOWN)
                except FileNotFoundError:
                    winreg.SetValueEx(icon, SHOWN, 0, winreg.REG_DWORD, 1)
                    return True
    return False if found else None


def _same_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _expand(path: str) -> str:
    """The path with a known folder's id, if it starts with one, turned back into the folder."""
    match = _KNOWN_FOLDER.match(path)
    if not match:
        return path
    folder = _known_folder(match.group(1))
    return folder + (match.group(2) or "") if folder else path


def _known_folder(folder_id: str) -> str | None:
    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32),
            ("Data2", ctypes.c_uint16),
            ("Data3", ctypes.c_uint16),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    # Our own handles, so the types set here affect nobody else (main.py uses the shared shell32).
    ole32 = ctypes.WinDLL("ole32")
    shell32 = ctypes.WinDLL("shell32")
    guid = GUID()
    if ole32.CLSIDFromString(ctypes.c_wchar_p(folder_id), ctypes.byref(guid)) != 0:
        return None
    found = ctypes.c_void_p()
    shell32.SHGetKnownFolderPath.argtypes = [
        ctypes.POINTER(GUID), ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    ]
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    try:
        if shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(found)) != 0:
            return None
        return ctypes.wstring_at(found.value)
    finally:
        ole32.CoTaskMemFree(found)
