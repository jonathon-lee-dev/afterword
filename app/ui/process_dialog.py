"""Asked before a meeting is processed, the first time or again: what happens, and roughly how long it takes."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from .message_box import Badge
from .processing import estimate_text, recording_seconds

_WIDTH = 460


def length_text(seconds: float) -> str:
    """A recording's length in words: "28 minutes", "1 hour 5 minutes"."""
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under a minute"
    if minutes < 60:
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    hours, rest = divmod(minutes, 60)
    text = f"{hours} hour{'' if hours == 1 else 's'}"
    return text + (f" {rest} minute{'' if rest == 1 else 's'}" if rest else "")


def timing_text(seconds: float | None, busy: bool) -> str:
    """The estimate as the dialog gives it, with a word on the queue when another meeting is being processed."""
    if seconds:
        text = f"The recording is {length_text(seconds)} long, so processing takes {estimate_text(seconds)}."
    else:
        text = f"Processing takes {estimate_text(seconds)}."
    text += " You can keep working meanwhile: the transcript opens when it is ready."
    if busy:
        text += " Another meeting is being processed now, so this one starts once that is done."
    return text


class ProcessDialog(QDialog):
    """Process (or process again) and Cancel. Processing again also asks how many people spoke."""

    def __init__(
        self,
        folder: str | Path,
        *,
        again: bool = False,
        busy: bool = False,
        count_prompt: tuple[str, str] | None = None,
        count: int | None = None,
        server: bool = False,
        parent: QWidget | None = None,
    ):
        """`server`: Settings send meetings to the processing server (remote.use_server), so it is done there."""
        super().__init__(parent)
        self.setObjectName("process")
        self.setWindowTitle("Process again" if again else "Process this meeting")
        self.setMinimumWidth(320)

        heading = QLabel("Process this meeting again?" if again else "Process this meeting?")
        heading.setObjectName("message_heading")
        heading.setWordWrap(True)
        if again:
            what = (
                "Processing again replaces this transcript, including your corrections and the names you gave. "
                "The recording is kept."
            )
        elif server:
            what = (
                "This recording has no transcript yet. Processing turns it into one, on your organisation's "
                "processing server. The recording stays on this laptop too."
            )
        else:
            what = "This recording has no transcript yet. Processing turns it into one, on this laptop."
        self.explanation = self._words(what)
        self.timing = self._words(timing_text(recording_seconds(folder), busy))
        self.timing.setProperty("role", "strong")

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(heading)
        layout.addWidget(self.explanation)
        layout.addWidget(self.timing)

        self.count: QLineEdit | None = None
        if count_prompt is not None:
            question, note = count_prompt
            self.count = QLineEdit(str(count or ""))
            self.count.setAccessibleName(question)
            self.count.setMaximumWidth(120)
            asked = QLabel(question)
            asked.setProperty("role", "field")
            asked.setBuddy(self.count)
            hint = self._words(" ".join(note.split()))  # the prompt's own line breaks are for a narrower box
            hint.setProperty("role", "small")
            field = QVBoxLayout()  # the question, its box and its note kept together
            field.setSpacing(6)
            field.addWidget(asked)
            field.addWidget(self.count)
            field.addWidget(hint)
            layout.addSpacing(4)
            layout.addLayout(field)
        layout.addStretch(1)  # any spare height goes below the words, not between them

        buttons = QDialogButtonBox()
        go = buttons.addButton("Process again" if again else "Process", QDialogButtonBox.ButtonRole.AcceptRole)
        go.setProperty("kind", "primary")
        go.setDefault(True)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        foot = QFrame()
        foot.setObjectName("footer")
        foot_layout = QHBoxLayout(foot)
        foot_layout.setContentsMargins(20, 12, 20, 12)
        foot_layout.addWidget(buttons)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        top = QHBoxLayout()  # the badge beside the words, as in every other box (message_box.py)
        top.setContentsMargins(20, 18, 20, 18)
        top.setSpacing(14)
        top.addWidget(Badge("question", "ask"), 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(layout, 1)
        outer.addLayout(top)
        outer.addWidget(foot)
        (self.count or go).setFocus()
        # Qt sizes a dialog for its narrowest width, where the words wrap tall; open it just tall enough for this one.
        self.resize(_WIDTH, outer.totalHeightForWidth(_WIDTH))

    @staticmethod
    def _words(text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        return label

    def count_text(self) -> str:
        return self.count.text() if self.count is not None else ""


def ask_to_process(parent: QWidget | None, folder: str | Path, **options) -> tuple[bool, str]:
    """Show the dialog. Returns (process it, what was typed for the number of people, if that was asked)."""
    dialog = ProcessDialog(folder, parent=parent, **options)
    try:
        return dialog.exec() == QDialog.DialogCode.Accepted, dialog.count_text()
    finally:
        dialog.deleteLater()  # one is made for each question: none is kept with the window
