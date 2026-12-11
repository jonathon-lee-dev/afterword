"""The record of test runs: benchmarks/results.json, and benchmarks/README.md to read it by.

Every timing or accuracy test worth comparing against later gets one entry, so
a new approach can be set beside the old ones and an old one can be found again.

    python scripts/bench.py <meeting folder> --record "what this run tries"
        Run the pipeline, time it, score it, and add the entry.

    python scripts/benchlog.py record <meeting folder> "what this run tried"
        Add an entry for a folder the pipeline has already processed.

    python scripts/benchlog.py add "what was tested" --result seconds=12.5 --result batch=8
        Add an entry for any other test: a timing of one part, a check, a trial of another model.

    python scripts/benchlog.py render
        Rebuild README.md from results.json, after editing the JSON by hand.

README.md is rewritten every time an entry is added. The raw output of a
pipeline run is copied to test-data/benchmark-runs/, which is never committed.
"""

import argparse
import copy
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import warnings
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import score  # noqa: E402

from app.store.paths import TRANSCRIPT_JSON, TRANSCRIPT_RAW_JSON  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
RESULTS = REPO / "benchmarks" / "results.json"
READABLE = "README.md"  # written beside the results file
RAW_DIR = REPO / "test-data" / "benchmark-runs"

# What is copied from a meeting folder when its raw output is kept. The audio is not: it stays in test-data.
KEPT = (TRANSCRIPT_RAW_JSON, TRANSCRIPT_JSON, "meeting.json", score.REFERENCE_JSON, "embeddings.npz", "export/transcript.txt")

SETTINGS = (
    "mode",
    "speaker_count",
    "engine",
    "diarizer",
    "diarizer_settings",
    "low_confidence_below",
    "vocabulary_corrections",
    "voiceprints",
)
PACKAGES = ("torch", "onnxruntime", "pyannote.audio", "onnx-asr", "faster-whisper", "numpy")

# Diarization error rate is reported twice: strictly, and forgiving 0.25 s either side of each reference boundary.
COLLARS = (("no_collar", 0.0), ("collar_0.25", 0.5))


def measure(folder: Path) -> dict:
    """What a processed meeting folder shows: its settings and timings and, given a reference, its scores."""
    raw = json.loads((folder / TRANSCRIPT_RAW_JSON).read_text(encoding="utf-8"))
    meta = raw["meta"]
    tracks = {
        name: {key: value for key, value in track.items() if key != "peak_dbfs"}
        for name, track in meta.get("tracks", {}).items()
    }
    recording = max((track.get("duration") or 0.0 for track in tracks.values()), default=0.0)
    result = {
        "when": meta.get("created_at"),
        "app_version": meta.get("app_version"),
        "settings": {key: meta[key] for key in SETTINGS if key in meta},
        "recording_seconds": recording,
    }
    if "seconds" in meta:
        result["seconds"] = meta["seconds"]
        if recording:
            result["times_recording_length"] = round(meta["seconds"]["total"] / recording, 3)
    if "network_attempts_blocked" in meta:
        result["network_attempts"] = meta["network_attempts_blocked"]
    result["tracks"] = tracks

    segments = {name: _full(found) for name, found in raw.get("diarization", {}).items()}
    for name, found in segments.items():
        tracks.setdefault(name, {})["segments"] = len(found)

    reference_file = folder / score.REFERENCE_JSON
    if reference_file.is_file():
        reference = json.loads(reference_file.read_text(encoding="utf-8"))
        result["words"] = word_summary(score.word_errors(reference, raw))
        result["speakers"] = speaker_summary(score.speaker_errors(reference, raw))
        result["speakers"]["if_suggestions_accepted"] = {
            key: value
            for key, value in speaker_summary(score.speaker_errors(reference, with_suggestions(raw))).items()
            if key in ("wrong_speaker_percent", "wrong_words")
        }
        for name, found in segments.items():
            error = diarization_error(reference, name, found)
            if error:
                tracks[name]["der_percent"] = error
    return result


def _full(found) -> list[dict]:
    """The speaker segments of one track, overlaps included."""
    return found.get("full", []) if isinstance(found, dict) else list(found)


def with_suggestions(transcript: dict) -> dict:
    """The transcript as it would be if a reviewer accepted every suggested speaker."""
    result = copy.deepcopy(transcript)
    for turn in result["turns"]:
        turn["speaker"] = turn.get("suggested_speaker") or turn["speaker"]
    return result


def word_summary(errors: dict) -> dict:
    return {
        "wer_percent": _percent(errors["wer"]),
        "errors": errors["errors"],
        "reference_words": errors["reference_words"],
        "wrong": errors["substitutions"],
        "missing": errors["deletions"],
        "extra": errors["insertions"],
    }


def speaker_summary(errors: dict) -> dict:
    return {
        "wrong_speaker_percent": _percent(errors["wrong_speaker_share"]),
        "wrong_words": errors["wrong_words"],
        "words": errors["words"],
        "doubt_turns": errors["doubt_turns"],
        "doubt_words": errors["doubt_words"],
        "wrong_words_in_doubt_turns": errors["wrong_words_in_doubt_turns"],
        "speakers_found": errors["detected_speakers"],
        "speakers_in_reference": errors["reference_speakers"],
    }


def _percent(share: float | None) -> float | None:
    return None if share is None else round(100 * share, 2)


def diarization_error(reference: dict, track: str, segments: list[dict]) -> dict | None:
    """Diarization error rate for one track, overlapping speech included, as pyannote.metrics counts it.

    None when the reference has no turns on the track, or pyannote.metrics is not installed.
    """
    turns = [turn for turn in reference["turns"] if turn.get("track", track) == track]
    if not turns or not segments:
        return None
    try:
        from pyannote.core import Annotation, Segment
        from pyannote.metrics.diarization import DiarizationErrorRate
    except ImportError:
        return None

    def annotation(items) -> "Annotation":
        result = Annotation()
        for index, item in enumerate(items):
            if item["end"] > item["start"]:
                result[Segment(item["start"], item["end"]), index] = str(item["speaker"])
        return result

    wanted, found = annotation(turns), annotation(segments)
    result = {}
    for name, collar in COLLARS:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # it says, every time, that it scores the stretch the two cover
            parts = DiarizationErrorRate(collar=collar, skip_overlap=False)(wanted, found, detailed=True)
        total = parts["total"]
        result[name] = {
            "der": round(100 * parts["diarization error rate"], 2),
            "missed": round(100 * parts["missed detection"] / total, 2),
            "false_alarm": round(100 * parts["false alarm"] / total, 2),
            "confusion": round(100 * parts["confusion"] / total, 2),
        }
    return result


def environment() -> dict:
    """The computer and the package versions a run was made with."""
    packages = {}
    for name in PACKAGES:
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return {
        "cpu": _cpu_name(),
        "logical_cores": os.cpu_count(),
        "memory_gb": _memory_gb(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "packages": packages,
    }


def _cpu_name() -> str:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine()


def _memory_gb() -> int | None:
    if sys.platform == "win32":
        import ctypes

        kilobytes = ctypes.c_ulonglong(0)
        if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kilobytes)):
            return round(kilobytes.value / 1024**2)
        return None
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3)
    except (AttributeError, ValueError, OSError):
        return None


def commit() -> str | None:
    """The commit the code is at, marked when files differ from it."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.strip()
        changed = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return f"{head} + uncommitted changes" if changed else head


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-")


def keep_raw(folder: Path, run_id: str, raw_dir: Path = RAW_DIR) -> Path:
    """Copy a run's output out of the meeting folder, where the next run would overwrite it."""
    target = raw_dir / run_id
    for name in KEPT:
        source = folder / name
        if source.is_file():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name)
    return target


def load(path: Path = RESULTS) -> dict:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"about": "Afterword test runs. See benchmarks/README.md.", "machines": {}, "recordings": {}, "solutions": {}, "runs": []}


def add(record: dict, machine: dict | None = None, path: Path = RESULTS) -> None:
    """Add a run to the results file, replacing an earlier entry with the same id."""
    data = load(path)
    if machine is not None:
        data["machines"].setdefault(record["machine"], machine)
    data["runs"] = [run for run in data["runs"] if run["id"] != record["id"]] + [record]
    save(data, path)


def save(data: dict, path: Path = RESULTS) -> None:
    """Write the results file and the page that shows it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (path.parent / READABLE).write_text(render(data), encoding="utf-8")


def record_pipeline_run(
    folder: Path,
    name: str,
    solution: str | None = None,
    notes: list[str] | None = None,
    peak_memory_gb: float | None = None,
    path: Path = RESULTS,
    raw_dir: Path = RAW_DIR,
) -> dict:
    """Measure a meeting folder the pipeline has just processed, keep its raw output, and add it to the results."""
    measured = measure(folder)
    here = environment()
    machine = {key: here[key] for key in ("cpu", "logical_cores", "memory_gb", "os")}
    run_id = f"{(measured['when'] or '')[:10]}-{slug(folder.name)}-{slug(name)}"
    kept = keep_raw(folder, run_id, raw_dir)
    record = {
        "id": run_id,
        "kind": "pipeline",
        "name": name,
        "solution": solution,
        "recording": folder.name,
        "machine": slug(here["cpu"]),
        "source": "scripts/bench.py --record",
        "commit": commit(),
        "python": here["python"],
        "packages": here["packages"],
        **measured,
        "peak_memory_gb": None if peak_memory_gb is None else round(peak_memory_gb, 2),
        "raw": kept.relative_to(REPO).as_posix() if kept.is_relative_to(REPO) else str(kept),
        "notes": list(notes or []),
    }
    add(record, machine, path)
    return record


def record_other(
    name: str,
    results: dict,
    kind: str = "other",
    recording: str | None = None,
    solution: str | None = None,
    method: str | None = None,
    notes: list[str] | None = None,
    path: Path = RESULTS,
) -> dict:
    """Add a test that is not a whole pipeline run: a timing of one part, a check, a trial of another model."""
    here = environment()
    when = datetime.now(UTC).isoformat(timespec="seconds")
    record = {
        "id": f"{when[:10]}-{slug(name)}",
        "when": when,
        "kind": kind,
        "name": name,
        "solution": solution,
        "recording": recording,
        "machine": slug(here["cpu"]),
        "source": "scripts/benchlog.py add",
        "commit": commit(),
        "python": here["python"],
        "packages": here["packages"],
        "method": method,
        "results": results,
        "notes": list(notes or []),
    }
    add(record, {key: here[key] for key in ("cpu", "logical_cores", "memory_gb", "os")}, path)
    return record


HOW_TO = """\
## Adding a test

Every test worth comparing against later goes in here, whatever it measured.

| What you ran | Command |
|---|---|
| The whole pipeline on a meeting folder, timed and scored | `python scripts/bench.py <folder> --record "what this run tries"` |
| A folder the pipeline has already processed | `python scripts/benchlog.py record <folder> "what this run tried"` |
| Anything else (one part timed, a check, another model) | `python scripts/benchlog.py add "what was tested" --result seconds=12.5 --note "..."` |

- `bench.py` rewrites the transcript files in the folder it is given. Run it on a copy of a `test-data` folder to keep the baseline there.
- Add `--solution <key>` to tie a run to a row of the table of solutions below, and `--note "..."` for anything a later reader needs to know, such as other programs running at the time.
- `add` also takes `--kind`, `--recording`, `--method`, and `--results-file <file.json>` for results too large for the command line.
- The raw output of every pipeline run is copied to `test-data/benchmark-runs/<id>/`. That folder is never committed, so it exists only on the computer that made it.
- To correct or extend an entry, edit `results.json` and run `python scripts/benchlog.py render`.

## Reading the numbers

- **Word errors:** words wrong, missing or extra, as a share of the reference words (`scripts/score.py`).
- **Wrong speaker:** the share of transcribed words placed under the wrong person. "After suggestions" is the same figure if a reviewer accepted every speaker the app suggested.
- **Speaker error (DER):** diarization error rate from pyannote.metrics, overlapping speech included, no collar. It counts time, not words: missed speech, false speech and speech given to the wrong person. The reference marks whole turns, pauses included, so missed speech is overstated; compare runs with each other, not with published figures.
- **x length:** processing time divided by the length of the recording. 0.17 means an hour takes about ten minutes.
"""


def render(data: dict) -> str:
    """The results as a page to read: one table per recording, then everything else."""
    runs = sorted(data["runs"], key=lambda run: (run.get("when") or "", run["id"]))
    lines = [
        "# Test results",
        "",
        "Every timing and accuracy test of Afterword, oldest first. This page is written by "
        "`scripts/benchlog.py` from [results.json](results.json), which holds more detail on each run. "
        "Do not edit this page: change the JSON and run `python scripts/benchlog.py render`.",
        "",
        HOW_TO,
    ]

    if data.get("solutions"):
        lines += ["## Solutions tried, and how to go back to one", ""]
        lines += _table(
            [
                {"Key": f"`{key}`", "What it is": entry.get("what", ""), "Status": entry.get("status", ""), "To run it again": entry.get("to_run_again", "")}
                for key, entry in data["solutions"].items()
            ]
        )
        lines.append("")

    pipeline = [run for run in runs if run.get("kind") == "pipeline"]
    if pipeline:
        lines += ["## Whole pipeline", ""]
        for recording in sorted({run.get("recording") or "" for run in pipeline}):
            about = data.get("recordings", {}).get(recording, {})
            lines += [f"### {recording or 'Recording not known'}", ""]
            if about.get("what"):
                lines += [about["what"], ""]
            lines += _table([_pipeline_row(run) for run in pipeline if (run.get("recording") or "") == recording])
            lines.append("")

    separation = [run for run in runs if run.get("kind") == "diarization-only"]
    if separation:
        lines += ["## Speaker separation on its own", ""]
        lines += _table([_separation_row(run) for run in separation])
        lines.append("")

    others = [run for run in runs if run.get("kind") not in ("pipeline", "diarization-only")]
    if others:
        lines += ["## Other tests", ""]
        for run in others:
            lines += [f"### {run['name']}", ""]
            facts = [f"`{run['id']}`", _date(run), run.get("recording"), run.get("solution") and f"`{run['solution']}`"]
            lines += [" · ".join(fact for fact in facts if fact), ""]
            if run.get("method"):
                lines += [run["method"], ""]
            lines += _results(run.get("results") or {})
            lines += [f"- Note: {note}" for note in run.get("notes") or []]
            lines.append("")

    noted = [run for run in runs if run.get("kind") in ("pipeline", "diarization-only") and run.get("notes")]
    if noted:
        lines += ["## Notes on runs", ""]
        lines += [f"- `{run['id']}`: {' '.join(run['notes'])}" for run in noted]
        lines.append("")

    if data.get("machines"):
        lines += ["## Computers", ""]
        lines += _table(
            [
                {
                    "Key": f"`{key}`",
                    "Processor": entry.get("cpu", ""),
                    "Logical cores": entry.get("logical_cores", ""),
                    "Memory GB": entry.get("memory_gb", ""),
                    "System": entry.get("os", ""),
                    "Notes": entry.get("notes", ""),
                }
                for key, entry in data["machines"].items()
            ]
        )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _date(run: dict) -> str:
    return (run.get("when") or "")[:10]


def _pipeline_row(run: dict) -> dict:
    seconds, words, speakers = run.get("seconds") or {}, run.get("words") or {}, run.get("speakers") or {}
    settings = run.get("settings") or {}
    errors = {
        track: info["der_percent"]["no_collar"]["der"]
        for track, info in (run.get("tracks") or {}).items()
        if info.get("der_percent")
    }
    engine = settings.get("engine") or ""
    return {
        "Date": _date(run),
        "Run": run.get("name", ""),
        "App": run.get("app_version"),
        "Speaker separation": f"`{run['solution']}`" if run.get("solution") else settings.get("diarizer"),
        "Speech to text": engine.replace("parakeet-tdt-0.6b-v2", "Parakeet v2").replace("whisper-large-v3", "Whisper large-v3"),
        "Total s": seconds.get("total"),
        "x length": run.get("times_recording_length"),
        "Separation s": seconds.get("diarize"),
        "Voiceprints s": seconds.get("voiceprints"),
        "Speech to text s": seconds.get("transcribe"),
        "Peak GB": run.get("peak_memory_gb"),
        "Word errors %": words.get("wer_percent"),
        "Wrong speaker %": speakers.get("wrong_speaker_percent"),
        "After suggestions %": (speakers.get("if_suggestions_accepted") or {}).get("wrong_speaker_percent"),
        "Speaker error (DER) %": ", ".join(str(value) for value in errors.values()) if errors else None,
        "Id": f"`{run['id']}`",
    }


def _separation_row(run: dict) -> dict:
    timing, speakers = run.get("timing") or {}, run.get("speakers") or {}
    error = (run.get("der_percent") or {}).get("no_collar") or {}
    return {
        "Date": _date(run),
        "Run": run.get("name", ""),
        "Recording": " ".join(part for part in (run.get("recording"), run.get("track")) if part),
        "Solution": f"`{run['solution']}`" if run.get("solution") else None,
        "Threads": timing.get("threads"),
        "Compute s": timing.get("compute_seconds"),
        "x real time": timing.get("speed_times_real_time"),
        "Peak MB": timing.get("peak_memory_mb"),
        "Speakers found": speakers.get("speakers_found", timing.get("speakers_found")),
        "Wrong speaker %": speakers.get("wrong_speaker_percent"),
        "Speaker error (DER) %": error.get("der"),
        "of which confusion %": error.get("confusion"),
        "Id": f"`{run['id']}`",
    }


def _results(results: dict) -> list[str]:
    lines = []
    for key, value in results.items():
        label = key.replace("_", " ")
        if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
            lines += [f"- {label}:", "", *_table(value), ""]
        elif isinstance(value, dict):
            lines.append(f"- {label}: " + "; ".join(f"{k.replace('_', ' ')} {_cell(v)}" for k, v in value.items()))
        else:
            lines.append(f"- {label}: {_cell(value)}")
    return lines


def _table(rows: list[dict]) -> list[str]:
    """A markdown table; columns with nothing in them are left out."""
    columns = [key for key in dict.fromkeys(key for row in rows for key in row) if any(row.get(key) not in (None, "") for row in rows)]
    lines = ["| " + " | ".join(str(column).replace("_", " ") for column in columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(_cell(row.get(column)) for column in columns) + " |" for row in rows]
    return lines


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, dict | list):
        value = json.dumps(value, ensure_ascii=False)
    return str(value).replace("|", "\\|").replace("\n", " ")


def _value(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Keep the record of test runs in benchmarks/results.json.")
    parser.add_argument("--file", type=Path, default=RESULTS, help="a results file other than benchmarks/results.json")
    commands = parser.add_subparsers(dest="command", required=True)

    record = commands.add_parser("record", help="add a meeting folder the pipeline has already processed")
    record.add_argument("folder", type=Path)
    record.add_argument("name")

    other = commands.add_parser("add", help="add any other test")
    other.add_argument("name")
    other.add_argument("--kind", default="other")
    other.add_argument("--recording")
    other.add_argument("--method", help="how the test was run, in a sentence")
    other.add_argument("--result", action="append", default=[], metavar="KEY=VALUE")
    other.add_argument("--results-file", type=Path, help="a JSON file holding an object of results")

    for command in (record, other):
        command.add_argument("--solution", help="the key in the results file's list of solutions")
        command.add_argument("--note", action="append", default=[])

    commands.add_parser("render", help="rebuild README.md from results.json")
    args = parser.parse_args(argv)

    if args.command == "render":
        save(load(args.file), args.file)
        print(args.file.parent / READABLE)
        return 0
    if args.command == "record":
        entry = record_pipeline_run(args.folder, args.name, args.solution, args.note, path=args.file)
    else:
        results = json.loads(args.results_file.read_text(encoding="utf-8")) if args.results_file else {}
        for item in args.result:
            key, _, value = item.partition("=")
            results[key] = _value(value)
        entry = record_other(args.name, results, args.kind, args.recording, args.solution, args.method, args.note, args.file)
    print(f"Recorded as {entry['id']} in {args.file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
