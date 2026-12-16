"""scripts/correction_effort.py: the edits a person made, counted from the raw and the edited transcript."""

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import correction_effort  # noqa: E402


def _turn(start, end, speaker, text, track="mic"):
    words = text.split()
    step = (end - start) / len(words)
    return {
        "start": start, "end": end, "speaker": speaker, "track": track, "text": text, "flags": [],
        "words": [{"w": w, "start": start + i * step, "end": start + (i + 1) * step, "conf": 0.9} for i, w in enumerate(words)],
    }


def _raw():
    return {
        "speakers": [
            {"id": "S1", "track": "mic", "name": "Alex", "auto_named": True},  # named by the app, from a voiceprint
            {"id": "S2", "track": "mic", "name": "Tom", "auto_named": True},
            {"id": "S3", "track": "mic", "name": None, "auto_named": False},
            {"id": "S4", "track": "mic", "name": None, "auto_named": False},
        ],
        "turns": [
            _turn(0, 4, "S1", "Shall we agree the budget today"),
            _turn(5, 9, "S2", "Yes Pria will send the figures"),
            _turn(10, 14, "S3", "The total is forty thousand dollars"),
            _turn(15, 19, "S4", "Thanks everyone see you next week"),
            _turn(16, 17, "S1", "Bye"),  # spoken over the line before it
        ],
    }


def _set_text(turn, text):
    words = text.split()
    turn["text"] = text
    turn["words"] = [{"w": w, "start": turn["start"], "end": turn["end"], "conf": None} for w in words]


def test_an_untouched_transcript_has_no_edits():
    raw = _raw()
    found = correction_effort.measure(raw, copy.deepcopy(raw))
    assert found["hand_edits"] == 0 and found["hand_edits_per_1000_words"] == 0.0
    assert (found["words"], found["lines"], found["voices"]) == (25, 5, 4)
    assert (found["app_names_kept"], found["voices_left_unnamed"]) == (2, 2)
    assert (found["lines_split"], found["lines_deleted"]) == (0, 0)  # the two lines spoken at once are each found again


def test_words_fixed_by_hand_are_counted_apart_from_ai_corrections_that_were_kept():
    raw, edited = _raw(), _raw()
    _set_text(edited["turns"][2], "The total is fourteen thousand dollars exactly")  # one word replaced, one added
    edited["turns"][1]["words"][1]["w"] = "Priya"  # the AI word check's correction, kept
    edited["turns"][1]["text"] = "Yes Priya will send the figures"
    edited["turns"][1]["corrected_words"] = [{"wrong": "Pria", "right": "Priya", "reason": "an attendee", "was": []}]
    found = correction_effort.measure(raw, edited)
    assert (found["words_changed_by_hand"], found["ai_corrections_kept"]) == (2, 1)
    assert found["hand_edits"] == 2


def test_lines_moved_split_and_deleted_and_a_voice_merged_into_another():
    raw, edited = _raw(), _raw()
    edited["turns"][0]["speaker"] = "S2"  # one line given to another speaker
    first, second = copy.deepcopy(edited["turns"][1]), copy.deepcopy(edited["turns"][1])  # a line split in two
    first["end"], second["start"] = 7, 7
    first["words"], second["words"] = first["words"][:3], second["words"][3:]
    edited["turns"][1:2] = [first, second]
    del edited["turns"][-1]  # "Bye" deleted
    for turn in edited["turns"]:  # the fourth voice was the third all along
        if turn["speaker"] == "S4":
            turn["speaker"] = "S3"
    edited["speakers"] = [s for s in edited["speakers"] if s["id"] != "S4"]
    found = correction_effort.measure(raw, edited)
    assert (found["lines_given_to_another_speaker"], found["lines_split"], found["lines_deleted"], found["voices_merged"]) == (1, 1, 1, 1)
    assert found["words_changed_by_hand"] == 1  # the deleted line's one word
    assert found["hand_edits"] == 5


def test_names_given_confirmed_and_put_right():
    raw, edited = _raw(), _raw()
    edited["speakers"][0].update(auto_named=False)  # "Alex", confirmed
    edited["speakers"][1].update(name="James", auto_named=False)  # the app said Tom: wrong
    edited["speakers"][2].update(name="Priya", auto_named=False)  # named by hand
    edited["speakers"][3].update(name="Mei", auto_named=True, named_from="teams")  # named by the app, from Teams
    found = correction_effort.measure(raw, edited)
    assert (found["app_names_confirmed"], found["app_names_changed"], found["voices_named_by_hand"], found["app_names_kept"]) == (1, 1, 1, 1)
    assert found["voices_left_unnamed"] == 0 and found["hand_edits"] == 2  # confirming a right name is not a fix


def test_meetings_are_found_in_a_data_folder_and_only_counts_are_printed(tmp_path, capsys):
    raw, edited = _raw(), _raw()
    _set_text(edited["turns"][0], "Shall we approve the budget today")
    for name, (was, now) in {"2026-12-01_090000": (raw, edited), "2026-12-02_090000": (raw, raw)}.items():
        folder = tmp_path / "meetings" / name
        folder.mkdir(parents=True)
        (folder / "transcript.raw.json").write_text(json.dumps(was), encoding="utf-8")
        (folder / "transcript.json").write_text(json.dumps(now), encoding="utf-8")
    (tmp_path / "meetings" / "2026-12-03_090000").mkdir()  # recorded, never processed
    broken = tmp_path / "meetings" / "2026-12-04_090000"
    broken.mkdir()
    (broken / "transcript.raw.json").write_text("{", encoding="utf-8")
    (broken / "transcript.json").write_text("{}", encoding="utf-8")

    assert correction_effort.main([str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert "2 meetings, 50 words: 1 edits by hand (20.0 per 1,000 words)" in printed and "could not be read" in printed
    assert "budget" not in printed and "Alex" not in printed

    assert correction_effort.main([str(tmp_path), "--json"]) == 0
    total = json.loads(capsys.readouterr().out)["total"]
    assert (total["meetings"], total["hand_edits"], total["words_changed_by_hand"]) == (2, 1, 1)
    assert correction_effort.meeting_folders(tmp_path / "meetings" / "2026-12-01_090000") == [tmp_path / "meetings" / "2026-12-01_090000"]
