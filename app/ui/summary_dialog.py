"""A meeting's summary by Claude, with Summarise again, Edit prompt and Copy (app/summary.py).

The prompt editor is here too: Settings shows the same one.
"""

from datetime import datetime
from html import escape

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app import ai, summary
from app.store.transcript import MeetingTranscript

from .ai_service import SUMMARY, AIService
from .widgets import FlowLayout, fit_to_screen, note


def show_markdown(document: QTextDocument, text: str) -> None:
    """Show the AI service's answer as formatted text, but only as text.

    What the service writes can be steered by what was said in the meeting or put in an invite's subject,
    so its HTML is shown as it is, never followed, and links and pictures are taken out: nothing in a
    summary can be clicked, fetch a picture from somewhere, or travel on in a copy pasted into an email.
    A link keeps its words; a picture is dropped.
    """
    features = QTextDocument.MarkdownFeature
    document.setMarkdown(text, features.MarkdownDialectGitHub | features.MarkdownNoHTML)
    found = []
    block = document.begin()
    while block.isValid():
        pieces = block.begin()
        while not pieces.atEnd():
            fragment = pieces.fragment()
            look = fragment.charFormat()
            if look.isImageFormat() or look.isAnchor():
                found.append((fragment.position(), fragment.length(), look.isImageFormat()))
            pieces += 1
        block = block.next()
    cursor = QTextCursor(document)
    for position, length, picture in reversed(found):  # from the end, so earlier positions stay put
        cursor.setPosition(position)
        cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
        if picture:
            cursor.removeSelectedText()
        else:
            look = cursor.charFormat()
            look.setAnchor(False)
            look.setAnchorHref("")
            look.setFontUnderline(False)
            look.clearForeground()
            cursor.setCharFormat(look)


def made_when(made_at: str) -> str:
    try:
        return datetime.fromisoformat(made_at).strftime("%a %d %b %Y at %H:%M")
    except (TypeError, ValueError):
        return made_at or "an earlier date"


class PromptEditor(QWidget):
    """The instructions sent to Claude after the transcript, with Reset to default."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.edit = QPlainTextEdit(text)
        self.edit.setAccessibleName("Summary prompt")
        self.edit.setTabChangesFocus(True)
        self.edit.setMinimumHeight(200)
        self.reset = QPushButton("Reset to default")
        self.reset.setToolTip("Put back the prompt Afterword comes with")
        self.reset.clicked.connect(self.reset_to_default)
        self._state = note("")
        self.edit.textChanged.connect(self._update)
        row = FlowLayout()
        row.addWidget(self.reset)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.edit)
        layout.addLayout(row)
        layout.addWidget(self._state)
        self._update()

    def text(self) -> str:
        return self.edit.toPlainText()

    def reset_to_default(self) -> None:
        self.edit.setPlainText(summary.DEFAULT_PROMPT)

    def is_default(self) -> bool:
        return self.text().strip() in ("", summary.DEFAULT_PROMPT.strip())

    def _update(self) -> None:
        default = self.is_default()
        self.reset.setEnabled(not default)
        self._state.setText(
            "This is the default prompt."
            if default
            else "This is your own prompt. Reset to default puts back the one Afterword comes with."
        )


class PromptDialog(QDialog):
    """Edit the prompt from the summary itself, then summarise again."""

    def __init__(self, db, parent: QWidget | None = None):
        super().__init__(parent)
        self._db = db
        self.setWindowTitle("Summary prompt")
        self.setMinimumSize(420, 380)
        fit_to_screen(self, 640, 560)
        heading = QLabel("Summary prompt")
        heading.setProperty("role", "title")
        self.editor = PromptEditor(summary.prompt(db))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("kind", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(heading)
        layout.addWidget(note("The AI reads the transcript, then these instructions. Used for every summary from now on."))
        layout.addWidget(self.editor, 1)
        layout.addWidget(buttons)

    def accept(self) -> None:
        summary.set_prompt(self._db, self.editor.text())
        super().accept()


class SummaryDialog(QDialog):
    def __init__(self, transcript: MeetingTranscript, db, service: AIService, title: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._transcript = transcript
        self._folder = str(transcript.folder)
        self._db = db
        self._service = service
        self.setObjectName("meetingsummary")
        self.setWindowTitle("Meeting summary")
        self.setMinimumSize(420, 360)
        fit_to_screen(self, 720, 620)

        heading = QLabel("Meeting summary")
        heading.setProperty("role", "title")
        meeting = QLabel(title)
        meeting.setProperty("role", "muted")
        meeting.setVisible(bool(title))
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.view = QTextBrowser()
        self.view.setAccessibleName("Summary")
        self.view.setOpenExternalLinks(False)
        self.view.setOpenLinks(False)  # show_markdown() leaves none, and none should be followed if one slipped through
        self.view.document().setDocumentMargin(12)

        body = QVBoxLayout()
        body.setContentsMargins(20, 16, 20, 12)
        body.setSpacing(8)
        top = FlowLayout()
        top.addWidget(heading)
        top.addWidget(meeting)
        body.addLayout(top)
        body.addWidget(self.status)
        body.addWidget(self.view, 1)

        self.buttons: dict[str, QPushButton] = {}
        actions = (
            ("summarise", "Summarise", self.summarise, "primary"),
            ("prompt", "Edit prompt…", self.edit_prompt, None),
            ("copy", "Copy", self.copy, None),
        )
        tools = FlowLayout()
        for key, label, action, kind in actions:
            button = QPushButton(label)
            if kind:
                button.setProperty("kind", kind)
            button.clicked.connect(lambda _=False, run=action: run())
            self.buttons[key] = button
            tools.addWidget(button)
        tools.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        self.buttons["close"] = close
        tools.addWidget(close)
        foot = QFrame()
        foot.setObjectName("footer")
        foot.setLayout(tools)
        tools.setContentsMargins(20, 12, 20, 12)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(body, 1)
        layout.addWidget(foot)

        service.started.connect(self._changed)
        service.finished.connect(self._changed)
        service.writing.connect(self._grew)
        self.show_state()

    def _say(self, text: str, role: str = "small") -> None:
        self.status.setProperty("role", role)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(text)

    def _changed(self, kind: str, folder: str, *_) -> None:
        if folder == self._folder:  # a word check matters too: its suggestions are mentioned here
            self.show_state()

    def _grew(self, folder: str) -> None:
        if folder == self._folder:
            self.show_state()

    def show_state(self) -> None:
        """Show the saved summary, or the one being written as it comes, and say where things stand."""
        saved = summary.saved(self._transcript.folder)
        ready = self._service.ready()
        busy = self._service.busy(SUMMARY, self._folder)
        error = self._service.errors.get((SUMMARY, self._folder))
        draft = self._service.draft(self._folder) if busy else ""
        scrolled = self.view.verticalScrollBar().value()  # kept while the summary being written grows
        if draft or saved:
            show_markdown(self.view.document(), draft or saved.text)
            if draft:
                self.view.verticalScrollBar().setValue(scrolled)
        else:
            self.view.setHtml(f"<p style='color: gray'>{escape('No summary yet.')}</p>")
        self.buttons["summarise"].setText("Summarise again" if saved else "Summarise")
        self.buttons["summarise"].setEnabled(ready and not busy)
        self.buttons["copy"].setEnabled(saved is not None and not draft)  # Copy takes what is on show

        if not ready:
            self._say("The AI service is off or not set up. Switch it on, and choose a service and add its key, under Settings.", "warn")
        elif busy and self._service.waiting_behind(SUMMARY, self._folder):
            self._say("Waiting for the AI service to finish another request…")
        elif busy and draft:
            self._say(f"{self._service.model_name()} is writing the summary…")
        elif busy:
            self._say(f"{self._service.model_name()} is writing the summary. A long meeting takes a minute or two.")
        elif error:
            self._say(error, "warn")
        elif saved:
            text = f"Written by {ai.model_name(saved.model)} on {made_when(saved.made_at)}"
            text += ", with your own prompt." if saved.own_prompt else "."
            if summary.is_stale(saved, summary.transcript_text(self._transcript)):
                self._say(f"{text} The transcript has changed since. Summarise again to include the changes.", "warn")
            elif self._transcript.has_word_suggestions():
                self._say(
                    f"{text} Suggested word corrections are waiting on the transcript. Accept or keep them, "
                    "then Summarise again to include them.", "warn",
                )
            else:
                self._say(f"{text} Check it against the transcript before you send it on.")
        elif summary.is_pending(self._transcript.folder):
            self._say("Waiting to be summarised when the computer is online.")
        else:
            self._say(f"Summarise sends the transcript's text to {self._service.company()}, and {self._service.model_name()} writes the summary.")

    def summarise(self) -> None:
        self._service.request(SUMMARY, self._folder)
        self.show_state()

    def edit_prompt(self) -> None:
        if PromptDialog(self._db, self).exec():
            self.show_state()

    def copy(self) -> None:
        """Formatted for an email or a document, with plain text for anything that cannot take formatting."""
        data = QMimeData()
        data.setHtml(self.view.toHtml())
        data.setText(self.view.toPlainText())
        QGuiApplication.clipboard().setMimeData(data)
        self._say("Copied the summary to the clipboard.", "ok")

    def done(self, result: int) -> None:
        self._service.started.disconnect(self._changed)
        self._service.finished.disconnect(self._changed)
        self._service.writing.disconnect(self._grew)
        super().done(result)
