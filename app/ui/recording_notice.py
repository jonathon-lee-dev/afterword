"""The note shown when a Teams meeting starts being recorded by itself.

Recording starts without a question, on Record or when a Teams meeting starts.
A recording the app started needs saying, so a small note in the corner of the
screen says so and offers Stop. It takes no click and goes away by itself.
"""

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

# How long the note stays up before it goes away by itself.
NOTICE_SECONDS = 10

_notice: "RecordingNotice | None" = None  # the note on screen, if any


class RecordingNotice(QFrame):
    """A small note in the corner of the screen: recording has started, with Stop.

    It takes no click: it does not take the focus from Teams, and it goes away by itself.
    """

    def __init__(self, on_stop: Callable[[], None]):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedWidth(340)

        heading = QLabel("Afterword is recording this meeting")
        heading.setProperty("role", "strong")
        detail = QLabel("It stops by itself when the meeting ends.")
        detail.setProperty("role", "small")
        detail.setWordWrap(True)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(lambda: (self.close(), on_stop()))
        dismiss = QPushButton("OK")
        dismiss.clicked.connect(self.close)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(dismiss)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        layout.addWidget(heading)
        layout.addWidget(detail)
        layout.addLayout(buttons)

        # A timer of its own, so it goes with the note when the note is closed sooner.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.close)
        self._timer.start(NOTICE_SECONDS * 1000)

    def closeEvent(self, event) -> None:
        global _notice
        if _notice is self:
            _notice = None
        super().closeEvent(event)

    def show_in_corner(self) -> None:
        self.adjustSize()
        screen = QGuiApplication.primaryScreen()
        if screen:
            room = screen.availableGeometry()
            self.move(room.right() - self.width() - 16, room.bottom() - self.height() - 16)
        self.show()


def show_recording_notice(on_stop: Callable[[], None]) -> RecordingNotice:
    """Show the note, replacing one already up."""
    global _notice
    hide_recording_notice()
    notice_box = _notice = RecordingNotice(on_stop)
    notice_box.show_in_corner()
    return notice_box


def hide_recording_notice() -> None:
    if _notice is not None:
        _notice.close()  # its closeEvent forgets it
