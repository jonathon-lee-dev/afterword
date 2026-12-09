"""The reminder shown before recording starts (F2), and the automatic alternative to it.

The wording lives here and nowhere else, so Phase 2 can add the video wording (V7).

By default the reminder shows every time. A user whose attendees are told some
other way, such as a line in every meeting invite, can switch on automatic
recording in Settings: recording then starts without the reminder, and a small
notice that takes no click says so and offers Stop. Automatic recording counts
as on only while that standing notice is written down (see `auto_record_on`).
"""

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from app.store.db import Database

REMINDER_TITLE = "Before you record"
REMINDER_TEXT = "Tell everyone in the meeting that it is being recorded, including anyone joining remotely."
REMINDER_DETAIL = (
    "The recording, the transcript and the voiceprints stay on this laptop. "
    "Nothing joins the call and nothing is uploaded."
)

# The same reminder when the app noticed a Teams meeting and offers to record it.
DETECTED_TITLE = "A Teams meeting has started"
DETECTED_TEXT = (
    "A Teams meeting has started. To record it, first tell everyone in the meeting "
    "that it is being recorded, including anyone joining remotely."
)
DETECTED_DETAIL = "The recording stops by itself when the meeting ends. " + REMINDER_DETAIL

# Automatic recording: "1" or "0" in the settings table, off unless switched on;
# and the user's own words for how attendees are told, without which it stays off.
AUTO_RECORD_SETTING = "auto_record"
NOTICE_SETTING = "auto_record_notice"

AUTO_RECORD_CONFIRM_TITLE = "Record without the reminder?"
AUTO_RECORD_CONFIRM_TEXT = (
    "Afterword will start recording without asking first, including when a Teams meeting starts. "
    "Nothing joins the call, so nobody in it can see that it is being recorded."
)
AUTO_RECORD_CONFIRM_DETAIL = (
    "Switch this on only if everyone in your meetings is told before they join, every time. "
    "In some states, such as New South Wales, everyone must agree to be recorded. "
    "Check with your manager or privacy contact before using it in meetings with people outside your organisation."
)

# A sample for the standing notice, offered in Settings.
SAMPLE_INVITE_LINE = (
    "This meeting is recorded and transcribed on the organiser's laptop for note-taking. "
    "Nothing is uploaded. If you would rather not be recorded, reply to this invite or say so at the start."
)

# How long the "recording" notice stays up before it goes away by itself.
NOTICE_SECONDS = 10

_offer: QMessageBox | None = None  # the open "a Teams meeting has started" reminder, if any
_notice: "RecordingNotice | None" = None  # the "recording" notice on screen, if any


def auto_record_on(db: Database) -> bool:
    """Recording starts without the reminder: switched on, with the standing notice written down."""
    return db.get_setting(AUTO_RECORD_SETTING, "0") == "1" and bool(standing_notice(db))


def standing_notice(db: Database) -> str:
    """How the user's attendees are told they are recorded, in the user's words."""
    return (db.get_setting(NOTICE_SETTING, "") or "").strip()


def confirm_recording(parent: QWidget | None = None, detected: bool = False) -> bool:
    """Show the reminder. Recording starts only when it is acknowledged.

    `detected` is the offer made when a Teams meeting starts: same reminder,
    kept above the Teams window so it is seen.
    """
    global _offer
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(DETECTED_TITLE if detected else REMINDER_TITLE)
    box.setText(DETECTED_TEXT if detected else REMINDER_TEXT)
    box.setInformativeText(DETECTED_DETAIL if detected else REMINDER_DETAIL)
    start = box.addButton("I've told them. Start recording", QMessageBox.ButtonRole.AcceptRole)
    if detected:
        box.addButton("Don't record", QMessageBox.ButtonRole.RejectRole)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
    else:
        box.addButton(QMessageBox.StandardButton.Cancel)
    if detected:
        _offer = box
    try:
        box.exec()
    finally:
        if _offer is box:
            _offer = None
    return box.clickedButton() is start


def confirm_auto_record(parent: QWidget | None = None) -> bool:
    """Asked once, when automatic recording is switched on."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(AUTO_RECORD_CONFIRM_TITLE)
    box.setText(AUTO_RECORD_CONFIRM_TEXT)
    box.setInformativeText(AUTO_RECORD_CONFIRM_DETAIL)
    yes = box.addButton("They are told every time. Switch it on", QMessageBox.ButtonRole.AcceptRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is yes


def withdraw_offer() -> None:
    """Close the offer to record a Teams meeting without recording: that meeting has ended.

    A reminder the user asked for by pressing Record is left alone.
    """
    if _offer is not None:
        _offer.reject()


class RecordingNotice(QFrame):
    """A small note in the corner of the screen: recording has started, with Stop.

    It takes no click: it does not take the focus from Teams, and it goes away by itself.
    """

    def __init__(self, notice: str, detected: bool, on_stop: Callable[[], None]):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedWidth(340)

        heading = QLabel("Afterword is recording this meeting" if detected else "Afterword is recording")
        heading.setProperty("role", "strong")
        how = QLabel(f"Attendees are told: {notice}")
        how.setProperty("role", "small")
        how.setWordWrap(True)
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
        layout.addWidget(how)
        layout.addLayout(buttons)

        # A timer of its own, so it goes with the notice when the notice is closed sooner.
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


def show_recording_notice(notice: str, detected: bool, on_stop: Callable[[], None]) -> RecordingNotice:
    """Show the "recording" notice, replacing one already up."""
    global _notice
    hide_recording_notice()
    notice_box = _notice = RecordingNotice(notice, detected, on_stop)
    notice_box.show_in_corner()
    return notice_box


def hide_recording_notice() -> None:
    if _notice is not None:
        _notice.close()  # its closeEvent forgets it
