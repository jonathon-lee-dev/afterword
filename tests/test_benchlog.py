import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import benchlog  # noqa: E402


def _turn(start, end, speaker, text, **more):
    step = (end - start) / len(text.split())
    words = [{"w": w, "start": start + i * step, "end": start + (i + 1) * step} for i, w in enumerate(text.split())]
    return {"start": start, "end": end, "speaker": speaker, "track": "mic", "text": text, "words": words, **more}


def _meeting(folder: Path) -> Path:
    """A processed meeting: two speakers, the second turn given to the wrong one and flagged."""
    folder.mkdir()
    reference = {"turns": [_turn(0, 4, "Alex", "Shall we make a start"), _turn(5, 9, "Priya", "Yes go ahead Alex")]}
    transcript = {
        "meta": {
            "app_version": "9.9.9",
            "created_at": "2026-12-10T04:00:00+00:00",
            "engine": "parakeet-tdt-0.6b-v2",
            "diarizer": "a diarizer",
            "diarizer_settings": {"runtime": "onnxruntime", "step": 0.1},
            "network_attempts_blocked": 0,
            "tracks": {"mic": {"status": "processed", "duration": 10.0, "peak_dbfs": -3.0, "speakers_detected": 2}},
            "seconds": {"load": 0.1, "diarize": 2.0, "voiceprints": 0.4, "transcribe": 1.5, "total": 4.0},
        },
        "turns": [
            _turn(0, 4, "S1", "Shall we make a start", flags=[]),
            _turn(5, 9, "S1", "Yes go ahead", flags=["speaker-doubt"], suggested_speaker="S2"),
        ],
        "diarization": {"mic": {"full": [{"start": 0, "end": 4, "speaker": "A"}, {"start": 5, "end": 9, "speaker": "A"}]}},
    }
    (folder / "reference.json").write_text(json.dumps(reference), encoding="utf-8")
    (folder / "transcript.raw.json").write_text(json.dumps(transcript), encoding="utf-8")
    return folder


def test_a_processed_folder_is_measured_from_what_it_holds(tmp_path):
    measured = benchlog.measure(_meeting(tmp_path / "02-board-room"))
    assert measured["app_version"] == "9.9.9" and measured["recording_seconds"] == 10.0
    assert measured["settings"]["diarizer_settings"] == {"runtime": "onnxruntime", "step": 0.1}
    assert measured["times_recording_length"] == 0.4
    assert measured["words"] == {"wer_percent": 11.11, "errors": 1, "reference_words": 9, "wrong": 0, "missing": 1, "extra": 0}
    assert (measured["speakers"]["wrong_words"], measured["speakers"]["doubt_turns"]) == (3, 1)
    assert measured["speakers"]["if_suggestions_accepted"] == {"wrong_speaker_percent": 0.0, "wrong_words": 0}
    track = measured["tracks"]["mic"]
    assert track["segments"] == 2 and "peak_dbfs" not in track
    assert track["der_percent"]["no_collar"] == {"der": 50.0, "missed": 0.0, "false_alarm": 0.0, "confusion": 50.0}


def test_a_recorded_run_lands_in_the_file_the_page_and_the_raw_folder(tmp_path):
    results, raw = tmp_path / "benchmarks" / "results.json", tmp_path / "raw"
    folder = _meeting(tmp_path / "02-board-room")
    record = benchlog.record_pipeline_run(folder, "A first try", "some-solution", ["quiet PC"], 4.123, path=results, raw_dir=raw)

    assert record["id"] == "2026-12-10-02-board-room-a-first-try" and record["peak_memory_gb"] == 4.12
    assert (raw / record["id"] / "transcript.raw.json").is_file() and (raw / record["id"] / "reference.json").is_file()
    data = json.loads(results.read_text(encoding="utf-8"))
    assert [run["id"] for run in data["runs"]] == [record["id"]] and record["machine"] in data["machines"]
    page = (results.parent / "README.md").read_text(encoding="utf-8")
    assert "### 02-board-room" in page and "A first try" in page and "quiet PC" in page

    benchlog.record_pipeline_run(folder, "A first try", path=results, raw_dir=raw)  # the same run again replaces it
    assert len(json.loads(results.read_text(encoding="utf-8"))["runs"]) == 1


def test_any_other_test_can_be_added_from_the_command_line(tmp_path):
    results = tmp_path / "benchmarks" / "results.json"
    command = ["--file", str(results), "add", "Batch size trial", "--result", "seconds=12.5", "--result", "engine=parakeet"]
    assert benchlog.main([*command, "--note", "one run"]) == 0
    (run,) = json.loads(results.read_text(encoding="utf-8"))["runs"]
    assert run["kind"] == "other" and run["results"] == {"seconds": 12.5, "engine": "parakeet"} and run["notes"] == ["one run"]
    page = (results.parent / "README.md").read_text(encoding="utf-8")
    assert "### Batch size trial" in page and "- seconds: 12.5" in page
