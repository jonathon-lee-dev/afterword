"""One copy of Afterword at a time.

With the app able to sit in the notification area, it is easy to start it again without
noticing it is already running. Two copies would both notice the same Teams meeting,
offer to record it twice and write to the same database.

Which copy runs is decided by a lock file in the user's own data folder (claim()), which
other Windows accounts cannot write to. A copy that does not get it asks the running one,
over a local pipe that only this user can connect to, to show its window, and closes. The
pipe's name alone does not decide: another account could take that name first, and every
copy would then think one was already running.
"""

import hashlib
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SHOW = b"show"  # started from a shortcut: bring the window forward
TRAY = b"tray"  # started at login: nothing to show
# A developer's copy that runs from a git checkout, asked to make way for newer code on main
# (scripts/follow_main.ps1): it quits only when nothing would be cut short, and otherwise ignores it.
QUIT_IF_IDLE = b"quit-if-idle"

LOCK_FILE = "afterword.lock"
_ANSWER = b"ok\n"
_WAIT_MS = 1000
# A copy started while the running one is still opening keeps asking it this long, this often.
HAND_OVER_SECONDS = 15.0
_RETRY_SECONDS = 0.25


def claim(data_dir: Path) -> QLockFile | None:
    """The lock that makes this the running copy for the data folder, or None when another copy
    of the app has it. Keep it for the app's life. A copy that crashed does not hold it: Qt sees
    that its process is gone."""
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(Path(data_dir) / LOCK_FILE))
    lock.setStaleLockTime(0)  # held for as long as the app runs, so never taken to be stale by its age
    return lock if lock.tryLock(0) else None


def server_name(data_dir: Path) -> str:
    """One name per data folder, so a copy run on test data does not hand over to the real one."""
    digest = hashlib.sha256(str(data_dir.resolve()).lower().encode("utf-8")).hexdigest()[:16]
    return f"Afterword-{digest}"


def hand_over(name: str, request: bytes) -> bool:
    """Pass the request to a copy already running. Returns whether there was one."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(_WAIT_MS):
        return False
    socket.write(request + b"\n")
    socket.waitForBytesWritten(_WAIT_MS)
    # Hanging up at once can lose the request before the running copy reads it, so wait for
    # its answer. A copy too busy to answer still counts as running.
    socket.waitForReadyRead(_WAIT_MS)
    socket.disconnectFromServer()
    if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        socket.waitForDisconnected(_WAIT_MS)
    return True


def hand_over_patiently(name: str, request: bytes, seconds: float = HAND_OVER_SECONDS) -> bool:
    """Pass the request to the copy that has the lock, waiting up to `seconds` for it to listen.

    The running copy takes the lock first and listens only once its window is made, which can take a few
    seconds; a copy started in between would otherwise find nobody to ask, and close without a word."""
    deadline = time.monotonic() + seconds
    while True:
        if hand_over(name, request):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_RETRY_SECONDS)


class Listener(QObject):
    """Answers copies started later, passing each request to `on_request`."""

    def __init__(self, name: str, on_request: Callable[[bytes], None], parent: QObject | None = None):
        super().__init__(parent)
        self._on_request = on_request
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)  # this Windows user only
        self._server.newConnection.connect(self._connected)
        QLocalServer.removeServer(name)  # left behind by a copy that crashed (Mac only; nothing to do on Windows)
        self.listening = self._server.listen(name)

    def _connected(self) -> None:
        while (socket := self._server.nextPendingConnection()) is not None:
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)
            self._read(socket)  # the request may have arrived with the connection

    def _read(self, socket: QLocalSocket) -> None:
        while socket.canReadLine():
            request = bytes(socket.readLine()).strip()
            socket.write(_ANSWER)
            socket.flush()
            self._on_request(request)
