"""Small secrets kept in the app's data folder: the Microsoft 365 sign-in and the Anthropic API key.

On Windows a file is encrypted for the signed-in Windows user (DPAPI), so another user of the
computer, or a copy of the file on another computer, cannot read it. Elsewhere the file is only
made private to the user.
"""

import os
import sys
from pathlib import Path


def protect(data: bytes) -> bytes:
    """Encrypt for the signed-in Windows user. Elsewhere the data is returned as it is."""
    if sys.platform != "win32":
        return data
    return _dpapi(data, protect=True)


def unprotect(data: bytes) -> bytes:
    """Decrypt what protect() wrote. Raises OSError when this Windows user cannot read it."""
    if sys.platform != "win32":
        return data
    return _dpapi(data, protect=False)


def write_private(path: Path, data: bytes) -> None:
    """Encrypt and write in one step: a half-written file never replaces a good one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.unlink(missing_ok=True)  # one left by a crash may have been made with other permissions
    # Made private from the start (the mode applies outside Windows), so the secret is never readable by
    # others, not even for the moment between writing it and changing the permissions.
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(descriptor, "wb") as file:
        file.write(protect(data))
    partial.replace(path)


def read_private(path: Path) -> bytes | None:
    """What write_private() wrote, or None when there is no file or it cannot be read
    (written by another Windows user, or damaged)."""
    if not path.is_file():
        return None
    try:
        return unprotect(path.read_bytes())
    except OSError:
        return None


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(data, len(data))
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = call(ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(result))  # 0x1: no UI
    if not ok:
        raise OSError("The saved data could not be read by this Windows user.")
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(result.pbData)
