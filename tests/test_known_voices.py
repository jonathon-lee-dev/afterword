"""scripts/known_voices.py: is a voice named in one meeting named right in a later one? Made-up voiceprints, no models."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import known_voices  # noqa: E402


def _print(*direction: float) -> np.ndarray:
    vector = np.zeros(256, dtype=np.float32)
    vector[: len(direction)] = direction
    return vector / np.linalg.norm(vector)


ALEX, PRIYA, TOM = _print(1, 0, 0), _print(0, 1, 0), _print(0, 0, 0, 1)


def _voice(sid, really, voiceprint, seconds=20.0):
    return {"id": sid, "track": "mic", "really": really, "seconds": seconds, "print": voiceprint}


def _groups(result):
    return {row["really"]: row["group"] for row in result["voices"]}


def test_each_voice_of_the_later_meeting_falls_in_one_group():
    first = [_voice("S1", "Alex", ALEX), _voice("S2", "Priya", PRIYA), _voice("S3", "Helen", _print(0, 0.6, 0.8)),
             _voice("S4", "Mumbler", _print(1, 1, 1), seconds=2.0)]  # too little speech: never saved
    later = [
        _voice("S1", "Alex", _print(1, 0.1, 0)),  # the same voice, a little different on the day
        _voice("S2", "Priya", _print(0.7, 0.7, 0)),  # as near Alex as herself: left without a name
        _voice("S3", "Tom", TOM),  # new, and like nobody
        _voice("S4", "James", _print(0.05, 1, 0)),  # new, and sounding just like Priya
        _voice("S5", "Helen", _print(1, 0.05, 0)),  # known, and sounding just like Alex today
        _voice("S6", "Mei", _print(0, 1, 0), seconds=1.5),
    ]
    result = known_voices.compare(first, later, None, 0.7, 0.15)
    assert result["known_people"] == ["Alex", "Helen", "Priya"]
    assert _groups(result) == {
        "Alex": "named_right", "Priya": "known_left_unnamed", "Tom": "new_left_unnamed",
        "James": "new_given_a_name", "Helen": "named_wrong", "Mei": "too_little_speech",
    }
    assert result["counts"] == dict.fromkeys(known_voices.GROUPS, 1)
    alex = result["voices"][0]
    assert alex["own_score"] > 0.99 and alex["best_other_score"] < 0.2 and alex["named"] == "Alex" and alex["met_before"]


def test_attendee_names_settle_a_voice_that_a_stranger_to_the_meeting_comes_near():
    first = [_voice("S1", "Alex", ALEX), _voice("S2", "Priya", PRIYA)]
    later = [_voice("S1", "Priya", _print(0.66, 0.75, 0))]  # Priya, with Alex not far behind
    assert _groups(known_voices.compare(first, later, None, 0.7, 0.15)) == {"Priya": "known_left_unnamed"}
    assert _groups(known_voices.compare(first, later, ["Priya", "Tom"], 0.7, 0.15)) == {"Priya": "named_right"}


def test_totals_give_the_share_of_known_voices_named_right_and_every_wrong_name():
    first = [_voice("S1", "Alex", ALEX), _voice("S2", "Priya", PRIYA)]
    pair = {"no_attendees": known_voices.compare(first, [
        _voice("S1", "Alex", ALEX), _voice("S2", "Priya", _print(0.7, 0.7, 0)), _voice("S3", "James", _print(0.05, 1, 0)),
    ], None, 0.7, 0.15)}
    total = known_voices.totals([pair, pair], "no_attendees")
    assert (total["known_voices"], total["named_right"], total["known_left_unnamed"]) == (4, 2, 2)
    assert total["known_named_right_share"] == 0.5 and total["wrong_names"] == 2 and total["new_voices"] == 2
