"""scripts/tidy_dist.ps1 removes older versions' zips from dist only when they match their published release."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")

pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="needs PowerShell")


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def tidy(tmp_path: Path, keep: str, folders: list[Path], releases: dict) -> str:
    assets = tmp_path / "assets.json"
    assets.write_text(json.dumps(releases), encoding="utf-8")
    command = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "tidy_dist.ps1"),
               "-Keep", keep, "-Assets", str(assets), "-Folder", ";".join(str(f) for f in folders)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_removes_only_published_matching_older_files(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    files = {
        "Afterword-0.2.46.zip": b"full 46",
        "Afterword-0.2.46.zip.sha256": b"sum 46",
        "Afterword-0.2.47-update.zip": b"update 47",
        "Afterword-0.2.47.zip": b"changed after publishing",  # not the published file
        "Afterword-0.2.40.zip": b"never published",
        "Afterword-0.2.48.zip": b"the new one",
        "Afterword-0.2.49.zip": b"newer, from another session",
        "notes.txt": b"not a zip",
    }
    for name, data in files.items():
        (dist / name).write_bytes(data)
    releases = {
        "v0.2.46": [{"name": "Afterword-0.2.46.zip", "digest": digest(b"full 46")},
                    {"name": "Afterword-0.2.46.zip.sha256", "digest": digest(b"sum 46")}],
        "v0.2.47": [{"name": "Afterword-0.2.47-update.zip", "digest": digest(b"update 47")},
                    {"name": "Afterword-0.2.47.zip", "digest": digest(b"full 47")}],
    }

    out = tidy(tmp_path, "0.2.48", [dist], releases)

    left = sorted(p.name for p in dist.iterdir())
    assert left == ["Afterword-0.2.40.zip", "Afterword-0.2.47.zip", "Afterword-0.2.48.zip", "Afterword-0.2.49.zip", "notes.txt"]
    assert "never published" in out
    assert "not the file on the 0.2.47 release" in out


def test_tidies_every_folder_given_and_skips_missing_ones(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    (first / "Afterword-0.2.47.zip").write_bytes(b"47")
    (second / "Afterword-0.2.47.zip").write_bytes(b"47")
    releases = {"v0.2.47": [{"name": "Afterword-0.2.47.zip", "digest": digest(b"47")}]}

    tidy(tmp_path, "0.2.48", [first, second, tmp_path / "missing"], releases)

    assert not any(first.iterdir())
    assert not any(second.iterdir())
