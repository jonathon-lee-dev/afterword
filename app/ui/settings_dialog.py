"""Settings: the owner's name, Teams meeting detection, the vocabulary list, saved voices, and the naming thresholds."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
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

from app.capture import teams
from app.pipeline.voiceprints import MATCH_MARGIN, MATCH_THRESHOLD
from app.store.db import Database


class SettingsDialog(QDialog):
    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self._db = db
        self.setWindowTitle("Settings")
        self.resize(620, 700)

        owner = db.owner()
        self._owner = QLineEdit(owner.name if owner else "")
        owner_form = QFormLayout()
        owner_form.addRow("Your name", self._owner)
        owner_note = QLabel("In an online meeting, everything on the microphone is labelled with this name.")
        owner_note.setWordWrap(True)
        owner_form.addRow("", owner_note)

        # Vocabulary
        self._vocabulary = QTableWidget(0, 2)
        self._vocabulary.setHorizontalHeaderLabels(["The app writes", "Always write"])
        self._vocabulary.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for wrong, right in db.vocabulary():
            self._add_vocabulary_row(wrong, right)
        add = QPushButton("Add")
        add.clicked.connect(lambda: self._add_vocabulary_row("", ""))
        remove = QPushButton("Remove selected")
        remove.clicked.connect(lambda: self._vocabulary.removeRow(self._vocabulary.currentRow()))
        vocabulary_buttons = QHBoxLayout()
        vocabulary_buttons.addWidget(add)
        vocabulary_buttons.addWidget(remove)
        vocabulary_buttons.addStretch()
        vocabulary_note = QLabel("Names, project names and acronyms the app gets wrong. Applied to the next meeting you process.")
        vocabulary_note.setWordWrap(True)
        vocabulary_box = QGroupBox("Vocabulary")
        vocabulary_layout = QVBoxLayout(vocabulary_box)
        vocabulary_layout.addWidget(vocabulary_note)
        vocabulary_layout.addWidget(self._vocabulary)
        vocabulary_layout.addLayout(vocabulary_buttons)

        # Saved voices
        self._people = QListWidget()
        self._fill_people()
        forget = QPushButton("Delete this person's voiceprints")
        forget.clicked.connect(self._forget)
        voices_note = QLabel("Voiceprints let the app name these people in later meetings. They are stored on this laptop only.")
        voices_note.setWordWrap(True)
        voices_box = QGroupBox("Saved voices")
        voices_layout = QVBoxLayout(voices_box)
        voices_layout.addWidget(voices_note)
        voices_layout.addWidget(self._people)
        voices_layout.addWidget(forget)

        # Thresholds
        self._threshold = self._spin(float(db.get_setting("match_threshold", MATCH_THRESHOLD)))
        self._margin = self._spin(float(db.get_setting("match_margin", MATCH_MARGIN)))
        naming_form = QFormLayout()
        naming_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        naming_form.addRow("Name a voice automatically when its match is at least", self._threshold)
        naming_form.addRow("and ahead of the next person by", self._margin)
        naming_box = QGroupBox("Automatic naming")
        naming_box.setLayout(naming_form)

        # Teams meetings (the app can only notice them on Windows)
        self._detect = QCheckBox("When a Teams meeting starts, offer to record it, and stop recording when it ends")
        self._detect.setChecked(db.get_setting(teams.DETECT_SETTING, "1") == "1")
        detect_note = QLabel("Nothing is recorded until you confirm that everyone has been told. The app has to be open.")
        detect_note.setWordWrap(True)
        detect_box = QGroupBox("Teams meetings")
        detect_layout = QVBoxLayout(detect_box)
        detect_layout.addWidget(self._detect)
        detect_layout.addWidget(detect_note)
        detect_box.setVisible(teams.available())

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        # The settings scroll when the screen is too short to show them all; Save and Cancel stay in view.
        inside = QWidget()
        content = QVBoxLayout(inside)
        content.addLayout(owner_form)
        content.addWidget(detect_box)
        content.addWidget(vocabulary_box)
        content.addWidget(voices_box)
        content.addWidget(naming_box)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inside)
        layout = QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        layout.addWidget(buttons)

        screen = QGuiApplication.primaryScreen()
        if screen:
            room = screen.availableGeometry().size()
            self.resize(min(620, room.width() - 40), min(700, room.height() - 80))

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

    def accept(self) -> None:
        name = self._owner.text().strip()
        if name:
            self._db.set_owner(name)
        self._db.replace_vocabulary(self.vocabulary_pairs())
        self._db.set_setting(teams.DETECT_SETTING, "1" if self._detect.isChecked() else "0")
        self._db.set_setting("match_threshold", round(self._threshold.value(), 2))
        self._db.set_setting("match_margin", round(self._margin.value(), 2))
        super().accept()
