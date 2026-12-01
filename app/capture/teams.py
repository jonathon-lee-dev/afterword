"""Noticing that a Teams meeting has started or ended (Windows; plan.md section 17).

Measured on new Teams on 1 Dec 2026: no process starts or exits with a meeting,
so two other signs are used.

- Windows records which app is using the microphone. Teams holds it from the
  pre-join screen until the meeting window closes, muted or not.
- The pre-join window's title starts with "Meeting join". Once the user has
  joined, no Teams window carries that title.

Nothing here touches Teams or the call: it reads one registry key and the
titles of the open windows.
"""

import sys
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


def probe() -> bool:
    """One reading: is the user in a Teams meeting right now?"""
    return mic_in_use() and in_meeting(True, window_titles())


class MeetingDetector:
    """Turns a run of readings into "started" and "ended", ignoring blips.

    Teams lets go of the microphone for a moment when the user changes device
    mid-call, and takes it a moment before the pre-join window has its title.
    A change only counts once it has held for a few readings in a row. Read ten
    times a second, the defaults notice a meeting about 0.3 seconds after it
    starts and about 0.8 seconds after it ends. Ending waits longer because a
    wrong "ended" stops a recording in the middle of a meeting.
    """

    def __init__(self, start_after: int = 3, end_after: int = 8):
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
