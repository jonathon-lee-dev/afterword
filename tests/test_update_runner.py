"""The updater that installs a downloaded version over Afterword's folder (app/update_runner.py), run on
folders made here, with its steps and the app's start replaced."""

import json
import os
import sys
import time
import zipfile
from pathlib import Path

import pytest

from app import update_runner as runner

OLD_FILES = {
    "pyproject.toml": 'name = "afterword"\nversion = "0.2.6"\n',
    "app/__init__.py": '__version__ = "0.2.6"\n',
    "app/kept.py": "old kept\n",
    "app/dropped.py": "dropped in the new version\n",
    "docs/INSTALL.md": "old guide\n",
}
NEW_FILES = {
    "pyproject.toml": 'name = "afterword"\nversion = "0.2.7"\n',
    "app/__init__.py": '__version__ = "0.2.7"\n',
    "app/kept.py": "new kept\n",
    "app/added.py": "new in this version\n",
    "docs/INSTALL.md": "new guide\n",
    "models/speaker-diarization-community-1/config.yaml": "model\n",
}


def _folder(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def _contents(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in root.rglob("*")
        if path.is_file()
    }


def _zip(path: Path, files: dict[str, str], version: str = "0.2.7", prefix: str | None = None) -> Path:
    prefix = f"Afterword-{version}/" if prefix is None else prefix
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(prefix, "")  # git archive lists the folders too
        for name, text in files.items():
            archive.writestr(prefix + name, text)
    return path


@pytest.fixture
def setup(tmp_path):
    """An installed 0.2.6, with the list of its files and the parts an update leaves alone, and a 0.2.7 zip."""
    root = tmp_path / "Afterword"
    _folder(root, OLD_FILES)
    runner.write_list(root / runner.FILES, [*OLD_FILES, runner.FILES])
    _folder(root, {".venv/Scripts/python.exe": "venv", "models/parakeet/model.onnx": "downloaded by setup"})
    zip_path = _zip(tmp_path / "Afterword-0.2.7.zip", {**NEW_FILES, runner.FILES: "\n".join(NEW_FILES)})
    plan = {
        "root": str(root),
        "zip": str(zip_path),
        "version": "0.2.7",
        "installed": "0.2.6",
        "pid": 1234,
        "log": str(tmp_path / "data" / "update" / "update.log"),
        "result": str(tmp_path / "data" / "update-result.json"),
        "install": [{"title": "Installing the libraries", "command": ["uv", "sync"], "required": True},
                    {"title": "Making the program file", "command": ["make_exe"], "required": False}],
        "restore": [{"title": "Installing the libraries", "command": ["uv", "sync"], "required": True}],
        "start": {"programs": [], "arguments": []},
    }
    (tmp_path / "data").mkdir()
    return root, plan


class Steps:
    """Stands in for run_step: records each command and the version in place when it ran."""

    def __init__(self, fail: str | None = None, versions=("0.2.7",)):
        self.ran: list[tuple[str, str]] = []
        self._fail, self._versions = fail, versions

    def __call__(self, step, root, log, show):
        version = (root / "app" / "__init__.py").read_text(encoding="utf-8").split('"')[1]
        self.ran.append((step["command"][0], version))
        if step["command"][0] == self._fail and step["required"] and version in self._versions:
            raise runner.Failed(f"{step['title']} did not finish (error 2).")


class _Key:
    def __init__(self, values):
        self.values = values

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FakeRegistry:
    """Stands in for winreg: the person's list of installed apps, with Afterword's entry if given."""

    HKEY_CURRENT_USER, KEY_READ, KEY_SET_VALUE, REG_SZ = "HKCU", 0x20019, 0x0002, 1

    def __init__(self, entry: dict | None = None):
        self.keys = {} if entry is None else {("HKCU", runner.UNINSTALL_KEY): dict(entry)}

    def OpenKey(self, root, path, reserved, access):  # noqa: N802 - winreg's names
        if (root, path) not in self.keys:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        return _Key(self.keys[(root, path)])

    def QueryValueEx(self, key, name):  # noqa: N802
        if name not in key.values:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        return key.values[name], self.REG_SZ

    def SetValueEx(self, key, name, reserved, kind, value):  # noqa: N802
        key.values[name] = value


def _update(plan, steps, waited=True, registry=None):
    started = []
    result = runner.update(plan, wait=lambda pid, seconds: waited, run=steps, start=started.append, registry=registry or FakeRegistry())
    return result, started


def test_an_update_puts_the_new_version_in_place(setup):
    root, plan = setup
    steps = Steps()
    result, started = _update(plan, steps)

    assert result["ok"] and result["message"] == "Afterword is updated to 0.2.7."
    assert steps.ran == [("uv", "0.2.7"), ("make_exe", "0.2.7")]  # the steps ran on the new files
    files = _contents(root)
    for name, text in NEW_FILES.items():
        assert files[name] == text
    assert "app/dropped.py" not in files  # the old version's list says it was the app's, and the new one has none
    assert files[".venv/Scripts/python.exe"] == "venv" and files["models/parakeet/model.onnx"] == "downloaded by setup"
    assert runner.read_list(root / runner.FILES) == sorted([*NEW_FILES, runner.FILES])
    assert not any((root / name).exists() for name in (runner.NEW, runner.OLD, runner.NAMES))
    assert not Path(plan["zip"]).exists()
    assert json.loads(Path(plan["result"]).read_text(encoding="utf-8"))["ok"] is True
    assert started == [plan]


def test_a_failed_step_puts_the_old_version_back(setup):
    root, plan = setup
    before = _contents(root)
    steps = Steps(fail="uv")
    result, started = _update(plan, steps)

    assert not result["ok"]
    assert result["message"] == "Installing the libraries did not finish (error 2). Afterword 0.2.6 was put back, unchanged."
    assert steps.ran == [("uv", "0.2.7"), ("uv", "0.2.6")]  # then uv sync again, on the old files
    assert _contents(root) == before
    assert Path(plan["zip"]).exists()  # kept, so trying again needs no download
    assert started == [plan]  # the old version is started again
    assert "error 2" in Path(plan["result"]).read_text(encoding="utf-8")


def test_when_even_the_old_libraries_cannot_be_installed_it_says_what_to_do(setup):
    root, plan = setup
    before = _contents(root)
    result, _ = _update(plan, Steps(fail="uv", versions=("0.2.6", "0.2.7")))  # no internet, say
    assert result["message"].endswith("If Afterword does not work, run install in Afterword's scripts folder.")
    assert _contents(root) == before  # the files are back all the same


MODEL = "models/speaker-diarization-community-1/config.yaml"


def _update_only_zip(plan) -> None:
    """An update-only zip, as scripts/package.ps1 makes it: no model, but its list of files names it."""
    files = {name: text for name, text in NEW_FILES.items() if name != MODEL}
    plan["zip"] = str(_zip(Path(plan["zip"]).with_name("Afterword-0.2.7-update.zip"), {**files, runner.FILES: "\n".join(NEW_FILES)}))


def test_an_update_only_zip_keeps_the_installed_model(setup):
    root, plan = setup
    _folder(root, {MODEL: "installed model\n"})
    runner.write_list(root / runner.FILES, [*OLD_FILES, MODEL, runner.FILES])
    _update_only_zip(plan)
    result, _ = _update(plan, Steps())
    assert result["ok"]
    files = _contents(root)
    assert files[MODEL] == "installed model\n" and files["app/kept.py"] == "new kept\n"
    assert "app/dropped.py" not in files
    assert MODEL in runner.read_list(root / runner.FILES)  # so the next update keeps it too


def test_an_update_only_zip_needs_the_files_it_leaves_out(setup):
    root, plan = setup
    _update_only_zip(plan)
    before = _contents(root)
    steps = Steps()
    result, _ = _update(plan, steps)
    assert not result["ok"] and "leaves out " + MODEL in result["message"] and "full Afterword-0.2.7.zip" in result["message"]
    assert steps.ran == [] and _contents(root) == before


@pytest.mark.parametrize(
    "files, version, prefix, message",
    [
        (NEW_FILES, "0.2.8", None, "not Afterword 0.2.8"),
        ({"readme.txt": "x"}, "0.2.7", None, "not a version of Afterword"),
        ({**NEW_FILES, "../outside.txt": "x"}, "0.2.7", None, "should not"),
        ({**NEW_FILES, ".venv/Scripts/python.exe": "x"}, "0.2.7", None, "should not"),
        (NEW_FILES, "0.2.7", "", "should not"),  # not in an Afterword-0.2.7 folder
    ],
)
def test_a_wrong_download_changes_nothing(setup, files, version, prefix, message):
    root, plan = setup
    plan["zip"] = str(_zip(Path(plan["zip"]).with_name("other.zip"), files, version, prefix))
    plan["version"] = version if prefix is None else plan["version"]
    before = _contents(root)
    steps = Steps()
    result, started = _update(plan, steps)
    assert not result["ok"] and message in result["message"]
    assert steps.ran == [] and _contents(root) == before and started == [plan]


def test_nothing_changes_while_afterword_is_still_running(setup):
    root, plan = setup
    before = _contents(root)
    result, _ = _update(plan, Steps(), waited=False)
    assert result["message"] == "Afterword did not close, so nothing was changed."
    assert _contents(root) == before


def test_an_update_cut_short_is_undone_first(setup):
    root, plan = setup
    before = _contents(root)
    # As if the computer turned off half-way through swapping: some new files placed, some old ones aside.
    names = runner.unpack(Path(plan["zip"]), root / runner.NEW, "0.2.7")
    runner.write_list(root / runner.NAMES, names)
    runner.move(root / "app/kept.py", root / runner.OLD / "app/kept.py")
    runner.move(root / runner.NEW / "app/kept.py", root / "app/kept.py")
    runner.move(root / runner.NEW / "app/added.py", root / "app/added.py")

    runner.undo_leftovers(root, runner.Log(None))
    assert _contents(root) == before


def test_a_finished_update_is_only_tidied_up(setup):
    root, plan = setup
    _folder(root, {f"{runner.OLD}/app/kept.py": "old kept\n"})
    runner.undo_leftovers(root, runner.Log(None))  # no .update-names: the update had finished
    assert not (root / runner.OLD).exists() and (root / "app/kept.py").read_text(encoding="utf-8") == "old kept\n"


def test_an_update_at_work_is_seen_from_outside_until_afterword_is_started(setup):
    """A copy of Afterword started during the update waits for it; the one the update starts does not."""
    root, plan = setup
    seen = []
    steps = Steps()
    started = []

    def run(step, folder, log, show):
        seen.append(runner.running(root))
        steps(step, folder, log, show)

    def start(plan):
        seen.append(runner.running(root))
        started.append(plan)

    assert not runner.running(root)
    result = runner.update(plan, wait=lambda pid, seconds: True, run=run, start=start, registry=FakeRegistry())
    assert result["ok"] and seen == [True, True, False] and started == [plan]
    assert not (root / runner.RUNNING).exists()


def test_a_second_update_at_the_same_time_changes_nothing(setup):
    root, plan = setup
    before = _contents(root)
    held = runner.hold(root)
    try:
        assert runner.running(root)
        steps = Steps()
        result, started = _update(plan, steps)
    finally:
        runner.let_go(held, root)
    assert result["message"] == "Another update of Afterword is under way, so nothing was changed."
    assert steps.ran == [] and started == [] and _contents(root) == before  # the update at work starts Afterword
    assert not Path(plan["result"]).exists()  # nor is its result written over
    assert not runner.running(root)


def test_an_update_cut_short_is_noticed(setup):
    root, plan = setup
    assert not runner.left_over(root)
    runner.write_list(root / runner.NAMES, ["app/kept.py"])
    assert runner.left_over(root)


def test_afterword_puts_back_an_update_cut_short_when_it_starts(setup, tmp_path):
    from app.main import BUSY, PUT_BACK, update_in_the_way

    root, plan = setup
    before = _contents(root)
    assert update_in_the_way(root) is None  # nothing to do: the usual start

    # Cut short half-way through swapping, with no update at work.
    names = runner.unpack(Path(plan["zip"]), root / runner.NEW, "0.2.7")
    runner.write_list(root / runner.NAMES, names)
    runner.move(root / "app/kept.py", root / runner.OLD / "app/kept.py")
    runner.move(root / runner.NEW / "app/kept.py", root / "app/kept.py")
    held = runner.hold(root)
    try:
        assert update_in_the_way(root) == BUSY  # the update at work is left to finish, and starts Afterword itself
    finally:
        runner.let_go(held, root)
    assert (root / runner.NAMES).exists()

    # No .update-running at all: the runner of an older version, which takes no lock, may still be at work.
    assert update_in_the_way(root) == BUSY and (root / runner.NAMES).exists()
    long_ago = time.time() - 31 * 60
    os.utime(root / runner.NAMES, (long_ago, long_ago))  # half an hour on, it is clearly over

    log = tmp_path / "data" / "update" / "undone.log"
    assert update_in_the_way(root, log) == PUT_BACK  # then Afterword starts afresh, from the old files
    assert _contents(root) == before
    assert "Undoing an earlier update" in log.read_text(encoding="utf-8")
    assert update_in_the_way(root) is None

    _folder(root, {f"{runner.OLD}/app/kept.py": "old kept\n"})  # an update that finished, but was not tidied
    assert update_in_the_way(root) is None and not (root / runner.OLD).exists()


def test_the_list_of_installed_apps_shows_the_new_version(setup):
    root, plan = setup
    registry = FakeRegistry({"DisplayName": "Afterword", "DisplayVersion": "0.2.6", "InstallLocation": str(root)})
    result, _ = _update(plan, Steps(), registry=registry)
    assert result["ok"] and registry.keys[("HKCU", runner.UNINSTALL_KEY)]["DisplayVersion"] == "0.2.7"


def test_the_list_of_installed_apps_is_changed_only_for_this_folder(tmp_path):
    other = FakeRegistry({"DisplayVersion": "0.2.6", "InstallLocation": str(tmp_path / "Other")})
    assert not runner.note_version(tmp_path / "Afterword", "0.2.7", other)
    assert other.keys[("HKCU", runner.UNINSTALL_KEY)]["DisplayVersion"] == "0.2.6"
    assert not runner.note_version(tmp_path / "Afterword", "0.2.7", FakeRegistry())  # installed by install.bat: no entry
    assert not runner.note_version(tmp_path / "Afterword", "0.2.7", FakeRegistry({"DisplayVersion": "0.2.6"}))
    same = FakeRegistry({"DisplayVersion": "0.2.6", "InstallLocation": str(tmp_path / "AFTERWORD") + "\\"})
    if sys.platform == "win32":
        assert runner.note_version(tmp_path / "Afterword", "0.2.7", same)  # Windows folders ignore case
        assert same.keys[("HKCU", runner.UNINSTALL_KEY)]["DisplayVersion"] == "0.2.7"


def test_when_the_old_files_cannot_be_put_back_it_points_to_the_silent_install(setup, monkeypatch):
    root, plan = setup

    def stuck(root, names):
        raise PermissionError("in use")

    monkeypatch.setattr(runner, "undo", stuck)
    result, _ = _update(plan, Steps(fail="uv"))
    assert "Putting Afterword 0.2.6 back did not finish either" in result["message"]
    assert "Afterword-0.2.7.zip" in result["message"] and f'silent_install.cmd -Destination "{root}"' in result["message"]


def test_a_step_runs_in_afterwords_folder_and_shows_its_last_line(tmp_path):
    shown, log = [], runner.Log(str(tmp_path / "update.log"))
    script = "import os; print('in', os.path.basename(os.getcwd())); print('working\\r50%\\r100%')"
    runner.run_step({"title": "A step", "command": [sys.executable, "-c", script], "required": True}, tmp_path, log, lambda **news: shown.append(news))
    assert shown == [{"detail": f"in {tmp_path.name}"}, {"detail": "100%"}]
    with pytest.raises(runner.Failed, match="A step did not finish"):
        runner.run_step({"title": "A step", "command": [sys.executable, "-c", "raise SystemExit(3)"], "required": True}, tmp_path, log, lambda **news: None)
    runner.run_step({"title": "Optional", "command": [sys.executable, "-c", "raise SystemExit(3)"], "required": False}, tmp_path, log, lambda **news: None)
    with pytest.raises(runner.Failed, match="could not start"):
        runner.run_step({"title": "Missing", "command": [str(tmp_path / "nothing.exe")], "required": True}, tmp_path, log, lambda **news: None)
    log.close()
    assert "(exit code 3)" in (tmp_path / "update.log").read_text(encoding="utf-8")


def test_waiting_for_a_process_that_has_ended(tmp_path):
    import subprocess

    finished = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
    assert runner.wait_for_exit(int(finished.stdout), 1)


def test_the_runner_needs_only_the_standard_library():
    # It runs with the Python .venv is built on, which has none of the app's libraries.
    source = Path(runner.__file__).read_text(encoding="utf-8")
    imported = {line.split()[1].split(".")[0] for line in source.splitlines() if line.startswith(("import ", "from "))}
    assert imported <= set(sys.stdlib_module_names) | {"__future__"}
