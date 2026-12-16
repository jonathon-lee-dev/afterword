"""Split a transcript line in two, where a second voice starts in it or one sentence runs into the next.

The person clicks in the line where the second part starts; a word clicked inside goes to the second part.
"""

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from .message_box import Badge

_WORD = re.compile(r"\S+")


def words_before(text: str, position: int) -> int:
    """How many whole words of `text` end at or before `position`: where the line splits for a cursor there."""
    return sum(1 for word in _WORD.finditer(text) if word.end() <= position)


class SplitDialog(QDialog):
    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("split")
        self.setWindowTitle("Split line")
        self.setMinimumWidth(420)
        self._text = " ".join(text.split())  # the line's words, one space apart, as the split counts them
        self._words = [word.start() for word in _WORD.finditer(self._text)]

        heading = QLabel("Split this line in two")
        heading.setObjectName("message_heading")
        how = QLabel("Click where the second part starts. A word you click inside goes to the second part. "
                     "Both parts keep the speaker; change either one afterwards.")
        how.setWordWrap(True)
        self.line = QPlainTextEdit(self._text)
        self.line.setAccessibleName("The line to split")
        self.line.setReadOnly(True)
        # Read-only, yet the cursor shows and moves with the mouse and the arrow keys.
        self.line.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.line.setMaximumHeight(110)
        self.line.cursorPositionChanged.connect(self._moved)
        self.first, self.second = QLabel(), QLabel()
        for part in (self.first, self.second):
            part.setTextFormat(Qt.TextFormat.PlainText)  # what was said, never read as rich text
            part.setWordWrap(True)
            part.setProperty("role", "small")
        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.split_button = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.split_button.setText("Split line")
        self.split_button.setProperty("kind", "primary")
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(heading)
        layout.addWidget(how)
        layout.addWidget(self.line)
        layout.addWidget(self.first)
        layout.addWidget(self.second)
        top = QHBoxLayout()  # the badge beside the words, and the buttons on a band, as in every other box
        top.setContentsMargins(20, 18, 20, 18)
        top.setSpacing(14)
        top.addWidget(Badge("split", "ask"), 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(layout, 1)
        foot = QFrame()
        foot.setObjectName("footer")
        foot_layout = QHBoxLayout(foot)
        foot_layout.setContentsMargins(20, 12, 20, 12)
        foot_layout.addWidget(self._buttons)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addLayout(top, 1)
        outer.addWidget(foot)

        # Start half-way through, at the start of a word, so the preview shows what a split looks like.
        self.place_before(len(self._words) // 2)
        self.line.setFocus()

    @property
    def at(self) -> int:
        """The number of words that stay in the first part."""
        return words_before(self._text, self.line.textCursor().position())

    def place_before(self, word: int) -> None:
        """Put the cursor at the start of word number `word`, counted from 0."""
        cursor = self.line.textCursor()
        cursor.setPosition(self._words[word] if 0 <= word < len(self._words) else len(self._text))
        cursor.clearSelection()
        self.line.setTextCursor(cursor)
        self._moved()

    def _moved(self) -> None:
        at, words = self.at, self._text.split()
        can_split = 0 < at < len(words)
        self.split_button.setEnabled(can_split)
        if can_split:
            self.first.setText(f"First part: {' '.join(words[:at])}")
            self.second.setText(f"Second part: {' '.join(words[at:])}")
        else:
            self.first.setText("Put the cursor between two words.")
            self.second.setText("")
        self.second.setVisible(can_split)

    def keyPressEvent(self, event) -> None:
        # Enter splits, as the button does, rather than doing nothing in the read-only line.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.split_button.isEnabled():
            self.accept()
            return
        super().keyPressEvent(event)

