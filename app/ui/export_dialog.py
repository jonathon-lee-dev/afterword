"""The transcript as text to copy, with Save as text file and Save as Word file (F9)."""

from datetime import datetime
from html import escape
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.store.db import Database
from app.store.paths import meeting_folder_time
from app.store.transcript import MeetingTranscript

from .widgets import FlowLayout, fit_to_screen

# Where the last file was saved, so the next save starts there.
FOLDER_SETTING = "export_folder"

FORMATS = {
    "text": (".txt", "Save as text file", "Text file (*.txt)"),
    "word": (".docx", "Save as Word file", "Word document (*.docx)"),
}


def file_stem(transcript: MeetingTranscript) -> str:
    """A file name for the transcript that says which meeting it is: "Transcript 2026-12-01 0930"."""
    started = None
    try:
        started = datetime.fromisoformat(transcript.meeting.get("started_at"))
    except (TypeError, ValueError):
        try:
            started = meeting_folder_time(transcript.folder.name)
        except ValueError:
            pass
    return f"Transcript {started:%Y-%m-%d %H%M}" if started else f"Transcript {transcript.folder.name}"


class CopyBox(QPlainTextEdit):
    """The transcript's text. A click copies all of it; dragging over part of it selects just that, for Ctrl+C."""

    copied = Signal()

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setReadOnly(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to copy the whole transcript. Drag over part of it to select just that.")
        self.setAccessibleName("Transcript text")

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and not self.textCursor().hasSelection():
            self.copy_all()

    def copy_all(self) -> None:
        QGuiApplication.clipboard().setText(self.toPlainText())
        self.selectAll()  # shows what went to the clipboard
        self.copied.emit()


class ExportDialog(QDialog):
    def __init__(self, transcript: MeetingTranscript, db: Database, title: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._transcript = transcript
        self._db = db
        self.setObjectName("export")
        self.setWindowTitle("Copy or export the transcript")
        self.setMinimumSize(420, 360)
        fit_to_screen(self, 720, 560)

        heading = QLabel("Copy or export the transcript")
        heading.setProperty("role", "title")
        meeting = QLabel(title)
        meeting.setProperty("role", "muted")
        meeting.setVisible(bool(title))
        hint = QLabel("Click the text to copy all of it, then paste it into an email or the minutes.")
        hint.setProperty("role", "small")
        hint.setWordWrap(True)

        self.box = CopyBox(transcript.text())
        self.box.copied.connect(lambda: self._say("Copied the whole transcript to the clipboard.", "ok"))
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.linkActivated.connect(lambda link: QDesktopServices.openUrl(QUrl(link)))
        self.status.hide()

        body = QVBoxLayout()
        body.setContentsMargins(20, 16, 20, 12)
        body.setSpacing(8)
        top = FlowLayout()
        top.addWidget(heading)
        top.addWidget(meeting)
        body.addLayout(top)
        body.addWidget(hint)
        body.addWidget(self.box, 1)
        body.addWidget(self.status)

        self.buttons: dict[str, QPushButton] = {}
        actions = (
            ("copy", "Copy all", self.box.copy_all, "primary"),
            ("text", "Save as text file…", lambda: self.save("text"), None),
            ("word", "Save as Word file…", lambda: self.save("word"), None),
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
        self.buttons["copy"].setFocus()

    def _say(self, html: str, role: str) -> None:
        self.status.setProperty("role", role)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(html)
        self.status.show()

    def _start_folder(self) -> Path:
        saved = self._db.get_setting(FOLDER_SETTING)
        if saved and Path(saved).is_dir():
            return Path(saved)
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        return Path(documents) if documents else Path.home()

    def choose_file(self, kind: str) -> str:
        """Ask where to save. An empty answer means the user cancelled."""
        suffix, caption, pattern = FORMATS[kind]
        start = self._start_folder() / (file_stem(self._transcript) + suffix)
        path, _ = QFileDialog.getSaveFileName(self, caption, str(start), pattern)
        return path

    def save(self, kind: str) -> Path | None:
        chosen = self.choose_file(kind)
        if not chosen:
            return None
        suffix = FORMATS[kind][0]
        path = Path(chosen)
        if path.suffix.lower() != suffix:
            path = path.with_name(path.name + suffix)
        try:
            self._transcript.save_as(path)
        except OSError as error:
            if isinstance(error, PermissionError):
                reason = "it may be open in another program, such as Word. Close it there and try again."
            else:
                reason = f"{error.strerror or error}."
            self._say(escape(f"Could not save {path.name}: {reason}"), "warn")
            return None
        self._db.set_setting(FOLDER_SETTING, str(path.parent))
        folder = QUrl.fromLocalFile(str(path.parent)).toString()
        self._say(f"Saved {escape(path.name)} in {escape(str(path.parent))}. <a href=\"{escape(folder)}\">Show in folder</a>", "ok")
        return path
