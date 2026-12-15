"""scripts/silent_install.ps1, the install for IT tools (docs/IT-INSTALL.md), run for real on a small fake
release. Nothing here reaches the network: the runs that get as far as the steps stop at uv, which finds no
lock file in the fake release. The real install was run end to end by hand (see the pull request)."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the silent install is for Windows")

ROOT = Path(__file__).resolve().parents[1]
APP_OPEN = 1618


def fake_release(folder: Path, version: str, extra: tuple[str, ...] = ()) -> Path:
    release = folder / f"Afterword-{version}"
    files = {
        "pyproject.toml": f'[project]\nname = "afterword"\nversion = "{version}"\n',
        "app/__init__.py": f'__version__ = "{version}"\n',
        **{name: "# part of the fake release\n" for name in extra},
    }
    for name, text in files.items():
        path = release / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for script in ("silent_install.ps1", "silent_install.cmd"):
        (release / "scripts").mkdir(exist_ok=True)
        shutil.copy2(ROOT / "scripts" / script, release / "scripts" / script)
    names = [*files, "scripts/silent_install.ps1", "scripts/silent_install.cmd", ".afterword-files"]
    (release / ".afterword-files").write_text("".join(f"{name}\n" for name in sorted(names)), encoding="utf-8")
    return release


def run(release: Path, destination: Path, log: Path, *options: str, local: Path | None = None) -> int:
    env = {**os.environ, "LOCALAPPDATA": str(local or log.parent)}
    command = [str(release / "scripts" / "silent_install.cmd"), "-Destination", str(destination), "-Log", str(log), "-NoShortcuts", *options]
    return subprocess.run(command, env=env, capture_output=True, timeout=300).returncode


def uv_found() -> bool:
    return bool(shutil.which("uv")) or (Path.home() / ".local" / "bin" / "uv.exe").is_file()


def test_a_folder_that_is_not_a_release_is_refused(tmp_path):
    release = fake_release(tmp_path / "src", "9.9.9")
    (release / ".afterword-files").unlink()
    code = run(release, tmp_path / "dest", tmp_path / "install.log")
    assert code == 1
    assert "not an unzipped Afterword release" in (tmp_path / "install.log").read_text(encoding="utf-8")
    assert not (tmp_path / "dest" / "app").exists()


def test_a_newer_copy_is_never_replaced(tmp_path):
    destination = tmp_path / "dest"
    newer = fake_release(tmp_path / "newer", "9.9.10")
    shutil.copytree(newer, destination)
    release = fake_release(tmp_path / "src", "9.9.9")
    code = run(release, destination, tmp_path / "install.log")
    assert code == 0
    assert '"9.9.10"' in (destination / "pyproject.toml").read_text(encoding="utf-8")
    assert "newer version is already installed" in (tmp_path / "install.log").read_text(encoding="utf-8")


@pytest.fixture
def uninstall_key():
    """A key of the test's own in place of Afterword's entry in the list of installed apps, deleted after."""
    import uuid
    import winreg

    path = rf"Software\AfterwordTests\{uuid.uuid4().hex}"
    yield path
    for key in (path, r"Software\AfterwordTests"):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except OSError:
            pass


def _entry(path: str, **values: str) -> dict:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
        for name, value in values.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        return {name: winreg.QueryValueEx(key, name)[0] for name in ("DisplayVersion", "InstallLocation")}


def test_a_newer_copy_updated_by_itself_shows_its_version_in_the_list_of_installed_apps(tmp_path, uninstall_key):
    destination = tmp_path / "dest"
    shutil.copytree(fake_release(tmp_path / "newer", "9.9.10"), destination)  # Afterword updated itself to 9.9.10
    _entry(uninstall_key, DisplayVersion="9.9.9", InstallLocation=str(destination))
    release = fake_release(tmp_path / "src", "9.9.9")
    assert run(release, destination, tmp_path / "install.log", "-UninstallKey", f"HKCU:\\{uninstall_key}") == 0
    assert _entry(uninstall_key)["DisplayVersion"] == "9.9.10"

    _entry(uninstall_key, DisplayVersion="9.9.9", InstallLocation=str(tmp_path / "another copy"))
    assert run(release, destination, tmp_path / "install.log", "-UninstallKey", f"HKCU:\\{uninstall_key}") == 0
    assert _entry(uninstall_key)["DisplayVersion"] == "9.9.9"  # not this copy's entry: left alone


def test_the_uv_checksum_is_empty_or_a_sha256():
    """Empty, uv comes from astral.sh's installer; filled in, from uv's own zip, checked against it."""
    import re

    script = (ROOT / "scripts" / "silent_install.ps1").read_text(encoding="utf-8")
    found = re.search(r'^\$UvSha256 = "([^"]*)"', script, re.MULTILINE)
    assert found and re.fullmatch(r"|[0-9a-fA-F]{64}", found.group(1))


def test_nothing_changes_while_afterword_is_open(tmp_path):
    destination = tmp_path / "dest"
    shutil.copytree(fake_release(tmp_path / "old", "9.9.8"), destination)
    # A Python of the installed copy's own, as Afterword runs (a copied program may be blocked from running here).
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(destination / ".venv")], check=True, timeout=120)
    program = destination / ".venv" / "Scripts" / "python.exe"
    running = subprocess.Popen([str(program), "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        release = fake_release(tmp_path / "src", "9.9.9")
        assert run(release, destination, tmp_path / "install.log") == APP_OPEN
        assert '"9.9.8"' in (destination / "pyproject.toml").read_text(encoding="utf-8")
        assert run(release, destination, tmp_path / "remove.log", "-Uninstall") == APP_OPEN
        assert destination.exists()
    finally:
        running.kill()
        running.wait()


@pytest.mark.skipif(not uv_found(), reason="needs uv installed, or the script would download it")
def test_files_are_copied_and_those_a_version_dropped_are_removed(tmp_path):
    destination = tmp_path / "dest"
    shutil.copytree(fake_release(tmp_path / "old", "9.9.8", extra=("app/dropped.py",)), destination)
    (destination / "app" / "mine.txt").write_text("not the app's", encoding="utf-8")
    release = fake_release(tmp_path / "src", "9.9.9", extra=("app/added.py",))
    code = run(release, destination, tmp_path / "install.log")
    log = (tmp_path / "install.log").read_text(encoding="utf-8")
    assert code == 1 and "Installing Python and the app's libraries" in log  # uv finds no lock file in the fake
    assert '"9.9.9"' in (destination / "pyproject.toml").read_text(encoding="utf-8")
    assert (destination / "app" / "added.py").is_file()
    assert not (destination / "app" / "dropped.py").exists()
    assert (destination / "app" / "mine.txt").is_file()  # not on the old list, so not the app's to remove
    assert "Run it again to carry on" in log


def test_uninstall_removes_the_app_and_keeps_the_person_s_data(tmp_path):
    destination = tmp_path / "dest"
    shutil.copytree(fake_release(tmp_path / "old", "9.9.8"), destination)
    long_folder = destination / ".venv" / "Lib" / "site-packages" / ("p" * 60) / ("q" * 60) / ("r" * 60) / ("s" * 60)
    os.makedirs("\\\\?\\" + str(long_folder))  # longer than Windows PowerShell 5.1 can remove itself
    data = tmp_path / "local" / "Afterword"
    data.mkdir(parents=True)
    (data / "app.db").write_bytes(b"the person's meetings")
    # From the installed copy itself, as the installed apps list runs it: its silent_install.cmd is still
    # being read when the script ends, so the folder goes a few seconds later.
    code = run(destination, destination, data / "install.log", "-Uninstall", local=tmp_path / "local")
    assert code == 0
    assert not (destination / "app").exists()
    for _ in range(100):
        if not destination.exists():
            break
        time.sleep(0.2)
    assert not destination.exists()
    assert (data / "app.db").read_bytes() == b"the person's meetings"
    assert "Afterword is removed" in (data / "install.log").read_text(encoding="utf-8")
