"""The record view: mode, devices, attendee names, level meters, Record and Stop (plan.md section 6)."""

import json
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.capture import CaptureError, Device
from app.capture.mic import MicSource, input_devices
from app.capture.mic_check import CHECK_SECONDS, record_check
from app.capture.recorder import Recorder
from app.store.db import Database
from app.store.paths import MEETING_JSON, MEETINGS_DIR, app_data_dir

from .consent import confirm_recording

if sys.platform == "win32":
    from app.capture import system_win as system_capture
elif sys.platform == "darwin":
    from app.capture import system_mac as system_capture
else:
    system_capture = None

MODE_LABELS = {"own-laptop": "Own laptop (Teams call)", "board-room": "Board room (everyone in one room)"}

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

# The meters show this many decibels below full scale.
_METER_RANGE_DB = 60
# In an online meeting, this long with no computer sound at all deserves a warning.
_SILENT_WARNING_SECONDS = 30.0


def parse_names(text: str) -> list[str]:
    """Attendee names, one per line."""
    return [line.strip() for line in text.splitlines() if line.strip()]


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

        self._modes = {mode: QRadioButton(label) for mode, label in MODE_LABELS.items()}
        self._modes[db.get_setting("mode", "own-laptop")].setChecked(True)
        mode_row = QHBoxLayout()
        for mode, button in self._modes.items():
            button.toggled.connect(lambda checked, m=mode: checked and self._mode_changed(m))
            mode_row.addWidget(button)
        mode_row.addStretch()

        self._mic = QComboBox()
        self._check_button = QPushButton("Check microphone")
        self._check_button.clicked.connect(self._check_microphone)
        self._check_result = QLabel("Use a wired or USB headset for Teams calls, and a table microphone in the board room.")
        self._check_result.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        mic_row = QHBoxLayout()
        mic_row.addWidget(self._mic, 1)
        mic_row.addWidget(self._check_button)

        self._output = QComboBox()
        self._names = QPlainTextEdit()
        self._names.setPlaceholderText("One name per line. After the meeting these become one-click choices when naming each voice.")
        self._names.setMaximumHeight(120)

        form = QFormLayout()
        form.addRow("Meeting type", mode_row)
        form.addRow("Microphone", mic_row)
        form.addRow("", self._check_result)
        form.addRow("Computer sound from", self._output)
        form.addRow("Attendees", self._names)

        self._meters = {"mic": self._meter(), "system": self._meter()}
        form.addRow("Microphone level", self._meters["mic"])
        form.addRow("Computer sound level", self._meters["system"])

        self._button = QPushButton("Record")
        self._button.setMinimumHeight(44)
        self._button.clicked.connect(self._toggle)
        self._status = QLabel("Ready.")
        self._status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self._button)
        layout.addWidget(self._status)
        layout.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)

        self.refresh_devices()

    @staticmethod
    def _meter() -> QProgressBar:
        meter = QProgressBar()
        meter.setRange(0, _METER_RANGE_DB)
        meter.setTextVisible(False)
        return meter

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

    def start(self, detected: bool = False) -> None:
        """Record, once the reminder is acknowledged. `detected`: offered because a Teams meeting started."""
        if self.is_recording or not confirm_recording(self, detected):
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
        self._button.setText("Stop")
        self._status.setText(warning or "Recording.")
        self._warning = warning
        self._timer.start()
        self.recording_started.emit(str(folder))

    def stop(self) -> None:
        if self._recorder is None:
            return
        self._timer.stop()
        # Cleared before the prompt below: the meeting ending while it is open must not stop this twice.
        self._detected = False
        duration = self._recorder.stop()
        errors = self._recorder.errors()
        title, label = COUNT_PROMPTS[self.mode]
        text, ok = QInputDialog.getText(self, title, label)
        speaker_count = parse_speaker_count(text) if ok else None
        self._write_meeting(speaker_count, round(duration, 1))
        folder, self._recorder = self._folder, None
        self._set_controls_enabled(True)
        self._button.setText("Record")
        for meter in self._meters.values():
            meter.setValue(0)
        self._status.setText("; ".join(f"Problem writing the {name} track: {e}" for name, e in errors.items()) or "Ready.")
        self.recorded.emit(str(folder))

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
        text = f"Recording  {seconds // 3600:d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
        if self._detected:
            text += "\nStops by itself when the Teams meeting ends."
        if self._warning:
            text += f"\n{self._warning}"
        elif self.mode == "own-laptop" and recorder.silent_seconds("system") > _SILENT_WARNING_SECONDS:
            text += (
                "\nNo computer sound for a while. If people are talking in the call, check that "
                "\"Computer sound from\" is the device Teams plays through."
            )
        self._status.setText(text)
