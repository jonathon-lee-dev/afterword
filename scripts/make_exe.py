"""Make Afterword.exe, so Task Manager shows the app as "Afterword" and not "Python".

    python scripts/make_exe.py

Windows names a process from details stored in its program file: a description, an
icon and a version. Afterword runs in Python, so it showed up as "Python". This copies
the Python program the venv is built on into .venv\\Scripts twice, under Afterword's
name, and rewrites those details in the copies:

    Afterword.exe            from pythonw.exe (no console): the app's window
    AfterwordProcessing.exe  from python.exe: the processing that makes a transcript

They are the same Python, so they run the same code. Python's DLLs are copied beside
them, because Windows looks for those next to the program. Python finds the venv's
libraries through .venv\\pyvenv.cfg, as .venv\\Scripts\\python.exe does.

The copies lose the Python Software Foundation's signature, which would no longer match
a changed file. scripts\\install.bat runs this, and "Start Afterword" runs it when
Afterword.exe is missing. Run it again after Python itself is updated. Windows only.
"""

import ctypes
import os
import shutil
import struct
import sys
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import __version__  # noqa: E402
from app.store.paths import APP_EXE, ICON_FILE, PROCESSING_EXE, REPO_ROOT  # noqa: E402

VENV = REPO_ROOT / ".venv"
# Each made program: the Python program it is copied from, and the description Task Manager shows.
PROGRAMS = {
    APP_EXE: ("pythonw.exe", "Afterword"),
    PROCESSING_EXE: ("python.exe", "Afterword processing"),
}

RT_ICON, RT_GROUP_ICON, RT_VERSION, RT_MANIFEST = 3, 14, 16, 24
ENGLISH_US = 0x0409
UNICODE_CODE_PAGE = 1200


def base_python(venv: Path) -> Path:
    """The folder of the Python the venv was made from: the `home` line of pyvenv.cfg."""
    for line in (venv / "pyvenv.cfg").read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip().lower() == "home":
            return Path(value.strip())
    raise RuntimeError(f"{venv / 'pyvenv.cfg'} does not say which Python the venv uses")


# --- Version details -------------------------------------------------------------------
# The layout is Windows' VS_VERSIONINFO: nested blocks, each a length, a value length,
# a type, a UTF-16 name, then the value and child blocks, each on a 4-byte boundary.


def _align(data: bytearray) -> None:
    data += b"\0" * (-len(data) % 4)


def _block(key: str, value: bytes = b"", children=(), text: bool = False) -> bytes:
    data = bytearray(struct.pack("<HHH", 0, 0, 1 if text else 0) + (key + "\0").encode("utf-16-le"))
    _align(data)
    data += value
    for child in children:
        _align(data)
        data += child
    struct.pack_into("<HH", data, 0, len(data), len(value) // 2 if text else len(value))
    return bytes(data)


def version_info(description: str, filename: str, version: str) -> bytes:
    numbers = ([int(part) for part in version.split(".") if part.isdigit()] + [0, 0, 0, 0])[:4]
    high, low = (numbers[0] << 16) | numbers[1], (numbers[2] << 16) | numbers[3]
    fixed = struct.pack(
        "<13I",
        0xFEEF04BD,  # signature
        0x00010000,  # layout version
        high, low,  # file version
        high, low,  # product version
        0x3F, 0,  # flags: none set
        0x00040004,  # for Windows NT
        1,  # an application
        0, 0, 0,
    )
    strings = {
        "FileDescription": description,
        "FileVersion": version,
        "InternalName": Path(filename).stem,
        "LegalCopyright": "Runs on Python, copyright Python Software Foundation",
        "OriginalFilename": filename,
        "ProductName": "Afterword",
        "ProductVersion": version,
    }
    table = _block(
        f"{ENGLISH_US:04X}{UNICODE_CODE_PAGE:04X}",
        children=[_block(name, (text + "\0").encode("utf-16-le"), text=True) for name, text in strings.items()],
        text=True,
    )
    translation = _block("Translation", struct.pack("<HH", ENGLISH_US, UNICODE_CODE_PAGE))
    return _block(
        "VS_VERSION_INFO",
        fixed,
        [_block("StringFileInfo", children=[table], text=True), _block("VarFileInfo", children=[translation], text=True)],
    )


# --- Icon ------------------------------------------------------------------------------


def icon_resources(ico: bytes) -> list[tuple[int, int, bytes]]:
    """An .ico file as program resources: one RT_ICON per size, and the RT_GROUP_ICON listing them."""
    _, _, count = struct.unpack_from("<HHH", ico, 0)
    resources, group = [], bytearray(struct.pack("<HHH", 0, 1, count))
    for number in range(1, count + 1):
        *fields, size, offset = struct.unpack_from("<BBBBHHII", ico, 6 + 16 * (number - 1))
        resources.append((RT_ICON, number, ico[offset : offset + size]))
        group += struct.pack("<BBBBHHIH", *fields, size, number)
    resources.append((RT_GROUP_ICON, 1, bytes(group)))
    return resources


# --- Program file ----------------------------------------------------------------------

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if sys.platform == "win32" else None
if _kernel32:
    for _name, _restype, _argtypes in (
        ("LoadLibraryExW", ctypes.c_void_p, [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]),
        ("FreeLibrary", wintypes.BOOL, [ctypes.c_void_p]),
        ("FindResourceW", ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]),
        ("SizeofResource", wintypes.DWORD, [ctypes.c_void_p, ctypes.c_void_p]),
        ("LoadResource", ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p]),
        ("LockResource", ctypes.c_void_p, [ctypes.c_void_p]),
        ("BeginUpdateResourceW", ctypes.c_void_p, [wintypes.LPCWSTR, wintypes.BOOL]),
        ("UpdateResourceW", wintypes.BOOL,
         [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD, ctypes.c_char_p, wintypes.DWORD]),
        ("EndUpdateResourceW", wintypes.BOOL, [ctypes.c_void_p, wintypes.BOOL]),
    ):
        getattr(_kernel32, _name).restype = _restype
        getattr(_kernel32, _name).argtypes = _argtypes


def _check(result, what: str):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error(), f"{what} failed")
    return result


def read_manifest(program: Path) -> bytes:
    """The program's manifest, which tells Windows things such as that Python handles long paths."""
    module = _check(_kernel32.LoadLibraryExW(str(program), None, 0x2 | 0x20), f"Opening {program}")  # as data only
    try:
        found = _check(_kernel32.FindResourceW(module, 1, RT_MANIFEST), f"Finding the manifest in {program}")
        size = _kernel32.SizeofResource(module, found)
        return ctypes.string_at(_kernel32.LockResource(_kernel32.LoadResource(module, found)), size)
    finally:
        _kernel32.FreeLibrary(module)


def strip_signature(program: Path) -> None:
    """Remove the signature, which sits at the end of the file and is listed in the PE header's
    data directory. A signature that no longer matches looks worse than none."""
    data = bytearray(program.read_bytes())
    optional_header = struct.unpack_from("<I", data, 0x3C)[0] + 24
    is_64_bit = struct.unpack_from("<H", data, optional_header)[0] == 0x20B
    entry = optional_header + (112 if is_64_bit else 96) + 4 * 8  # data directory 4: the certificates
    offset, size = struct.unpack_from("<II", data, entry)
    if size:
        del data[offset:]
        struct.pack_into("<II", data, entry, 0, 0)
        program.write_bytes(data)


def make_program(source: Path, target: Path, description: str, version: str) -> None:
    """Copy `source` to `target` with Afterword's description, version and icon."""
    working = target.with_name(target.name + ".new")
    shutil.copyfile(source, working)
    try:
        strip_signature(working)
        resources = [(RT_MANIFEST, 1, read_manifest(source)), (RT_VERSION, 1, version_info(description, target.name, version))]
        resources += icon_resources(ICON_FILE.read_bytes())
        update = _check(_kernel32.BeginUpdateResourceW(str(working), True), f"Opening {working}")  # True: drop Python's own
        for kind, name, data in resources:
            if not _kernel32.UpdateResourceW(update, kind, name, ENGLISH_US, data, len(data)):
                error = ctypes.get_last_error()
                _kernel32.EndUpdateResourceW(update, True)
                raise ctypes.WinError(error, f"Writing into {working} failed")
        _check(_kernel32.EndUpdateResourceW(update, False), f"Saving {working}")
        os.replace(working, target)
    except PermissionError as error:
        raise RuntimeError(f"Could not replace {target}. Quit Afterword (right-click its icon by the clock, Quit Afterword) and run this again.") from error
    finally:
        working.unlink(missing_ok=True)


def copy_dlls(home: Path, scripts: Path) -> None:
    """Python's own DLLs (python3.dll, python312.dll, the C runtime), which Windows looks for beside the program."""
    for dll in home.glob("*.dll"):
        copy = scripts / dll.name
        if copy.is_file() and copy.stat().st_size == dll.stat().st_size and copy.stat().st_mtime == dll.stat().st_mtime:
            continue  # already there, and may be in use by a running Afterword
        shutil.copy2(dll, copy)


def make(venv: Path = VENV) -> list[Path]:
    home, scripts, version = base_python(venv), venv / "Scripts", __version__
    copy_dlls(home, scripts)
    made = []
    for name, (source, description) in PROGRAMS.items():
        make_program(home / source, scripts / name, description, version)
        made.append(scripts / name)
    return made


def main() -> int:
    if sys.platform != "win32":
        print("Only needed on Windows.")
        return 0
    try:
        for program in make():
            print(f"Made {program}")
    except (OSError, RuntimeError) as error:
        print(f"Could not make Afterword.exe: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
