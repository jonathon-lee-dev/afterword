"""Check GitHub for a newer version of Afterword, download it and install it, only when the user asks.

New versions are published on the repository's Releases page by scripts/package.ps1 -Publish, each
tagged with its version, such as v0.2.7, with the zip as its one file. "Check for updates" in Settings
asks GitHub for the latest release and compares its version with this one. The request carries nothing
about the user or their meetings.

When there is a newer version, the zip is downloaded into the app's data folder and checked against the
SHA-256 checksum GitHub publishes for it, so a damaged or altered download is never installed. "Restart
to update" then starts app/update_runner.py, which waits for Afterword to close, puts the new files in
place, runs the same steps as scripts/install.bat, and starts Afterword again; if any step fails it puts
the old version back. The runner tells the next start how it went (take_result).

Only an installed copy on Windows updates itself (install_problem). Elsewhere, and in a developer's git
checkout, the check offers the download page instead, and the user follows docs/INSTALL.md.
"""

import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from app import __version__
from app.store.paths import REPO_ROOT, app_data_dir

REPOSITORY = "jonathon-lee-dev/afterword"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases/latest"
TIMEOUT_SECONDS = 15
USER_AGENT = "Afterword-update-check"

UPDATE_DIR = "update"  # in the app's data folder: the downloaded zip, the runner and its log
RESULT_FILE = "update-result.json"  # in the app's data folder: how the last update went, read at the next start
RUNNER = Path(__file__).with_name("update_runner.py")
CHUNK = 1 << 20


def zip_name(version: str) -> str:
    """The release's file, as scripts/package.ps1 names it."""
    return f"Afterword-{version}.zip"


@dataclass(frozen=True)
class Download:
    """The release's zip: where to get it, its size in bytes, and its SHA-256 checksum in hex."""

    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class UpdateCheck:
    """What the check found: `latest` is None when nothing has been published yet. `download` is None
    when the release has no zip with a checksum to check it against: then only the page is offered."""

    installed: str
    latest: str | None = None
    page: str = RELEASES_PAGE
    download: Download | None = None

    @property
    def newer_available(self) -> bool:
        return self.latest is not None and version_key(self.latest) > version_key(self.installed)


class UpdateCheckError(Exception):
    """GitHub could not be asked: the message says why, in words for the user."""


class UpdateError(Exception):
    """The update could not be downloaded or started: the message says why, in words for the user."""


class DownloadCancelled(Exception):
    """The download was stopped because Settings closed."""


def version_key(version: str) -> tuple[int, ...]:
    """'v0.2.10' -> (0, 2, 10), so versions compare as numbers and 0.2.10 comes after 0.2.9.
    Each number is cut to 9 digits, so no tag, however long, can stop the comparison."""
    return tuple(int(number[:9]) for number in re.findall(r"\d+", version))


def release_page(url) -> str:
    """The page to open for a new version: the one GitHub names, if it is this repository's own release
    page, and otherwise the Releases page. Only a page under the repository is ever opened."""
    if isinstance(url, str) and url.startswith(f"https://github.com/{REPOSITORY}/releases/"):
        return url
    return RELEASES_PAGE


def _fetch_latest() -> dict | None:
    request = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:  # the repository has no published release yet
            return None
        raise UpdateCheckError(f"GitHub did not answer the check (error {error.code}). Try again later.") from error
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:
        # HTTPException: the connection closed part-way through the answer (IncompleteRead and the like).
        raise UpdateCheckError(
            "Could not reach GitHub. Check the internet connection and try again. "
            "An office network may block it."
        ) from error
    except ValueError as error:
        raise UpdateCheckError("GitHub's answer could not be read. Try again later.") from error


def _download_of(release: dict, version: str) -> Download | None:
    """The release's zip for `version`, if it has one with a SHA-256 checksum (GitHub's `digest`), from this
    repository's own releases. The version names files on disk, so it must be plain: digits, letters, dots."""
    if not re.fullmatch(r"[0-9][0-9A-Za-z.\-]{0,40}", version):
        return None
    assets = release.get("assets")
    for asset in assets if isinstance(assets, list) else []:
        if not isinstance(asset, dict) or asset.get("name") != zip_name(version):
            continue
        digest, url, size = asset.get("digest"), asset.get("browser_download_url"), asset.get("size")
        if (
            isinstance(digest, str)
            and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest)
            and isinstance(url, str)
            and url.startswith(f"https://github.com/{REPOSITORY}/releases/download/")
        ):
            return Download(url, size if isinstance(size, int) and size > 0 else 0, digest[7:].lower())
    return None


def check(installed: str = __version__, fetch=_fetch_latest) -> UpdateCheck:
    """Ask GitHub for the latest published version. Raises UpdateCheckError when it cannot."""
    release = fetch()
    if not release:
        return UpdateCheck(installed)
    if not isinstance(release, dict):
        raise UpdateCheckError("GitHub's answer could not be read. Try again later.")
    tag = release.get("tag_name")
    latest = (tag if isinstance(tag, str) else "").lstrip("v") or None
    return UpdateCheck(
        installed,
        latest,
        release_page(release.get("html_url")),
        _download_of(release, latest) if latest else None,
    )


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


def install_problem(root: Path = REPO_ROOT, platform: str = sys.platform, uv=find_uv) -> str | None:
    """Why this copy cannot update itself, in words for the user, or None when it can."""
    if platform != "win32":
        return "On this computer Afterword does not update itself yet. Download the new version from its page."
    if (root / ".git").exists():
        return "This is a developer's copy of Afterword, kept up to date with git, so it does not update itself."
    home = venv_home(root)
    if home is None or not (home / "pythonw.exe").is_file() or not (root / ".venv" / "Scripts" / "python.exe").is_file():
        return "Afterword was not set up by scripts\\install, so it cannot update itself. Download the new version from its page."
    if uv() is None:
        return "uv, the tool that installs Afterword's libraries, was not found. Run install in Afterword's scripts folder once, then try again."
    probe = root / ".update-write-check"
    try:
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return "This Windows account cannot change the files in Afterword's folder, so it cannot update itself."
    return None


# Download


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def download(
    found: UpdateCheck,
    folder: Path | None = None,
    progress=lambda done, total: None,
    cancelled=lambda: False,
    opener=urllib.request.urlopen,
) -> Path:
    """Download the newer version's zip into `folder`, check its checksum, and return where it is.

    A zip already downloaded and checked is used again. Older downloads are deleted. Raises UpdateError
    when it cannot be downloaded or does not match, and DownloadCancelled when `cancelled()` turns true.
    """
    if found.download is None or not found.latest:
        raise UpdateError("This version has no download to install. Download it from its page instead.")
    wanted = found.download
    folder = folder or app_data_dir() / UPDATE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / zip_name(found.latest)
    for old in folder.glob("Afterword-*.zip*"):
        if old != target:
            old.unlink(missing_ok=True)
    if target.is_file() and _sha256(target) == wanted.sha256:
        return target
    partial = target.with_name(target.name + ".partial")
    request = urllib.request.Request(wanted.url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    try:
        with opener(request, timeout=TIMEOUT_SECONDS) as response, partial.open("wb") as file:
            total = int(response.headers.get("Content-Length") or wanted.size or 0)
            done = 0
            while block := response.read(CHUNK):
                if cancelled():
                    raise DownloadCancelled
                file.write(block)
                digest.update(block)
                done += len(block)
                progress(done, total)
    except DownloadCancelled:
        partial.unlink(missing_ok=True)
        raise
    except urllib.error.HTTPError as error:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"GitHub did not send the new version (error {error.code}). Try again later.") from error
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:
        partial.unlink(missing_ok=True)
        raise UpdateError(
            "The download stopped. Check the internet connection and try again. An office network may block it."
        ) from error
    if digest.hexdigest() != wanted.sha256:
        partial.unlink(missing_ok=True)
        raise UpdateError("The download did not match the checksum GitHub published for it, so it was deleted. Try again.")
    partial.replace(target)
    return target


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
