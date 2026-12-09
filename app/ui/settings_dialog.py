"""Settings: the owner's name, Teams meeting detection, the vocabulary list, saved voices, the naming
thresholds, and checking for a newer version."""

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import __version__, updates
from app.capture import teams
from app.pipeline.voiceprints import MATCH_MARGIN, MATCH_THRESHOLD
from app.store.db import Database

from . import theme
from .widgets import FlowLayout


class _UpdateCheckWorker(QThread):
    """Asks GitHub off the window's thread, so the window stays responsive while it waits."""

    done = Signal(object)  # an UpdateCheck, or an UpdateCheckError

    def run(self) -> None:
        try:
            self.done.emit(updates.check())
        except updates.UpdateCheckError as error:
            self.done.emit(error)


def update_message(result) -> str:
    """What the check found, in words for the user."""
    if isinstance(result, updates.UpdateCheckError):
        return str(result)
    if result.newer_available:
        return f"Afterword {result.latest} is available. Download it, then follow the steps on its page to update."
    if result.latest is None:
        return "No version of Afterword has been published yet."
    return "This is the latest version."


class SettingsDialog(QDialog):
    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self._db = db
        self.setWindowTitle("Settings")
        self.setObjectName("settings")
        self.resize(620, 700)

        # Laid out like the main window's side panels: a small heading over a card for each group of settings.
        owner = db.owner()
        self._owner = QLineEdit(owner.name if owner else "")
        owner_section = self._section(
            "Your name",
            self._owner,
            self._note("In an online meeting, everything on the microphone is labelled with this name."),
        )

        # Teams meetings (the app can only notice them on Windows)
        detect_text = "When a Teams meeting starts, offer to record it, and stop recording when it ends"
        self._detect = QCheckBox()
        self._detect.setAccessibleName(detect_text)
        self._detect.setChecked(db.get_setting(teams.DETECT_SETTING, "1") == "1")
        # The words are a label of their own so that they wrap in a narrow window; clicking them ticks the box.
        detect_label = QLabel(detect_text)
        detect_label.setWordWrap(True)
        detect_label.mousePressEvent = lambda event: self._detect.toggle()
        detect_row = QHBoxLayout()
        detect_row.setSpacing(10)
        detect_row.addWidget(self._detect, 0, Qt.AlignmentFlag.AlignTop)
        detect_row.addWidget(detect_label, 1)
        detect_section = self._section(
            "Teams meetings",
            detect_row,
            self._note("Nothing is recorded until you confirm that everyone has been told. The app has to be open."),
        )
        detect_section.setVisible(teams.available())

        # Vocabulary
        self._vocabulary = QTableWidget(0, 2)
        self._vocabulary.setHorizontalHeaderLabels(["The app writes", "Always write"])  # sentence case, as the transcript's
        header = self._vocabulary.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setHighlightSections(False)
        self._vocabulary.verticalHeader().setVisible(False)
        self._vocabulary.verticalHeader().setDefaultSectionSize(34)
        self._vocabulary.setShowGrid(False)
        self._vocabulary.setMinimumHeight(150)
        self._vocabulary.setMaximumHeight(240)
        for wrong, right in db.vocabulary():
            self._add_vocabulary_row(wrong, right)
        add = QPushButton("Add")
        add.clicked.connect(lambda: self._add_vocabulary_row("", ""))
        remove = QPushButton("Remove selected")
        remove.clicked.connect(lambda: self._vocabulary.removeRow(self._vocabulary.currentRow()))
        vocabulary_buttons = FlowLayout()
        vocabulary_buttons.addWidget(add)
        vocabulary_buttons.addWidget(remove)
        vocabulary_section = self._section(
            "Vocabulary",
            self._note("Names, project names and acronyms the app gets wrong. Applied to the next meeting you process."),
            self._vocabulary,
            vocabulary_buttons,
        )

        # Saved voices
        self._people = QListWidget()
        self._people.setMinimumHeight(110)
        self._people.setMaximumHeight(170)
        self._fill_people()
        forget = QPushButton("Delete this person's voiceprints")
        forget.setProperty("kind", "danger")
        forget.clicked.connect(self._forget)
        forget_row = FlowLayout()
        forget_row.addWidget(forget)
        voices_section = self._section(
            "Saved voices",
            self._note("Voiceprints let the app name these people in later meetings. They are stored on this laptop only."),
            self._people,
            forget_row,
        )

        # Thresholds
        self._threshold = self._spin(float(db.get_setting("match_threshold", MATCH_THRESHOLD)))
        self._margin = self._spin(float(db.get_setting("match_margin", MATCH_MARGIN)))
        naming_form = QFormLayout()
        naming_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        naming_form.setHorizontalSpacing(16)
        naming_form.setVerticalSpacing(10)
        naming_form.addRow("Name a voice automatically when its match is at least", self._threshold)
        naming_form.addRow("and ahead of the next person by", self._margin)
        naming_section = self._section("Automatic naming", naming_form)

        # Updates: only when asked, as the app otherwise never goes online
        self._update_worker: _UpdateCheckWorker | None = None
        self._update_page = updates.RELEASES_PAGE
        self._check_updates = QPushButton("Check for updates")
        self._check_updates.clicked.connect(self._start_update_check)
        self._open_download = QPushButton("Open download page")
        self._open_download.setProperty("kind", "primary")
        self._open_download.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self._update_page)))
        self._open_download.hide()
        self._update_result = QLabel()
        self._update_result.setWordWrap(True)
        self._update_result.hide()
        update_buttons = FlowLayout()
        update_buttons.addWidget(self._check_updates)
        update_buttons.addWidget(self._open_download)
        updates_section = self._section(
            "Updates",
            QLabel(f"This is Afterword {__version__}."),
            update_buttons,
            self._update_result,
            self._note("Checking asks GitHub for the latest version number. Nothing about you or your meetings is sent."),
        )

        title = QLabel("Settings")
        title.setProperty("role", "title")
        top = QFrame()
        top.setObjectName("bar")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(20, 12, 20, 12)
        top_layout.addWidget(title)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("kind", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        foot = QFrame()
        foot.setObjectName("footer")
        foot_layout = QHBoxLayout(foot)
        foot_layout.setContentsMargins(20, 12, 20, 12)
        foot_layout.addWidget(buttons)

        # The settings scroll when the screen is too short to show them all; Save and Cancel stay in view.
        inside = QWidget()
        content = QVBoxLayout(inside)
        content.setContentsMargins(20, 16, 20, 16)
        content.setSpacing(18)
        for section in (owner_section, detect_section, vocabulary_section, voices_section, naming_section, updates_section):
            content.addWidget(section)
        content.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(top)
        layout.addWidget(scroll, 1)
        layout.addWidget(foot)

        self.setMinimumSize(340, 360)
        screen = QGuiApplication.primaryScreen()
        if screen:
            room = screen.availableGeometry().size()
            self.resize(min(620, room.width() - 40), min(760, room.height() - 80))

    @staticmethod
    def _note(text: str) -> QLabel:
        note = QLabel(text)
        note.setProperty("role", "small")
        note.setWordWrap(True)
        return note

    @staticmethod
    def _section(heading: str, *contents) -> QWidget:
        """A small heading in capitals over a card holding the widgets and layouts given."""
        caption = QLabel(heading.upper())
        caption.setProperty("role", "caption")
        caption.setFont(theme.spaced_capitals(caption.font()))
        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(12, 12, 12, 12)
        card_layout.setSpacing(8)
        for item in contents:
            if isinstance(item, QWidget):
                card_layout.addWidget(item)
            else:
                card_layout.addLayout(item)
        section = QWidget()
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(caption)
        layout.addWidget(card)
        return section

    @staticmethod
    def _spin(value: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0.0, 1.0)
        spin.setSingleStep(0.05)
        spin.setDecimals(2)
        spin.setValue(value)
        return spin

    def _add_vocabulary_row(self, wrong: str, right: str) -> None:
        row = self._vocabulary.rowCount()
        self._vocabulary.insertRow(row)
        self._vocabulary.setItem(row, 0, QTableWidgetItem(wrong))
        self._vocabulary.setItem(row, 1, QTableWidgetItem(right))

    def vocabulary_pairs(self) -> list[tuple[str, str]]:
        pairs = []
        for row in range(self._vocabulary.rowCount()):
            wrong, right = self._vocabulary.item(row, 0), self._vocabulary.item(row, 1)
            pairs.append((wrong.text() if wrong else "", right.text() if right else ""))
        return pairs

    def _fill_people(self) -> None:
        self._people.clear()
        counts = self._db.voiceprint_counts()
        for person in self._db.people():
            count = counts.get(person.id, 0)
            label = f"{person.name}{' (you)' if person.is_owner else ''}: {count} voiceprint{'' if count == 1 else 's'}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, person.id)
            self._people.addItem(item)

    def _forget(self) -> None:
        item = self._people.currentItem()
        if item is None:
            return
        person = self._db.person(item.data(Qt.ItemDataRole.UserRole))
        answer = QMessageBox.question(
            self,
            "Delete voiceprints",
            f"Delete every saved voiceprint for {person.name}? The app will no longer recognise this voice. "
            "Transcripts already made are not changed.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._db.delete_voiceprints(person.id)
            self._fill_people()

    def _start_update_check(self) -> None:
        self._check_updates.setEnabled(False)
        self._open_download.hide()
        self._update_result.setText("Checking…")
        self._update_result.show()
        self._update_worker = _UpdateCheckWorker(self)
        self._update_worker.done.connect(self._update_check_done)
        self._update_worker.start()

    def _update_check_done(self, result) -> None:
        self._check_updates.setEnabled(True)
        self._update_result.setText(update_message(result))
        self._update_result.show()
        if isinstance(result, updates.UpdateCheck) and result.newer_available:
            self._update_page = result.page
            self._open_download.show()

    def done(self, result: int) -> None:
        # A check still waiting on GitHub finishes on its own (within its timeout); its answer is no longer wanted.
        if self._update_worker is not None and self._update_worker.isRunning():
            self._update_worker.done.disconnect()
        super().done(result)

    def accept(self) -> None:
        name = self._owner.text().strip()
        if name:
            self._db.set_owner(name)
        self._db.replace_vocabulary(self.vocabulary_pairs())
        self._db.set_setting(teams.DETECT_SETTING, "1" if self._detect.isChecked() else "0")
        self._db.set_setting("match_threshold", round(self._threshold.value(), 2))
        self._db.set_setting("match_margin", round(self._margin.value(), 2))
        super().accept()
