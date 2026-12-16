"""The name and work address of the person signed in to Windows: "Your name" on first start, and the owner's
email, which tells them apart from someone of the same name in the shared library (app/library_sync.py)."""

import getpass
import sys

_NAME_DISPLAY = 3  # EXTENDED_NAME_FORMAT NameDisplay: the full name, "Alex Chen", where Windows has one
_NAME_USER_PRINCIPAL = 8  # NameUserPrincipal: "alex@organisation.org", for a work or school account


def windows_name() -> str:
    """The account's full name, else its user name without the domain, else "" (never raises)."""
    return _display_name() or _user_name()


def windows_email() -> str:
    """The work sign-in address of an account in a Microsoft 365 / Entra ID or Active Directory organisation,
    "alex@organisation.org", else "" (a local or personal Microsoft account; never raises). Read from Windows:
    nobody signs in to anything for it."""
    address = _user_name_ex(_NAME_USER_PRINCIPAL)
    local, at, domain = address.partition("@")
    return address if local and at and "." in domain and " " not in address else ""


def _display_name() -> str:
    if sys.platform != "win32":
        return _account_full_name()
    return _user_name_ex(_NAME_DISPLAY)  # "" for a local account with no full name, say


def _account_full_name() -> str:
    """Mac and Linux: the account's full name, the first part of its GECOS field ("Alex Chen,,,")."""
    try:
        import pwd

        return pwd.getpwnam(getpass.getuser()).pw_gecos.split(",", 1)[0].strip()
    except Exception:
        return ""


def _user_name_ex(form: int) -> str:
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
        if not get(form, buffer, ctypes.byref(size)):
            return ""
        return buffer.value.strip()
    except Exception:
        return ""


def _user_name() -> str:
    try:
        return getpass.getuser().rsplit("\\", 1)[-1].strip()
    except Exception:
        return ""
