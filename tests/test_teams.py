import sys

import pytest

from app.capture.teams import ENDED, STARTED, MeetingDetector, in_meeting, is_prejoin, mic_in_use, window_titles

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
