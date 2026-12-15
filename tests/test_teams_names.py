"""Naming the remote voices of a Teams call from Teams' own transcript (app/teams_names.py)."""

import json
from pathlib import Path

import pytest

from app.teams_names import Cue, line_up, name_speakers, parse_vtt

VTT = """WEBVTT

00:00:01.000 --> 00:00:04.500
<v Priya Shah>Morning everyone, can you hear me?</v>

3f2a-1/12-0
00:00:05.000 --> 00:00:06.200
<v Tom Reid>Loud and clear.</v>

0:1:10.5 --> 0:1:14.25
<v Priya Shah>Two lines
in one cue.</v>

00:02:00.000 --> 00:02:03.000
No speaker on this line.
"""


def test_a_teams_transcript_is_read_as_who_spoke_when():
    assert parse_vtt(VTT) == [
        Cue(1.0, 4.5, "Priya Shah"),
        Cue(5.0, 6.2, "Tom Reid"),
        Cue(70.5, 74.25, "Priya Shah"),
    ]
    assert parse_vtt("not a transcript at all") == []


def _stamp(seconds: float) -> str:
    return f"{int(seconds // 3600):02d}:{int(seconds % 3600 // 60):02d}:{seconds % 60:06.3f}"


def _vtt(lines: list[tuple[float, float, str]]) -> str:
    return "WEBVTT\n\n" + "\n".join(f"{_stamp(start)} --> {_stamp(end)}\n<v {name}>words</v>\n" for start, end, name in lines)


def _turn(start, end, speaker, track="system"):
    return {"start": start, "end": end, "speaker": speaker, "track": track, "text": "words", "words": []}


def _speaker(sid, track="system", name=None):
    return {"id": sid, "track": track, "name": name, "person_id": None, "auto_named": False}


def _call(said: list[tuple[float, float, str]], shift: float = 0.0, track_of=None):
    """A transcript and Teams' record of one call. `said` is (start, end, who) on the recording's clock;
    Teams' transcript started `shift` seconds into the recording."""
    people = list(dict.fromkeys(who for _, _, who in said))
    ids = {who: f"S{i + 1}" for i, who in enumerate(people)}
    track_of = track_of or {}
    transcript = {
        "speakers": [_speaker(ids[who], track_of.get(who, "system")) for who in people],
        "turns": [_turn(start, end, ids[who], track_of.get(who, "system")) for start, end, who in said],
    }
    return transcript, _vtt([(start - shift, end - shift, who) for start, end, who in said if start - shift >= 0]), ids


# An uneven back-and-forth, so the two records agree at one position only.
SAID = [
    (2.0, 9.5, "Priya Shah"), (10.4, 13.0, "Tom Reid"), (14.1, 26.8, "Priya Shah"), (28.0, 31.2, "Mei Chen"),
    (33.5, 47.0, "Tom Reid"), (48.2, 50.1, "Priya Shah"), (52.6, 66.3, "Mei Chen"), (67.0, 70.4, "Tom Reid"),
    (73.3, 88.9, "Priya Shah"), (90.2, 97.7, "Mei Chen"), (99.0, 104.5, "Tom Reid"), (107.8, 119.0, "Mei Chen"),
]


@pytest.mark.parametrize("shift", [0.0, 7.4, 31.0, -12.6])
def test_the_two_records_are_lined_up_whatever_the_clocks_say(shift):
    transcript, vtt, _ = _call(SAID, shift)
    found = line_up(parse_vtt(vtt), transcript["turns"])
    assert found == pytest.approx(shift, abs=0.4)


def test_each_remote_voice_takes_the_name_teams_has_for_it():
    transcript, vtt, ids = _call(SAID, shift=7.4)
    result = name_speakers(transcript, [vtt])
    assert result.lined_up and result.shared == []
    assert {found.speaker_id: found.name for found in result.names} == {ids[who]: who for who in ids}
    assert all(found.share > 0.9 and found.seconds >= 5 for found in result.names)


def test_the_owner_and_the_microphone_track_are_never_named_from_teams():
    said = [(start, end, "Alex Owner" if who == "Mei Chen" else who) for start, end, who in SAID]
    transcript, vtt, ids = _call(said, track_of={"Alex Owner": "mic"})
    named = {found.name for found in name_speakers(transcript, [vtt], skip=("Alex Owner",)).names}
    assert named == {"Priya Shah", "Tom Reid"}
    # Were the owner's voice heard on the computer sound, their name would still be passed over.
    transcript, vtt, ids = _call(said)
    assert "Alex Owner" not in {found.name for found in name_speakers(transcript, [vtt], skip=("alex owner",)).names}


def test_a_voice_teams_heard_under_two_names_is_left_unnamed():
    transcript, vtt, ids = _call(SAID)
    # Afterword took Tom and Mei for one voice: Teams' names for it are split, so it gets neither.
    for turn in transcript["turns"]:
        if turn["speaker"] == ids["Mei Chen"]:
            turn["speaker"] = ids["Tom Reid"]
    transcript["speakers"] = [s for s in transcript["speakers"] if s["id"] != ids["Mei Chen"]]
    result = name_speakers(transcript, [vtt])
    assert {found.name for found in result.names} == {"Priya Shah"}


def test_people_sharing_one_device_are_left_for_the_user():
    # Three people in a room joined as "Board Room 2": Teams has one name for all of them.
    transcript, vtt, _ = _call(SAID)
    room = _vtt([(start, end, "Board Room 2") for start, end, _ in SAID])
    result = name_speakers(transcript, [room])
    assert result.lined_up and result.names == [] and result.shared == ["Board Room 2"]


def test_a_scrap_split_off_a_voice_does_not_stop_the_voice_being_named():
    transcript, vtt, ids = _call(SAID)
    transcript["speakers"].append(_speaker("S9"))
    transcript["turns"].append(_turn(120.0, 128.5, "S9"))  # a few seconds of Priya, heard as a new voice
    transcript["turns"].append(_turn(130.0, 150.0, ids["Priya Shah"]))
    more = "".join(f"\n{_stamp(start)} --> {_stamp(end)}\n<v Priya Shah>more</v>\n" for start, end in ((120.0, 128.5), (130.0, 150.0)))
    result = name_speakers(transcript, [vtt + more])
    assert {found.speaker_id: found.name for found in result.names}[ids["Priya Shah"]] == "Priya Shah"
    assert "S9" not in {found.speaker_id for found in result.names}  # the scrap itself is left for the user


def test_a_transcript_of_another_meeting_names_nobody():
    transcript, _, _ = _call(SAID)
    other = _vtt([(start * 1.7 + 3, start * 1.7 + 4, "Someone Else") for start, _, _ in SAID])
    result = name_speakers(transcript, [other])
    assert not result.lined_up and result.names == []
    assert not name_speakers(transcript, []).lined_up


@pytest.mark.parametrize("late", [0.0, 9.3])  # how long after recording began Teams' transcript was switched on
def test_the_synthetic_teams_call_is_named_from_a_transcript_built_from_its_reference(late):
    """On the test recording of a Teams call: the app's own transcript against Teams-style lines made from the truth."""
    folder = Path(__file__).resolve().parents[1] / "test-data" / "01-teams-call"
    if not (folder / "transcript.json").is_file() or not (folder / "reference.json").is_file():
        pytest.skip("the test recordings are not in this checkout")
    transcript = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
    reference = json.loads((folder / "reference.json").read_text(encoding="utf-8"))
    vtt = _vtt([(turn["start"] - late, turn["end"] - late, turn["speaker"]) for turn in reference["turns"] if turn["start"] >= late])
    result = name_speakers(transcript, [vtt], skip=("Alex",))
    assert result.lined_up
    remote = {speaker["id"] for speaker in transcript["speakers"] if speaker["track"] == "system"}
    assert {found.speaker_id for found in result.names} <= remote
    assert {found.name for found in result.names} == {"Priya", "Tom", "Mei"}


def test_a_long_teams_line_still_counts_where_it_ends():
    from app.teams_names import _overlap

    # Someone talked for two minutes without a break: Teams wrote one cue from 10 s to 130 s.
    cues = [Cue(10.0, 130.0, "Priya Shah"), Cue(130.5, 135.0, "Tom Reid")]
    heard = _overlap([(100.0, 120.0), (131.0, 134.0)], cues)
    assert heard == {"Priya Shah": 20.0, "Tom Reid": 3.0}