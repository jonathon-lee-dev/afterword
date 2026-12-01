"""The reminder shown every time before recording starts (F2).

The wording lives here and nowhere else, so Phase 2 can add the video wording (V7).
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QWidget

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

_offer: QMessageBox | None = None  # the open "a Teams meeting has started" reminder, if any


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


def withdraw_offer() -> None:
    """Close the offer to record a Teams meeting without recording: that meeting has ended.

    A reminder the user asked for by pressing Record is left alone.
    """
    if _offer is not None:
        _offer.reject()
