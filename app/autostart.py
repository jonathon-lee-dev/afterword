"""Starting Afterword when the user logs in, with its window hidden.

It sits in the notification area from the start of the day, so it is ready to notice a
Teams meeting. On by default: setup switches it on, and so does the first start of a copy
installed before it was the default (switch_on_once). After that it is the switch in
Settings, and a later "off" there or in Task Manager is kept.

On Windows the switch is a shortcut in the user's Startup folder, which Windows opens at
every login. A shortcut, and not a Run entry in the registry, because only a shortcut can
say which folder to start in (the app runs as `python -m app.main` from the Afterword
folder) and because Task Manager's "Startup apps" list then shows it as Afterword, with
its icon. Turned off there, Windows keeps the shortcut and notes the choice in the
registry; is_on() reads that note, and turning the switch on here clears it.

On a Mac it is a launch agent (~/Library/LaunchAgents), and on Linux a desktop entry in
the autostart folder (~/.config/autostart), which every freedesktop.org desktop opens at
login. A desktop entry turned off in the desktop's own startup settings (Hidden=true or
X-GNOME-Autostart-enabled=false) counts as off, as one turned off in Task Manager does.
Neither has been run on its system yet.
"""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

from app.store.paths import APP_EXE, ICON_FILE, PROCESSING_EXE, REPO_ROOT

SHORTCUT = "Afterword.lnk"
MAC_LABEL = "afterword.app"  # the launch agent's name, and its file's
LINUX_ENTRY = "afterword.desktop"
LINUX_ICON = "afterword"  # the icon's name, saved by scripts/make_linux_entry.py
TRAY_ARGUMENT = "--tray"  # start with the window hidden
COMMAND_SETTING = "start_at_login_command"  # what the shortcut runs, to notice the folder being moved
SWITCHED_ON_ONCE_SETTING = "start_at_login_default_done"  # "1": switched on by default once; never again

# Task Manager's on/off note for each shortcut in the Startup folder. The first byte is
# even when the shortcut is allowed to run and odd when it was turned off.
_APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"

# The shortcut is written by Windows' own shell through PowerShell, the one way to make
# a shortcut without an extra library. The values come in through the environment, so
# no folder name can break the quoting.
_MAKE_SHORTCUT = (
    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:AFTERWORD_LINK); "
    "$s.TargetPath = $env:AFTERWORD_TARGET; "
    "$s.Arguments = $env:AFTERWORD_ARGUMENTS; "
    "$s.WorkingDirectory = $env:AFTERWORD_FOLDER; "
    "$s.IconLocation = $env:AFTERWORD_ICON + ',0'; "
    "$s.Description = 'Start Afterword in the notification area'; "
    "$s.Save()"
)


class AutostartError(Exception):
    pass


def _platform() -> str:
    """sys.platform, as "win32", "darwin" or "linux"; a function of its own so tests can stand in for it."""
    return "linux" if sys.platform.startswith("linux") else sys.platform


def available() -> bool:
    return _platform() in ("win32", "darwin", "linux")


def startup_folder() -> Path:
    system = _platform()
    if system == "darwin":
        return Path.home() / "Library" / "LaunchAgents"
    if system == "linux":
        return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart"
    roaming = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(roaming) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def shortcut_path() -> Path:
    system = _platform()
    if system == "darwin":
        return startup_folder() / f"{MAC_LABEL}.plist"
    if system == "linux":
        return startup_folder() / LINUX_ENTRY
    return startup_folder() / SHORTCUT


def windowed_python(executable: str | None = None) -> str:
    """The program the shortcut starts: Afterword.exe beside the Python running the app now, so
    Task Manager shows "Afterword" (scripts/make_exe.py); failing that, the Python with no
    console, so no black window opens at login."""
    path = Path(executable or sys.executable)
    if path.name.lower() in {"python.exe", "pythonw.exe", PROCESSING_EXE.lower()}:
        for twin in (APP_EXE, "pythonw.exe"):
            if path.with_name(twin).is_file():
                return str(path.with_name(twin))
    return str(path)


def command() -> tuple[str, str]:
    """(program, arguments) the shortcut runs, from the Afterword folder."""
    return windowed_python(), f"-X utf8 -m app.main {TRAY_ARGUMENT}"


def _command_text() -> str:
    program, arguments = command()
    return f'"{program}" {arguments} in "{REPO_ROOT}"'


def _argv() -> list[str]:
    program, arguments = command()
    return [program, *arguments.split()]


def mac_agent() -> bytes:
    """The launch agent: the app, hidden in the menu bar, from the Afterword folder, at login."""
    return plistlib.dumps({
        "Label": MAC_LABEL,
        "ProgramArguments": _argv(),
        "WorkingDirectory": str(REPO_ROOT),
        "RunAtLoad": True,
        "EnvironmentVariables": {"PYTHONUTF8": "1"},
        "ProcessType": "Interactive",
    })


def desktop_quote(argument: str) -> str:
    """One argument of a desktop entry's Exec line, quoted as the freedesktop.org specification says."""
    if argument and not any(c in argument for c in ' \t\n"\'\\><~|&;$*?#()`'):
        return argument.replace("%", "%%")
    escaped = "".join("\\" + c if c in '"`$\\' else c for c in argument)
    return f'"{escaped}"'.replace("%", "%%")


def linux_entry() -> str:
    """The autostart desktop entry: the app, hidden in the tray, from the Afterword folder, at login."""
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=Afterword",
        "Comment=Start Afterword in the notification area",
        "Exec=" + " ".join(desktop_quote(part) for part in _argv()),
        f"Path={REPO_ROOT}",
        f"Icon={LINUX_ICON}",
        "Terminal=false",
        "X-GNOME-Autostart-enabled=true",
        "",
    ])


def _desktop_entry_turned_off(text: str) -> bool:
    for line in text.splitlines():
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().lower()
        if (key == "Hidden" and value == "true") or (key == "X-GNOME-Autostart-enabled" and value == "false"):
            return True
    return False


def _turned_off_in_task_manager() -> bool:
    """Windows: turned off in Task Manager. Linux: turned off in the desktop's startup settings."""
    system = _platform()
    if system == "linux":
        try:
            return _desktop_entry_turned_off(shortcut_path().read_text(encoding="utf-8"))
        except OSError:
            return False
    if system != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _APPROVED_KEY) as key:
            note = winreg.QueryValueEx(key, SHORTCUT)[0]
    except OSError:  # no note: never switched in Task Manager
        return False
    return bool(note) and note[0] % 2 == 1


def _forget_task_manager_note() -> None:
    if _platform() != "win32":
        return  # elsewhere the note is in the file itself, which turn_on writes afresh
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, SHORTCUT)
    except OSError:
        pass


def is_on() -> bool:
    return available() and shortcut_path().is_file() and not _turned_off_in_task_manager()


def turn_on(db) -> None:
    """Make the shortcut, or remake it, and remember what it runs. Raises AutostartError."""
    if _platform() in ("darwin", "linux"):
        _write_start_file()
        db.set_setting(COMMAND_SETTING, _command_text())
        return
    program, arguments = command()
    folder = startup_folder()
    environment = dict(
        os.environ,
        AFTERWORD_LINK=str(folder / SHORTCUT),
        AFTERWORD_TARGET=program,
        AFTERWORD_ARGUMENTS=arguments,
        AFTERWORD_FOLDER=str(REPO_ROOT),
        AFTERWORD_ICON=str(ICON_FILE),
    )
    try:
        folder.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _MAKE_SHORTCUT],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AutostartError(f"The shortcut could not be made: {error}") from error
    if result.returncode != 0 or not (folder / SHORTCUT).is_file():
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise AutostartError("The shortcut could not be made" + (f": {detail[0]}" if detail else "."))
    _forget_task_manager_note()  # switched on here, so on in Task Manager too
    db.set_setting(COMMAND_SETTING, _command_text())


def _write_start_file() -> None:
    """Mac and Linux: write the launch agent or the desktop entry, whole or not at all."""
    path = shortcut_path()
    content = mac_agent() if _platform() == "darwin" else linux_entry().encode("utf-8")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        partial.write_bytes(content)
        partial.replace(path)
    except OSError as error:
        raise AutostartError(f"The login item could not be made: {error}") from error


def turn_off(db) -> None:
    try:
        shortcut_path().unlink(missing_ok=True)
    except OSError as error:
        raise AutostartError(f"The shortcut could not be removed: {error}") from error
    _forget_task_manager_note()
    db.set_setting(COMMAND_SETTING, "")


def keep_current(db) -> None:
    """Remake the shortcut if the Afterword folder has moved since it was made, so it still
    works. Run at every start; it does nothing unless the switch is on and the shortcut out of
    date. One turned off in Task Manager is left alone, so remaking it cannot turn it back on."""
    if is_on() and db.get_setting(COMMAND_SETTING) != _command_text():
        turn_on(db)


def installed_copy(root: Path = REPO_ROOT) -> bool:
    """An installed Afterword, not a developer's git checkout, which would start at every login otherwise."""
    return not (root / ".git").exists()


def switch_on_once(db, root: Path = REPO_ROOT) -> bool:
    """Switch starting at login on, the first time this runs for this person; True when it did.

    Run at setup and at every start. It acts once: a shortcut already there, even one turned off in Task
    Manager, is left as it is, and once it has run, switching it off in Settings is the person's choice and
    stays. Raises AutostartError, and tries again next time, when the shortcut cannot be made."""
    if not available() or not installed_copy(root) or db.get_setting(SWITCHED_ON_ONCE_SETTING) == "1":
        return False
    made = not shortcut_path().is_file()
    if made:
        turn_on(db)
    db.set_setting(SWITCHED_ON_ONCE_SETTING, "1")
    return made


def main() -> int:
    """`python -m app.autostart`: what setup runs, after making the shortcuts, so Afterword starts at the next
    login without having been opened first."""
    from app.store.db import Database
    from app.store.paths import DB_FILE, app_data_dir

    db = Database(app_data_dir() / DB_FILE)
    try:
        switch_on_once(db)
    except AutostartError as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
