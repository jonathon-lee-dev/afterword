import os
import subprocess
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from app import single_instance
from app.store.paths import REPO_ROOT

# A second copy of the app starting up: it hands over a "show", then a "tray", and prints whether each was taken.
_SECOND_COPY = """
import sys
from PySide6.QtCore import QCoreApplication
from app import single_instance
application = QCoreApplication([])
print(single_instance.hand_over(sys.argv[1], single_instance.SHOW))
print(single_instance.hand_over(sys.argv[1], single_instance.TRAY))
"""


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_a_second_copy_hands_its_request_to_the_first(qapp, tmp_path):
    name = single_instance.server_name(tmp_path)
    assert not single_instance.hand_over(name, single_instance.SHOW)  # nothing running yet

    requests = []
    listener = single_instance.Listener(name, requests.append)
    assert listener.listening
    try:
        # The second copy is another program, so this one is free to answer while it waits.
        second = subprocess.Popen(
            [sys.executable, "-c", _SECOND_COPY, name], cwd=REPO_ROOT, stdout=subprocess.PIPE, text=True,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        )
        deadline = time.monotonic() + 60
        while second.poll() is None and time.monotonic() < deadline:
            qapp.processEvents()
        output, _ = second.communicate(timeout=10)
        qapp.processEvents()
        assert output.split() == ["True", "True"]
        assert requests == [single_instance.SHOW, single_instance.TRAY]
    finally:
        listener._server.close()
        listener.deleteLater()
        qapp.processEvents()


def test_the_lock_in_the_data_folder_decides_which_copy_runs(tmp_path):
    """Not the pipe: another Windows account could take its name first and make every copy think one was
    running. It cannot write in this user's data folder."""
    first = single_instance.claim(tmp_path)
    assert first is not None and (tmp_path / single_instance.LOCK_FILE).exists()
    assert single_instance.claim(tmp_path) is None  # a second copy
    first.unlock()
    assert single_instance.claim(tmp_path) is not None  # the first has gone


def test_the_pipe_takes_requests_from_this_user_only(qapp, tmp_path):
    from PySide6.QtNetwork import QLocalServer

    listener = single_instance.Listener(single_instance.server_name(tmp_path), lambda _: None)
    try:
        assert listener._server.socketOptions() == QLocalServer.SocketOption.UserAccessOption
    finally:
        listener._server.close()
        listener.deleteLater()


def test_each_data_folder_has_its_own_name(tmp_path):
    names = {single_instance.server_name(tmp_path / "a"), single_instance.server_name(tmp_path / "b")}
    assert len(names) == 2
    assert single_instance.server_name(tmp_path / "a") == single_instance.server_name(tmp_path / "A")  # Windows ignores case


# A copy started while the running one is still opening: it asks, patiently, and prints whether it was heard.
_PATIENT_COPY = """
import sys
from PySide6.QtCore import QCoreApplication
from app import single_instance
application = QCoreApplication([])
print(single_instance.hand_over_patiently(sys.argv[1], single_instance.SHOW, seconds=30))
"""


def test_a_copy_started_while_the_first_is_still_opening_waits_to_be_heard(qapp, tmp_path):
    name = single_instance.server_name(tmp_path)
    second = subprocess.Popen(
        [sys.executable, "-c", _PATIENT_COPY, name], cwd=REPO_ROOT, stdout=subprocess.PIPE, text=True,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    requests, listener = [], None
    try:
        time.sleep(2.0)  # the first copy has the lock, but is still making its window: nobody is listening yet
        assert second.poll() is None  # the second has not given up
        listener = single_instance.Listener(name, requests.append)
        deadline = time.monotonic() + 60
        while second.poll() is None and time.monotonic() < deadline:
            qapp.processEvents()
        output, _ = second.communicate(timeout=10)
        qapp.processEvents()
        assert output.split() == ["True"] and requests == [single_instance.SHOW]
    finally:
        if second.poll() is None:
            second.kill()
        if listener is not None:
            listener._server.close()
            listener.deleteLater()
            qapp.processEvents()


def test_a_copy_that_finds_nobody_gives_up_in_the_end(qapp, tmp_path):
    began = time.monotonic()
    assert not single_instance.hand_over_patiently(single_instance.server_name(tmp_path), single_instance.SHOW, seconds=0.5)
    assert time.monotonic() - began < 5