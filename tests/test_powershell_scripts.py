"""The PowerShell scripts are plain ASCII.

Windows PowerShell 5.1 reads a script saved without a byte-order mark as ANSI, so any other character in
one is garbled: "Install update from file…" in package.ps1 reached the 0.2.40 and 0.2.41 release pages as
"Install update from fileâ€¦". A character the scripts need is written as its number, as [char]0x2026.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_powershell_script_is_ascii():
    scripts = sorted(ROOT.joinpath("scripts").glob("*.ps1"))
    assert scripts, "no PowerShell scripts found"
    for script in scripts:
        for number, line in enumerate(script.read_bytes().splitlines(), 1):
            assert line.isascii(), f"{script.name}, line {number}: not ASCII, so Windows PowerShell 5.1 garbles it"
