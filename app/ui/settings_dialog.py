"""Settings: the owner's name, Teams meeting detection, automatic recording, processing during the meeting,
starting at login, the vocabulary list, the naming thresholds, and checking for a newer version. The saved voices are on the People page."""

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
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import __version__, autostart, updates
from app.capture import teams
from app.capture.live_feed import LIVE_SETTING
from app.pipeline.transcribe import DEFAULT_ENGINE, ENGINE_SETTING
from app.pipeline.voiceprints import MATCH_MARGIN, MATCH_THRESHOLD
from app.store.db import Database

from .consent import AUTO_RECORD_SETTING, NOTICE_SETTING, SAMPLE_INVITE_LINE, confirm_auto_record, standing_notice
from .widgets import FlowLayout, note, section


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
        self._detect = QCheckBox()
        self._detect.setChecked(db.get_setting(teams.DETECT_SETTING, "1") == "1")
        detect_section = self._section(
            "Teams meetings",
            self._check_row(self._detect, "When a Teams meeting starts, offer to record it, and stop recording when it ends"),
            self._note(
                "Nothing is recorded until you confirm that everyone has been told, unless recording is automatic "
                "(below). The app has to be running: open, or in the notification area by the clock."
            ),
        )
        detect_section.setVisible(teams.available())

        # Automatic recording: no reminder, for users whose attendees are always told another way
        self._auto = QCheckBox()
        self._auto.setChecked(db.get_setting(AUTO_RECORD_SETTING, "0") == "1")
        auto_row = self._check_row(
            self._auto, "Start recording without the reminder, because my attendees are always told beforehand"
        )
        self._notice = QLineEdit(standing_notice(db))
        self._notice.setPlaceholderText("How they are told, for example: a line in every meeting invite")
        self._notice.setAccessibleName("How your attendees are told they are recorded")
        copy_sample = QPushButton("Copy a sample invite line")
        copy_sample.clicked.connect(lambda: QGuiApplication.clipboard().setText(SAMPLE_INVITE_LINE))
        sample_row = FlowLayout()
        sample_row.addWidget(copy_sample)
        auto_section = self._section(
            "Recording reminder",
            auto_row,
            self._notice,
            self._note(
                "Recording then starts as soon as you press Record or a Teams meeting starts, and a note in the "
                "corner of the screen says so. Nothing joins the call, so attendees only know if you have told them."
            ),
            sample_row,
        )

        # Starting on the processing during the meeting (app/pipeline/live.py)
        self._live = QCheckBox()
        self._live.setChecked(db.get_setting(LIVE_SETTING, "1") == "1")
        self._int8 = QCheckBox()
        self._int8.setChecked(db.get_setting(ENGINE_SETTING, DEFAULT_ENGINE) == "parakeet-int8")
        int8_row = self._check_row(self._int8, "Use the smaller speech model (8-bit)")
        live_section = self._section(
            "Processing",
            self._check_row(self._live, "Start on the transcript while the meeting is still being recorded"),
            self._note(
                "The transcript is then ready sooner after the meeting. This uses some of the computer's power "
                "during the call, at low priority. Switch it off if calls stutter while you record."
            ),
            int8_row,
            self._note(
                "It needs about 1.4 GB less memory and is a little faster. Its words differ from the full model's in "
                "a few places, and on the test recordings it was as accurate. Applies to meetings recorded from now on."
            ),
        )

        # Starting at login (Windows only)
        self._at_login = QCheckBox()
        self._at_login.setChecked(autostart.is_on())
        login_section = self._section(
            "Starting up",
            self._check_row(self._at_login, "Start Afterword when I log in to Windows"),
            self._note(
                "It starts in the notification area by the clock, without opening its window, "
                "so it is ready to notice a Teams meeting."
            ),
        )
        login_section.setVisible(autostart.available())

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

        # Thresholds. The saved voices themselves are on the People page.
        self._threshold = self._spin(float(db.get_setting("match_threshold", MATCH_THRESHOLD)))
        self._margin = self._spin(float(db.get_setting("match_margin", MATCH_MARGIN)))
        naming_form = QFormLayout()
        naming_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        naming_form.setHorizontalSpacing(16)
        naming_form.setVerticalSpacing(10)
        naming_form.addRow("Name a voice automatically when its match is at least", self._threshold)
        naming_form.addRow("and ahead of the next person by", self._margin)
        naming_section = self._section(
            "Automatic naming",
            naming_form,
            self._note("The people and their saved voices are on the People page, at the bottom left of the main window."),
        )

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
        sections = (
            owner_section, detect_section, auto_section, live_section, login_section,
            vocabulary_section, naming_section, updates_section,
        )
        for section in sections:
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

    _note = staticmethod(note)  # a line of small, quiet explanation

    def _check_row(self, box: QCheckBox, text: str) -> QHBoxLayout:
        """A tick box and its words. The words are a label of their own so that they wrap in a
        narrow window; clicking them ticks the box."""
        box.setAccessibleName(text)
        label = QLabel(text)
        label.setWordWrap(True)
        # Through the dialog, not the box alone: a handler holding only the box left unparented
        # dialogs to be destroyed after the application, which crashed Python as the tests ended.
        label.mousePressEvent = lambda event: self._toggle(box)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(label, 1)
        return row

    @staticmethod
    def _toggle(box: QCheckBox) -> None:
        box.toggle()

    _section = staticmethod(section)  # a small heading in capitals over a card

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

    def _auto_record_agreed(self) -> bool:
        """Automatic recording needs the standing notice written down, and a yes when it is newly switched on."""
        if not self._auto.isChecked():
            return True
        if not self._notice.text().strip():
            QMessageBox.warning(
                self,
                "How are attendees told?",
                "To record without the reminder, write how your attendees are told they are recorded, "
                "for example \"a line in every meeting invite\".",
            )
            self._notice.setFocus()
            return False
        if self._db.get_setting(AUTO_RECORD_SETTING, "0") == "1":
            return True  # already agreed to
        if confirm_auto_record(self):
            return True
        self._auto.setChecked(False)
        return False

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
        if not self._auto_record_agreed():
            return
        self._db.set_setting(AUTO_RECORD_SETTING, "1" if self._auto.isChecked() else "0")
        self._db.set_setting(NOTICE_SETTING, self._notice.text().strip())
        name = self._owner.text().strip()
        if name:
            self._db.set_owner(name)
        self._db.replace_vocabulary(self.vocabulary_pairs())
        self._db.set_setting(teams.DETECT_SETTING, "1" if self._detect.isChecked() else "0")
        self._db.set_setting(LIVE_SETTING, "1" if self._live.isChecked() else "0")
        self._db.set_setting(ENGINE_SETTING, "parakeet-int8" if self._int8.isChecked() else DEFAULT_ENGINE)
        self._db.set_setting("match_threshold", round(self._threshold.value(), 2))
        self._db.set_setting("match_margin", round(self._margin.value(), 2))
        if autostart.available() and self._at_login.isChecked() != autostart.is_on():
            try:
                (autostart.turn_on if self._at_login.isChecked() else autostart.turn_off)(self._db)
            except autostart.AutostartError as error:
                # The other settings are saved; this one is reported and the dialog closes as usual.
                QMessageBox.warning(self, "Starting up", f"{error}\n\nThe other settings are saved.")
        super().accept()
