import sys

import pytest

from app.capture import teams
from app.capture.teams import ENDED, STARTED, MeetingDetector, in_meeting, is_prejoin, mic_in_use, teams_running, window_titles

# Window titles seen in the test meetings of 1 Dec 2026.
MAIN = "Calendar | Microsoft Teams"
PREJOIN = "Meeting join | Meeting with Alex | Microsoft Teams"
MEETING = "Meeting with Alex | Microsoft Teams"


def test_the_prejoin_window_is_told_apart_from_the_meeting_window():
    assert is_prejoin(PREJOIN)
    assert not is_prejoin(MEETING)
    assert not is_prejoin(MAIN)
    assert not is_prejoin("Meeting join | notes.txt - Notepad")  # another app's window


def test_a_meeting_needs_the_microphone_and_no_prejoin_window():
    assert in_meeting(True, [MAIN, MEETING])
    assert not in_meeting(True, [MAIN, PREJOIN])  # still choosing audio and video
    assert not in_meeting(False, [MAIN, MEETING])  # the window lingers a moment after leaving
    assert not in_meeting(False, [MAIN])


def test_a_change_counts_only_once_it_has_held():
    detector = MeetingDetector(start_after=2, end_after=3)
    assert [detector.update(r) for r in (False, True, True)] == [None, None, STARTED]
    assert detector.active
    assert [detector.update(r) for r in (True, False, False, False)] == [None, None, None, ENDED]
    assert not detector.active


def test_blips_are_ignored():
    detector = MeetingDetector(start_after=2, end_after=3)
    assert [detector.update(r) for r in (True, False, True, False)] == [None] * 4  # never two in a row
    detector.update(True)
    assert detector.update(True) == STARTED
    # The microphone drops out for two readings while the user changes headset, then comes back.
    assert [detector.update(r) for r in (False, False, True, False, False)] == [None] * 5
    assert detector.update(False) == ENDED


def test_reset_forgets_a_meeting_in_progress():
    detector = MeetingDetector(start_after=1)
    assert detector.update(True) == STARTED
    detector.reset()
    assert detector.update(True) == STARTED  # noticed afresh


@pytest.mark.skipif(sys.platform != "win32", reason="reads the Windows registry and window list")
def test_the_windows_readings_run_on_this_computer():
    assert isinstance(mic_in_use(), bool)
    titles = window_titles()
    assert all(isinstance(title, str) and title for title in titles)


def test_a_microphone_dropping_out_for_a_few_seconds_does_not_end_the_meeting():
    detector = MeetingDetector()  # read ten times a second, as the app does
    assert [detector.update(True) for _ in range(3)][-1] == STARTED
    # A Bluetooth headset reconnecting: Teams has no microphone for four seconds.
    assert [detector.update(False) for _ in range(40)] == [None] * 40
    assert detector.update(True) is None and detector.active
    # Gone for good: noticed five seconds later.
    readings = [detector.update(False) for _ in range(50)]
    assert readings[-1] == ENDED and readings[:-1] == [None] * 49


def test_teams_must_be_running_for_a_meeting(monkeypatch):
    assert teams_running(["explorer.exe", "ms-teams.exe"])
    assert teams_running(["Teams.exe"])  # classic Teams
    assert not teams_running(["explorer.exe", "msedgewebview2.exe"])

    # Teams crashed while it had the microphone: Windows still says the microphone is in use.
    monkeypatch.setattr(teams, "mic_in_use", lambda: True)
    monkeypatch.setattr(teams, "window_titles", lambda: [MEETING])
    monkeypatch.setattr(teams, "process_names", lambda: ["explorer.exe"])
    monkeypatch.setattr(teams, "_running", (float("-inf"), False))
    assert not teams.probe()
    monkeypatch.setattr(teams, "process_names", lambda: ["explorer.exe", "ms-teams.exe"])
    assert not teams.probe()  # the list is read again only every couple of seconds: it takes a while
    monkeypatch.setattr(teams, "_running", (float("-inf"), False))
    assert teams.probe()


@pytest.mark.skipif(sys.platform != "win32", reason="reads the Windows process list")
def test_the_running_programs_can_be_listed_on_this_computer():
    names = teams.process_names()
    assert any(name.lower() == "python.exe" or name.lower().startswith("python") for name in names)

def test_the_join_screen_holding_the_microphone_means_a_meeting_is_about_to_start(monkeypatch):
    state = {"mic": True, "running": True, "titles": [MAIN, PREJOIN]}
    monkeypatch.setattr(teams, "mic_in_use", lambda: state["mic"])
    monkeypatch.setattr(teams, "teams_running", lambda names=None: state["running"])
    monkeypatch.setattr(teams, "window_titles", lambda: state["titles"])

    assert teams.about_to_join() and not teams.probe()
    state["titles"] = [MAIN, MEETING]
    assert not teams.about_to_join() and teams.probe()  # joined
    state.update(titles=[MAIN, PREJOIN], mic=False)
    assert not teams.about_to_join()
    state.update(mic=True, running=False)
    assert not teams.about_to_join()