"""The record view: mode, devices, attendee names, level traces, Record and Stop (plan.md section 6).

When the user has signed in to Microsoft 365 (Settings), pressing Record also
looks up the calendar event happening now, and its invited people fill the
Attendees box if it is empty (graph_calendar.py).

While it records, the live notes under the form show what has been said so far: the draft the live
worker saves up to four times a second when it changes (pieces.save_draft), with speakers numbered as
the first speaker pass hears them. Words show within about a second of being said (streaming.py; a
few seconds with the quick draft, live.QuickNotes, when its model is not installed), first under
"Speaker ?"; on a track with several speakers the speaker pass reaches them some 30 seconds later and
numbers them. Without a live worker (switched off in Settings, or the models are not installed) there
are no live notes.

The worker is started ahead when this page is shown or Teams shows its "join" screen (`prepare_live`),
so the first words do not wait about five seconds for the live notes' model to load.
"""

import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from string import Template

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app import graph_calendar, remote
from app.capture import CaptureError, Device
from app.capture.live_feed import LIVE_SETTING, LiveFeed, Standby, models_ready
from app.capture.mic import MicSource, input_devices
from app.capture.mic import rescan as rescan_microphones
from app.capture.mic_check import CHECK_SECONDS, record_check
from app.capture.recorder import Recorder
from app.graph_calendar import CalendarError
from app.pipeline import pieces
from app.pipeline.nemotron import MAX_SPEAKERS as NEMOTRON_MAX_SPEAKERS
from app.pipeline.pieces import UNKNOWN_SPEAKER
from app.pipeline.run import (
    chosen_diarizer,
    diarized_tracks,
    fast_voiceprints_chosen,
    one_speaker,
    speaker_hints,
)
from app.pipeline.transcribe import DEFAULT_ENGINE, ENGINE_SETTING, usable_engine
from app.store.db import Database
from app.store.files import write_json
from app.store.ids import MEETING, new_uid
from app.store.paths import (
    LIVE_DIR,
    MEETING_JSON,
    MEETINGS_DIR,
    MODELS_DIR,
    app_data_dir,
    new_meeting_folder,
)

from . import theme
from .processing import clock_text, draft_lines, pipeline_python
from .record_parts import (
    DeviceChip,
    LevelBars,
    LiveBadge,
    LiveNotes,
    MicBadge,
    PeopleList,
    Person,
    PillButton,
    StatePill,
    clock_font,
)
from .recording_notice import hide_recording_notice, show_recording_notice
from .widgets import FlowLayout

if sys.platform == "win32":
    from app.capture import system_win as system_capture
elif sys.platform == "darwin":
    from app.capture import system_mac as system_capture
elif sys.platform.startswith("linux"):
    from app.capture import system_linux as system_capture
else:
    system_capture = None

MODE_LABELS = {"own-laptop": "Own device (Teams call)", "board-room": "Board room (everyone in one room)"}

# The number of people who spoke, entered only when the user processes a meeting again
# (main_window.reprocess); it is no longer asked on Stop. Nemotron, the default speaker model,
# is not given it, and on the three test recordings (14 Dec 2026) the transcripts came out
# the same without it. It still matters in two cases: 1 means a track holds one person and
# is not separated, and more than nemotron.MAX_SPEAKERS sends the meeting to pyannote.
COUNT_PROMPTS = {
    "own-laptop": (
        "How many other people spoke?",
        "Not counting you. A call with one other person is processed faster when you say so.\n"
        "Leave it blank if you are not sure.",
    ),
    "board-room": (
        "How many people spoke?",
        f"Everyone in the room, including you. With more than {NEMOTRON_MAX_SPEAKERS} people, the number lets\n"
        "the app tell them all apart. Leave it blank if you are not sure.",
    ),
}

# The devices the user picked, per meeting type for the microphone. Nothing saved, or "", means "whichever is the
# Windows default when recording starts": a headset plugged in for a call is then the one recorded. (Before
# this change the device used last time was saved under mic_device.<mode> and output_device and always won over the
# default, so a call on a headset recorded the laptop speakers, silent, if they were used last. Only the board
# room's table microphone is still read from there.)
MIC_CHOICE = "mic_choice.{mode}"
OUTPUT_CHOICE = "output_choice"
_OLD_ROOM_MIC = "mic_device.board-room"
# A second press of Record or Stop this soon after the first is the same click twice (a double-click).
_PRESS_GAP_SECONDS = 1.0

# The level traces show this many decibels below full scale.
_METER_RANGE_DB = 60
# In an online meeting, this long with no computer sound at all deserves a warning.
_SILENT_WARNING_SECONDS = 30.0
# Below these widths the view stacks: the stage above the form, then each label above its field.
# The view also stacks whenever the form and the stage would not fit side by side, whatever the fonts.
_STACK_BELOW = 760
_WRAP_BELOW = 520
_STAGE_MIN_WIDTH = 320
_LABELS_BESIDE_FROM = 1180  # the form's labels sit beside their fields from this width, and above them below it
_GAP = 16  # round the cards and between them
# Someone is "speaking now" while the live notes' last words are this recent.
_SPEAKING_SECONDS = 3.0

# The page in the People page's look: white cards with round corners on the page's pale colour.
_QSS = Template("""
QWidget#record_page { background: $bg; }
QFrame#rec_card { background: $panel; border: 1px solid $line; border-radius: 12px; }
QFrame#rec_rule { background: $line_soft; border: 0; }
QFrame#rec_chip { background: $raised; border: 0; border-radius: 13px; }
QFrame#rec_chip QLabel { color: $ink_2; }
QLabel#rec_title { font-size: 15pt; font-weight: 600; }
QLabel#rec_notes_title { font-size: 11pt; font-weight: 600; }
QLabel#rec_clock[recording="false"] { color: $muted; }
QTextBrowser#rec_notes { background: transparent; border: 0; }
QFrame#rec_person { background: transparent; border: 0; border-radius: 8px; }
QFrame#rec_person[speaking="true"] { background: $accent_soft; }
QLabel#rec_person_note { color: $muted; font-size: 8.25pt; }
QLabel#rec_person_note[speaking="true"] { color: $accent_ink; font-weight: 600; }
""")
_CLOCK_AT_REST = "0:00:00"
# How often the live notes look for a newer draft, in milliseconds. The worker saves one up to four times
# a second (live.DRAFT_EVERY_SECONDS); a look that finds none newer costs one file stat.
_NOTES_EVERY_MS = 200
_NOTES_WAITING = "Words appear here moments after they are said."
# The output of a live worker standing by, until it is told the meeting (in the app's data folder).
STANDBY_LOG = "live-standby.log"
# The live worker runs below other programs, so a busy computer gives the call its turn first and the notes
# wait (a 2-core laptop with three busy programs gave the worker a tenth of a core and no notes at all).
# Said so once the notes have got this far behind the recording, or once nothing at all has come this long.
_NOTES_BUSY_AFTER_SECONDS = 20.0
_NOTES_FIRST_WAIT_SECONDS = 60.0
_NOTES_BUSY = (
    "This computer is busy, so the live notes are {behind} behind and will catch up when it is less busy. "
    "The full transcript is still made after the meeting."
)
_NOTES_BUSY_NONE_YET = (
    "This computer is busy, so the live notes have not started yet. "
    "The full transcript is still made after the meeting."
)
_NOTES_STOPPED = (
    "Live notes stopped: this computer could not keep up while recording. "
    "The full transcript is still made after the meeting."
)


def same_start(first: str, second: str) -> int:
    """How many characters the two texts share at their start."""
    low, high = 0, min(len(first), len(second))
    while low < high:  # halving: each comparison is one quick look at a long stretch
        middle = (low + high + 1) // 2
        if first[:middle] == second[:middle]:
            low = middle
        else:
            high = middle - 1
    return low


def behind_text(seconds: float) -> str:
    """How far the live notes are behind the recording, roughly: "a few seconds", "about 40 s", "about 2 min"."""
    if seconds < 10:
        return "a few seconds"
    if seconds < 55:
        return f"about {int(round(seconds / 10) * 10)} s"
    return f"about {max(1, int(round(seconds / 60)))} min"


def speech_engine(db: Database) -> str:
    """The speech engine for a new recording: the one chosen in Settings, if it is installed."""
    return usable_engine(db.get_setting(ENGINE_SETTING, DEFAULT_ENGINE), MODELS_DIR)


def live_wanted(db: Database) -> bool:
    """Whether a recording gets a live worker: not when that is switched off (the `live_processing` setting),
    the speech model is not installed, or meetings are processed on the processing server, which leaves the
    laptop free during the call."""
    return db.get_setting(LIVE_SETTING, "1") == "1" and models_ready() and not remote.use_server(db)


def live_standby(db: Database) -> Standby | None:
    """A live worker to start ahead of the next recording (live_feed.Standby), or None when recordings get none."""
    if not live_wanted(db):
        return None
    return Standby(app_data_dir() / STANDBY_LOG, python=pipeline_python())


def live_feed(db: Database, folder: Path, mode: str, engine: str = DEFAULT_ENGINE) -> LiveFeed | None:
    """What starts on the processing while the meeting is recorded, so less is left to do afterwards.
    None when recordings get no live worker (`live_wanted`)."""
    if not live_wanted(db):
        return None
    return LiveFeed(
        folder,
        mode,
        python=pipeline_python(),
        engine=engine,
        diarizer=chosen_diarizer(db),
        voiceprints=fast_voiceprints_chosen(db),
    )


def calendar_lookup(db: Database):
    """A function that opens the user's Microsoft 365 calendar, to be called off the window's thread,
    or None when they have not signed in (Settings)."""
    found = graph_calendar.calendar_settings(db)
    if found is None:
        return None
    client_id, tenant = found
    data_dir = app_data_dir()
    return lambda: graph_calendar.open_signed_in(client_id, tenant, data_dir)


def one_speaker_tracks(mode: str, attendees: list[str], owner: str | None) -> list[str]:
    """The tracks the attendee names say hold one person, decided as the pipeline decides it (run.py)."""
    return [track for track in diarized_tracks(mode) if one_speaker(speaker_hints(mode, track, None, attendees, owner))]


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


class _CalendarWorker(QThread):
    """Asks the calendar off the window's thread: the answer can take a few seconds."""

    done = Signal(object)  # (CalendarMeeting or None, the account's email), or a CalendarError

    def __init__(self, open_calendar, online: bool, parent=None):
        super().__init__(parent)
        self._open_calendar = open_calendar
        self._online = online

    def run(self) -> None:
        try:
            calendar = self._open_calendar()
            self.done.emit((calendar.meeting_now(online=self._online), calendar.account()))
        except CalendarError as error:
            self.done.emit(error)
        except Exception as error:  # noqa: BLE001 - a failed lookup must never disturb the recording
            self.done.emit(CalendarError(f"The calendar could not be read ({type(error).__name__})."))


class _ScanRelay(QObject):
    """Brings the devices found by a scan in the background (RecordView._scan_devices) to the window's thread."""

    found = Signal(object)  # (microphones, outputs)


class RecordView(QWidget):
    recording_started = Signal(str)  # meeting folder
    recorded = Signal(str)  # meeting folder, once Stop is pressed and meeting.json is written
    recording_problem = Signal(str)  # a track stopped being written during the recording: say so at once

    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self._db = db
        self._recorder: Recorder | None = None
        self._reported: set[str] = set()  # tracks whose failure during this recording has been announced
        self._folder: Path | None = None
        self._worker = None  # (folder, LiveFeed): the live worker of the meeting just recorded, until it is taken
        self._standby: Standby | None = None  # a live worker started ahead of the next recording (`prepare_live`)
        self._engine = DEFAULT_ENGINE
        self._calendar_worker: _CalendarWorker | None = None
        self._calendar_meeting = None  # graph_calendar.CalendarMeeting for the recording, if one was found
        self._me: str | None = None  # the signed-in Microsoft 365 account
        self._started_at: str | None = None
        self._check_worker: _MicCheckWorker | None = None
        self._scan: threading.Thread | None = None  # reading the devices in the background (_scan_devices)
        self._scan_relay = _ScanRelay(self)
        self._scan_relay.found.connect(self._scanned)
        self._warning: str | None = None
        self._calendar_note = ""  # what the calendar look-up found, kept in the status while recording
        self._silence_reported = False
        self._last_press = 0.0  # time.monotonic() of the last Record or Stop
        self._detected = False
        self._stacked: bool | None = None
        self._chip_room = 220  # how wide a device's name may be in the heading, in pixels

        self.setObjectName("record_page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)  # the page's pale colour round the cards

        # The heading, like a meeting's: the badge, what is happening, and the meeting type and the two devices
        # as chips, each device with its level meter in it. The meters lie flat until Record.
        self._meters = {
            "mic": LevelBars("wave_mic", _METER_RANGE_DB),
            "system": LevelBars("wave_sys", _METER_RANGE_DB),
        }
        self._meters["mic"].setAccessibleName("Microphone level")
        self._meters["system"].setAccessibleName("Computer sound level")
        self._badge = MicBadge()
        self._title = QLabel("New recording")
        self._title.setObjectName("rec_title")
        self._mode_chip = DeviceChip("user")
        self._mic_chip = DeviceChip("mic", self._meters["mic"])
        self._output_chip = DeviceChip("speaker", self._meters["system"])
        chips_box = QWidget()
        chips = FlowLayout(chips_box, spacing=6)
        for chip in (self._mode_chip, self._mic_chip, self._output_chip):
            chips.addWidget(chip)
        self._pill = StatePill()
        heading = QVBoxLayout()
        heading.setSpacing(8)
        heading.addWidget(self._title)
        heading.addWidget(chips_box)
        header = QFrame()
        header.setObjectName("rec_card")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 10, 20, 10)  # the badge keeps room round it for its pulse
        header_layout.setSpacing(10)
        header_layout.addWidget(self._badge, 0, Qt.AlignmentFlag.AlignVCenter)
        header_layout.addLayout(heading, 1)
        header_layout.addWidget(self._pill, 0, Qt.AlignmentFlag.AlignVCenter)

        # The setup form
        self._modes = {mode: QPushButton(label) for mode, label in MODE_LABELS.items()}
        choice = QButtonGroup(self)
        self._mode_box = QVBoxLayout()
        self._mode_box.setSpacing(0)
        for button, edge in zip(self._modes.values(), ("top", "bottom")):
            button.setCheckable(True)
            button.setProperty("segmented", "true")
            button.setProperty("seg", edge)
            choice.addButton(button)
            self._mode_box.addWidget(button)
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
        # Only a device the user picks is remembered; otherwise the Windows default is used (MIC_CHOICE).
        self._mic.activated.connect(self._mic_picked)
        self._output.activated.connect(self._output_picked)
        for box in (self._mic, self._output):
            box.currentIndexChanged.connect(self._show_device_chips)
        self._names = QPlainTextEdit()
        self._names.setPlaceholderText("One name per line. After the meeting these become one-click choices when naming each voice.")
        self._names.setMinimumHeight(96)
        self._names.setMaximumHeight(160)
        self._names.textChanged.connect(self._names_changed)

        self._form = QFormLayout()
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setHorizontalSpacing(16)
        self._form.setVerticalSpacing(14)
        self._form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        mic_field = QVBoxLayout()  # the hint or the check's answer sits under the microphone, in the same row
        mic_field.setSpacing(8)
        mic_field.addLayout(self._mic_row)
        mic_field.addWidget(self._check_result)
        for text, field in (
            ("Meeting type", self._mode_box),
            ("Microphone", mic_field),
            ("Computer sound from", self._output),
            ("Attendees", self._names),
        ):
            label = QLabel(text)
            label.setProperty("role", "field")
            self._form.addRow(label, field)
        # The live notes, under the attendees while recording: the devices are fixed then, and shown in the heading
        notes_heading = QLabel("Live notes")
        notes_heading.setObjectName("rec_notes_title")
        self._live_badge = LiveBadge()
        notes_top = QHBoxLayout()
        notes_top.setSpacing(10)
        notes_top.addWidget(notes_heading)
        notes_top.addWidget(self._live_badge)
        notes_top.addStretch()
        self._notes_state = QLabel(_NOTES_WAITING)
        self._notes_state.setProperty("role", "small")
        self._notes_state.setWordWrap(True)
        self.notes = LiveNotes()
        self.notes.setObjectName("rec_notes")
        self.notes.setMinimumHeight(160)
        self.notes.setAccessibleName("Live notes")
        self._notes_box = QWidget()
        notes_layout = QVBoxLayout(self._notes_box)
        notes_layout.setContentsMargins(0, 0, 0, 4)
        notes_layout.setSpacing(6)
        rule = QFrame()
        rule.setObjectName("rec_rule")
        rule.setFixedHeight(1)
        notes_layout.addLayout(notes_top)
        notes_layout.addWidget(self._notes_state)
        notes_layout.addWidget(self.notes, 1)
        notes_layout.addSpacing(8)
        notes_layout.addWidget(rule)  # the attendees, still to edit, under it
        self._notes_box.hide()
        self._notes_stamp: tuple | None = None
        self._notes_text = ""  # the text the notes show
        self._notes_until: float | None = None  # where in the recording the draft's last words end
        self._notes_heard: float | None = None  # how far into the recording the live notes have got
        self._last_turn: tuple[str, str, float] | None = None  # who spoke last in the draft, on which track, until when
        self._notes_timer = QTimer(self)
        self._notes_timer.setInterval(_NOTES_EVERY_MS)
        self._notes_timer.timeout.connect(self._refresh_notes)

        self._form_side = QFrame()
        self._form_side.setObjectName("rec_card")
        form_layout = QVBoxLayout(self._form_side)
        form_layout.setContentsMargins(22, 20, 22, 20)
        form_layout.setSpacing(14)
        form_layout.addWidget(self._notes_box, 1)  # while recording, the notes come first and take the spare height
        form_layout.addLayout(self._form)
        self._form_rest = QWidget()  # otherwise it goes under the form, not between its rows
        form_layout.addWidget(self._form_rest, 1)

        # The sidebar: the clock beside Record and Stop, then who is here, and who is speaking while recording
        self._clock = QLabel(_CLOCK_AT_REST)
        self._clock.setFont(clock_font())
        self._clock.setObjectName("rec_clock")
        self._clock.setAccessibleName("Time recorded")
        self._clock.setProperty("recording", "false")
        self._status = QLabel("Ready.")
        self._status.setProperty("role", "small")
        self._status.setWordWrap(True)
        self._button = PillButton("Record")
        self._button.clicked.connect(self._toggle)
        clock_row = QHBoxLayout()
        clock_row.setSpacing(12)
        clock_row.addWidget(self._clock, 1, Qt.AlignmentFlag.AlignVCenter)
        clock_row.addWidget(self._button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._people_caption = QLabel("ATTENDEES")
        self._people_caption.setProperty("role", "caption")
        self._people_caption.setFont(theme.spaced_capitals(self._people_caption.font()))
        self._people = PeopleList(_METER_RANGE_DB)
        self._people_note = QLabel("Speakers are numbered about 30 seconds after they first speak, and named after the meeting.")
        self._people_note.setProperty("role", "small")
        self._people_note.setWordWrap(True)
        self._people_note.hide()
        side_rule = QFrame()
        side_rule.setObjectName("rec_rule")
        side_rule.setFixedHeight(1)

        self._stage = QFrame()
        self._stage.setObjectName("rec_card")
        stage_layout = QVBoxLayout(self._stage)
        stage_layout.setContentsMargins(20, 18, 20, 18)
        stage_layout.setSpacing(10)
        stage_layout.addLayout(clock_row)
        stage_layout.addWidget(self._status)
        stage_layout.addSpacing(4)
        stage_layout.addWidget(side_rule)
        stage_layout.addSpacing(4)
        stage_layout.addWidget(self._people_caption)
        stage_layout.addWidget(self._people)
        stage_layout.addWidget(self._people_note)
        stage_layout.addStretch(1)

        # Side by side in a wide window, stacked in a narrow one; it scrolls when the window is short.
        self._body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(_GAP)
        inside = QWidget()
        inside_layout = QVBoxLayout(inside)
        inside_layout.setContentsMargins(_GAP, _GAP, _GAP, _GAP)
        inside_layout.setSpacing(_GAP)
        inside_layout.addWidget(header)
        inside_layout.addLayout(self._body, 1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(inside)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._scroll, 1)
        self._arrange()

        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)

        self.refresh_devices()
        self._show_mode_chip()
        self._show_attendees()
        self.restyle()

    def restyle(self) -> None:
        """Redraw what takes its colours from the look: called when the look is switched."""
        self.setStyleSheet(_QSS.substitute(theme.tokens()))
        for chip in (self._mode_chip, self._mic_chip, self._output_chip):
            chip.restyle()
        self._people.restyle()
        self.notes.restyle()
        self.update()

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

    def _side_by_side_width(self) -> int:
        """The narrowest the view can be with the form beside the stage and nothing cut off.

        Measured, not fixed: the form's labels and buttons grow with the font and the display scaling.
        """
        return (
            self._form_side.minimumSizeHint().width()
            + _STAGE_MIN_WIDTH
            + 3 * _GAP  # either side of the cards and between them
            + self._scroll.verticalScrollBar().sizeHint().width()
            + 2 * self._scroll.frameWidth()
        )

    def _arrange(self) -> None:
        wrap = self.width() < _WRAP_BELOW
        # Beside the sidebar the form is narrow: its labels go above their fields, so the two still fit side by side.
        labels_above = self.width() < _LABELS_BESIDE_FROM
        self._form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows if labels_above else QFormLayout.RowWrapPolicy.DontWrapRows)
        self._mic_row.setDirection(QBoxLayout.Direction.TopToBottom if wrap else QBoxLayout.Direction.LeftToRight)
        # Measured after the wrap is set; below _WRAP_BELOW the view is stacked whatever the measure says.
        stacked = self.width() < max(_STACK_BELOW, self._side_by_side_width())
        if stacked == self._stacked:
            return
        # In a narrow window the heading keeps to its width: shorter device names, and the badge alone says Recording.
        self._chip_room = 96 if stacked else 220
        self._show_device_chips()
        self._show_mode_chip()
        self._pill.setVisible(not stacked)
        self._stacked = stacked
        for side in (self._form_side, self._stage):
            self._body.removeWidget(side)
        if stacked:
            # The clock and Record come first: the devices need no choosing (the Windows default, or the one picked).
            self._body.setDirection(QBoxLayout.Direction.TopToBottom)
            self._body.addWidget(self._stage)
            self._body.addWidget(self._form_side, 1)
        else:
            self._body.setDirection(QBoxLayout.Direction.LeftToRight)
            self._body.addWidget(self._form_side, 3)
            self._body.addWidget(self._stage, 2)
        self._stage.setMinimumWidth(0 if stacked else _STAGE_MIN_WIDTH)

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

    def refresh_devices(self, rescan: bool = False) -> None:
        """List the devices again. `rescan`: read the microphones afresh too, so one plugged in since the app
        started is there (and is chosen, when it is now the Windows default)."""
        self.wait_for_scan()
        self._show_devices(*self._read_devices(rescan and not self.is_recording))

    @staticmethod
    def _read_devices(rescan: bool) -> tuple[list[Device], list[Device]]:
        """The microphones and the outputs whose sound can be recorded, read from the sound system."""
        if rescan:
            rescan_microphones()
        try:
            microphones = input_devices()
        except Exception:  # no sound system at all
            microphones = []
        try:
            outputs = system_capture.output_devices() if system_capture else []
        except Exception:
            outputs = []
        return microphones, outputs

    def _scan_devices(self) -> None:
        """Read the devices again in the background, as the page is shown: asking Windows takes a tenth of a
        second, which every visit to the page waited for. The lists are filled in once it answers."""
        if self._scan is not None and self._scan.is_alive():
            return
        relay = self._scan_relay

        def scan():
            found = RecordView._read_devices(True)
            try:
                relay.found.emit(found)
            except RuntimeError:  # the page went while Windows answered
                pass

        self._scan = threading.Thread(target=scan, name="device scan", daemon=True)
        self._scan.start()

    def _scanned(self, found) -> None:
        if not self.is_recording:
            self._show_devices(*found)

    def wait_for_scan(self) -> None:
        """Let a scan in the background finish first: it restarts the sound system, which must not happen
        as a microphone is opened or listed."""
        if self._scan is not None:
            self._scan.join()
            self._scan = None

    def _show_devices(self, microphones: list[Device], outputs: list[Device]) -> None:
        self._fill(self._mic, microphones, self._mic_choice())
        self._fill(self._output, outputs, self._db.get_setting(OUTPUT_CHOICE))
        self._output.setEnabled(bool(outputs) and not self.is_recording)
        if not outputs:
            self._output.addItem("Not available on this computer")

    def _mic_choice(self) -> str | None:
        chosen = self._db.get_setting(MIC_CHOICE.format(mode=self.mode))
        if chosen is None and self.mode == "board-room":
            chosen = self._db.get_setting(_OLD_ROOM_MIC)  # the room's table microphone, saved by earlier versions
        return chosen

    @staticmethod
    def _picked(combo: QComboBox, index: int) -> str:
        """What to remember of a pick: the device's name, or "" for the one marked as the default, which
        means "the default", so a device plugged in later and made the default is followed."""
        name = combo.itemData(index)
        return "" if name is None or combo.itemText(index).endswith(" (default)") else name

    def _mic_picked(self, index: int) -> None:
        self._db.set_setting(MIC_CHOICE.format(mode=self.mode), self._picked(self._mic, index))

    def _output_picked(self, index: int) -> None:
        self._db.set_setting(OUTPUT_CHOICE, self._picked(self._output, index))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.is_recording:
            self._scan_devices()  # a headset may have been plugged in since
            self.prepare_live()  # Record may be next

    # A live worker standing by

    def prepare_live(self) -> None:
        """Start a live worker ahead of the recording, so the live notes' first words show about a second
        after Record rather than five or more. It costs about 0.75 GB of memory while it waits, and goes by
        itself after ten minutes (live_feed.Standby). Called when this page is shown, and when Teams shows
        its "join" screen (main_window)."""
        if self.is_recording or (self._standby is not None and self._standby.usable):
            return
        self.drop_standby()
        standby = live_standby(self._db)
        if standby is not None and standby.start():
            self._standby = standby

    def drop_standby(self) -> None:
        """Let the worker standing by go, if there is one (the app is quitting, or it is not wanted)."""
        standby, self._standby = self._standby, None
        if standby is not None:
            standby.close()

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
        self._show_mode_chip()

    # The heading's chips and the sidebar's people

    def _show_mode_chip(self) -> None:
        online = self.mode == "own-laptop"
        self._mode_chip.set_icon("said" if online else "user")
        self._mode_chip.set_text("Teams call" if online else "Board room")

    def _show_device_chips(self) -> None:
        """Name the chosen microphone and output in the heading's chips, without "(default)"."""
        for chip, box, absent in ((self._mic_chip, self._mic, "No microphone"), (self._output_chip, self._output, "No computer sound")):
            text = box.currentText().removesuffix(" (default)") if box.currentData() is not None else absent
            chip.set_text(text, self._chip_room)

    def _owner_name(self) -> str:
        owner = self._db.owner()
        return owner.name if owner else "You"

    def _names_changed(self) -> None:
        if not self.is_recording:
            self._show_attendees()

    def _show_attendees(self) -> None:
        """Before recording, the sidebar lists you and the attendees typed in."""
        self._people_caption.setText("ATTENDEES")
        self._people_note.hide()
        owner = self._owner_name()
        people = [Person("owner", owner, 0, "You" if owner != "You" else "")]
        for number, name in enumerate(parse_names(self._names.toPlainText()), start=1):
            if name != owner:
                people.append(Person(f"name:{name}", name, number, "Invited"))
        self._people.show_people(people)

    def _show_heard(self, turns: list[dict]) -> None:
        """While recording, the sidebar lists the voices the live notes have heard, you first, numbered as the
        notes number them, and remembers who spoke last so `_tick` can mark them while they speak."""
        owner = self._owner_name()
        people = {"owner": Person("owner", owner, 0, "You" if owner != "You" else "", "mic" if self.mode == "own-laptop" else None)}
        numbers: dict[tuple[str, str], int] = {}
        for turn in turns:  # numbered as processing.draft_lines numbers them, so the list matches the notes
            key = (turn["track"], turn["speaker"])
            if turn["speaker"] == "OWNER":
                people["owner"].track = turn["track"]
            elif turn["speaker"] != UNKNOWN_SPEAKER:
                number = numbers.setdefault(key, len(numbers) + 1)
                people.setdefault(f"{key[0]}/{key[1]}", Person(f"{key[0]}/{key[1]}", f"Speaker {number}", number, "Voice heard", turn["track"]))
        last = max(turns, key=lambda turn: turn["end"]) if turns else None
        if last is not None:
            if last["speaker"] == "OWNER":
                key = "owner"
            elif last["speaker"] == UNKNOWN_SPEAKER:
                key = "?"
                people["?"] = Person("?", "Speaker ?", 0, "New voice", last["track"])
            else:
                key = f"{last['track']}/{last['speaker']}"
            self._last_turn = (key, last["track"], last["end"])
        self._people.show_people(list(people.values()))

    # Microphone check

    def _check_microphone(self) -> None:
        self.wait_for_scan()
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
        # A double-click is two clicks: without this it started a recording and stopped it at once, or
        # stopped one and started another that nobody meant to make.
        now = time.monotonic()
        if now - self._last_press < _PRESS_GAP_SECONDS:
            return
        self._last_press = now
        if self.is_recording:
            self.stop()
        else:
            self.start()

    def _show_state(self, recording: bool) -> None:
        self._button.setText("Stop" if recording else "Record")
        self._pill.show_state(recording)
        self._badge.set_recording(recording)
        self._title.setText("Recording now" if recording else "New recording")
        theme.restyle(self._clock, recording="true" if recording else "false")
        # While recording the devices are fixed and named in the heading: only the attendees stay to edit.
        for row in range(self._form.rowCount() - 1):
            self._form.setRowVisible(row, not recording)

    def start(self, detected: bool = False) -> None:
        """Record, at once and without a question.

        `detected`: started because a Teams meeting started, not by the user.
        """
        if self.is_recording:
            return
        # The devices as they are now, not as they were when the window opened: a call joined on a headset
        # plugged in since then records that headset and the sound Teams plays through it.
        self.refresh_devices(rescan=True)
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

        folder = new_meeting_folder(app_data_dir() / MEETINGS_DIR, datetime.now())  # never one already used
        engine = speech_engine(self._db)
        live = live_feed(self._db, folder, self.mode, engine)
        standby, self._standby = self._standby, None
        if isinstance(live, LiveFeed):
            live.use_standby(standby)  # taken over when the recording starts, if it can be used
        elif standby is not None:
            standby.close()
        recorder = Recorder(folder, mic, system, live=live)
        try:
            recorder.start()
        except CaptureError as error:
            QMessageBox.critical(self, "Cannot record", str(error))
            return

        self._recorder, self._folder, self._detected, self._engine = recorder, folder, detected, engine
        self._reported: set[str] = set()  # tracks whose failure has been announced
        self._started_at = datetime.now().astimezone().isoformat(timespec="seconds")
        self._uid = new_uid(MEETING)  # the meeting's permanent id: the list takes it from meeting.json
        self._last_press = time.monotonic()  # started from Teams or the tray counts too
        self._calendar_note, self._silence_reported = "", False
        self._calendar_meeting = None
        # Written now as well as at Stop, so a recording survives a crash and can still be processed.
        self._write_meeting(speaker_count=None, duration=None)
        self._write_hints()
        self._look_up_calendar()
        self._set_controls_enabled(False)
        self._show_state(recording=True)
        self._status.setText(warning or "Recording.")
        self._warning = warning
        self._timer.start()
        self._begin_notes(recorder.live is not None)
        if detected:
            # The user did not press Record, so say that recording has started, in a note that needs no click.
            show_recording_notice(self.stop)
        self.recording_started.emit(str(folder))

    def stop(self) -> None:
        if self._recorder is None:
            return
        hide_recording_notice()
        self._timer.stop()
        self._end_notes()  # the page of the meeting being processed shows the draft from here on
        self._detected = False
        self._last_press = time.monotonic()  # stopped from the note, the tray or Teams counts too
        recorder = self._recorder
        duration = recorder.stop()
        errors = dict(recorder.errors())
        try:
            self._write_meeting(speaker_count=None, duration=round(duration, 1))
        except OSError as error:
            # The details written at Record are still there, so the meeting can be processed; only its length
            # is missing. Whatever happens, the view must leave the recording state.
            errors["meeting details"] = str(error)
        # The live worker was told when the recording stopped. It waits, with its models in memory,
        # for whoever processes the meeting to take it (`take_worker`) and have it finish the job.
        live = recorder.hand_over_live()
        self._worker = (str(self._folder), live) if live is not None else None
        folder, self._recorder = self._folder, None
        self._set_controls_enabled(True)
        self._show_state(recording=False)
        for meter in self._meters.values():
            meter.clear()
        self._show_attendees()
        self._clock.setText(_CLOCK_AT_REST)
        self._status.setText("; ".join(f"Problem writing the {name}: {e}" if name == "meeting details" else f"Problem writing the {name} track: {e}" for name, e in errors.items()) or "Ready.")
        self.recorded.emit(str(folder))
        # Nobody took the worker: the meeting is waiting its turn, or the app is quitting. It saves what
        # it found and goes, and the meeting is processed from that, as it always was before.
        leftover = self.take_worker(str(folder))
        if leftover is not None:
            leftover.close()
            leftover.wait()

    def take_worker(self, folder: str):
        """The live worker of the meeting just recorded in `folder`, still running, or None.
        Whoever takes it must have it finish the meeting, or close it."""
        if self._worker is None or self._worker[0] != str(folder):
            return None
        (_, live), self._worker = self._worker, None
        return live

    def _write_meeting(self, speaker_count: int | None, duration: float | None) -> None:
        owner = self._db.owner()
        meeting = {
            "uid": self._uid,
            "mode": self.mode,
            "started_at": self._started_at,
            "duration": duration,
            "devices": self._recorder.devices,
            "speaker_count": speaker_count,
            "attendee_names": parse_names(self._names.toPlainText()),
            "owner": owner.name if owner else None,
            "speech_engine": self._engine,
        }
        if self._calendar_meeting is not None:
            meeting["calendar"] = self._calendar_meeting.to_json(self._me)
        write_json(self._folder / MEETING_JSON, meeting)

    def _write_hints(self) -> None:
        """Tell the live worker which tracks hold one person, from the names known now."""
        owner = self._db.owner()
        attendees = parse_names(self._names.toPlainText())
        try:
            pieces.save_hints(self._folder, one_speaker_tracks(self.mode, attendees, owner.name if owner else None))
        except OSError:
            pass  # the worker then separates speakers; the pipeline still decides correctly afterwards

    def _look_up_calendar(self) -> None:
        open_calendar = calendar_lookup(self._db)
        if open_calendar is None:
            return
        self._calendar_worker = _CalendarWorker(open_calendar, online=self.mode == "own-laptop", parent=self)
        self._calendar_worker.done.connect(self._calendar_answered)
        self._calendar_worker.start()

    def _calendar_answered(self, result) -> None:
        if self._recorder is None:
            return  # the recording has already stopped
        if isinstance(result, CalendarError):
            # Kept, not just shown: the status is written afresh ten times a second while recording (_tick).
            self._calendar_note = f"Calendar: {result}"
            self._tick()  # shown now, and on every tick after
            return
        meeting, self._me = result
        if meeting is None:
            return
        self._calendar_meeting = meeting
        names = meeting.names(self._me)
        if names and not parse_names(self._names.toPlainText()):
            self._names.setPlainText("\n".join(names))
            self._calendar_note = f"Attendees from the calendar: {meeting.subject}."
            self._tick()
        self._write_meeting(speaker_count=None, duration=None)
        self._write_hints()

    # Live notes

    def _begin_notes(self, live: bool) -> None:
        """Show the live notes for the recording just started, if a live worker is making them."""
        self.notes.clear()
        self._notes_stamp = self._notes_until = self._notes_heard = None
        self._notes_text = ""
        self._notes_state.setText(_NOTES_WAITING)
        self._notes_box.setVisible(live)
        self._form_rest.setVisible(not live)
        self._last_turn = None
        self.notes.owner = self._owner_name()
        self.notes.set_live(live)
        self._live_badge.set_live(live)
        if live:
            # Who is speaking comes from the live notes: without them the sidebar keeps the attendees.
            self._people_caption.setText("SPEAKING NOW")
            self._people_note.show()
            self._show_heard([])
            self._notes_timer.start()

    def _end_notes(self) -> None:
        self._notes_timer.stop()
        self._notes_box.hide()
        self._form_rest.show()
        self.notes.set_live(False)
        self._live_badge.set_live(False)
        self.notes.clear()
        self._notes_text = ""
        self._last_turn = None

    def _refresh_notes(self) -> None:
        """Show the worker's newest draft, and how far behind the recording it is."""
        recorder = self._recorder
        if recorder is None or self._folder is None:
            return
        path = self._folder / LIVE_DIR / pieces.DRAFT_FILE
        try:
            info = path.stat()
            stamp = (info.st_mtime_ns, info.st_size)
        except OSError:
            stamp = None
        if stamp is not None and stamp != self._notes_stamp:
            turns, heard = pieces.load_draft_info(self._folder)
            if turns is not None:  # one that cannot be read now is read at the next look
                self._notes_stamp = stamp
                if heard is not None:
                    self._notes_heard = heard
            if turns:
                self._notes_until = max(turn["end"] for turn in turns)
                bar = self.notes.verticalScrollBar()
                following = bar.value() >= bar.maximum() - 4  # at the foot: keep up with the new words
                place = bar.value()
                text = "\n\n".join(draft_lines(turns, self.notes.owner))
                shown = self._notes_text
                if text != shown:
                    # Several times a second only the end changes: new words, a full stop added to the last
                    # ones, a speaker's number in place of "Speaker ?". Write the notes again from the first
                    # character that differs, rather than lay out an hour's notes each time; the new words fade in.
                    self.notes.show_text(text, same_start(shown, text))
                self._notes_text = text
                self._show_heard(turns)
                bar.setValue(bar.maximum() if following else place)
        live = recorder.live
        busy = self._notes_busy(recorder.elapsed())
        if live is None or not live.running:
            self._notes_state.setText(_NOTES_STOPPED)
        elif busy is not None:
            self._notes_state.setText(busy)
        elif self._notes_until is not None:
            behind = max(0.0, recorder.elapsed() - self._notes_until)
            self._notes_state.setText(
                f"A draft, up to {clock_text(self._notes_until)}: {behind_text(behind)} behind. "
                "Speaker ? is someone not yet told apart. Who said what can still change, "
                "and names are added after the meeting."
            )

    def _notes_busy(self, elapsed: float) -> str | None:
        """What to say when a busy computer is holding the live notes back, or None."""
        if self._notes_heard is not None:
            late = elapsed - self._notes_heard
            if late > _NOTES_BUSY_AFTER_SECONDS:
                return _NOTES_BUSY.format(behind=behind_text(late)) if self._notes_until is not None else _NOTES_BUSY_NONE_YET
            return None
        if self._notes_until is None and elapsed > _NOTES_FIRST_WAIT_SECONDS:
            return _NOTES_BUSY_NONE_YET  # not a word, nor a draft saying how far the notes have got
        return None

    def _set_controls_enabled(self, enabled: bool) -> None:
        for widget in (*self._modes.values(), self._mic, self._check_button):
            widget.setEnabled(enabled)
        self._output.setEnabled(enabled and self._output.currentData() is not None)

    def _tick(self) -> None:
        recorder = self._recorder
        if recorder is None:
            return
        levels = {name: int(max(0.0, min(_METER_RANGE_DB, _METER_RANGE_DB + level))) for name, level in recorder.levels().items()}
        for name, level in levels.items():
            self._meters[name].setValue(level)
        # Whoever the live notes heard last is speaking while their words are recent; their meter shows their track.
        speaking = self._last_turn
        if speaking is not None and recorder.elapsed() - speaking[2] <= _SPEAKING_SECONDS:
            self._people.set_speaking(speaking[0], levels.get(speaking[1]))
        else:
            self._people.set_speaking(None)
        seconds = int(recorder.elapsed())
        self._clock.setText(f"{seconds // 3600:d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}")
        notes = []
        errors = recorder.errors()
        for name, error in errors.items():
            notes.append(f"Problem writing the {name} track: {error}. It is no longer being recorded.")
        if set(errors) - self._reported:
            self._reported |= set(errors)
            self.recording_problem.emit(
                f"The {' and '.join(sorted(errors))} track stopped recording: {'; '.join(errors.values())}"
            )
        if self._detected:
            notes.append("Stops by itself when the Teams meeting ends.")
        if self._warning:
            notes.append(self._warning)
        elif self.mode == "own-laptop" and recorder.silent_seconds("system") > _SILENT_WARNING_SECONDS:
            notes.append(
                "No computer sound for a while. If people are talking in the call, check that "
                "\"Computer sound from\" is the device Teams plays through."
            )
            if not self._silence_reported:
                # Once, by the clock as well: during a call the window is usually behind Teams.
                self._silence_reported = True
                self.recording_problem.emit(
                    f"No sound from \"{self._output.currentText()}\" for {_SILENT_WARNING_SECONDS:.0f} seconds. "
                    "If people are talking in the call, Teams may be playing through another device: "
                    "open Afterword and check \"Computer sound from\"."
                )
        if self._calendar_note:
            notes.append(self._calendar_note)
        self._status.setText("\n".join(notes) or "Recording.")
