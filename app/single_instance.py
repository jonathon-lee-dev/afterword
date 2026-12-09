"""One copy of Afterword at a time.

With the app able to sit in the notification area, it is easy to start it again without
noticing it is already running. Two copies would both notice the same Teams meeting,
offer to record it twice and write to the same database. So a new copy first asks a
running one to show its window, and closes if one answers.
"""

import hashlib
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SHOW = b"show"  # started from a shortcut: bring the window forward
TRAY = b"tray"  # started at login: nothing to show

_ANSWER = b"ok\n"
_WAIT_MS = 1000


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


class Listener(QObject):
    """Answers copies started later, passing each request to `on_request`."""

    def __init__(self, name: str, on_request: Callable[[bytes], None], parent: QObject | None = None):
        super().__init__(parent)
        self._on_request = on_request
        self._server = QLocalServer(self)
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
