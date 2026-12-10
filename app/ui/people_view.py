"""The People page: who the app knows, and the voiceprints it names them by (plan.md section 8).

A person gets a voiceprint in one of two ways. Either a voice is named in a transcript, which has
always saved it; or, here, the person reads a short passage to the microphone (or a recording of
them is chosen) before any meeting, so the app can name them the first time it hears them.

The voiceprint is worked out in a process of its own, as a meeting is, so the window stays
responsive and the model's memory is given back afterwards.
"""

import json
import os
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.capture import CaptureError
from app.capture.mic import MicSource, input_devices
from app.capture.mic_check import assess
from app.capture.sample import VoiceSample, write_sample
from app.pipeline.voiceprints import MATCH_THRESHOLD, match_people
from app.store.db import FROM_FILE, FROM_SAMPLE, Database, Person, SavedVoice, normal_email
from app.store.paths import REPO_ROOT

from . import theme
from .processing import pipeline_python
from .widgets import BusyBar, FlowLayout, LevelTrace, note, section

# Read aloud for a voice sample: about twenty seconds at an ordinary pace, in the words of a meeting.
PASSAGE = (
    "Thanks, everyone, for joining today. Before we start, I would like to go over the agenda and check "
    "that we have the right people in the room. We will look at last month's figures first, then the plans "
    "for next quarter, and finish with any questions. If something is unclear, please stop me and ask."
)

# A sample shorter than this is not worth working out; one this long stops by itself.
SAMPLE_MIN_SECONDS = 8.0
SAMPLE_MAX_SECONDS = 45.0

# A microphone check verdict that makes a sample useless (app/capture/mic_check.py).
_UNUSABLE = {"silent", "too-quiet", "clipping"}

_METER_RANGE_DB = 60
# Below this width the list of people sits above the person, not beside them.
_STACK_BELOW = 700
_LIST_WIDTH = 300
_VOICES_MAX_HEIGHT = 190  # about five voiceprints; a person keeps up to ten, and the rest scroll
_NO_LIMIT = 16_777_215  # Qt's "no maximum size"

_SOUND_FILES = "Sound files (*.wav *.flac *.mp3 *.ogg *.aiff *.aif);;All files (*)"
_HEARD_ON = {"mic": "heard on the microphone", "system": "heard in the computer sound"}
_FAILED = "The voiceprint could not be worked out."


def read_result(output: str) -> tuple[np.ndarray | None, float, str]:
    """What `python -m app.pipeline.enroll` printed: (voiceprint, seconds of speech it came from, error message)."""
    for line in reversed(output.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("stage") == "done" and event.get("embedding"):
            return np.asarray(event["embedding"], dtype=np.float32), float(event.get("seconds") or 0.0), ""
        if event.get("stage") == "error":
            return None, 0.0, str(event.get("message") or _FAILED)
    return None, 0.0, ""


def _day(stamp: str | None) -> str:
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%d %b %Y")
    except (TypeError, ValueError):
        return ""


def voice_label(voice: SavedVoice) -> str:
    """One saved voiceprint in words: where it came from and when."""
    made = _day(voice.created_at)
    if voice.source == FROM_SAMPLE:
        return f"Voice sample recorded here, {made}"
    if voice.source == FROM_FILE:
        return f"Imported recording, {made}"
    try:
        when = datetime.fromisoformat(voice.meeting_started_at).strftime("%a %d %b %Y, %H:%M")
        text = f"Named in the meeting on {when}"
    except (TypeError, ValueError):  # the meeting has been deleted, with its voices kept
        text = f"Named in a meeting, {made}"
    heard = _HEARD_ON.get(voice.source)
    return f"{text} ({heard})" if heard else text


def person_label(person: Person, voices: int) -> str:
    count = "No voiceprint yet" if not voices else f"{voices} voiceprint{'' if voices == 1 else 's'}"
    return f"{person.name}{' (you)' if person.is_owner else ''}\n{count}"


class VoiceprintJob(QObject):
    """Works out the voiceprint of a sound file, in a process of its own."""

    done = Signal(object, float, str)  # the voiceprint or None, seconds of speech it came from, error message

    def __init__(self, path: Path, parent: QObject | None = None):
        super().__init__(parent)
        self._path = Path(path)
        self._process: QProcess | None = None

    def start(self) -> None:
        process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYTHONUTF8", "1")
        process.setProcessEnvironment(environment)
        process.setWorkingDirectory(str(REPO_ROOT))
        process.setProgram(pipeline_python())
        process.setArguments(["-m", "app.pipeline.enroll", str(self._path)])
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._failed_to_start)
        self._process = process
        process.start()

    def _failed_to_start(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._report(None, 0.0, "The voiceprint program could not be started.")

    def _finished(self, *_) -> None:
        if self._process is None:
            return
        output = bytes(self._process.readAllStandardOutput()).decode("utf-8", errors="replace")
        stderr = bytes(self._process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        embedding, seconds, message = read_result(output)
        if embedding is None and not message:
            message = stderr.splitlines()[-1] if stderr else _FAILED
        self._report(embedding, seconds, message)

    def _report(self, embedding, seconds: float, message: str) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.deleteLater()
        self.done.emit(embedding, seconds, message)

    def cancel(self) -> None:
        """Stop now, because the app is quitting. Nothing is reported."""
        process, self._process = self._process, None
        if process is not None:
            process.kill()
            process.waitForFinished(3000)


class PeopleView(QWidget):
    def __init__(
        self,
        db: Database,
        data_dir: Path,
        meeting_recording: Callable[[], bool] = lambda: False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._db = db
        self._data_dir = Path(data_dir)
        self._meeting_recording = meeting_recording
        self._sample: VoiceSample | None = None  # a voice sample being recorded now
        self._job: VoiceprintJob | None = None  # a voiceprint being worked out now
        self._job_for: tuple[int, str, Path | None] = (0, "", None)  # its person, source, and file to delete after
        self._stacked: bool | None = None

        title = QLabel("People")
        title.setProperty("role", "title")
        self._add = QPushButton("Add person")
        self._add.setProperty("kind", "primary")
        self._add.clicked.connect(self.add_person)
        header = QFrame()
        header.setObjectName("bar")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 12, 20, 12)
        header_layout.addWidget(title)
        header_layout.addStretch()
        header_layout.addWidget(self._add)

        # Who the app knows
        self._list = QListWidget()
        self._list.setAccessibleName("People")
        self._list.currentItemChanged.connect(lambda *_: self._show_person())
        self._list_side = QWidget()
        list_layout = QVBoxLayout(self._list_side)
        list_layout.setContentsMargins(20, 16, 10, 16)
        list_layout.addWidget(section("Who the app knows", self._list), 1)

        # The person picked: their name
        self._name = QLineEdit()
        self._name.setAccessibleName("Name")
        self._name.returnPressed.connect(self.save_name)
        # Their work email is how a calendar invite names them, whatever the invite calls them.
        self._email = QLineEdit()
        self._email.setAccessibleName("Email")
        self._email.setPlaceholderText("Work email (optional)")
        self._email.returnPressed.connect(self.save_name)
        self._save_name = QPushButton("Save")
        self._save_name.clicked.connect(self.save_name)
        name_buttons = FlowLayout()
        name_buttons.addWidget(self._save_name)
        self._name_note = note("")
        name_section = section("Name and email", self._name, self._email, name_buttons, self._name_note)

        # Their saved voice
        self._voice_status = QLabel()
        self._voice_status.setWordWrap(True)
        self._voices = QListWidget()
        self._voices.setAccessibleName("Saved voiceprints")
        # A long line wraps in a narrow window; the list is as tall as its lines, up to a limit (_fit_voices).
        self._voices.setWordWrap(True)
        self._voices.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._voices.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._voices.itemSelectionChanged.connect(self._update_controls)
        self._delete_voice = QPushButton("Delete selected voiceprint")
        self._delete_voice.clicked.connect(self.delete_selected_voice)
        self._delete_voices = QPushButton("Delete all their voiceprints")
        self._delete_voices.setProperty("kind", "danger")
        self._delete_voices.clicked.connect(self.delete_all_voices)
        voice_buttons = FlowLayout()
        voice_buttons.addWidget(self._delete_voice)
        voice_buttons.addWidget(self._delete_voices)
        voice_section = section(
            "Saved voice",
            self._voice_status,
            self._voices,
            voice_buttons,
            note(
                "A voiceprint is a set of numbers that identifies a voice. It is stored on this laptop only and "
                "is never uploaded. Deleting one does not change transcripts already made."
            ),
        )

        # A new voice sample
        passage = QLabel(f"“{PASSAGE}”")
        passage.setWordWrap(True)
        passage.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._mic = theme.DropDown()
        self._mic.setAccessibleName("Microphone for the voice sample")
        self._mic.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._mic.setMinimumContentsLength(14)
        self._record = QPushButton("Record a sample")
        self._record.setProperty("kind", "primary")
        self._record.clicked.connect(self.toggle_sample)
        self._import = QPushButton("Use a recording…")
        self._import.clicked.connect(lambda: self.import_recording())
        sample_buttons = FlowLayout()
        sample_buttons.addWidget(self._record)
        sample_buttons.addWidget(self._import)
        self._trace = LevelTrace("wave_mic", _METER_RANGE_DB)
        self._trace.setAccessibleName("Microphone level")
        self._trace.hide()
        self._busy = BusyBar()
        self._busy.hide()
        self._sample_status = QLabel()
        self._sample_status.setWordWrap(True)
        self._sample_status.hide()
        sample_section = section(
            "Add a voice sample",
            note(
                "To have someone named the first time the app hears them, ask them to read this aloud, on the "
                "microphone and at the distance they use in meetings. About twenty seconds is enough."
            ),
            passage,
            self._mic,
            sample_buttons,
            self._trace,
            self._busy,
            self._sample_status,
            note(
                "Only the voiceprint is kept; the recording is deleted. Use a recording to pick a sound file "
                "of this person talking alone, such as the voice recording they can export from Teams "
                "(Settings, then Recognition). Record or use someone's voice only with their agreement."
            ),
        )

        # Removing them
        self._delete_person = QPushButton("Delete this person")
        self._delete_person.setProperty("kind", "danger")
        self._delete_person.clicked.connect(self.delete_person)
        remove_buttons = FlowLayout()
        remove_buttons.addWidget(self._delete_person)
        self._remove_note = note("")
        remove_section = section("Remove", remove_buttons, self._remove_note)

        self._details = QWidget()
        details_layout = QVBoxLayout(self._details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(18)
        for part in (name_section, voice_section, sample_section, remove_section):
            details_layout.addWidget(part)
        self._empty = QLabel(
            "Nobody yet. Click Add person to set someone up before a meeting, "
            "or name a voice in a transcript and they appear here."
        )
        self._empty.setProperty("role", "muted")
        self._empty.setWordWrap(True)

        inside = QWidget()
        inside_layout = QVBoxLayout(inside)
        inside_layout.setContentsMargins(10, 16, 20, 16)
        inside_layout.addWidget(self._empty)
        inside_layout.addWidget(self._details)
        inside_layout.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(inside)

        # Side by side in a wide window; in a narrow one the list sits above the person.
        self._body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(0)
        self._body.addWidget(self._list_side)
        self._body.addWidget(self._scroll, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addLayout(self._body, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)
        # The list of voiceprints is fitted to its lines once the layout has settled at the new width.
        self._voice_fit = QTimer(self)
        self._voice_fit.setSingleShot(True)
        self._voice_fit.setInterval(0)
        self._voice_fit.timeout.connect(self._fit_voices)

        self.restyle()
        self._arrange()
        self.refresh()

    def restyle(self) -> None:
        """Redraw what takes its colours from the look: called when the look is switched."""
        self._add.setIcon(theme.icon("plus", "on_accent"))

    # Fitting the window

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()
        self._voice_fit.start()

    def _fit_voices(self) -> None:
        """Make the list of voiceprints as tall as its lines, up to a limit, so two lines do not sit in a tall empty box."""
        # A line's height as laid out, which counts its wrapped lines; before the first layout, its one-line height.
        rows = sum(
            max(self._voices.visualItemRect(self._voices.item(row)).height(), self._voices.sizeHintForRow(row))
            for row in range(self._voices.count())
        )
        self._voices.setFixedHeight(min(rows + 14, _VOICES_MAX_HEIGHT))

    def _arrange(self) -> None:
        stacked = self.width() < _STACK_BELOW
        if stacked == self._stacked:
            return
        self._stacked = stacked
        self._body.setDirection(QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight)
        if stacked:
            self._list_side.setMaximumSize(_NO_LIMIT, 230)
        else:
            self._list_side.setMaximumSize(_LIST_WIDTH, _NO_LIMIT)
        self._list_side.layout().setContentsMargins(20, 16, 20 if stacked else 10, 0 if stacked else 16)
        self._scroll.widget().layout().setContentsMargins(20 if stacked else 10, 16, 20, 16)

    # The list of people

    def refresh(self, select: int | None = None) -> None:
        """Read the people and their voices again, keeping the same person picked (or picking `select`)."""
        current = self.current_person()
        wanted = select if select is not None else (current.id if current else None)
        counts = self._db.voiceprint_counts()
        people = self._db.people()
        self._list.blockSignals(True)
        self._list.clear()
        for person in people:
            item = QListWidgetItem(person_label(person, counts.get(person.id, 0)))
            item.setData(Qt.ItemDataRole.UserRole, person.id)
            self._list.addItem(item)
        ids = [person.id for person in people]
        if people:
            self._list.setCurrentRow(ids.index(wanted) if wanted in ids else 0)
        self._list.blockSignals(False)
        self._fill_microphones()
        self._show_person()

    def _fill_microphones(self) -> None:
        if self._sample is not None:
            return  # the one in use stays as it is
        try:
            devices = input_devices()
        except Exception:  # no sound system at all
            devices = []
        chosen = self._mic.currentData() or self._db.get_setting("sample_device")
        self._mic.clear()
        for device in devices:
            self._mic.addItem(f"{device.name} (default)" if device.is_default else device.name, device.name)
        names = [device.name for device in devices]
        if chosen not in names:
            chosen = next((device.name for device in devices if device.is_default), None)
        if chosen in names:
            self._mic.setCurrentIndex(names.index(chosen))
        if not devices:
            self._mic.addItem("No microphone found")

    def current_person(self) -> Person | None:
        item = self._list.currentItem()
        return self._db.person(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None

    def select_person(self, person_id: int) -> None:
        for row in range(self._list.count()):
            if self._list.item(row).data(Qt.ItemDataRole.UserRole) == person_id:
                self._list.setCurrentRow(row)

    def _show_person(self) -> None:
        person = self.current_person()
        self._empty.setVisible(person is None)
        self._details.setVisible(person is not None)
        if person is None:
            self._update_controls()
            return
        self._name.setText(person.name)
        self._email.setText(person.email or "")
        self._name_note.setText(
            "This is you. In an online meeting, everything on your microphone is labelled with this name."
            if person.is_owner
            else "The name used in transcripts from now on. Transcripts already made keep the name they have. "
            "With an email, a meeting's invite tells the app to expect them, so their voice is matched more surely."
        )
        voices = self._db.person_voices(person.id)
        self._voices.clear()
        for voice in voices:
            item = QListWidgetItem(voice_label(voice))
            item.setToolTip(item.text())  # in full, where a narrow window cuts the line short
            item.setData(Qt.ItemDataRole.UserRole, voice.id)
            self._voices.addItem(item)
        self._voices.setVisible(bool(voices))
        self._fit_voices()
        self._voice_fit.start()  # and again once the window has settled, when the lines may wrap differently
        if voices:
            self._voice_status.setText(
                f"{person.name} is named automatically when a voice in a meeting matches "
                f"{'this voiceprint' if len(voices) == 1 else 'one of these voiceprints'}. Each time you name or "
                "confirm them in a transcript, another is added, which makes the match more reliable."
            )
        else:
            self._voice_status.setText(
                f"No voiceprint yet, so the app cannot recognise {person.name}. Add a voice sample below, "
                "or name them once in a transcript: both save their voice for later meetings."
            )
        self._remove_note.setText(
            "You cannot be deleted: your name labels your own microphone. Change it above or in Settings."
            if person.is_owner
            else "Removes them from this list and deletes their voiceprints. Transcripts already made are not changed."
        )
        self._update_controls()

    def _update_controls(self) -> None:
        person = self.current_person()
        recording, working = self._sample is not None, self._job is not None
        free = person is not None and not recording and not working
        self._list.setEnabled(not recording and not working)
        self._add.setEnabled(not recording and not working)
        for widget in (self._name, self._email, self._save_name, self._import):
            widget.setEnabled(free)
        self._mic.setEnabled(free and self._mic.currentData() is not None)
        self._record.setEnabled(person is not None and not working and self._mic.currentData() is not None)
        self._delete_voice.setEnabled(free and self._voices.currentItem() is not None)
        self._delete_voices.setEnabled(free and self._voices.count() > 0)
        self._delete_person.setEnabled(free and not person.is_owner)

    # Adding, renaming and removing

    def add_person(self) -> None:
        name, ok = QInputDialog.getText(self, "Add person", "Their name, as it should appear in transcripts:")
        if ok and name.strip():
            self.refresh(select=self._db.get_or_add_person(name).id)  # someone already of that name is picked

    def save_name(self) -> None:
        """Save the name and the email shown for the person picked."""
        person = self.current_person()
        name = self._name.text().strip()
        if person is None or not name:
            return
        email = normal_email(self._email.text())
        if email != person.email:
            if email and ("@" not in email or " " in email):
                QMessageBox.information(self, "Email", f"{email} does not look like an email address.")
                return
            if not self._db.set_email(person.id, email):
                other = self._db.person_with_email(email)
                QMessageBox.information(
                    self, "Email already used", f"{other.name} already has the email {email}. Two people cannot share one."
                )
                return
        if name != person.name and not self._db.rename_person(person.id, name):
            QMessageBox.information(
                self, "Name already used", f"Someone else is already called {name}. Pick another name, or delete one of the two."
            )
            return
        self.refresh()

    def delete_selected_voice(self) -> None:
        item = self._voices.currentItem()
        if item is None:
            return
        answer = QMessageBox.question(self, "Delete voiceprint", f"Delete this voiceprint?\n\n{item.text()}")
        if answer == QMessageBox.StandardButton.Yes:
            self._db.delete_voiceprint(item.data(Qt.ItemDataRole.UserRole))
            self.refresh()

    def delete_all_voices(self) -> None:
        person = self.current_person()
        if person is None:
            return
        answer = QMessageBox.question(
            self,
            "Delete voiceprints",
            f"Delete every saved voiceprint for {person.name}? The app will no longer recognise this voice. "
            "Transcripts already made are not changed.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._db.delete_voiceprints(person.id)
            self.refresh()

    def delete_person(self) -> None:
        person = self.current_person()
        if person is None or person.is_owner:
            return
        answer = QMessageBox.question(
            self,
            "Delete person",
            f"Delete {person.name} and their saved voiceprints? The app will no longer recognise this voice. "
            "Transcripts already made are not changed.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._db.delete_person(person.id)
            self.refresh()

    # A voice sample

    def _say(self, text: str, role: str = "small") -> None:
        self._sample_status.setText(text)
        self._sample_status.setVisible(bool(text))
        theme.restyle(self._sample_status, role=role)

    def toggle_sample(self) -> None:
        if self._sample is not None:
            self.stop_sample()
        else:
            self.start_sample()

    def start_sample(self) -> None:
        if self.current_person() is None or self._sample is not None or self._job is not None:
            return
        if self._meeting_recording():
            QMessageBox.information(
                self, "A meeting is being recorded", "Record the voice sample once the meeting's recording has stopped."
            )
            return
        try:
            sample = VoiceSample(MicSource(self._mic.currentData()))
            sample.start()
        except CaptureError as error:
            QMessageBox.critical(self, "Cannot record", str(error))
            return
        self._sample = sample
        self._db.set_setting("sample_device", self._mic.currentData())
        self._record.setText("Stop")
        self._trace.clear()
        self._trace.show()
        self._say("Recording. Read the passage aloud, then click Stop.")
        self._update_controls()
        self._timer.start()

    def _tick(self) -> None:
        sample = self._sample
        if sample is None:
            return
        self._trace.setValue(int(max(0.0, min(_METER_RANGE_DB, _METER_RANGE_DB + sample.level_dbfs()))))
        seconds = sample.elapsed()
        self._say(f"Recording, {int(seconds)} seconds so far. Read the passage aloud, then click Stop.")
        if seconds >= SAMPLE_MAX_SECONDS:
            self.stop_sample()

    def stop_sample(self) -> None:
        sample, self._sample = self._sample, None
        if sample is None:
            return
        self._timer.stop()
        seconds = sample.elapsed()
        samples = sample.stop()
        self._record.setText("Record a sample")
        self._trace.hide()
        check = assess(samples, sample.sample_rate)
        if check.verdict in _UNUSABLE:
            self._say(f"{check.message} Nothing was saved.", "warn")
        elif seconds < SAMPLE_MIN_SECONDS:
            self._say(f"That was too short. Read for at least {SAMPLE_MIN_SECONDS:.0f} seconds. Nothing was saved.", "warn")
        else:
            self._data_dir.mkdir(parents=True, exist_ok=True)
            handle, name = tempfile.mkstemp(prefix="voice-sample-", suffix=".flac", dir=self._data_dir)
            os.close(handle)
            write_sample(Path(name), samples, sample.sample_rate)
            self._work_out(Path(name), FROM_SAMPLE, temporary=True)
        self._update_controls()

    def import_recording(self, path: str | None = None) -> None:
        """Make a voiceprint from a sound file of this person talking alone. The file is only read."""
        if self.current_person() is None or self._sample is not None or self._job is not None:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Use a recording of this person", "", _SOUND_FILES)
        if path:
            self._work_out(Path(path), FROM_FILE, temporary=False)

    def _work_out(self, path: Path, source: str, temporary: bool) -> None:
        self._job_for = (self.current_person().id, source, path if temporary else None)
        self._job = VoiceprintJob(path, self)
        self._job.done.connect(self._worked_out)
        self._busy.show()
        self._say("Working out the voiceprint. This can take a minute.")
        self._update_controls()
        self._job.start()

    def _worked_out(self, embedding, seconds: float, error: str) -> None:
        person_id, source, temporary = self._job_for
        job, self._job = self._job, None
        if job is not None:
            job.deleteLater()
        self._busy.hide()
        if temporary is not None:
            temporary.unlink(missing_ok=True)  # only the voiceprint is kept
        if embedding is None:
            self._say(f"{error or _FAILED} Nothing was saved.", "warn")
            self._update_controls()
            return
        # Does it sound like somebody else the app already knows? Then one of the two is probably a duplicate.
        others = [voice for voice in self._db.voiceprints() if voice.person_id != person_id]
        threshold = float(self._db.get_setting("match_threshold", MATCH_THRESHOLD))
        alike = match_people(embedding, others, threshold, margin=0.0)
        self._db.save_voiceprint(person_id, embedding, source)
        text, role = f"Saved a voiceprint from {seconds:.0f} seconds of speech.", "ok"
        if alike is not None:
            text += (
                f" It also sounds like {alike.name}. If they are the same person, delete one of the two: "
                "the app names a voice automatically only when one person is clearly the best match."
            )
            role = "warn"
        self.refresh(select=person_id)
        self._say(text, role)

    def shut_down(self) -> None:
        """Stop a sample or a voiceprint under way, because the app is closing. Nothing is saved."""
        self._timer.stop()
        sample, self._sample = self._sample, None
        if sample is not None:
            sample.stop()
        job, self._job = self._job, None
        if job is not None:
            job.cancel()
            temporary = self._job_for[2]
            if temporary is not None:
                temporary.unlink(missing_ok=True)
