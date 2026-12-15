"""Afterword's icon in the notification area, by the clock (the menu bar on a Mac).

With the icon there, closing the window only hides it. The app keeps running: it still
notices Teams meetings, a recording carries on, and processing finishes. Quit is on the
icon's menu. The icon changes while recording, so a recording never runs unseen.
"""

import sys
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app import tray_setting
from app.store.paths import APP_EXE, ICON_FILE

from . import theme

IDLE, RECORDING, PROCESSING = "idle", "recording", "processing"

TOOLTIPS = {
    IDLE: "Afterword",
    RECORDING: "Afterword: recording",
    PROCESSING: "Afterword: making a transcript",
}

NOTICE_MS = 8000  # how long a notification stays up, where the system lets the app say

# When to look for Windows' record of the icon, which it writes a moment after the icon appears.
BY_CLOCK_TRIES_MS = (1000, 3000, 10000, 30000)


def available() -> bool:
    """Whether this computer has a notification area to put the icon in."""
    return QSystemTrayIcon.isSystemTrayAvailable()


def recording_icon(size: int = 32) -> QIcon:
    """The app's icon with a red recording light in its lower right corner."""
    scale = 4  # drawn large, so it stays sharp on a high-resolution screen
    pixmap = QIcon(str(ICON_FILE)).pixmap(size * scale, size * scale)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    radius = size * scale * 0.22
    centre = QPointF(size * scale - radius - scale, size * scale - radius - scale)
    painter.setPen(QPen(Qt.GlobalColor.white, scale * 1.5))  # a white ring keeps it apart from the icon behind
    painter.setBrush(theme.colour("rec"))
    painter.drawEllipse(centre, radius, radius)
    painter.end()
    return QIcon(pixmap)


class Tray(QObject):
    """The icon and its menu. It only asks; the main window does the work."""

    open_requested = Signal()
    record_requested = Signal()  # start a recording, or stop the one running
    quit_requested = Signal()
    message_clicked = Signal()

    def __init__(self, parent: QObject | None = None, executable: str = sys.executable):
        super().__init__(parent)
        self._executable = executable
        self._by_clock_tries: list[int] = []
        self._icons = {IDLE: QIcon(str(ICON_FILE)), RECORDING: recording_icon()}
        self._icons[PROCESSING] = self._icons[IDLE]
        self.icon = QSystemTrayIcon(self._icons[IDLE], self)
        self.menu = QMenu()
        self.menu.addAction("Open Afterword").triggered.connect(self.open_requested)
        self.record_action = self.menu.addAction("Start recording")  # it starts at once: nothing more is asked
        self.record_action.triggered.connect(self.record_requested)
        self.menu.addSeparator()
        self.menu.addAction("Quit Afterword").triggered.connect(self.quit_requested)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        self.icon.messageClicked.connect(self.message_clicked)
        self.state = IDLE
        self.set_state(IDLE)

    def show(self) -> None:
        self.icon.show()
        # Only as Afterword.exe: python.exe's record would cover other programs' icons too.
        if Path(self._executable).name.lower() == APP_EXE.lower():
            self._by_clock_tries = list(BY_CLOCK_TRIES_MS)
            self._try_by_clock_later()

    def _try_by_clock_later(self) -> None:
        if self._by_clock_tries:
            QTimer.singleShot(self._by_clock_tries.pop(0), self, self._try_by_clock)

    def _try_by_clock(self) -> None:
        """Put the icon by the clock, outside the hidden area, unless someone chose where it goes."""
        try:
            done = tray_setting.show_by_clock(self._executable)
        except OSError:
            return  # not allowed to change it: the icon stays where Windows put it
        if done is None:
            self._try_by_clock_later()

    def hide(self) -> None:
        self.icon.hide()

    def set_state(self, state: str) -> None:
        self.state = state
        self.icon.setIcon(self._icons[state])
        self.icon.setToolTip(TOOLTIPS[state])
        self.record_action.setText("Stop recording" if state == RECORDING else "Start recording")

    def notify(self, title: str, text: str) -> None:
        self.icon.showMessage(title, text, self._icons[IDLE], NOTICE_MS)

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        # A click opens the window; a right-click opens the menu by itself.
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_requested.emit()
