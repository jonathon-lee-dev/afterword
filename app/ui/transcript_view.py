"""The transcript, its review tools and the naming panel (plan.md sections 3.3, 8 and 9)."""

from html import escape
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAbstractTextDocumentLayout, QColor, QDesktopServices, QPalette, QTextDocument
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.export.txt import hhmmss
from app.pipeline.flags import CROSSTALK, LOW_CONFIDENCE, SPEAKER_DOUBT
from app.store.db import Database
from app.store.transcript import MeetingTranscript

TIME, SPEAKER, TEXT, CHECK = range(4)
NEW_SPEAKER = "New speaker…"

_DOUBT_COLOUR = QColor(214, 69, 65)
_CROSSTALK_COLOUR = QColor(230, 145, 56)
_WORD_COLOUR = QColor(241, 196, 15)


def _tint(base: QColor, accent: QColor, share: float) -> QColor:
    """Mix a little of `accent` into the window's own background, so it works in light and dark themes."""
    mix = lambda a, b: round(a + (b - a) * share)  # noqa: E731
    return QColor(mix(base.red(), accent.red()), mix(base.green(), accent.green()), mix(base.blue(), accent.blue()))


def turn_html(turn: dict, low_confidence_below: float, highlight: str) -> str:
    """A line's words, with the ones the speech engine was unsure of highlighted."""
    if LOW_CONFIDENCE not in turn.get("flags", []):
        return escape(turn["text"])
    parts = []
    for word in turn["words"]:
        text = escape(word["w"])
        doubtful = word.get("conf") is not None and word["conf"] < low_confidence_below
        parts.append(f'<span style="background-color:{highlight}">{text}</span>' if doubtful else text)
    return " ".join(parts)


def check_text(turn: dict, names: dict[str, str]) -> str:
    """What the reviewer should look at in a line, in words (colour alone is not enough)."""
    notes = []
    flags = turn.get("flags", [])
    if SPEAKER_DOUBT in flags:
        suggested = names.get(turn.get("suggested_speaker"))
        notes.append(f"Sounds like {suggested}?" if suggested else "Speaker unsure")
    if CROSSTALK in flags:
        notes.append("Talked over")
    if LOW_CONFIDENCE in flags:
        notes.append("Unsure words")
    return "\n".join(notes)


def words_before(text: str, position: int) -> int:
    """How many whole words come before the word the cursor is in or in front of."""
    position = max(0, min(position, len(text)))
    while position > 0 and not text[position - 1].isspace():
        position -= 1
    return len(text[:position].split())


class _SplitDialog(QDialog):
    """Asks where a line shared by two people should be cut."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Split line")
        self.resize(560, 220)
        self._text = QPlainTextEdit(text)
        # Not editable, but the cursor can still be placed.
        self._text.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Split here")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Click on the first word the second person says, then choose Split here."))
        layout.addWidget(self._text)
        layout.addWidget(buttons)

    def word_count(self) -> int:
        return words_before(self._text.toPlainText(), self._text.textCursor().position())


class _HtmlDelegate(QStyledItemDelegate):
    """Draws the text column as wrapped rich text."""

    def _document(self, option: QStyleOptionViewItem, index, width: int) -> QTextDocument:
        document = QTextDocument()
        document.setDefaultFont(option.font)
        document.setDocumentMargin(4)
        document.setHtml(index.data(Qt.ItemDataRole.UserRole) or "")
        document.setTextWidth(max(width, 50))
        return document

    def paint(self, painter, option, index) -> None:
        options = QStyleOptionViewItem(option)
        self.initStyleOption(options, index)
        options.text = ""
        style = options.widget.style() if options.widget else None
        if style:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, options, painter, options.widget)
        document = self._document(options, index, options.rect.width())
        # Take the text colour from the theme, so the words stay readable in dark mode.
        selected = bool(options.state & QStyle.StateFlag.State_Selected)
        role = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette.setColor(QPalette.ColorRole.Text, options.palette.color(role))
        painter.save()
        painter.translate(options.rect.topLeft())
        painter.setClipRect(0, 0, options.rect.width(), options.rect.height())
        document.documentLayout().draw(painter, context)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        width = self.parent().columnWidth(index.column())
        document = self._document(option, index, width)
        return QSize(width, int(document.size().height()))


class ClipPlayer:
    """Plays one stretch of a track: a line, or a speaker's naming clip."""

    def __init__(self, parent: QWidget):
        self._player = QMediaPlayer(parent)
        self._output = QAudioOutput(parent)
        self._player.setAudioOutput(self._output)
        self._player.mediaStatusChanged.connect(self._status_changed)
        self._pending: tuple[int, int] | None = None
        self._stop_at: int | None = None
        self._timer = QTimer(parent)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._watch)

    def play(self, path: Path, start: float, end: float) -> None:
        span = (int(start * 1000), int(end * 1000))
        url = QUrl.fromLocalFile(str(path))
        if self._player.source() != url:
            self._pending = span  # seek once the file has loaded
            self._player.setSource(url)
        else:
            self._begin(span)

    def stop(self) -> None:
        self._timer.stop()
        self._stop_at = self._pending = None
        self._player.pause()

    def _status_changed(self, status) -> None:
        loaded = (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia)
        if self._pending and status in loaded:
            span, self._pending = self._pending, None
            self._begin(span)

    def _begin(self, span: tuple[int, int]) -> None:
        self._player.setPosition(span[0])
        self._stop_at = span[1]
        self._player.play()
        self._timer.start()

    def _watch(self) -> None:
        if self._stop_at is not None and self._player.position() >= self._stop_at:
            self.stop()


class TranscriptView(QWidget):
    reprocess_requested = Signal(str)  # meeting folder

    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self._db = db
        self._transcript: MeetingTranscript | None = None
        self._meeting_id: int | None = None
        self._player = ClipPlayer(self)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Time", "Speaker", "What was said", "Check"])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setWordWrap(True)
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(TIME, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(SPEAKER, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(TEXT, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(CHECK, QHeaderView.ResizeMode.ResizeToContents)
        header.sectionResized.connect(lambda *_: self._table.resizeRowsToContents())
        self._table.setItemDelegateForColumn(TEXT, _HtmlDelegate(self._table))
        self._table.cellDoubleClicked.connect(self._double_clicked)
        self._table.itemSelectionChanged.connect(self._update_buttons)

        self._buttons: dict[str, QPushButton] = {}
        line_tools = (
            ("play", "Play line", self.play_line),
            ("stop", "Stop", self._player.stop),
            ("edit", "Edit text", self.edit_text),
            ("speaker", "Change speaker", self.change_speaker),
            ("split", "Split line", self.split_line),
            ("delete", "Delete line", self.delete_line),
            ("export", "Export Word and text", self.export),
        )
        flag_tools = (
            ("next", "Next flagged", self.next_flagged),
            ("accept", "Accept suggestion", self.accept_suggestion),
            ("keep", "Speaker is right", self.keep_speaker),
            ("accept_all", "Accept all suggestions", self.accept_all_suggestions),
            ("again", "Process again", self.process_again),
        )
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        for tools in (line_tools, flag_tools):
            toolbar = QHBoxLayout()
            for key, label, action in tools:
                button = QPushButton(label)
                button.clicked.connect(lambda _=False, run=action: run())
                self._buttons[key] = button
                if key == "export":
                    toolbar.addStretch()
                toolbar.addWidget(button)
            if tools is flag_tools:
                toolbar.addStretch()
            left_layout.addLayout(toolbar)
        self._summary = QLabel()
        self._summary.setWordWrap(True)
        left_layout.addWidget(self._table)
        left_layout.addWidget(self._summary)

        self._naming = QVBoxLayout()
        naming_box = QGroupBox("Who is who")
        naming_box.setLayout(self._naming)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(naming_box)
        scroll.setMinimumWidth(300)

        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(scroll)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(splitter)

    # Loading and drawing

    @property
    def transcript(self) -> MeetingTranscript | None:
        return self._transcript

    def open(self, folder: str, meeting_id: int | None = None) -> None:
        self._player.stop()
        self._transcript = MeetingTranscript(Path(folder))
        self._meeting_id = meeting_id
        self.refresh()

    def refresh(self) -> None:
        transcript = self._transcript
        row = self.current_row()
        names = transcript.names()
        base = self.palette().base().color()
        highlight = _tint(base, _WORD_COLOUR, 0.55).name()
        threshold = transcript.low_confidence_below()

        self._table.setRowCount(len(transcript.turns))
        for i, turn in enumerate(transcript.turns):
            flags = turn.get("flags", [])
            cells = [hhmmss(turn["start"]), names[turn["speaker"]], "", check_text(turn, names)]
            colour = None
            if SPEAKER_DOUBT in flags:
                colour = _tint(base, _DOUBT_COLOUR, 0.22)
            elif CROSSTALK in flags:
                colour = _tint(base, _CROSSTALK_COLOUR, 0.22)
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                if column == TEXT:
                    item.setData(Qt.ItemDataRole.UserRole, turn_html(turn, threshold, highlight))
                    item.setToolTip("Double-click to edit")
                if colour:
                    item.setBackground(colour)
                self._table.setItem(i, column, item)
        self._table.resizeRowsToContents()
        if 0 <= row < self._table.rowCount():
            self._table.selectRow(row)

        flagged = len(transcript.flagged())
        self._summary.setText(
            f"{len(transcript.turns)} lines, {flagged} flagged for checking. "
            "Double-click a line's time to hear it, its speaker to change it, or its text to edit it."
        )
        self._draw_naming(names)
        self._update_buttons()

    def _draw_naming(self, names: dict[str, str]) -> None:
        while self._naming.count():
            item = self._naming.takeAt(0)
            widget = item.widget()
            if widget:
                widget.setParent(None)  # gone from the panel now, not at the next idle moment
                widget.deleteLater()
        transcript = self._transcript
        choices = list(dict.fromkeys([*transcript.meeting.get("attendee_names", []), *(p.name for p in self._db.people())]))
        spoken = {turn["speaker"] for turn in transcript.turns}
        for speaker in transcript.speakers:
            if speaker["id"] not in spoken:
                continue
            row = QWidget()
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 8)
            label = names[speaker["id"]]
            if speaker.get("name") and speaker.get("auto_named"):
                label += "  (named automatically)"
            title = QLabel(label)
            title.setStyleSheet("font-weight: bold")
            layout.addWidget(title)
            if "same-person" in speaker.get("flags", []):
                warning = QLabel("Another voice in this meeting matched the same person. Check both.")
                warning.setWordWrap(True)
                layout.addWidget(warning)

            name_box = QComboBox()
            name_box.setEditable(True)
            name_box.addItems(choices)
            name_box.setCurrentText(speaker.get("name") or "")
            name_box.lineEdit().setPlaceholderText("Type a name or pick one")
            play = QPushButton("Play clip")
            play.clicked.connect(lambda _=False, s=speaker: self.play_clip(s["id"]))
            save = QPushButton("Confirm" if speaker.get("auto_named") and speaker.get("name") else "Save name")
            save.clicked.connect(lambda _=False, s=speaker, box=name_box: self.name_speaker(s["id"], box.currentText()))
            layout.addWidget(name_box)
            controls = QHBoxLayout()
            controls.addWidget(play)
            controls.addWidget(save)
            controls.addStretch()
            layout.addLayout(controls)
            self._naming.addWidget(row)
        self._naming.addStretch()

    def _update_buttons(self) -> None:
        transcript, row = self._transcript, self.current_row()
        has_row = transcript is not None and 0 <= row < len(transcript.turns)
        for key in ("play", "edit", "speaker", "delete"):
            self._buttons[key].setEnabled(has_row)
        self._buttons["again"].setEnabled(transcript is not None)
        self._buttons["split"].setEnabled(has_row and len(transcript.turns[row]["words"]) > 1)
        doubted = has_row and SPEAKER_DOUBT in transcript.turns[row].get("flags", [])
        self._buttons["accept"].setEnabled(bool(doubted and transcript.turns[row].get("suggested_speaker")))
        self._buttons["keep"].setEnabled(bool(doubted))
        any_suggestion = transcript is not None and any(t.get("suggested_speaker") for t in transcript.turns)
        self._buttons["accept_all"].setEnabled(any_suggestion)
        self._buttons["next"].setEnabled(transcript is not None and bool(transcript.flagged()))

    def current_row(self) -> int:
        return self._table.currentRow()

    def select_row(self, row: int) -> None:
        self._table.selectRow(row)
        self._table.scrollToItem(self._table.item(row, TEXT))

    def _double_clicked(self, row: int, column: int) -> None:
        self._table.selectRow(row)
        if column == TIME:
            self.play_line()
        elif column == SPEAKER:
            self.change_speaker()
        elif column == TEXT:
            self.edit_text()

    # Review tools

    def play_line(self) -> None:
        turn = self._transcript.turns[self.current_row()]
        self._player.play(self._transcript.track_file(turn["track"]), turn["start"], turn["end"])

    def play_clip(self, speaker_id: str) -> None:
        speaker = self._transcript.speaker(speaker_id)
        clip = speaker["clip"]
        self._player.play(self._transcript.track_file(speaker["track"]), clip["start"], clip["end"])

    def edit_text(self) -> None:
        row = self.current_row()
        turn = self._transcript.turns[row]
        text, ok = QInputDialog.getMultiLineText(self, "Edit line", "What was said:", turn["text"])
        if ok:
            self._transcript.set_text(row, text)
            self.refresh()

    def change_speaker(self) -> None:
        row = self.current_row()
        turn = self._transcript.turns[row]
        names = self._transcript.names()
        # Only voices from the same track: a remote voice cannot be on the room microphone.
        ids = [s["id"] for s in self._transcript.speakers if s["track"] == turn["track"]]
        labels = [names[i] for i in ids] + [NEW_SPEAKER]
        current = ids.index(turn["speaker"]) if turn["speaker"] in ids else 0
        choice, ok = QInputDialog.getItem(self, "Change speaker", "Who said this line?", labels, current, False)
        if not ok:
            return
        if choice == NEW_SPEAKER:
            self._transcript.add_speaker(row)
        else:
            self._transcript.set_speaker(row, ids[labels.index(choice)])
        self.refresh()

    def split_line(self) -> None:
        row = self.current_row()
        dialog = _SplitDialog(self._transcript.turns[row]["text"], self)
        if dialog.exec() and self._transcript.split(row, dialog.word_count()):
            self.refresh()
            self.select_row(row + 1)  # the second half: usually the one whose speaker needs changing

    def delete_line(self) -> None:
        row = self.current_row()
        self._player.stop()
        self._transcript.delete(row)
        self.refresh()
        if self._transcript.turns:
            self.select_row(min(row, len(self._transcript.turns) - 1))

    def process_again(self) -> None:
        self._player.stop()
        self.reprocess_requested.emit(str(self._transcript.folder))

    def next_flagged(self) -> None:
        flagged = self._transcript.flagged()
        if not flagged:
            return
        row = self.current_row()
        self.select_row(next((i for i in flagged if i > row), flagged[0]))

    def accept_suggestion(self) -> None:
        if self._transcript.accept_suggestion(self.current_row()):
            self.refresh()

    def keep_speaker(self) -> None:
        self._transcript.keep_speaker(self.current_row())
        self.refresh()

    def accept_all_suggestions(self) -> None:
        if self._transcript.accept_all_suggestions():
            self.refresh()

    def name_speaker(self, speaker_id: str, name: str) -> None:
        self._transcript.name_speaker(speaker_id, name, self._db, self._meeting_id)
        self.refresh()

    def export(self, reveal: bool = True) -> None:
        text, _ = self._transcript.export()
        self._summary.setText(f"Exported to {text.parent}")
        if reveal:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(text.parent)))
