"""Run the tests several files at once, each in a Python of its own.

    uv run python scripts/run_tests.py                     every test file
    uv run python scripts/run_tests.py tests/test_ui.py    only these files
    uv run python scripts/run_tests.py --at-once 4         how many run side by side (default: half the cores)
    uv run python scripts/run_tests.py --whole             cut no file into parts
    uv run python scripts/run_tests.py tests/test_ui.py --times 5    run them five times over
    uv run python scripts/run_tests.py -- -k split         what follows "--" goes to pytest as it is

One file after another, a full run takes about twenty minutes, half of it tests/test_ui.py. Here the
files run side by side, and the slowest are cut into parts (SPLIT) that run side by side too: the same
tests in two or three minutes (1 min 24 s and 2 min 45 s, measured). (tests/test_ui.py slows down as it
goes in one process, because every test's window stays open to the end: its six parts take half a
minute each, the whole file over ten. The windows are left open on purpose: see its `window` fixture.)

Each file, or part, runs in its own process, and its exit code is reported beside its result. That is
how a crash as Python closes is caught: every test passes and the process still ends badly (an access
violation from Qt, say). `uv run pytest` over everything in one process hides which file did it.

Such a crash comes in some runs and not in others, so one clean run does not clear a change to the
windows: run the files it touches several times (--times). Measured on 15 Dec 2026 with a known crash
put back (FlowLayout.takeAt calling invalidate()): tests/test_ui.py in six parts caught it in 4 runs
of 8, at 36 seconds a run; the whole file in 1 run of 3, at 14 minutes a run.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The files that take longest, and how many parts each is cut into. Their parts start first.
SPLIT = {
    "test_ui.py": 6,
    "test_corrections.py": 2,
    "test_meeting_preview.py": 2,
    "test_delete_meeting.py": 2,
}

OK, NO_TESTS = 0, 5  # pytest's exit codes for "all passed" and "nothing to run" (every test skipped at import)
_COUNT = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected)")


@dataclass
class Job:
    name: str  # as reported: "test_ui [2/6]"
    targets: list[str]  # what pytest is given: a file, or some of its tests


@dataclass
class Result:
    name: str
    code: int
    seconds: float
    summary: str  # pytest's last line: "15 passed in 95.10s"
    counts: dict[str, int] = field(default_factory=dict)
    tail: str = ""  # the end of the output, shown when something went wrong


def parts(tests: list[str], count: int) -> list[list[str]]:
    """Deal the tests out into `count` parts, one each in turn, so slow neighbours land in different parts.
    Within a part they keep their order. Fewer tests than parts gives fewer parts."""
    dealt = [tests[start::count] for start in range(count)]
    return [part for part in dealt if part]


def summary_counts(line: str) -> dict[str, int]:
    """ "3 passed, 2 skipped in 5.19s" as {"passed": 3, "skipped": 2}."""
    counts: dict[str, int] = {}
    for number, what in _COUNT.findall(line):
        what = "errors" if what.startswith("error") else what
        counts[what] = counts.get(what, 0) + int(number)
    return counts


def verdict(result: Result) -> str:
    """ "" when all is well, or what went wrong, in words."""
    if result.code in (OK, NO_TESTS):
        return ""
    if result.code == 1:
        return "tests failed"
    if result.counts.get("passed") and not result.counts.get("failed") and not result.counts.get("errors"):
        return f"every test passed, then Python ended badly (exit {result.code}): a crash as it closed"
    return f"pytest ended badly (exit {result.code})"


def _pytest(args: list[str], basetemp: Path | None = None) -> subprocess.CompletedProcess:
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:faulthandler", *args]
    if basetemp is not None:
        command.append(f"--basetemp={basetemp}")
    # Python's own fault handler, on until the very end, names where a crash happened even as Python
    # closes; pytest's (switched off above) stops listening before then.
    env = dict(os.environ, PYTHONFAULTHANDLER="1", PYTHONUTF8="1")
    return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")


def start_from(targets: list[str]) -> list[str]:
    """For files outside the repo, where pytest is to start collecting: the folder they are in.

    Run from the repo on a file elsewhere (its own tests give it files in the temporary folder), pytest
    collects from the folder the two share, here the user's own, down through every folder between. It
    looks at each thing in those folders as it goes, and in the temporary folder other test runs make and
    delete folders all the time: one gone between being listed and being looked at stopped the run with
    FileNotFoundError (5 runs in 6, with folders being made and deleted there; measured 15 Dec 2026).
    Files in the repo need nothing: pytest starts from the repo. A mix of the two, which nothing runs, is
    left as it is."""
    files = [Path(target.split("::")[0]).resolve() for target in targets]
    if not files or any(file.is_relative_to(ROOT) for file in files):
        return []
    return [f"--confcutdir={os.path.commonpath([str(file.parent) for file in files])}"]


def collect(file: Path) -> list[str]:
    """The tests in a file, as pytest names them ("tests/test_ui.py::test_small_parsers")."""
    done = _pytest([str(file), "--collect-only", *start_from([str(file)])])
    return [line.strip() for line in done.stdout.splitlines() if "::" in line and not line.startswith(" ")]


def plan(files: list[Path], split: dict[str, int], tests_in=collect) -> list[Job]:
    """One job per file, or per part of a file in `split`; the parts first, since they take longest."""
    cut, whole = [], []
    for file in sorted(files):
        wanted = split.get(file.name, 1)
        tests = tests_in(file) if wanted > 1 else []
        pieces = parts(tests, wanted)
        if len(pieces) > 1:
            cut += [Job(f"{file.stem} [{number}/{len(pieces)}]", piece) for number, piece in enumerate(pieces, 1)]
        else:
            whole.append(Job(file.stem, [str(file)]))
    return cut + whole


def run(job: Job, extra: list[str], temp: Path) -> Result:
    started = time.monotonic()
    folder = temp / re.sub(r"\W+", "_", job.name)  # a temporary folder of its own: no two jobs share one
    done = _pytest([*job.targets, *start_from(job.targets), *extra], folder)  # the user's own options last
    lines = [line for line in (done.stdout + done.stderr).splitlines() if line.strip()]
    summary = next((line.strip("= ") for line in reversed(done.stdout.splitlines()) if _COUNT.search(line)), "no result")
    return Result(job.name, done.returncode, time.monotonic() - started, summary, summary_counts(summary), "\n".join(lines[-25:]))


def took(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    extra = []
    if "--" in argv:
        at = argv.index("--")
        argv, extra = argv[:at], argv[at + 1:]
    parser = argparse.ArgumentParser(description="Run the tests several files at once, each in a Python of its own.")
    parser.add_argument("files", nargs="*", type=Path, help="test files to run (default: every tests/test_*.py)")
    parser.add_argument("--at-once", type=int, default=max(2, (os.cpu_count() or 4) // 2), help="how many run side by side")
    parser.add_argument("--whole", action="store_true", help="cut no file into parts")
    parser.add_argument("--times", type=int, default=1, help="run everything this many times over, to catch a crash that only comes sometimes")
    args = parser.parse_args(argv)

    files = [file.resolve() for file in args.files] or sorted((ROOT / "tests").glob("test_*.py"))
    missing = [str(file) for file in files if not file.is_file()]
    if missing:
        parser.error(f"no such test file: {', '.join(missing)}")
    started = time.monotonic()
    temp = Path(tempfile.mkdtemp(prefix="afterword-tests-"))
    results: list[Result] = []
    try:
        jobs = plan(files, {} if args.whole else SPLIT)
        if args.times > 1:
            jobs = [Job(f"{job.name} (run {number})", job.targets) for number in range(1, args.times + 1) for job in jobs]
        print(f"{len(files)} test file{'' if len(files) == 1 else 's'} as {len(jobs)} runs, {args.at_once} at once", flush=True)
        width = max(len(job.name) for job in jobs)
        with ThreadPoolExecutor(max_workers=args.at_once) as pool:
            for finished in as_completed([pool.submit(run, job, extra, temp) for job in jobs]):
                result = finished.result()
                results.append(result)
                print(f"{result.name:<{width}} : {result.summary} (exit {result.code})", flush=True)
    finally:
        shutil.rmtree(temp, ignore_errors=True)

    totals: dict[str, int] = {}
    for result in results:
        for what, number in result.counts.items():
            totals[what] = totals.get(what, 0) + number
    wrong = [(result, verdict(result)) for result in sorted(results, key=lambda r: r.name) if verdict(result)]
    for result, why in wrong:
        print(f"\n--- {result.name}: {why}\n{result.tail}")
    counted = ", ".join(f"{number} {what}" for what, number in totals.items()) or "no tests ran"
    print(f"\n{counted}, in {took(time.monotonic() - started)}.")
    if wrong:
        print(f"{len(wrong)} of {len(results)} runs went wrong: " + "; ".join(result.name for result, _ in wrong))
        return 1
    print(f"All {len(results)} runs ended cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
