"""Install a newer version of Afterword from its zip file, which whoever supports Afterword sends the user.

Afterword never looks for new versions online. A new version is the zip scripts/package.ps1 makes,
Afterword-<version>.zip, with its checksum beside it as Afterword-<version>.zip.sha256. In Settings,
"Install update from file" lets the user choose the zip. prepare() checks that it holds a newer version of
Afterword (and matches its checksum file, if that is beside it), then copies it into the app's data folder,
so the user's own file is left alone.

"Restart to update" then starts app/update_runner.py, which waits for Afterword to close, puts the new
files in place, runs the same steps as scripts/install.bat, and starts Afterword again; if any step fails it
puts the old version back. The runner tells the next start how it went (take_result).

Only an installed copy on Windows updates itself (install_problem). Elsewhere, and in a developer's git
checkout, the user follows "Updating by hand" in docs/INSTALL.md.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app import __version__
from app.store.paths import REPO_ROOT, app_data_dir

UPDATE_DIR = "update"  # in the app's data folder: the chosen zip, the runner and its log
RESULT_FILE = "update-result.json"  # in the app's data folder: how the last update went, read at the next start
RUNNER = Path(__file__).with_name("update_runner.py")
CHECKSUM = ".sha256"  # scripts/package.ps1 writes the zip's SHA-256 beside it, in a file named after it plus this
CHUNK = 1 << 20
# The version names files on disk, so it must be plain: digits, letters, dots and dashes.
PLAIN_VERSION = r"[0-9][0-9A-Za-z.\-]{0,40}"
# The files every version's zip holds, inside its Afterword-<version> folder.
NEEDED = ("app/__init__.py", "pyproject.toml", ".afterword-files")
NOT_AFTERWORD = "This file is not an Afterword update. Choose the Afterword-<version>.zip file you were sent."


def zip_name(version: str) -> str:
    """The new version's file, as scripts/package.ps1 names it."""
    return f"Afterword-{version}.zip"


class UpdateError(Exception):
    """The update could not be prepared or started: the message says why, in words for the user."""


def version_key(version: str) -> tuple[int, ...]:
    """'v0.2.10' -> (0, 2, 10), so versions compare as numbers and 0.2.10 comes after 0.2.9.
    Each number is cut to 9 digits, so no version, however long, can stop the comparison."""
    return tuple(int(number[:9]) for number in re.findall(r"\d+", version))


# Can this copy update itself?


def venv_home(root: Path = REPO_ROOT) -> Path | None:
    """The folder of the Python that .venv is built on (pyvenv.cfg's `home`). uv sync leaves it alone, so
    the runner runs in it while .venv is changed."""
    try:
        text = (root / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return None
    found = re.search(r"^\s*home\s*=\s*(.+?)\s*$", text, re.MULTILINE)
    return Path(found.group(1)) if found else None


def find_uv() -> list[str] | None:
    """How to run uv, which installs the app's libraries: on the PATH, or where scripts/install.bat put it."""
    found = shutil.which("uv")
    if found:
        return [found]
    installed = Path.home() / ".local" / "bin" / "uv.exe"
    return [str(installed)] if installed.is_file() else None


BY_HAND = 'To update, follow "Updating by hand" in docs\\INSTALL.md in Afterword\'s folder.'


def install_problem(root: Path = REPO_ROOT, platform: str = sys.platform, uv=find_uv) -> str | None:
    """Why this copy cannot update itself, in words for the user, or None when it can."""
    if platform != "win32":
        return f"On this computer Afterword does not update itself yet. {BY_HAND}"
    if (root / ".git").exists():
        return "This is a developer's copy of Afterword, kept up to date with git, so it does not update itself."
    home = venv_home(root)
    if home is None or not (home / "pythonw.exe").is_file() or not (root / ".venv" / "Scripts" / "python.exe").is_file():
        return f"Afterword was not set up by scripts\\install, so it cannot update itself. {BY_HAND}"
    if uv() is None:
        return "uv, the tool that installs Afterword's libraries, was not found. Run install in Afterword's scripts folder once, then try again."
    probe = root / ".update-write-check"
    try:
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return "This Windows account cannot change the files in Afterword's folder, so it cannot update itself."
    return None


# The chosen zip


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class Release:
    """What a version's zip holds: its version, its files, the files that version has (.afterword-files, which
    in an update-only zip also lists the files left out), and the model hashes it was tested with."""

    version: str
    files: frozenset[str]
    listed: frozenset[str]
    model_hashes: dict

    @property
    def left_out(self) -> list[str]:
        """The files an update-only zip leaves out, which the installed copy must already have."""
        return sorted(self.listed - self.files)


def read_release(path: Path) -> Release:
    """Read the zip at `path`, checked as app/update_runner.py checks it before installing: one
    Afterword-<version> folder, holding the files every version has, and a pyproject.toml of that version.
    Raises UpdateError when it is not such a zip."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            folders = {name.split("/", 1)[0] for name in names}
            found = re.fullmatch(rf"Afterword-({PLAIN_VERSION})", folders.pop()) if len(folders) == 1 else None
            if not found or any(f"{found.group(0)}/{name}" not in names for name in NEEDED):
                raise UpdateError(NOT_AFTERWORD)
            prefix = found.group(0) + "/"
            project = archive.read(prefix + "pyproject.toml").decode("utf-8", "replace")
            listed = archive.read(prefix + ".afterword-files").decode("utf-8", "replace").splitlines()
            hashes_name = prefix + "scripts/model_hashes.json"
            hashes = json.loads(archive.read(hashes_name)) if hashes_name in names else {}
    except (zipfile.BadZipFile, OSError, ValueError) as error:
        raise UpdateError(NOT_AFTERWORD) from error
    version = found.group(1)
    if f'\nversion = "{version}"' not in "\n" + project:
        raise UpdateError(NOT_AFTERWORD)
    files = frozenset(name[len(prefix):] for name in names if name.startswith(prefix) and not name.endswith("/"))
    listed_files = frozenset(line.strip() for line in listed if line.strip()) | files
    return Release(version, files, listed_files, hashes if isinstance(hashes, dict) else {})


def version_in(path: Path) -> str:
    """The version of Afterword the zip at `path` holds. Raises UpdateError when it is not such a zip."""
    return read_release(path).version


def _left_out_problem(release: Release, root: Path) -> str | None:
    """Why this copy cannot take an update-only zip, or None. The files it leaves out must be in Afterword's
    folder already, and a model file must be the one the new version was tested with."""
    for name in release.left_out:
        path = root / name
        if not path.is_file():
            return (
                f"This update-only file needs {name} in Afterword's folder, and it is not there. Ask for the full "
                f"Afterword-{release.version}.zip instead."
            )
        if name.startswith("models/") and release.model_hashes.get(name[len("models/"):]) != _sha256(path):
            return (
                f"Afterword {release.version} needs a different speaker-separation model, which an update-only file "
                f"does not carry. Ask for the full Afterword-{release.version}.zip instead."
            )
    return None


def _published_checksum(source: Path) -> str | None:
    """The SHA-256 in the checksum file beside `source`, if there is one ("<hex>  <name>", as package.ps1 writes it)."""
    try:
        text = source.with_name(source.name + CHECKSUM).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = re.match(r"\s*([0-9a-fA-F]{64})\b", text)
    return found.group(1).lower() if found else ""


def prepare(source: Path, installed: str = __version__, folder: Path | None = None, root: Path = REPO_ROOT) -> tuple[Path, str]:
    """Check the zip the user chose and copy it into `folder` (the data folder's update folder) as
    Afterword-<version>.zip, ready for Restart to update. Returns the copy and its version.

    The copy is what is checked, so the file installed is the file checked. Raises UpdateError when the zip
    is not an Afterword update, does not match its checksum file, is not newer than `installed`, or is an
    update-only zip that leaves out files this copy (in `root`) does not have as the new version needs them.
    """
    folder = folder or app_data_dir() / UPDATE_DIR
    partial = folder / "Afterword-chosen.zip.partial"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, partial)
    except OSError as error:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"The file could not be read ({error}).") from error
    try:
        release = read_release(partial)
        version = release.version
        wanted = _published_checksum(source)
        if wanted is not None and _sha256(partial) != wanted:
            raise UpdateError(
                f"{source.name} does not match its checksum file, {source.name}{CHECKSUM}, so it may be damaged "
                "or altered. Ask for it again."
            )
        if version_key(version) == version_key(installed):
            raise UpdateError(f"This is Afterword {version}, the version already installed.")
        if version_key(version) < version_key(installed):
            raise UpdateError(f"This is Afterword {version}, older than this one ({installed}), so it was not installed.")
        problem = _left_out_problem(release, root)
        if problem:
            raise UpdateError(problem)
        target = folder / zip_name(version)
        for old in folder.glob("Afterword-*.zip*"):
            if old != partial:
                old.unlink(missing_ok=True)  # an earlier choice, or an older download
        partial.replace(target)
    except OSError as error:
        raise UpdateError(f"The file could not be made ready to install ({error}).") from error
    finally:
        partial.unlink(missing_ok=True)
    return target, version


# Install


def plan(zip_path: Path, version: str, pid: int, root: Path = REPO_ROOT, data: Path | None = None, uv: list[str] | None = None) -> dict:
    """What the runner is to do: install `zip_path` over `root` once process `pid` has ended."""
    data = data or app_data_dir()
    folder = data / UPDATE_DIR
    python = str(root / ".venv" / "Scripts" / "python.exe")
    sync = {"title": "Installing the libraries Afterword needs", "command": [*(uv or find_uv() or ["uv"]), "sync", "--frozen", "--no-dev"], "required": True}
    exe = {"title": "Making Afterword's program file", "command": [python, "scripts/make_exe.py"], "required": False}
    return {
        "root": str(root),
        "zip": str(zip_path),
        "version": version,
        "installed": __version__,
        "pid": pid,
        "log": str(folder / "update.log"),
        "result": str(data / RESULT_FILE),
        # The same steps as scripts/install.bat, after the files are in place.
        "install": [
            sync,
            {"title": "Checking the speech models", "command": [python, "scripts/setup_models.py"], "required": True},
            exe,
        ],
        # After a failure, with the old files back: the old version's libraries again.
        "restore": [sync, exe],
        "start": {
            "programs": [str(root / ".venv" / "Scripts" / "Afterword.exe"), str(root / ".venv" / "Scripts" / "pythonw.exe")],
            "arguments": ["-m", "app.main"],
        },
    }


def start_install(zip_path: Path, version: str, pid: int | None = None, root: Path = REPO_ROOT, data: Path | None = None, launch=subprocess.Popen) -> None:
    """Start the runner, which waits for this app (process `pid`) to end, then installs `zip_path`.
    The caller then quits the app. Raises UpdateError when the runner cannot be started."""
    problem = install_problem(root)
    if problem:
        raise UpdateError(problem)
    data = data or app_data_dir()
    folder = data / UPDATE_DIR
    try:
        folder.mkdir(parents=True, exist_ok=True)
        # A copy outside Afterword's folder, as the runner replaces the files there, itself included.
        runner = folder / RUNNER.name
        shutil.copyfile(RUNNER, runner)
        steps = plan(zip_path, version, os.getpid() if pid is None else pid, root, data)
        plan_file = folder / "plan.json"
        plan_file.write_text(json.dumps(steps, indent=2), encoding="utf-8")
        (data / RESULT_FILE).unlink(missing_ok=True)
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        launch(
            [str(venv_home(root) / "pythonw.exe"), "-I", str(runner), str(plan_file)],
            cwd=str(folder),
            env=_clean_environment(),
            creationflags=flags,
            close_fds=True,
        )
    except OSError as error:
        raise UpdateError(f"The update could not be started ({error}). Afterword is unchanged.") from error


def _clean_environment() -> dict[str, str]:
    """This app's environment without the variables that would point the runner's Python at .venv."""
    environment = {key: value for key, value in os.environ.items() if key.upper() not in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__")}
    environment["PYTHONUTF8"] = "1"
    return environment


def take_result(data: Path | None = None) -> dict | None:
    """How the last update went, once: {"ok": bool, "version": ..., "installed": ..., "message": ..., "log": ...}."""
    path = (data or app_data_dir()) / RESULT_FILE
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        path.unlink(missing_ok=True)
    return result if isinstance(result, dict) else None
