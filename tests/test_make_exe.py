"""scripts/make_exe.py: Python under Afterword's name, so Task Manager shows "Afterword"."""

import ctypes
import struct
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import make_exe  # noqa: E402

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="the program files are Windows ones")


def _description(program: Path) -> str:
    """The description Task Manager shows, read back through Windows itself."""
    version = ctypes.windll.version
    size = version.GetFileVersionInfoSizeW(str(program), None)
    data = ctypes.create_string_buffer(size)
    assert version.GetFileVersionInfoW(str(program), 0, size, data)
    value, length = ctypes.c_void_p(), ctypes.c_uint()
    key = "\\StringFileInfo\\040904B0\\FileDescription"
    assert version.VerQueryValueW(data, key, ctypes.byref(value), ctypes.byref(length))
    return ctypes.wstring_at(value.value)


def test_version_details_are_laid_out_on_four_byte_boundaries():
    info = make_exe.version_info("Afterword", "Afterword.exe", "0.2.6")
    length, value_length, kind = struct.unpack_from("<HHH", info, 0)
    assert (length, value_length, kind) == (len(info), 52, 0)
    fixed = info.index(struct.pack("<I", 0xFEEF04BD))
    assert fixed % 4 == 0
    assert struct.unpack_from("<II", info, fixed + 8) == (0x00000002, 0x00060000)  # 0.2.6.0


def test_the_icon_becomes_one_resource_per_size_and_a_group():
    resources = make_exe.icon_resources(make_exe.ICON_FILE.read_bytes())
    *sizes, (kind, number, group) = resources
    assert kind == make_exe.RT_GROUP_ICON and number == 1
    assert struct.unpack_from("<HHH", group, 0) == (0, 1, len(sizes))
    assert len(group) == 6 + 14 * len(sizes)


@windows_only
def test_made_programs_show_as_afterword_and_run_python_in_the_venv(tmp_path):
    venv = tmp_path / ".venv"
    (venv / "Scripts").mkdir(parents=True)
    # Its own, as the repository's .venv is not there in a git worktree: built on the Python running the tests.
    (venv / "pyvenv.cfg").write_text(f"home = {sys.base_prefix}\ninclude-system-site-packages = false\n", encoding="utf-8")

    made = make_exe.make(venv)

    assert [program.name for program in made] == ["Afterword.exe", "AfterwordProcessing.exe"]
    assert _description(made[0]) == "Afterword"
    assert _description(made[1]) == "Afterword processing"
    result = subprocess.run(
        [str(made[1]), "-c", "import sys, sqlite3; print(sys.prefix)"], capture_output=True, text=True, check=True
    )
    assert Path(result.stdout.strip()) == venv
