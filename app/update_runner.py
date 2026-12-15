"""Install a downloaded version of Afterword over the one in its folder, then start Afterword again.

app/updates.py starts this when the user clicks "Restart to update", from a copy in the app's data folder
and with the Python that .venv is built on, because the files in Afterword's folder and .venv are what it
changes:

    pythonw -I update_runner.py plan.json

It uses Python's standard library only. The plan (updates.plan) names the zip, the process to wait for,
the steps to run and how to start Afterword. In order, it:

1. waits for Afterword to close;
2. unpacks the zip into .update-new, checking that it holds this version of Afterword;
3. moves the files it replaces, and the files the new version no longer has, into .update-old (the files an
   update-only zip leaves out, such as the speaker-separation model, stay where they are);
4. moves the new files into place;
5. runs the steps of scripts/install.bat: uv sync, the model check, Afterword.exe;
6. deletes .update-old and the zip, and writes down how it went (updates.take_result);
7. starts Afterword.

If a step fails, it removes the new files, moves the old ones back and runs uv sync again, so the old
version works as before. If it is cut short (the computer turned off, say), Afterword undoes what it left
when it next starts (app/main.py), as does the next update: .update-names lists the new files until the
new version is fully in place. While it works it holds .update-running locked, so a copy of Afterword
started meanwhile knows to wait (running()); the system lets go of the lock however this ends.

After a good update, the version in the person's list of installed apps is brought up to date, when
scripts/silent_install.ps1 put Afterword there for this folder (note_version).

.venv and .git are never touched. Recordings, transcripts, voices and settings are in the app's data
folder, which this never touches either.

A small window says what it is doing. It has no close button that works, as closing it half-way would
leave Afterword half-updated; without tkinter it runs with no window.
"""

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from datetime import datetime
from pathlib import Path

NEW = ".update-new"  # the new version's files, unpacked, until they are moved into place
OLD = ".update-old"  # the files they replace, until the new version is fully in place
NAMES = ".update-names"  # the new version's files, while an update is under way
RUNNING = ".update-running"  # held locked while this runs
FILES = ".afterword-files"  # the installed version's files (also in each zip), so files a version drops are removed
LEFT_ALONE = {".venv", ".git", NEW, OLD, NAMES, RUNNING}  # never moved or deleted
# The entry in the person's list of installed apps that scripts/silent_install.ps1 writes (HKEY_CURRENT_USER).
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Afterword"
WAIT_SECONDS = 120
WINDOWS = sys.platform == "win32"
NO_WINDOW = 0x08000000 if WINDOWS else 0  # CREATE_NO_WINDOW: no console for uv and the scripts
DETACHED = 0x00000008 if WINDOWS else 0  # DETACHED_PROCESS: Afterword outlives this


class Failed(Exception):
    """A step did not work: the message says which, in words for the user."""


class Log:
    def __init__(self, path: str | None):
        self._file = None
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._file = open(path, "w", encoding="utf-8", errors="replace")

    def write(self, text: str) -> None:
        if self._file:
            self._file.write(f"{datetime.now():%H:%M:%S} {text.rstrip()}\n")
            self._file.flush()

    def close(self) -> None:
        if self._file:
            self._file.close()


# The files


def valid(name: str) -> bool:
    """A relative path inside Afterword's folder, written with forward slashes."""
    if not name or "\\" in name or ":" in name or name.startswith("/"):
        return False
    return all(part not in ("", ".", "..") for part in name.split("/"))


def managed(name: str) -> bool:
    """A file of the app's own, which an update may replace or delete."""
    return valid(name) and name.split("/")[0] not in LEFT_ALONE


def read_list(path: Path) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [line.strip() for line in lines if managed(line.strip())]


def write_list(path: Path, names: list[str]) -> None:
    path.write_text("".join(f"{name}\n" for name in sorted(names)), encoding="utf-8")


def unpack(zip_path: Path, target: Path, version: str) -> list[str]:
    """Unpack the zip's Afterword-<version> folder into `target`; return its files."""
    prefix = f"Afterword-{version}/"
    if target.exists():
        shutil.rmtree(target)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            entries = [info for info in archive.infolist() if not info.is_dir()]
            names = []
            for info in entries:
                name = info.filename[len(prefix):] if info.filename.startswith(prefix) else ""
                if not managed(name):
                    raise Failed(f"The download holds a file it should not ({info.filename}), so it was not installed.")
                names.append(name)
            if "app/__init__.py" not in names or "pyproject.toml" not in names:
                raise Failed("The download is not a version of Afterword, so it was not installed.")
            project = archive.read(prefix + "pyproject.toml").decode("utf-8", "replace")
            if f'\nversion = "{version}"' not in "\n" + project:
                raise Failed(f"The download is not Afterword {version}, so it was not installed.")
            for info, name in zip(entries, names):
                path = target / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, open(path, "wb") as copy:
                    shutil.copyfileobj(source, copy)
    except (zipfile.BadZipFile, OSError) as error:
        raise Failed(f"The download could not be unpacked ({error}).") from error
    return names


def files_of(root: Path, names: list[str], version: str) -> tuple[list[str], list[str]]:
    """The new version's files: those in the zip, and those its .afterword-files lists but the zip leaves out.
    An update-only zip (scripts/package.ps1) leaves out the speaker-separation model, which then stays as it
    is in Afterword's folder; the model check after it makes sure it is the one the new version needs.
    Returns (all the new version's files, the ones kept from the folder). Raises Failed if a file left out
    is not in the folder either."""
    listed = sorted(set(names) | set(read_list(root / NEW / FILES)))
    zipped = set(names)
    kept = [name for name in listed if name not in zipped]
    missing = [name for name in kept if not (root / name).is_file()]
    if missing:
        raise Failed(
            f"This update file leaves out {missing[0]}, which Afterword's folder does not have either, so it was "
            f"not installed. Install the full Afterword-{version}.zip instead."
        )
    return listed, kept


def move(source: Path, target: Path) -> None:
    """Move one file, trying again for a few seconds while something (a virus scanner, say) has it open."""
    target.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(20):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)


def swap(root: Path, names: list[str], old: list[str]) -> None:
    """Move the old files aside, and the new ones into their places."""
    try:
        for name in sorted(set(names) | set(old)):
            if managed(name) and (root / name).is_file():
                move(root / name, root / OLD / name)
        for name in names:
            move(root / NEW / name, root / name)
    except OSError as error:
        raise Failed(f"A file in Afterword's folder could not be replaced ({error}). Another program may have it open.") from error


def undo(root: Path, names: list[str]) -> None:
    """Put the old files back: remove each new file that was moved into place, then move the old ones back."""
    for name in names:
        if managed(name) and not (root / NEW / name).exists() and (root / name).is_file():
            (root / name).unlink()  # it came from .update-new, so it is the new version's
    backup = root / OLD
    if backup.is_dir():
        for path in sorted(backup.rglob("*")):
            if path.is_file():
                move(path, root / path.relative_to(backup))
    finish(root)


def finish(root: Path) -> None:
    """Remove what the update used. .update-names goes first: once it is gone, the update is complete."""
    (root / NAMES).unlink(missing_ok=True)
    for folder in (OLD, NEW):
        shutil.rmtree(root / folder, ignore_errors=True)


def undo_leftovers(root: Path, log: Log) -> None:
    """An earlier update was cut short: undo it if it had not finished, or just tidy up if it had."""
    if (root / NAMES).exists():
        log.write("Undoing an earlier update that did not finish")
        undo(root, read_list(root / NAMES))
    elif (root / OLD).exists() or (root / NEW).exists():
        finish(root)


def left_over(root: Path) -> bool:
    """An earlier update left something to undo or tidy away."""
    return any((root / name).exists() for name in (NAMES, OLD, NEW))


# While it runs


def _lock(file) -> None:
    """Lock the file's first byte, or raise OSError at once when another process has it."""
    file.seek(0)
    if WINDOWS:
        import msvcrt

        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(file) -> None:
    file.seek(0)
    if WINDOWS:
        import msvcrt

        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(file.fileno(), fcntl.LOCK_UN)


def hold(root: Path):
    """Lock .update-running for as long as this update runs. Returns the open file, to give to let_go();
    None when another update holds it."""
    file = open(root / RUNNING, "a+b")
    try:
        _lock(file)
    except OSError:
        file.close()
        return None
    return file


def let_go(file, root: Path) -> None:
    try:
        _unlock(file)
    except OSError:
        pass
    file.close()
    try:
        (root / RUNNING).unlink(missing_ok=True)
    except OSError:
        pass  # a copy of Afterword is looking at it; left, it is not locked, so it means nothing


def running(root: Path) -> bool:
    """An update is at work on this folder now. Only a file to look for, when none is."""
    if not (root / RUNNING).exists():
        return False
    try:
        file = open(root / RUNNING, "a+b")
    except OSError:
        return False
    try:
        _lock(file)
    except OSError:
        return True
    else:
        _unlock(file)
        return False
    finally:
        file.close()


# The list of installed apps


def _same_folder(first: str, second: Path) -> bool:
    return os.path.normcase(os.path.abspath(str(first).rstrip("\\/"))) == os.path.normcase(os.path.abspath(str(second)))


def note_version(root: Path, version: str, registry=None) -> bool:
    """Show `version` in the person's list of installed apps, when scripts/silent_install.ps1 put Afterword
    there for this folder. False, and nothing changes, when there is no such entry, or on a Mac.
    `registry`: the winreg module, or a stand-in for tests."""
    if registry is None:
        try:
            import winreg as registry
        except ImportError:
            return False
    try:
        with registry.OpenKey(registry.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, registry.KEY_READ | registry.KEY_SET_VALUE) as key:
            location, _ = registry.QueryValueEx(key, "InstallLocation")
            if not isinstance(location, str) or not _same_folder(location, root):
                return False  # another copy of Afterword, in another folder
            registry.SetValueEx(key, "DisplayVersion", 0, registry.REG_SZ, version)
    except OSError:
        return False
    return True


# The steps


def environment() -> dict[str, str]:
    values = {key: value for key, value in os.environ.items() if key.upper() not in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")}
    values["PYTHONUTF8"] = "1"
    return values


def run_step(step: dict, root: Path, log: Log, show) -> None:
    """Run one command in Afterword's folder, showing its latest line. Raises Failed if a required one fails."""
    log.write(f"$ {' '.join(step['command'])}")
    try:
        process = subprocess.Popen(
            step["command"], cwd=root, env=environment(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )
    except OSError as error:
        log.write(f"Could not start: {error}")
        if step.get("required"):
            raise Failed(f"{step['title']} could not start ({error}).") from error
        return
    for raw in iter(process.stdout.readline, b""):
        text = raw.decode("utf-8", "replace")
        log.write(text)
        latest = text.replace("\r", "\n").strip().splitlines()
        if latest and latest[-1].strip():
            show(detail=latest[-1].strip()[:110])
    code = process.wait()
    log.write(f"(exit code {code})")
    if code and step.get("required"):
        raise Failed(f"{step['title']} did not finish (error {code}).")


def wait_for_exit(pid: int, seconds: float) -> bool:
    """Wait for process `pid` to end. True once it has, False if it is still running after `seconds`."""
    if WINDOWS:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return True  # already gone
        try:
            return kernel32.WaitForSingleObject(handle, int(seconds * 1000)) == 0
        finally:
            kernel32.CloseHandle(handle)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.2)
    return False


def start_app(plan: dict) -> bool:
    for program in plan["start"]["programs"]:
        if Path(program).is_file():
            subprocess.Popen(
                [program, *plan["start"]["arguments"]], cwd=plan["root"], env=environment(),
                creationflags=DETACHED, close_fds=True,
            )
            return True
    return False


def update(plan: dict, show=lambda **_: None, wait=wait_for_exit, run=run_step, start=start_app, registry=None) -> dict:
    """Do the whole update; return what is written to the result file. `registry`: as note_version's."""
    root = Path(plan["root"])
    result = {"ok": False, "version": plan["version"], "installed": plan["installed"], "log": plan.get("log"), "message": ""}
    try:
        held = hold(root)
    except OSError:
        held = None  # the folder cannot be written to: the update fails below, and says why
    else:
        if held is None:
            # Another update is at work on this folder. Its log and result are left alone, and it starts Afterword.
            return {**result, "message": "Another update of Afterword is under way, so nothing was changed."}
    log = Log(plan.get("log"))
    names: list[str] = []
    swapped = False
    try:
        show(step="Waiting for Afterword to close")
        if not wait(plan["pid"], WAIT_SECONDS):
            raise Failed("Afterword did not close, so nothing was changed.")
        undo_leftovers(root, log)
        show(step="Unpacking the new version")
        names = unpack(Path(plan["zip"]), root / NEW, plan["version"])
        log.write(f"{len(names)} files in the new version")
        listed, kept = files_of(root, names, plan["version"])
        if kept:
            log.write(f"{len(kept)} files kept from the installed version (an update-only zip leaves them out)")
        write_list(root / NAMES, names)  # from here, an update cut short is undone next time
        swapped = True
        show(step="Putting the new files in place")
        swap(root, names, [name for name in read_list(root / FILES) if name not in listed])
        for step in plan["install"]:
            show(step=step["title"], detail="")
            run(step, root, log, show)
        write_list(root / FILES, listed)
        finish(root)
        Path(plan["zip"]).unlink(missing_ok=True)
        try:
            if note_version(root, plan["version"], registry):
                log.write(f"The list of installed apps shows {plan['version']}")
        except Exception:  # noqa: BLE001 - the update itself worked
            log.write(traceback.format_exc())
        result.update(ok=True, message=f"Afterword is updated to {plan['version']}.")
    except Exception as error:  # noqa: BLE001 - every failure is reported, and the old version put back
        log.write(traceback.format_exc())
        message = str(error) if isinstance(error, Failed) else f"Something unexpected went wrong ({type(error).__name__}: {error})."
        if swapped:
            show(step=f"Putting back Afterword {plan['installed']}", detail="")
            try:
                undo(root, names)
            except Exception:  # noqa: BLE001
                log.write(traceback.format_exc())
                download = Path(plan["zip"])
                message += (
                    f" Putting Afterword {plan['installed']} back did not finish either. To repair it, unzip {download.name} "
                    f"(in {download.parent}), or any version's zip from Afterword's releases page, and run "
                    f'scripts\\silent_install.cmd -Destination "{root}" from the unzipped folder. It puts every file in place again.'
                )
            else:
                try:
                    for step in plan["restore"]:
                        run(step, root, log, show)
                    message += f" Afterword {plan['installed']} was put back, unchanged."
                except Exception:  # noqa: BLE001 - often the same cause, such as no internet; the old libraries may well be intact
                    log.write(traceback.format_exc())
                    message += (
                        f" Afterword {plan['installed']} was put back, but its libraries could not be checked. "
                        "If Afterword does not work, run install in Afterword's scripts folder."
                    )
        else:
            shutil.rmtree(root / NEW, ignore_errors=True)
        result["message"] = message
    log.write(result["message"])
    try:
        Path(plan["result"]).write_text(json.dumps(result, indent=2), encoding="utf-8")
    except OSError:
        pass
    if held is not None:
        let_go(held, root)  # before Afterword starts, or it would take itself to be in the update's way
    show(step="Starting Afterword", detail="")
    try:
        start(plan)
    except OSError as error:
        log.write(f"Could not start Afterword: {error}")
    log.close()
    return result


# The window


class Window:
    """A small window saying what the update is doing. Tkinter is not safe across threads, so the work
    sends its news through a queue that the window reads."""

    def __init__(self, version: str, icon: Path | None = None):
        import tkinter as tk
        from tkinter import ttk

        self._news: queue.Queue = queue.Queue()
        self._root = tk.Tk()
        self._root.title("Updating Afterword")
        self._root.resizable(False, False)
        self._root.protocol("WM_DELETE_WINDOW", lambda: None)  # closing it half-way would leave Afterword half-updated
        if icon and icon.is_file():
            try:
                self._root.iconbitmap(str(icon))
            except tk.TclError:
                pass
        frame = ttk.Frame(self._root, padding=20)
        frame.grid()
        ttk.Label(frame, text=f"Updating Afterword to {version}", font=("Segoe UI Semibold", 12)).grid(sticky="w")
        self._step = tk.StringVar(value="Starting")
        ttk.Label(frame, textvariable=self._step, font=("Segoe UI", 10)).grid(sticky="w", pady=(10, 4))
        bar = ttk.Progressbar(frame, mode="indeterminate", length=420)
        bar.grid(sticky="we")
        bar.start(12)
        self._detail = tk.StringVar()
        ttk.Label(frame, textvariable=self._detail, font=("Segoe UI", 8), foreground="#666", width=70).grid(sticky="w", pady=(4, 10))
        ttk.Label(
            frame,
            text="Afterword opens again by itself when this is finished, usually within a few minutes.\n"
            "Your recordings, transcripts, voices and settings are kept.",
            font=("Segoe UI", 9),
            justify="left",
        ).grid(sticky="w")
        self._root.update_idletasks()
        width, height = self._root.winfo_width(), self._root.winfo_height()
        x = (self._root.winfo_screenwidth() - width) // 2
        y = (self._root.winfo_screenheight() - height) // 3
        self._root.geometry(f"+{x}+{y}")

    def show(self, step: str | None = None, detail: str | None = None) -> None:
        self._news.put((step, detail))

    def run(self, work) -> None:
        thread = threading.Thread(target=work)
        thread.start()

        def poll() -> None:
            while not self._news.empty():
                step, detail = self._news.get()
                if step is not None:
                    self._step.set(step + "…")
                if detail is not None:
                    self._detail.set(detail)
            if thread.is_alive():
                self._root.after(100, poll)
            else:
                self._root.destroy()

        poll()
        self._root.mainloop()
        thread.join()


def main(argv: list[str]) -> int:
    plan = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    try:
        window = Window(plan["version"], Path(plan["root"]) / "app" / "assets" / "afterword.ico")
    except Exception:  # noqa: BLE001 - no tkinter, or no screen: update without a window
        window = None
    if window is None:
        update(plan)
    else:
        window.run(lambda: update(plan, window.show))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
