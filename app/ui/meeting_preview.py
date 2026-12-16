"""A meeting at a glance, beside the meetings list, as Outlook's reading pane shows a message.

This is a processed meeting's Summary tab: who spoke, and the AI service's summary split into
cards by its headings (Overview, Decisions, Action items...). The meeting's name and its tabs are
in the heading over it (meeting_header.py), which it shares with the transcript. With no summary
yet, Summarise asks for one, as the summary window does.

It looks like the People page: white cards with 12 pixel corners on the page's pale background.
The summary is the AI service's words, so it is shown only as text (summary_dialog.show_markdown):
nothing in it can be clicked or fetch a picture.
"""

import re
from pathlib import Path
from string import Template

from PySide6.QtCore import QMimeData, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPixmap, QTextDocument
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from app import ai, summary
from app.store.paths import TRANSCRIPT_JSON
from app.store.transcript import MeetingTranscript

from . import theme
from .ai_service import SUMMARY, AIService
from .people_view import Card
from .summary_dialog import PromptDialog, made_when, show_markdown
from .transcript_view import initials
from .widgets import FlowLayout, note

# Below this width the summary's cards are in one column; above it, two sit side by side.
TWO_COLUMNS_FROM = 640
# Shown side by side when both are there: short lists that read well next to each other.
SIDE_BY_SIDE = ("decisions", "action items")

_QSS = Template("""
QWidget#preview_page { background: $bg; }
QFrame#pcard { background: $panel; border: 1px solid $line; border-radius: 12px; }
QFrame#chip { background: $panel; border: 1px solid $line; border-radius: 14px; }
QLabel#section { color: $ink_2; }
""")


def split_sections(text: str) -> list[tuple[str, str]]:
    """The summary's sections in order, as (heading, the Markdown under it). Words before the first
    heading come first with an empty heading; a summary with no headings is one such section."""
    sections: list[tuple[str, str]] = []
    heading, lines = "", []
    for line in text.splitlines():
        found = re.match(r"^\s{0,3}#{1,4}\s+(.+?)\s*#*\s*$", line)
        if found:
            if heading or "\n".join(lines).strip():
                sections.append((heading, "\n".join(lines).strip()))
            heading, lines = found.group(1).strip().strip("*_").strip(), []
        else:
            lines.append(line)
    if heading or "\n".join(lines).strip():
        sections.append((heading, "\n".join(lines).strip()))
    return sections


def safe_html(markdown: str) -> str:
    """The Markdown as HTML with no links or pictures left in it, for a label to show."""
    document = QTextDocument()
    show_markdown(document, markdown)
    return document.toHtml()


def avatar(name: str, index: int, size: int = 22) -> QPixmap:
    """A round badge with a voice's initials, in the colour the transcript gives that voice."""
    scale = 3
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(theme.avatar_colour(index))
    painter.drawEllipse(QRectF(0, 0, size, size))
    font = QFont(painter.font())
    font.setPixelSize(round(size * 0.42))
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, initials(name))
    painter.end()
    return pixmap


def speakers(transcript: MeetingTranscript) -> tuple[list[str], int]:
    """The named voices in the order they were first heard, and how many were left unnamed."""
    names = transcript.names()
    order = []
    for turn in transcript.turns:
        if turn.get("speaker") not in order:
            order.append(turn.get("speaker"))
    for speaker in transcript.speakers:  # one with no lines left still counts
        if speaker["id"] not in order:
            order.append(speaker["id"])
    known = {s["id"]: bool(s.get("name")) for s in transcript.speakers}
    named = [names.get(sid, sid) for sid in order if known.get(sid)]
    return list(dict.fromkeys(named)), sum(1 for sid in order if sid in known and not known[sid])


def _discard(widget: QWidget) -> None:
    """Take a widget off the page at once, not only when Qt gets round to deleting it: until then
    it would still be drawn where it was, over the next meeting's cards."""
    widget.hide()
    widget.setParent(None)
    widget.deleteLater()


class _Chip(QFrame):
    """A voice's badge and name, as on the transcript's speakers."""

    def __init__(self, name: str, index: int):
        super().__init__()
        self.setObjectName("chip")
        badge = QLabel()
        badge.setPixmap(avatar(name, index))
        words = QLabel(name)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 10, 3)
        layout.setSpacing(6)
        layout.addWidget(badge)
        layout.addWidget(words)


class MeetingPreview(QWidget):
    """The reading pane. `try_again` asks the window to process the meeting again, after processing it
    again failed."""

    try_again = Signal(str)

    def __init__(self, db, service: AIService, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("preview_page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._db = db
        self._service = service
        self.folder: str | None = None
        self._transcript: MeetingTranscript | None = None
        self._cards: list[tuple[str, Card]] = []
        self._two_columns: bool | None = None
        self._cards_for: str | None = None  # the words the cards show (refresh)

        self.summarise_button = QPushButton("Summarise")
        self.summarise_button.setProperty("small", "true")
        self.summarise_button.clicked.connect(self.summarise)
        # What the summary window offers, here too: the summary copied, formatted, for an email or the
        # minutes, and the prompt the AI service is given.
        self.copy_button = QPushButton("Copy")
        self.copy_button.setProperty("small", "true")
        self.copy_button.setToolTip("Copy the summary, formatted, for an email or the minutes")
        self.copy_button.clicked.connect(self.copy)
        self.prompt_button = QPushButton("Edit prompt…")
        self.prompt_button.setProperty("small", "true")
        self.prompt_button.setToolTip("Change what the AI service is asked to write")
        self.prompt_button.clicked.connect(self.edit_prompt)

        # Processing it again failed: why, in the words kept with the meeting, and a way to try again.
        # The transcript from before is still there, so the rest of the page is as it was.
        self.failure = note("")
        theme.restyle(self.failure, role="warn")
        self.failure.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.try_again_button = QPushButton("Try again")
        self.try_again_button.setProperty("small", "true")
        self.try_again_button.clicked.connect(self._try_again)
        self._failure_box = QWidget()
        failure_row = QHBoxLayout(self._failure_box)
        failure_row.setContentsMargins(0, 0, 0, 0)
        failure_row.setSpacing(10)
        failure_row.addWidget(self.failure, 1)
        failure_row.addWidget(self.try_again_button, 0, Qt.AlignmentFlag.AlignTop)
        self._failure_box.hide()
        self._people_box = QWidget()
        self._people = FlowLayout(self._people_box, spacing=6)
        # Under the cards: where the summary stands (who wrote it and when, or why there is none), and
        # beside it Summarise, which asks for one, or a fresh one, Copy and Edit prompt.
        self.status = note("")
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        status_row.addWidget(self.status, 1)
        for button in (self.copy_button, self.prompt_button, self.summarise_button):
            status_row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        self._grid = QGridLayout()
        self._grid.setHorizontalSpacing(16)
        self._grid.setVerticalSpacing(16)
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(24, 18, 24, 24)
        column.setSpacing(14)
        column.addWidget(self._failure_box)
        column.addWidget(self._people_box)
        column.addLayout(self._grid)
        column.addLayout(status_row)
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(scroll, 1)

        service.started.connect(self._service_changed)
        service.finished.connect(self._service_changed)
        service.writing.connect(self._summary_grew)
        self.restyle()

    # Showing a meeting

    def show_meeting(self, folder: str, failure: str | None = None) -> None:
        """Show this meeting, and `failure`, why processing it again failed, if it did."""
        self.folder = str(folder)
        self.failure.setText(failure or "")
        self._failure_box.setVisible(bool(failure))
        self._transcript = MeetingTranscript(Path(folder)) if (Path(folder) / TRANSCRIPT_JSON).is_file() else None
        self._show_people()
        self.refresh()

    def flagged(self) -> int:
        """How many of the meeting's lines are flagged for checking, for the Transcript tab."""
        return len(self._transcript.flagged()) if self._transcript is not None else 0

    def _show_people(self) -> None:
        while self._people.count():
            item = self._people.takeAt(0)
            if item.widget():
                _discard(item.widget())
        self._people.invalidate()
        if self._transcript is None:
            self._people_box.hide()
            return
        named, unnamed = speakers(self._transcript)
        for index, name in enumerate(named):
            self._people.addWidget(_Chip(name, index))
        if unnamed:
            more = note(f"{'and ' if named else ''}{unnamed} voice{'' if unnamed == 1 else 's'} not named yet")
            more.setWordWrap(False)
            more.setMinimumHeight(30)  # the chips' height, so the words sit level with the names
            self._people.addWidget(more)
        self._people_box.setVisible(bool(named or unnamed))

    def refresh(self) -> None:
        """Show the saved summary as cards, and say where it stands."""
        saved = summary.saved(Path(self.folder)) if self.folder is not None else None
        busy = self.folder is not None and self._service.busy(SUMMARY, self.folder)
        draft = self._service.draft(self.folder) if busy else ""  # the summary being written, shown as it comes
        # The cards are made again only when their words change: making them is most of the wait for a
        # meeting's Summary tab, and going between its two tabs, or to a meeting with no summary either, keeps them.
        shown = None if self.folder is None else (draft or (saved.text if saved else ""))
        if shown is not None and shown == self._cards_for and self._cards:
            self._show_state(saved, busy, draft)
            return
        for _, card in self._cards:
            self._grid.removeWidget(card)
            _discard(card)
        self._cards = []
        self._cards_for = None
        if self.folder is None:
            return
        self._show_state(saved, busy, draft)
        self._cards_for = shown
        if draft or saved:
            for heading, markdown in split_sections(draft or saved.text):
                card = Card(heading)
                text = QLabel()
                text.setObjectName("section")
                text.setTextFormat(Qt.TextFormat.RichText)  # made safe by safe_html: no links or pictures
                text.setText(safe_html(markdown))
                text.setWordWrap(True)
                text.setOpenExternalLinks(False)
                text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                card.add(text)
                self._cards.append((heading.lower(), card))
        else:
            card = Card("Summary")
            card.add(note("No summary yet."))
            self._cards.append(("summary", card))
        self._two_columns = None
        self._lay_out_cards()

    def _show_state(self, saved, busy: bool, draft: str) -> None:
        """The buttons over the summary, and the line saying where it stands (refresh)."""
        ready = self._service.ready()
        error = self._service.errors.get((SUMMARY, self.folder))
        self.summarise_button.setText("Summarise again" if saved else "Summarise")
        self.summarise_button.setEnabled(ready and not busy and self._transcript is not None)
        self.summarise_button.setVisible(ready or saved is None)
        self.copy_button.setVisible(saved is not None and not draft)  # Copy takes the saved one, not the one on show
        self.prompt_button.setVisible(ready)
        if busy and self._service.waiting_behind(SUMMARY, self.folder):
            words, role = "Waiting for the AI service to finish another request…", "small"
        elif busy and draft:
            words, role = f"{self._service.model_name()} is writing the summary…", "small"
        elif busy:
            words, role = f"{self._service.model_name()} is writing the summary. A long meeting takes a minute or two.", "small"
        elif error:
            words, role = error, "warn"
        elif saved:
            words = f"Summary written by {ai.model_name(saved.model)} on {made_when(saved.made_at)}{summary.how_made(saved)}"
            role = "small"
            if self._transcript is not None and summary.is_stale(saved, summary.transcript_text(self._transcript)):
                words += " The transcript has changed since. Summarise again to include the changes."
                role = "warn"
        elif not ready:
            words, role = "Summaries are written by the AI service, which is off or not set up. Switch it on under Settings.", "small"
        elif summary.is_pending(Path(self.folder)):
            words, role = "Waiting to be summarised when the computer is online.", "small"
        else:
            words, role = f"Summarise sends the transcript's text to {self._service.company()}, and {self._service.model_name()} writes the summary.", "small"
        theme.restyle(self.status, role=role)
        self.status.setText(words)

    def _lay_out_cards(self) -> None:
        """Cards one under the other, except Decisions and Action items side by side when there is room."""
        two = self.width() >= TWO_COLUMNS_FROM
        if two == self._two_columns:
            return
        self._two_columns = two
        for _, card in self._cards:
            self._grid.removeWidget(card)
        row = column = 0
        pairable = two and all(any(name == wanted for name, _ in self._cards) for wanted in SIDE_BY_SIDE)
        for name, card in self._cards:
            if pairable and name in SIDE_BY_SIDE:
                self._grid.addWidget(card, row, column, Qt.AlignmentFlag.AlignTop)
                column += 1
                if column == 2:
                    row, column = row + 1, 0
                continue
            if column:  # a pair left half done
                row, column = row + 1, 0
            self._grid.addWidget(card, row, 0, 1, 2)
            row += 1
        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnStretch(1, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._lay_out_cards()

    # Acting

    def _try_again(self) -> None:
        if self.folder:
            self.try_again.emit(self.folder)

    def summarise(self) -> None:
        if self.folder and self._transcript is not None:
            self._service.request(SUMMARY, self.folder)
            self.refresh()

    def copy(self) -> None:
        """The summary on the clipboard: formatted for an email or a document, with plain text for
        anything that cannot take formatting. Shown only as text, as on the page (show_markdown)."""
        saved = summary.saved(Path(self.folder)) if self.folder else None
        if saved is None:
            return
        document = QTextDocument()
        show_markdown(document, saved.text)
        data = QMimeData()
        data.setHtml(document.toHtml())
        data.setText(document.toPlainText())
        QGuiApplication.clipboard().setMimeData(data)
        theme.restyle(self.status, role="ok")
        self.status.setText("Copied the summary to the clipboard.")

    def edit_prompt(self) -> None:
        dialog = PromptDialog(self._db, self)
        if dialog.exec():
            self.refresh()
        dialog.deleteLater()  # one is made each time: none is kept with the page

    def _service_changed(self, kind: str, folder: str, *_) -> None:
        if folder == self.folder and kind == SUMMARY:
            self.refresh()

    def _summary_grew(self, folder: str) -> None:
        if folder == self.folder:
            self.refresh()

    def restyle(self) -> None:
        """Redraw what takes its colours from the look: called when the look is switched."""
        self.setStyleSheet(_QSS.substitute(theme.tokens()))
        self._cards_for = None  # made again in the new look's colours
        if self.folder is not None:
            self._show_people()
            self.refresh()
