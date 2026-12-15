"""The app's windows.

Text in labels and message boxes is shown as it is, never read as HTML. Qt's default is to guess: text
that looks like HTML is drawn as HTML, and much of what the windows show comes from outside the app
(a calendar invite's subject, names from Teams, the AI service's answers and error messages). Drawn as
HTML, an invite subject could pull in a picture from a network share, which makes Windows offer the
user's sign-in to that share. So every QLabel and QMessageBox starts as plain text here, before any
window is made; the few that show HTML on purpose (the export dialog's "Show in folder" link) set rich
text themselves, and escape what they put in it.

Tooltips cannot be told, so text from outside the app goes through plain_tip() first.
"""

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMessageBox

_PLAIN = Qt.TextFormat.PlainText


def _plain_by_default(cls) -> None:
    original = cls.__init__
    if getattr(original, "_plain_by_default", False):
        return

    def __init__(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.setTextFormat(_PLAIN)

    __init__._plain_by_default = True
    cls.__init__ = __init__


def _message(icon: QMessageBox.Icon, default_buttons: QMessageBox.StandardButton):
    """QMessageBox's static functions (question, warning...) as plain text."""

    def show(parent, title, text, buttons=default_buttons, defaultButton=QMessageBox.StandardButton.NoButton):
        box = QMessageBox(icon, title, text, buttons, parent)
        box.setTextFormat(_PLAIN)
        if defaultButton != QMessageBox.StandardButton.NoButton:
            box.setDefaultButton(defaultButton)
        box.exec()
        answer = box.standardButton(box.clickedButton()) if box.clickedButton() else QMessageBox.StandardButton.NoButton
        box.deleteLater()  # one is made for each message: none is kept with the window it belongs to
        return answer

    return staticmethod(show)


def plain_tip(text: str) -> str:
    """A tooltip that shows `text` as it is: escaped, with its line breaks kept."""
    return f"<p style='white-space: pre-wrap'>{escape(text, quote=False)}</p>" if text else ""


_plain_by_default(QLabel)
_plain_by_default(QMessageBox)
_Button = QMessageBox.StandardButton
QMessageBox.information = _message(QMessageBox.Icon.Information, _Button.Ok)
QMessageBox.warning = _message(QMessageBox.Icon.Warning, _Button.Ok)
QMessageBox.critical = _message(QMessageBox.Icon.Critical, _Button.Ok)
QMessageBox.question = _message(QMessageBox.Icon.Question, _Button.Yes | _Button.No)
