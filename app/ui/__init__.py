"""The app's windows.

Text in labels and message boxes is shown as it is, never read as HTML. Qt's default is to guess: text
that looks like HTML is drawn as HTML, and much of what the windows show comes from outside the app
(a calendar invite's subject, names from Teams, the AI service's answers and error messages). Drawn as
HTML, an invite subject could pull in a picture from a network share, which makes Windows offer the
user's sign-in to that share. So every QLabel and QMessageBox starts as plain text here, before any
window is made; the few that show HTML on purpose (the export dialog's "Show in folder" link) set rich
text themselves, and escape what they put in it.

Tooltips cannot be told, so text from outside the app goes through plain_tip() first.

QMessageBox's and QInputDialog's static functions show the app's own boxes (message_box.py), drawn like
the People page's cards, with the same arguments and answers as Qt's.
"""

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog, QLabel, QMessageBox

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


def _message(kind: str, default_buttons: QMessageBox.StandardButton):
    """QMessageBox's static functions (question, warning...) as the app's own boxes (message_box.py), in plain text."""

    def show(parent, title, text, buttons=default_buttons, defaultButton=QMessageBox.StandardButton.NoButton):
        from .message_box import show_message  # here, not above: it needs this package loaded first

        return show_message(parent, title, text, buttons, defaultButton, kind=kind)

    return staticmethod(show)


def _input(name: str):
    """One of QInputDialog's static functions (getText...) as the app's own box (message_box.py)."""

    def show(*args, **kwargs):
        from . import message_box

        return getattr(message_box, name)(*args, **kwargs)

    return staticmethod(show)


def plain_tip(text: str) -> str:
    """A tooltip that shows `text` as it is: escaped, with its line breaks kept."""
    return f"<p style='white-space: pre-wrap'>{escape(text, quote=False)}</p>" if text else ""


_plain_by_default(QLabel)
_plain_by_default(QMessageBox)
_Button = QMessageBox.StandardButton
QMessageBox.information = _message("information", _Button.Ok)
QMessageBox.warning = _message("warning", _Button.Ok)
QMessageBox.critical = _message("critical", _Button.Ok)
QMessageBox.question = _message("question", _Button.Yes | _Button.No)
QInputDialog.getText = _input("get_text")
QInputDialog.getMultiLineText = _input("get_multiline_text")
QInputDialog.getItem = _input("get_item")
