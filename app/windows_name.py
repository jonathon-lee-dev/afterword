"""The name of the person signed in to Windows, offered as "Your name" on first start."""

import getpass
import sys

_NAME_DISPLAY = 3  # EXTENDED_NAME_FORMAT NameDisplay: the full name, "Alex Chen", where Windows has one


def windows_name() -> str:
    """The account's full name, else its user name without the domain, else "" (never raises)."""
    return _display_name() or _user_name()


def _display_name() -> str:
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        get = ctypes.windll.secur32.GetUserNameExW
        get.argtypes = [ctypes.c_int, wintypes.LPWSTR, ctypes.POINTER(wintypes.ULONG)]
        get.restype = wintypes.BOOLEAN
        size = wintypes.ULONG(256)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not get(_NAME_DISPLAY, buffer, ctypes.byref(size)):
            return ""  # a local account with no full name, say
        return buffer.value.strip()
    except Exception:
        return ""


def _user_name() -> str:
    try:
        return getpass.getuser().rsplit("\\", 1)[-1].strip()
    except Exception:
        return ""
