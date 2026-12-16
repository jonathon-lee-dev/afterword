"""A meeting at a glance, beside the meetings list, as Outlook's reading pane shows a message.

This is a processed meeting's Summary tab: the AI service's summary split into cards by its
headings (Overview, Decisions, Action items...), each with a small icon. The meeting's name, who
spoke and its tabs are in the heading over it (meeting_header.py), which it shares with the
transcript; this page's toolbar (Copy, Edit prompt, Summarise) sits at the right of those tabs.
With no summary yet, Summarise asks for one, as the summary window does.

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
from .widgets import note

# Below this width the summary's cards are in one column; above it, two sit side by side.
TWO_COLUMNS_FROM = 640
# Pairs shown side by side when both are there: short lists that read well next to each other.
SIDE_BY_SIDE = (("decisions", "action items"), ("agreed", "to follow up"))

_QSS = Template("""
QWidget#preview_page { background: $bg; }
QFrame#pcard { background: $panel; border: 1px solid $line; border-radius: 12px; }
QLabel#section { color: $ink_2; }
QLabel#section_icon { background: $accent_soft; border-radius: 8px; }
QLabel#section_icon[tone="warn"] { background: $unsure_bg; }
""")

# A section's icon, by words in its heading, from every layout's headings (app/summary.py), and the
# colours it is drawn in. The first that fits is taken; anything else is something said.
_SECTION_ICONS = (
    (("agreed", "decision", "motion"), "tick", "ok_ink", "accent"),
    (("action",), "user", "accent_ink", "accent"),
    (("follow up", "question", "held over"), "flag", "unsure_ink", "warn"),
    (("overview", "meeting", "summary"), "sparkle", "accent_ink", "accent"),
)


def section_icon(heading: str) -> tuple[str, str, str]:
    """The icon for a summary section's heading, its colour, and the tone of the tile under it."""
    words = heading.lower()
    for keys, icon, colour, tone in _SECTION_ICONS:
        if any(key in words for key in keys):
            return icon, colour, tone
    return "said", "accent_ink", "accent"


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


def _with_icon(card: Card, heading: str) -> None:
    """Put the section's icon on a small tile before the card's title, as the mock-up's cards have."""
    icon, colour, tone = section_icon(heading)
    tile = QLabel()
    tile.setObjectName("section_icon")
    tile.setProperty("tone", tone)
    tile.setFixedSize(30, 30)
    tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
    tile.setPixmap(theme.icon(icon, colour).pixmap(16, 16))
    layout = card.layout()
    layout.removeWidget(card.title)
    row = QHBoxLayout()
    row.setSpacing(10)
    row.addWidget(tile)
    row.addWidget(card.title, 1)
    layout.insertLayout(0, row)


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
        # The three as a toolbar, which the window puts at the right of the meeting's tabs (meeting_header.py),
        # shown with the Summary tab, as Word or Loop put a page's commands over it.
        self.tools = QFrame()
        self.tools.setObjectName("summary_tools")
        tools = QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 0, 6)
        tools.setSpacing(2)
        tools.addStretch(1)
        for button in (self.copy_button, self.prompt_button, self.summarise_button):
            tools.addWidget(button)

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
        # Under the cards: where the summary stands (who wrote it and when, or why there is none).
        self.status = note("")
        self._grid = QGridLayout()
        self._grid.setHorizontalSpacing(16)
        self._grid.setVerticalSpacing(16)
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(12, 12, 12, 24)  # level with the heading's card over it (meeting_header.py)
        column.setSpacing(14)
        column.addWidget(self._failure_box)
        column.addLayout(self._grid)
        column.addWidget(self.status)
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
        self.refresh()

    def flagged(self) -> int:
        """How many of the meeting's lines are flagged for checking, for the Transcript tab."""
        return len(self._transcript.flagged()) if self._transcript is not None else 0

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
                if heading:
                    _with_icon(card, heading)
                self._cards.append((heading.lower(), card))
        else:
            card = Card("Summary")
            card.add(note("No summary yet."))
            _with_icon(card, "Summary")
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
        """Cards one under the other, except the pairs in SIDE_BY_SIDE (Decisions and Action items, Agreed and
        To follow up) side by side when there is room and both are there, on the row of the first of them."""
        two = self.width() >= TWO_COLUMNS_FROM
        if two == self._two_columns:
            return
        self._two_columns = two
        for _, card in self._cards:
            self._grid.removeWidget(card)
        by_name: dict[str, Card] = {}
        for name, card in self._cards:
            by_name.setdefault(name, card)
        mates: dict[str, str] = {}
        if two:
            for first, second in SIDE_BY_SIDE:
                if first in by_name and second in by_name:
                    mates[first], mates[second] = second, first
        placed: set[int] = set()
        row = 0
        for name, card in self._cards:
            if id(card) in placed:
                continue
            mate = by_name.get(mates.get(name, ""))
            if mate is not None and mate is not card and id(mate) not in placed:
                self._grid.addWidget(card, row, 0)  # both as tall as the taller, as the mock-up's are
                self._grid.addWidget(mate, row, 1)
                placed.add(id(mate))
            else:
                self._grid.addWidget(card, row, 0, 1, 2)
            placed.add(id(card))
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
            self.refresh()
