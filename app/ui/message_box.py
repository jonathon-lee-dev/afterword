"""The app's own message boxes and input boxes, drawn like the People page's cards: a round badge in the
colour of what the box is about, a short heading, the words under it, and the buttons on a band at the
bottom.

QMessageBox's and QInputDialog's static functions (question, warning, getText...) are pointed here in
app/ui/__init__.py, so every call keeps its arguments and its answer, and a test can still stand in for
one by name. What the buttons say comes from the box's title (ASKS): "Delete person" asks with a red
Delete person button and Cancel, not Yes and No.

Every word is shown as plain text: names, subjects and error messages come from outside the app.
"""

import re
from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme

Button = QMessageBox.StandardButton
WIDTH = 440
HEADING_MOST = 90  # a first sentence longer than this stays in the words; the title is the heading instead

# Each kind of box: the badge's fill and the colour of its drawing, as named in theme.THEMES.
TONES = {
    "danger": ("doubt_bg", "doubt_ink"),  # deletes something
    "error": ("doubt_bg", "doubt_ink"),  # crashed, or cannot start
    "warn": ("cross_bg", "cross_ink"),  # could not do what was asked
    "ask": ("accent_soft", "accent_ink"),
    "info": ("info_bg", "info_ink"),
    "ok": ("ok_bg", "ok_ink"),  # done
}


@dataclass(frozen=True)
class Ask:
    """What a question's buttons say. `yes` answers Yes, `no` answers No; red when it deletes something."""

    yes: str
    no: str = "Cancel"
    danger: bool = False
    icon: str = "question"


# By the box's title, as the code asks them. A title not here asks with Yes and No.
ASKS = {
    "Delete voiceprint": Ask("Delete voiceprint", danger=True, icon="mic"),
    "Delete voiceprints": Ask("Delete all", danger=True, icon="mic"),
    "Delete person": Ask("Delete person", danger=True, icon="trash"),
    "Remove key": Ask("Remove key", danger=True, icon="key"),
    "Keeping recordings": Ask("Delete recordings", "Keep them", danger=True, icon="trash"),
    "Edit line": Ask("Delete line", "Keep the line", danger=True, icon="pencil"),
    "Stop processing": Ask("Stop processing", "Keep going", icon="stop"),
    "Recording in progress": Ask("Stop and quit", "Keep recording", icon="mic"),
    "Processing in progress": Ask("Quit", "Keep Afterword open"),
    "Sign out": Ask("Sign out", icon="user"),
    "Share meetings": Ask("Share meetings", icon="share"),
    "Share people and voices": Ask("Share", icon="share"),
    "Same person?": Ask("Same person", "Not the same", icon="user"),
}
# What a note's Open button says, by title, for a note that offers a way to act on it: the caller asks
# with QMessageBox.StandardButton.Open among the buttons, and does it when Open is the answer.
ACTIONS = {
    "Check words": "Open Settings",
    "Processing failed": "Open meeting",
    "Could not delete the meeting": "Show folder",
    "Update did not work": "Open log",
    "Afterword": "Open log",  # something went wrong (app/main.py)
}
# Notes that say something is done, by title: green, with a tick.
DONE = {"Afterword updated"}
# The drawing on a note's badge, by title, where a plainer one than the kind's own says more.
ICONS = {
    "Still recording": "mic", "Cannot record": "mic", "A meeting is being recorded": "mic",
    "Update": "update", "Update did not work": "update", "Afterword updated": "done",
    "Check words": "sparkle", "AI service": "sparkle", "Processing server": "server",
    "Correction": "pencil", "Not saved": "pencil", "Email": "user", "Email already used": "user",
    "Name already used": "user", "Your name": "user", "Could not delete the meeting": "trash",
}


def split_message(title: str, text: str) -> tuple[str, str, str]:
    """A box's words as (heading, words under it, a quieter note at the end).

    A question's heading is the sentence that asks it; anything else's is its first sentence, when that
    is short. Otherwise the title is the heading and every word stays below it. Later paragraphs are the note.
    """
    paragraphs = [part.strip() for part in text.split("\n\n")]
    first, note = paragraphs[0], "\n\n".join(part for part in paragraphs[1:] if part)
    asked = first.find("?")
    if asked != -1:
        start = max(first.rfind(". ", 0, asked), first.rfind("! ", 0, asked))
        start = start + 2 if start != -1 else 0
        heading = first[start:asked + 1]
        if len(heading) <= 2 * HEADING_MOST:
            return heading, f"{first[:start].strip()} {first[asked + 1:].strip()}".strip(), note
        return title, first, note
    end = re.search(r"(?<=[.!])\s+", first)
    sentence = first[:end.start()] if end else first
    if "\n" not in sentence and len(sentence) <= HEADING_MOST:
        return sentence.removesuffix("."), first[end.end():] if end else "", note
    return title, first, note


class Badge(QWidget):
    """A round badge with a line drawing, in the colours of one kind of box (TONES)."""

    def __init__(self, icon: str, tone: str, size: int = 36, parent: QWidget | None = None):
        super().__init__(parent)
        self._icon, self._tone = icon, tone if tone in TONES else "ask"
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event) -> None:
        fill, ink = TONES[self._tone]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.colour(fill))
        painter.drawEllipse(QRectF(self.rect()))
        side = round(self.width() / 2)
        picture = theme.icon(self._icon, ink, size=side).pixmap(QSize(side, side))
        painter.drawPixmap((self.width() - side) // 2, (self.height() - side) // 2, picture)
        painter.end()


class Initials(QWidget):
    """A person's round badge with their initials, as on the People page; a + for a new one."""

    def __init__(self, name: str, index: int, size: int = 24, parent: QWidget | None = None):
        super().__init__(parent)
        words = [word for word in re.split(r"\s+", name) if word[:1].isalnum()]
        self._letters = "".join(word[0] for word in words[:2]).upper() or "+"
        self._index = index
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.colour("faint") if self._letters == "+" else theme.avatar_colour(self._index))
        painter.drawEllipse(QRectF(self.rect()))
        font = QFont(self.font())
        font.setPixelSize(max(9, round(self.height() * 0.42)))
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(Qt.GlobalColor.white)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._letters)
        painter.end()


def _label(text: str, name: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class MessageBox(QDialog):
    """A box with a badge, a heading, words, any extra controls, and buttons on a band at the bottom.

    It answers as QMessageBox does: exec(), then clickedButton(), and standardButton() for the answer.
    """

    def __init__(self, parent: QWidget | None, title: str, heading: str, body: str = "", note: str = "", *,
                 tone: str = "info", icon: str = "info"):
        super().__init__(parent)
        self.setObjectName("message")
        self.setWindowTitle(title)
        self._text = "\n\n".join(part for part in (heading, body, note) if part)
        self._buttons: dict[QPushButton, Button] = {}
        self._by_standard: dict[Button, QPushButton] = {}
        self._clicked: QPushButton | None = None
        self._escape: QPushButton | None = None

        self.heading = _label(heading, "message_heading")
        self.heading.setAccessibleName(heading)
        self._column = QVBoxLayout()
        self._column.setSpacing(8)
        self._column.addWidget(self.heading)
        if body:
            self._column.addWidget(_label(body, "message_body"))
        self._note = _label(note, "message_note") if note else None
        if self._note is not None:
            self._column.addWidget(self._note)

        top = QHBoxLayout()
        top.setContentsMargins(20, 18, 20, 18)
        top.setSpacing(14)
        top.addWidget(Badge(icon, tone), 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(self._column, 1)

        self._footer = QFrame()
        self._footer.setObjectName("message_footer")
        self._row = QHBoxLayout(self._footer)
        self._row.setContentsMargins(16, 12, 16, 12)
        self._row.setSpacing(8)
        self._row.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addLayout(top, 1)
        outer.addWidget(self._footer)

    # Building

    def add_widget(self, widget: QWidget) -> None:
        """A control under the words, above the note."""
        self._column.insertWidget(self._column.count() - (1 if self._note is not None else 0), widget)

    def add_button(self, text: str, answer: Button, kind: str = "plain", *, left: bool = False) -> QPushButton:
        """`kind`: primary (blue), destructive (red) or plain. A `left` button sits apart, at the band's left."""
        button = QPushButton(text)
        button.setProperty("kind", kind)
        button.setAutoDefault(False)
        button.clicked.connect(self._chose)
        self._buttons[button] = answer
        self._by_standard[answer] = button
        if left:
            self._row.insertWidget(0, button)
        else:
            self._row.addWidget(button)
        return button

    def set_default(self, button: QPushButton) -> None:
        """The button Enter presses, which also has the focus to start with."""
        button.setDefault(True)
        button.setFocus()

    def set_escape(self, button: QPushButton) -> None:
        """The button Esc and the title bar's close button stand for."""
        self._escape = button

    # Answering, as QMessageBox does

    def _chose(self) -> None:
        self._clicked = self.sender()
        answer = self._buttons.get(self._clicked)
        self.done(0 if answer in (Button.No, Button.Cancel) else 1)

    def reject(self) -> None:
        if self._escape is not None and self._clicked is None:
            self._clicked = self._escape
        super().reject()

    def clickedButton(self) -> QPushButton | None:
        return self._clicked

    def button(self, which: Button) -> QPushButton | None:
        return self._by_standard.get(which)

    def standardButton(self, button: QPushButton | None) -> Button:
        return self._buttons.get(button, Button.NoButton)

    def answer(self) -> Button:
        return self.standardButton(self._clicked)

    def text(self) -> str:
        return self._text

    def textFormat(self) -> Qt.TextFormat:
        return Qt.TextFormat.PlainText

    def exec(self) -> int:
        self.setFixedWidth(WIDTH)
        # Qt sizes a dialog for its narrowest width, where the words wrap tall; open it just tall enough.
        self.resize(WIDTH, self.layout().totalHeightForWidth(WIDTH))
        return super().exec()


def show_message(parent, title: str, text: str, buttons=Button.Ok, default=Button.NoButton, *, kind: str) -> Button:
    """QMessageBox.information, warning, critical or question (`kind`), in the app's look."""
    ask = ASKS.get(title) if kind == "question" else None
    heading, body, note = split_message(title, text)
    if kind == "question":
        tone, icon = ("danger" if ask and ask.danger else "ask"), (ask.icon if ask else "question")
    elif title in DONE:
        tone, icon = "ok", "done"
    else:
        tone = {"information": "info", "warning": "warn", "critical": "error"}[kind]
        icon = ICONS.get(title, {"information": "info", "warning": "alert", "critical": "alert"}[kind])
    box = MessageBox(parent, title, heading, body, note, tone=tone, icon=icon)
    words = {Button.Ok: "OK", Button.Cancel: "Cancel", Button.Yes: ask.yes if ask else "Yes", Button.No: ask.no if ask else "No"}
    made = {}
    if buttons & Button.Open:  # a way to act on what the box says, apart on the left (ACTIONS)
        made[Button.Open] = box.add_button(ACTIONS.get(title, "Open"), Button.Open, left=True)
    if buttons & Button.Cancel and buttons & (Button.Yes | Button.No):
        made[Button.Cancel] = box.add_button("Cancel", Button.Cancel, left=True)
    for which in (Button.Yes, Button.Ok, Button.No, Button.Cancel):
        if buttons & which and which not in made:
            kind_of = "plain"
            if which in (Button.Yes, Button.Ok):
                kind_of = "destructive" if tone == "danger" else "primary"
            made[which] = box.add_button(words[which], which, kind_of)
    first = made.get(Button.Yes) or made.get(Button.Ok) or next(b for w, b in made.items() if w != Button.Open)
    box.set_default(made.get(default, first))
    box.set_escape(made.get(Button.Cancel) or made.get(Button.No) or made.get(Button.Ok) or first)
    try:
        box.exec()
        return box.answer()
    finally:
        box.deleteLater()  # one is made for each message: none is kept with the window it belongs to


# Input boxes, in place of QInputDialog's

_OK_WORDS = {"Add person": "Add person", "Welcome to Afterword": "Continue", "Edit line": "Save", "Change speaker": "Change speaker"}


def _field_label(text: str) -> QLabel:
    label = QLabel(text.rstrip().removesuffix(":"))
    label.setObjectName("message_field")
    label.setWordWrap(True)
    return label


def _input_box(parent, title: str, question: str = "", *, icon: str = "pencil") -> tuple[MessageBox, QPushButton]:
    """A box headed by `question`, or else by its title, with OK (named for what it does) and Cancel."""
    box = MessageBox(parent, title, question.strip() or title, tone="ask", icon=icon)
    go = box.add_button(_OK_WORDS.get(title, "OK"), Button.Ok, "primary")
    cancel = box.add_button("Cancel", Button.Cancel)
    go.setDefault(True)
    box.set_escape(cancel)
    return box, go


def get_text(parent, title: str, label: str, echo=QLineEdit.EchoMode.Normal, text: str = "", *_, **__) -> tuple[str, bool]:
    """QInputDialog.getText: one line of text, and whether OK was pressed."""
    box, _go = _input_box(parent, title, icon="user")
    box.add_widget(_field_label(label))
    field = QLineEdit(text)
    field.setEchoMode(echo)
    field.setAccessibleName(label.rstrip(": "))
    box.add_widget(field)
    field.setFocus()
    field.selectAll()
    try:
        accepted = box.exec() == 1
        return field.text(), accepted
    finally:
        box.deleteLater()


def get_multiline_text(parent, title: str, label: str, text: str = "", *_, **__) -> tuple[str, bool]:
    """QInputDialog.getMultiLineText: several lines of text, and whether OK was pressed. Enter makes a new line."""
    box, go = _input_box(parent, title)
    go.setDefault(False)
    box.add_widget(_field_label(label))
    field = QPlainTextEdit(text)
    field.setAccessibleName(label.rstrip(": "))
    field.setTabChangesFocus(True)
    field.setFixedHeight(120)  # about five lines; a longer one scrolls
    box.add_widget(field)
    field.setFocus()
    try:
        accepted = box.exec() == 1
        return field.toPlainText(), accepted
    finally:
        box.deleteLater()


def get_item(parent, title: str, label: str, items, current: int = 0, editable: bool = False, *_, **__) -> tuple[str, bool]:
    """QInputDialog.getItem: one of `items`, picked from a list with each name's badge, and whether OK was pressed."""
    items = list(items)
    asks = label.rstrip().endswith("?")
    box, _go = _input_box(parent, title, label if asks else "", icon="user")
    if not asks and label:
        box.add_widget(_label(label, "message_body"))
    choices = QListWidget()
    choices.setObjectName("message_choices")
    choices.setAccessibleName(label or title)
    choices.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    choices.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    for index, name in enumerate(items):
        item = QListWidgetItem(choices)
        row = QWidget()
        row.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(10)
        new = name.startswith("New ")
        layout.addWidget(Initials("" if new else name, index))
        words = QLabel(name)
        words.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(words, 1)
        item.setSizeHint(QSize(0, 40))
        item.setData(Qt.ItemDataRole.AccessibleTextRole, name)
        choices.setItemWidget(item, row)
    rows = min(len(items), 6)
    choices.setFixedHeight(rows * 44)
    if items:
        choices.setCurrentRow(current if 0 <= current < len(items) else 0)
    choices.itemDoubleClicked.connect(lambda _item: box.done(1))
    box.add_widget(choices)
    choices.setFocus()
    try:
        accepted = box.exec() == 1 and choices.currentRow() >= 0
        return (items[choices.currentRow()] if accepted else ""), accepted
    finally:
        box.deleteLater()
