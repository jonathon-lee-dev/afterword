"""The record view: mode, devices, attendee names, level traces, Record and Stop (plan.md section 6)."""

import json
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.capture import CaptureError, Device
from app.capture.mic import MicSource, input_devices
from app.capture.mic_check import CHECK_SECONDS, record_check
from app.capture.recorder import Recorder
from app.store.db import Database
from app.store.paths import MEETING_JSON, MEETINGS_DIR, app_data_dir

from . import theme
from .consent import auto_record_on, confirm_recording, hide_recording_notice, show_recording_notice, standing_notice
from .widgets import LevelTrace, RecordButton, StatusPill

if sys.platform == "win32":
    from app.capture import system_win as system_capture
elif sys.platform == "darwin":
    from app.capture import system_mac as system_capture
else:
    system_capture = None

MODE_LABELS = {"own-laptop": "Own device (Teams call)", "board-room": "Board room (everyone in one room)"}

# Asked on Stop (F4). The count tells the speaker separation how many voices to
# look for; without it, one person is sometimes split into two or three.
COUNT_PROMPTS = {
    "own-laptop": (
        "How many other people spoke?",
        "Not counting you. Entering the number improves the result, and a call with\n"
        "one other person is processed much faster. Leave it blank if you are not sure.",
    ),
    "board-room": (
        "How many people spoke?",
        "Everyone in the room, including you. Entering the number improves the result.\n"
        "Leave it blank if you are not sure.",
    ),
}

# "1" in the settings table: ask the question above only when it helps (`count_needed`).
# Off unless switched on, so by default it is asked after every recording.
COUNT_WHEN_NEEDED_SETTING = "ask_count_when_needed"
# Without attendee names, a meeting shorter than this is still asked about. On the synthetic
# test meetings (9 Dec 2026) a 2-minute call with nothing to go on split one voice in two;
# an hour-long board-room meeting came out the same with or without the count.
SHORT_MEETING_SECONDS = 15 * 60

# The level traces show this many decibels below full scale.
_METER_RANGE_DB = 60
# In an online meeting, this long with no computer sound at all deserves a warning.
_SILENT_WARNING_SECONDS = 30.0
# Below these widths the view stacks: the stage above the form, then each label above its field.
_STACK_BELOW = 760
_WRAP_BELOW = 520
_CLOCK_AT_REST = "0:00:00"


def parse_names(text: str) -> list[str]:
    """Attendee names, one per line."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def count_needed(mode: str, names: list[str], owner: str | None, seconds: float) -> bool:
    """With "ask only when it helps" on: is the "how many people spoke" question worth asking?

    Attendee names typed in give the speaker separation an upper bound, which did as
    well as the count in every test, and one other name on a call already marks it as
    one-to-one. Without names, ask after a Teams call, which may be one-to-one and is
    then processed much faster when the user says so, and after a short meeting.
    """
    others = [name for name in names if name != owner] if mode == "own-laptop" else names
    if others:
        return False
    return mode == "own-laptop" or seconds < SHORT_MEETING_SECONDS


def parse_speaker_count(text: str) -> int | None:
    """The number typed into the "how many people spoke" prompt; blank or nonsense is "unknown"."""
    text = text.strip()
    return int(text) if text.isdigit() and int(text) > 0 else None


class _MicCheckWorker(QThread):
    done = Signal(object)

    def __init__(self, device_name: str | None, parent=None):
        super().__init__(parent)
        self._device_name = device_name

    def run(self) -> None:
        try:
            self.done.emit(record_check(self._device_name))
        except CaptureError as error:
            self.done.emit(error)


class RecordView(QWidget):
    recording_started = Signal(str)  # meeting folder
    recorded = Signal(str)  # meeting folder, once Stop is pressed and meeting.json is written

    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self._db = db
        self._recorder: Recorder | None = None
        self._folder: Path | None = None
        self._started_at: str | None = None
        self._check_worker: _MicCheckWorker | None = None
        self._warning: str | None = None
        self._detected = False
        self._stacked: bool | None = None

        title = QLabel("New recording")
        title.setProperty("role", "title")
        self._pill = StatusPill()
        header = QFrame()
        header.setObjectName("bar")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 12, 20, 12)
        header_layout.addWidget(title)
        header_layout.addStretch()
        header_layout.addWidget(self._pill)

        # The setup form
        self._modes = {mode: QPushButton(label) for mode, label in MODE_LABELS.items()}
        choice = QButtonGroup(self)
        mode_box = QVBoxLayout()
        mode_box.setSpacing(0)
        for (mode, button), edge in zip(self._modes.items(), ("top", "bottom")):
            button.setCheckable(True)
            button.setProperty("segmented", "true")
            button.setProperty("seg", edge)
            choice.addButton(button)
            mode_box.addWidget(button)
        self._modes[db.get_setting("mode", "own-laptop")].setChecked(True)
        for mode, button in self._modes.items():
            button.toggled.connect(lambda checked, m=mode: checked and self._mode_changed(m))

        self._mic = self._device_box()
        self._check_button = QPushButton("Check microphone")
        self._check_button.setProperty("kind", "outline")
        self._check_button.clicked.connect(self._check_microphone)
        self._check_result = QLabel("Use a wired or USB headset for Teams calls, and a table microphone in the board room.")
        self._check_result.setProperty("role", "muted")
        self._check_result.setWordWrap(True)
        self._mic_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._mic_row.setSpacing(8)
        self._mic_row.addWidget(self._mic, 1)
        self._mic_row.addWidget(self._check_button)

        self._output = self._device_box()
        self._names = QPlainTextEdit()
        self._names.setPlaceholderText("One name per line. After the meeting these become one-click choices when naming each voice.")
        self._names.setMinimumHeight(96)
        self._names.setMaximumHeight(160)

        self._form = QFormLayout()
        self._form.setContentsMargins(20, 20, 20, 20)
        self._form.setHorizontalSpacing(16)
        self._form.setVerticalSpacing(14)
        self._form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for text, field in (
            ("Meeting type", mode_box),
            ("Microphone", self._mic_row),
            ("", self._check_result),
            ("Computer sound from", self._output),
            ("Attendees", self._names),
        ):
            label = QLabel(text)
            label.setProperty("role", "field")
            self._form.addRow(label, field)
        self._form_side = QWidget()
        form_layout = QVBoxLayout(self._form_side)
        form_layout.setContentsMargins(0, 0, 0, 0)
        form_layout.addLayout(self._form)
        form_layout.addStretch(1)  # spare height goes under the form, not between its rows

        # The stage: a live trace for each track, the clock, and the round Record and Stop button
        self._meters = {
            "mic": LevelTrace("wave_mic", _METER_RANGE_DB),
            "system": LevelTrace("wave_sys", _METER_RANGE_DB),
        }
        self._clock = QLabel(_CLOCK_AT_REST)
        self._clock.setFont(theme.mono(40, QFont.Weight.DemiBold))
        self._clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status = QLabel("Ready.")
        self._status.setProperty("role", "muted")
        self._status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status.setWordWrap(True)
        self._button = RecordButton("Record")
        self._button.clicked.connect(self._toggle)
        self._button_label = QLabel("Record")
        self._button_label.setProperty("role", "strong")
        self._button_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._stage = QFrame()
        self._stage.setObjectName("stage")
        stage_layout = QVBoxLayout(self._stage)
        stage_layout.setContentsMargins(24, 20, 24, 20)
        stage_layout.setSpacing(8)
        for name, text in (("mic", "Microphone level"), ("system", "Computer sound level")):
            label = QLabel(text)
            label.setProperty("role", "strong")
            self._meters[name].setAccessibleName(text)
            stage_layout.addWidget(label)
            stage_layout.addWidget(self._meters[name])
            stage_layout.addSpacing(6)
        stage_layout.addWidget(self._clock)
        stage_layout.addWidget(self._status)
        stage_layout.addSpacing(6)
        stage_layout.addWidget(self._button, 0, Qt.AlignmentFlag.AlignHCenter)
        stage_layout.addWidget(self._button_label)
        stage_layout.addStretch(1)

        # Side by side in a wide window, stacked in a narrow one; it scrolls when the window is short.
        self._body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(0)
        inside = QWidget()
        inside.setLayout(self._body)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inside)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addWidget(scroll, 1)
        self._arrange()

        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)

        self.refresh_devices()

    @staticmethod
    def _device_box() -> QComboBox:
        box = theme.DropDown()
        # A long device name is cut short rather than forcing the window wider.
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(14)
        return box

    # Fitting the window

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        stacked = self.width() < _STACK_BELOW
        wrap = self.width() < _WRAP_BELOW
        self._form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows if wrap else QFormLayout.RowWrapPolicy.DontWrapRows)
        self._mic_row.setDirection(QBoxLayout.Direction.TopToBottom if wrap else QBoxLayout.Direction.LeftToRight)
        if stacked == self._stacked:
            return
        self._stacked = stacked
        for side in (self._form_side, self._stage):
            self._body.removeWidget(side)
        if stacked:
            # The clock and Record come first: the devices are remembered from last time.
            self._body.setDirection(QBoxLayout.Direction.TopToBottom)
            self._body.addWidget(self._stage)
            self._body.addWidget(self._form_side, 1)
        else:
            self._body.setDirection(QBoxLayout.Direction.LeftToRight)
            self._body.addWidget(self._form_side, 3)
            self._body.addWidget(self._stage, 2)
        self._stage.setMinimumWidth(0 if stacked else 340)
        theme.restyle(self._stage, stacked="true" if stacked else "false")  # its dividing line moves from its left to its foot

    # Devices and mode

    @property
    def mode(self) -> str:
        return next(mode for mode, button in self._modes.items() if button.isChecked())

    @property
    def is_recording(self) -> bool:
        return self._recorder is not None

    @property
    def detected(self) -> bool:
        """This recording was offered when a Teams meeting started, and stops when that meeting ends."""
        return self._detected

    def refresh_devices(self) -> None:
        try:
            microphones = input_devices()
        except Exception:  # no sound system at all
            microphones = []
        try:
            outputs = system_capture.output_devices() if system_capture else []
        except Exception:
            outputs = []
        self._fill(self._mic, microphones, self._db.get_setting(f"mic_device.{self.mode}"))
        self._fill(self._output, outputs, self._db.get_setting("output_device"))
        self._output.setEnabled(bool(outputs))
        if not outputs:
            self._output.addItem("Not available on this computer")

    @staticmethod
    def _fill(combo: QComboBox, devices: list[Device], remembered: str | None) -> None:
        combo.clear()
        for device in devices:
            combo.addItem(f"{device.name} (default)" if device.is_default else device.name, device.name)
        names = [d.name for d in devices]
        chosen = remembered if remembered in names else next((d.name for d in devices if d.is_default), None)
        if chosen in names:
            combo.setCurrentIndex(names.index(chosen))

    def _mode_changed(self, mode: str) -> None:
        self._db.set_setting("mode", mode)
        self.refresh_devices()  # the microphone choice is remembered per mode

    # Microphone check

    def _check_microphone(self) -> None:
        self._check_button.setEnabled(False)
        self._check_result.setText(f"Listening for {CHECK_SECONDS:.0f} seconds. Talk as you would in the meeting…")
        self._check_worker = _MicCheckWorker(self._mic.currentData(), self)
        self._check_worker.done.connect(self._check_done)
        self._check_worker.start()

    def _check_done(self, result) -> None:
        self._check_button.setEnabled(not self.is_recording)
        text = str(result) if isinstance(result, Exception) else result.message
        self._check_result.setText(text)
        if not isinstance(result, Exception):
            self._check_result.setToolTip(f"Voice {result.speech_dbfs:.0f} dB, background {result.noise_dbfs:.0f} dB, peak {result.peak_dbfs:.0f} dB")

    # Record and Stop

    def _toggle(self) -> None:
        if self.is_recording:
            self.stop()
        else:
            self.start()

    def _show_state(self, recording: bool) -> None:
        word = "Stop" if recording else "Record"
        self._button.setText(word)
        self._button_label.setText(word)
        self._pill.show_state(recording)

    @property
    def records_automatically(self) -> bool:
        """Recording starts without the reminder, because attendees are told another way (Settings)."""
        return auto_record_on(self._db)

    def start(self, detected: bool = False) -> None:
        """Record, once the reminder is acknowledged, or at once if recording is automatic.

        `detected`: offered because a Teams meeting started.
        """
        if self.is_recording:
            return
        automatic = self.records_automatically
        if not automatic and not confirm_recording(self, detected):
            return
        mic_name, output_name = self._mic.currentData(), self._output.currentData()
        try:
            mic = MicSource(mic_name)
        except CaptureError as error:
            QMessageBox.critical(self, "Cannot record", str(error))
            return
        system, warning = None, None
        try:
            system = system_capture.SystemSource(output_name) if system_capture else None
        except CaptureError as error:
            warning = str(error)

        folder = app_data_dir() / MEETINGS_DIR / datetime.now().strftime("%Y-%m-%d_%H%M%S")
        recorder = Recorder(folder, mic, system)
        try:
            recorder.start()
        except CaptureError as error:
            QMessageBox.critical(self, "Cannot record", str(error))
            return

        self._recorder, self._folder, self._detected = recorder, folder, detected
        self._started_at = datetime.now().astimezone().isoformat(timespec="seconds")
        self._db.set_setting(f"mic_device.{self.mode}", mic.device_name)
        if system is not None:
            self._db.set_setting("output_device", system.device_name)
        # Written now as well as at Stop, so a recording survives a crash and can still be processed.
        self._write_meeting(speaker_count=None, duration=None)
        self._set_controls_enabled(False)
        self._show_state(recording=True)
        self._status.setText(warning or "Recording.")
        self._warning = warning
        self._timer.start()
        if automatic:
            # No reminder was shown, so say that recording has started, in a note that needs no click.
            show_recording_notice(standing_notice(self._db), detected, self.stop)
        self.recording_started.emit(str(folder))

    def stop(self) -> None:
        if self._recorder is None:
            return
        hide_recording_notice()
        self._timer.stop()
        # Cleared before the prompt below: the meeting ending while it is open must not stop this twice.
        self._detected = False
        duration = self._recorder.stop()
        errors = self._recorder.errors()
        speaker_count = None
        if self._should_ask_count(duration):
            title, label = COUNT_PROMPTS[self.mode]
            text, ok = QInputDialog.getText(self, title, label)
            speaker_count = parse_speaker_count(text) if ok else None
        self._write_meeting(speaker_count, round(duration, 1))
        folder, self._recorder = self._folder, None
        self._set_controls_enabled(True)
        self._show_state(recording=False)
        for meter in self._meters.values():
            meter.clear()
        self._clock.setText(_CLOCK_AT_REST)
        self._status.setText("; ".join(f"Problem writing the {name} track: {e}" for name, e in errors.items()) or "Ready.")
        self.recorded.emit(str(folder))

    def _should_ask_count(self, seconds: float) -> bool:
        """Every time, unless the user chose to be asked only when it helps (Settings)."""
        if self._db.get_setting(COUNT_WHEN_NEEDED_SETTING, "0") != "1":
            return True
        owner = self._db.owner()
        return count_needed(self.mode, parse_names(self._names.toPlainText()), owner.name if owner else None, seconds)

    def _write_meeting(self, speaker_count: int | None, duration: float | None) -> None:
        owner = self._db.owner()
        meeting = {
            "mode": self.mode,
            "started_at": self._started_at,
            "duration": duration,
            "devices": self._recorder.devices,
            "speaker_count": speaker_count,
            "attendee_names": parse_names(self._names.toPlainText()),
            "owner": owner.name if owner else None,
        }
        (self._folder / MEETING_JSON).write_text(json.dumps(meeting, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _set_controls_enabled(self, enabled: bool) -> None:
        for widget in (*self._modes.values(), self._mic, self._check_button):
            widget.setEnabled(enabled)
        self._output.setEnabled(enabled and self._output.currentData() is not None)

    def _tick(self) -> None:
        recorder = self._recorder
        if recorder is None:
            return
        for name, level in recorder.levels().items():
            self._meters[name].setValue(int(max(0.0, min(_METER_RANGE_DB, _METER_RANGE_DB + level))))
        seconds = int(recorder.elapsed())
        self._clock.setText(f"{seconds // 3600:d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}")
        notes = []
        if self._detected:
            notes.append("Stops by itself when the Teams meeting ends.")
        if self._warning:
            notes.append(self._warning)
        elif self.mode == "own-laptop" and recorder.silent_seconds("system") > _SILENT_WARNING_SECONDS:
            notes.append(
                "No computer sound for a while. If people are talking in the call, check that "
                "\"Computer sound from\" is the device Teams plays through."
            )
        self._status.setText("\n".join(notes) or "Recording.")
