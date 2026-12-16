"""Noticing that a Teams meeting has started or ended (Windows; plan.md section 17).

Measured on new Teams on 1 Dec 2026: no process starts or exits with a meeting,
so two other signs are used.

- Windows records which app is using the microphone. Teams holds it from the
  pre-join screen until the meeting window closes, muted or not.
- The pre-join window's title starts with "Meeting join". Once the user has
  joined, no Teams window carries that title.

Teams must also be running: if it crashes while it has the microphone, Windows'
note that it is using it stays, and a recording it started would never stop.

Nothing here touches Teams or the call: it reads one registry key, the titles
of the open windows and the names of the running programs.
"""

import sys
import time
from collections.abc import Iterable

DETECT_SETTING = "detect_teams"  # "1" or "0" in the settings table; on unless switched off

STARTED, ENDED = "started", "ended"

# Where Windows notes the last time the Teams app used the microphone. The stop
# time is zero while the microphone is still in use.
_MIC_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
    r"\ConsentStore\microphone\MSTeams_8wekyb3d8bbwe"
)
# English Teams. With another language the pre-join screen is not recognised and
# a meeting is noticed about 20 seconds early, while the user is still on it.
_PREJOIN_PREFIX = "Meeting join |"
_TEAMS_SUFFIX = "| Microsoft Teams"
# The programs of new Teams and of classic Teams, in lower case.
_TEAMS_PROGRAMS = {"ms-teams.exe", "teams.exe"}
# Listing the running programs takes about 20 ms, too long for ten readings a second, so the answer is
# kept this long. It is read only while the microphone is in use, and Teams is running long before that.
RUNNING_CHECK_SECONDS = 2.0
_running = (float("-inf"), False)  # when it was last read, and the answer


def available() -> bool:
    return sys.platform == "win32"


def is_prejoin(title: str) -> bool:
    """The "choose your audio and video" window shown before the user joins."""
    return title.startswith(_PREJOIN_PREFIX) and title.endswith(_TEAMS_SUFFIX)


def in_meeting(mic_in_use: bool, titles: Iterable[str]) -> bool:
    """Teams holds the microphone and the user is past the pre-join screen."""
    return mic_in_use and not any(is_prejoin(title) for title in titles)


def mic_in_use() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _MIC_KEY) as key:
            started = winreg.QueryValueEx(key, "LastUsedTimeStart")[0]
            stopped = winreg.QueryValueEx(key, "LastUsedTimeStop")[0]
    except OSError:  # Teams is not installed, or has never used the microphone
        return False
    return bool(started) and stopped == 0


def window_titles() -> list[str]:
    """The title of every visible top-level window, minimised ones included."""
    import ctypes
    from ctypes import wintypes

    visitor = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32 = ctypes.WinDLL("user32")  # our own handle, so the types set here affect nobody else
    user32.EnumWindows.argtypes = [visitor, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    titles: list[str] = []

    @visitor
    def visit(window, _):
        if user32.IsWindowVisible(window):
            length = user32.GetWindowTextLengthW(window)
            if length:
                text = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(window, text, length + 1)
                titles.append(text.value)
        return True

    user32.EnumWindows(visit, 0)
    return titles


def teams_running(names: Iterable[str] | None = None) -> bool:
    """Whether Teams is running: new Teams (ms-teams.exe) or classic Teams (Teams.exe).

    Windows' note that Teams is using the microphone stays as it is if Teams crashes while it has the
    microphone, so it is not trusted alone. `names` are the running programs' names; without them the
    list is read, at most every RUNNING_CHECK_SECONDS, as reading it takes a while."""
    global _running
    if names is not None:
        return any(name.lower() in _TEAMS_PROGRAMS for name in names)
    now = time.monotonic()
    checked_at, running = _running
    if now - checked_at >= RUNNING_CHECK_SECONDS:
        running = teams_running(process_names())
        _running = (now, running)
    return running


def process_names() -> list[str]:
    """The program name of every running process, such as "ms-teams.exe"."""
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # our own handle, as in window_titles
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), "The list of running programs could not be read")
    names = []
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(ProcessEntry)
        found = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            names.append(entry.szExeFile)
            found = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return names


def probe() -> bool:
    """One reading: is the user in a Teams meeting right now?"""
    return mic_in_use() and teams_running() and in_meeting(True, window_titles())


def about_to_join() -> bool:
    """One reading: is Teams showing its pre-join screen, holding the microphone? A meeting is likely to
    start within seconds, and the live worker is started ahead of it (record_view.prepare_live)."""
    return mic_in_use() and teams_running() and any(is_prejoin(title) for title in window_titles())


class MeetingDetector:
    """Turns a run of readings into "started" and "ended", ignoring blips.

    Teams lets go of the microphone for a moment when the user changes device
    mid-call, and takes it a moment before the pre-join window has its title.
    A change only counts once it has held for a few readings in a row. Read ten
    times a second, the defaults notice a meeting about 0.3 seconds after it
    starts and about 5 seconds after it ends. Ending waits much longer because a
    wrong "ended" stops a recording in the middle of a meeting, splitting it in
    two: switching to another headset, or a Bluetooth one reconnecting, can take
    the microphone away for a few seconds.
    """

    def __init__(self, start_after: int = 3, end_after: int = 50):
        self._start_after, self._end_after = start_after, end_after
        self.active = False
        self._streak = 0

    def reset(self) -> None:
        self.active, self._streak = False, 0

    def update(self, reading: bool) -> str | None:
        if reading == self.active:
            self._streak = 0
            return None
        self._streak += 1
        if self._streak < (self._start_after if reading else self._end_after):
            return None
        self.active, self._streak = reading, 0
        return STARTED if reading else ENDED
