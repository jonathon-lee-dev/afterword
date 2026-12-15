import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import run_tests  # noqa: E402
from run_tests import Job, Result, parts, plan, summary_counts, took, verdict  # noqa: E402


def test_tests_are_dealt_into_parts_in_turn_and_keep_their_order():
    tests = [f"t{number}" for number in range(7)]
    assert parts(tests, 3) == [["t0", "t3", "t6"], ["t1", "t4"], ["t2", "t5"]]
    assert sorted(sum(parts(tests, 3), [])) == tests  # every test once
    assert parts(["a", "b"], 6) == [["a"], ["b"]]  # fewer tests than parts
    assert parts([], 4) == []


def test_pytests_last_line_is_counted():
    assert summary_counts("3 passed, 2 skipped in 5.19s") == {"passed": 3, "skipped": 2}
    assert summary_counts("1 failed, 87 passed in 600.10s (0:10:00)") == {"failed": 1, "passed": 87}
    assert summary_counts("2 errors in 0.40s") == {"errors": 2} == summary_counts("1 error, 1 error in 0.40s")
    assert summary_counts("no result") == {}


def test_a_run_is_judged_by_its_exit_code_as_well_as_its_tests():
    def result(code, summary):
        return Result("test_x", code, 1.0, summary, summary_counts(summary))

    assert verdict(result(0, "5 passed in 1.00s")) == ""
    assert verdict(result(5, "1 skipped in 0.10s")) == ""  # nothing to run here: not a fault
    assert verdict(result(1, "1 failed, 4 passed in 1.00s")) == "tests failed"
    # Qt crashing as Python closes, after every test has passed: the reason each file has its own process.
    crashed = verdict(result(-1073741819, "88 passed in 600.00s"))
    assert "every test passed" in crashed and "-1073741819" in crashed
    assert verdict(result(3, "no result")) == "pytest ended badly (exit 3)"


def test_the_slow_files_are_cut_into_parts_and_start_first():
    files = [Path("tests/test_b.py"), Path("tests/test_slow.py"), Path("tests/test_a.py")]
    asked = []

    def tests_in(file):
        asked.append(file.name)
        return [f"{file.as_posix()}::test_{number}" for number in range(5)]

    jobs = plan(files, {"test_slow.py": 2}, tests_in)
    assert asked == ["test_slow.py"]  # only a file to be cut is looked into
    assert [job.name for job in jobs] == ["test_slow [1/2]", "test_slow [2/2]", "test_a", "test_b"]
    assert jobs[0].targets == ["tests/test_slow.py::test_0", "tests/test_slow.py::test_2", "tests/test_slow.py::test_4"]
    assert jobs[2].targets == [str(Path("tests/test_a.py"))]
    # Cut nothing, and a file with one test or none stays whole.
    assert [job.name for job in plan(files, {}, tests_in)] == ["test_a", "test_b", "test_slow"]
    assert plan(files[:1], {"test_b.py": 4}, lambda file: ["only::one"]) == [Job("test_b", [str(files[0])])]


def test_files_outside_the_repo_are_collected_from_their_own_folder(tmp_path):
    # From the repo, pytest would otherwise walk the temporary folder, where other runs' folders come and go.
    inside = run_tests.ROOT / "tests" / "test_ui.py"
    assert run_tests.start_from([str(inside), f"{inside}::test_small_parsers"]) == []
    assert run_tests.start_from([str(tmp_path / "test_a.py"), f"{tmp_path / 'test_b.py'}::test_one"]) == [f"--confcutdir={tmp_path}"]
    (tmp_path / "deeper").mkdir()
    assert run_tests.start_from([str(tmp_path / "test_a.py"), str(tmp_path / "deeper" / "test_c.py")]) == [f"--confcutdir={tmp_path}"]
    assert run_tests.start_from([str(inside), str(tmp_path / "test_a.py")]) == []  # a mix is left as it is
    assert run_tests.start_from([]) == []


def test_times_are_given_in_minutes_and_seconds():
    assert (took(42.4), took(60), took(251.6)) == ("42 s", "1 min 0 s", "4 min 12 s")


def test_a_real_run_reports_each_file_and_catches_a_bad_ending(tmp_path, capsys):
    good, failing, crashing = tmp_path / "test_good.py", tmp_path / "test_failing.py", tmp_path / "test_crashing.py"
    good.write_text("def test_one():\n    assert True\n\ndef test_two():\n    assert True\n", encoding="utf-8")
    failing.write_text("def test_one():\n    assert 1 == 2\n", encoding="utf-8")
    # Passes, then ends with a code of its own as Python closes: what a crash in Qt's shutdown looks like.
    crashing.write_text("import atexit, os\n\natexit.register(lambda: os._exit(7))\n\ndef test_one():\n    assert True\n", encoding="utf-8")

    assert run_tests.main([str(good), "--at-once", "2"]) == 0
    out = capsys.readouterr().out
    assert "test_good : 2 passed" in out and "(exit 0)" in out and "All 1 runs ended cleanly." in out

    assert run_tests.main([str(good), str(failing), str(crashing), "--at-once", "3"]) == 1
    out = capsys.readouterr().out
    assert "--- test_failing: tests failed" in out and "assert 1 == 2" in out
    assert "--- test_crashing: every test passed, then Python ended badly (exit 7)" in out
    assert "2 of 3 runs went wrong: test_crashing; test_failing" in out
    assert "--- test_good" not in out


def test_what_follows_two_dashes_goes_to_pytest(tmp_path, capsys):
    file = tmp_path / "test_pick.py"
    file.write_text("def test_this():\n    assert True\n\ndef test_that():\n    assert True\n", encoding="utf-8")
    assert run_tests.main([str(file), "--", "-k", "this"]) == 0
    assert "1 passed, 1 deselected" in capsys.readouterr().out


def test_times_runs_everything_again(tmp_path, capsys):
    file = tmp_path / "test_again.py"
    file.write_text("def test_one():\n    assert True\n", encoding="utf-8")
    assert run_tests.main([str(file), "--times", "3"]) == 0
    out = capsys.readouterr().out
    assert "1 test file as 3 runs" in out and "test_again (run 3) : 1 passed" in out and "3 passed" in out


def test_every_file_named_for_cutting_exists():
    tests = Path(__file__).parent
    assert [name for name in run_tests.SPLIT if not (tests / name).is_file()] == []
