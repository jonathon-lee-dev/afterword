"""The reminder shown every time before recording starts (F2).

The wording lives here and nowhere else, so Phase 2 can add the video wording (V7).
"""

from PySide6.QtWidgets import QMessageBox, QWidget

REMINDER_TITLE = "Before you record"
REMINDER_TEXT = "Tell everyone in the meeting that it is being recorded, including anyone joining remotely."
REMINDER_DETAIL = (
    "The recording, the transcript and the voiceprints stay on this laptop. "
    "Nothing joins the call and nothing is uploaded."
)


def confirm_recording(parent: QWidget | None = None) -> bool:
    """Show the reminder. Recording starts only when it is acknowledged."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(REMINDER_TITLE)
    box.setText(REMINDER_TEXT)
    box.setInformativeText(REMINDER_DETAIL)
    start = box.addButton("I've told them. Start recording", QMessageBox.ButtonRole.AcceptRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is start
