"""Settings, on six pages chosen from a list down the left: General (the owner's name, starting at login,
installing a newer version from its zip file), Recording (Teams meeting detection, processing during the
meeting, how long recordings are kept), Names and vocabulary (the vocabulary list, the naming thresholds), Processing server (making
transcripts on the organisation's server), Microsoft 365 (the calendar, Teams transcripts) and the AI service
for summaries and corrections. The saved voices are on the People page."""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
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
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import (
    __version__,
    ai,
    autostart,
    corrections,
    keep_recordings,
    learned_words,
    library_meetings,
    library_sync,
    remote,
    summary,
    updates,
)
from app.capture import teams
from app import graph_calendar
from app.capture.live_feed import LIVE_SETTING
from app.pipeline.nemotron import MAX_SPEAKERS as NEMOTRON_MAX_SPEAKERS
from app.pipeline.run import DEFAULT_DIARIZER, DIARIZER_SETTING, chosen_diarizer, fast_voiceprints_chosen
from app.pipeline.transcribe import DEFAULT_ENGINE, ENGINE_SETTING
from app.pipeline.voiceprints import FAST_SETTING, MATCH_MARGIN, MATCH_THRESHOLD
from app.store.db import Database
from app.store.paths import app_data_dir

from . import theme
from .summary_dialog import PromptEditor
from .widgets import FlowLayout, fit_to_screen, note, section


class _PrepareWorker(QThread):
    """Copies the chosen zip and checks it (updates.prepare) off the window's thread, as the file may be on a
    slow network drive or in OneDrive."""

    done = Signal(object)  # (the copy, its version), or an UpdateError

    def __init__(self, source: Path, parent=None):
        super().__init__(parent)
        self._source = source

    def run(self) -> None:
        try:
            self.done.emit(updates.prepare(self._source))
        except updates.UpdateError as error:
            self.done.emit(error)
        except Exception as error:  # noqa: BLE001 - shown to the user instead of closing the app
            self.done.emit(updates.UpdateError(f"The file could not be checked ({type(error).__name__}: {error})."))


class _AIWorker(QThread):
    """Asks the AI service something small (does the key work, which models are there), off the window's thread."""

    done = Signal(object)  # the answer (None when there is nothing to say), or an AIError

    def __init__(self, ask, parent=None):
        super().__init__(parent)
        self._ask = ask

    def run(self) -> None:
        try:
            self.done.emit(self._ask())
        except ai.AIError as error:
            self.done.emit(error)
        except Exception as error:  # noqa: BLE001 - shown to the user instead of closing the app
            self.done.emit(ai.AIError(f"The service could not be asked ({type(error).__name__}: {error})."))


class _SignInRelay(QObject):
    """Carries a sign-in's answer to Settings, on the window's thread. It belongs to the dialog."""

    done = Signal(object)  # the account's email, or a CalendarError


class _SignInWorker:
    """Signs in to Microsoft 365 in the browser, off the window's thread.

    A plain thread, not a QThread: signing in waits on the browser for up to graph_calendar.SIGN_IN_MINUTES,
    and Settings may be closed and deleted, or the app quit, meanwhile. A QThread deleted while it still runs
    stops the whole app; this thread belongs to no window, so it is left to finish (or is dropped when the app
    ends). It answers through `relay` only while Settings still wants the answer (forget).
    """

    def __init__(self, client_id: str, tenant: str, transcripts: bool, relay: _SignInRelay):
        self._client_id, self._tenant, self._transcripts = client_id, tenant, transcripts
        self._relay: _SignInRelay | None = relay
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="Microsoft 365 sign-in", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def isRunning(self) -> bool:  # named as QThread's, like the other workers here
        return self._thread.is_alive()

    def wait(self, milliseconds: int) -> bool:
        """Wait at most this long for the sign-in to end. True when it has."""
        self._thread.join(milliseconds / 1000)
        return not self._thread.is_alive()

    def forget(self) -> None:
        """No answer is wanted any more: Settings is closing."""
        with self._lock:
            self._relay = None

    def _run(self) -> None:
        try:
            result = open_calendar(self._client_id, self._tenant, self._transcripts).sign_in()
        except graph_calendar.CalendarError as error:
            result = error
        except Exception as error:  # noqa: BLE001 - shown to the user instead of closing the app
            result = graph_calendar.CalendarError(f"Signing in did not work ({type(error).__name__}: {error}).")
        with self._lock:  # Settings cannot forget it half-way through the answer
            if self._relay is not None:
                try:
                    self._relay.done.emit(result)
                except RuntimeError:
                    pass  # Settings went without saying so first: nobody is waiting for the answer


class _ServerTestWorker(QThread):
    """Asks the processing server how it is (remote.check_server), off the window's thread."""

    done = Signal(object)  # its health answer, or a ServerError

    def __init__(self, client: remote.Client, parent=None):
        super().__init__(parent)
        self._client = client

    def run(self) -> None:
        try:
            self.done.emit(remote.check_server(self._client))
        except remote.ServerError as error:
            self.done.emit(error)
        except Exception as error:  # noqa: BLE001 - shown to the user instead of closing the app
            self.done.emit(remote.ServerError(f"The server could not be asked ({type(error).__name__}: {error})."))


def server_message(result) -> str:
    """What testing the processing server found, in words for the user."""
    if isinstance(result, remote.ServerError):
        return str(result)
    waiting = int(result.get("queued", 0)) + int(result.get("running", 0))
    busy = "nothing is being processed" if not waiting else f"{waiting} meeting{'' if waiting == 1 else 's'} being processed or waiting"
    return f"Connected to the processing server (Afterword {result.get('version', '?')}): {busy}."


class _ClickableLabel(QLabel):
    """A label that says when it is clicked, so that clicking a tick box's words ticks the box."""

    clicked = Signal()

    def mousePressEvent(self, event) -> None:
        self.clicked.emit()


def open_calendar(client_id: str, tenant: str, transcripts: bool = False):
    """The calendar for these settings (tests replace this). `transcripts`: also ask to read Teams transcripts."""
    return graph_calendar.Calendar(client_id, app_data_dir() / graph_calendar.TOKEN_FILE, tenant, transcripts=transcripts)


# A question before removing or signing out: No is the default, so pressing Enter by habit removes nothing.
_YES_NO = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
_NO = QMessageBox.StandardButton.No

# How sure the app must be to name a voice by itself. Each choice is the pair pipeline/voiceprints.py's
# match_people uses: the match the best person must reach (how alike two voiceprints are, from 0 to 1) and
# how far ahead of the next person. Normal is the app's own default. Stricter asks for a closer match and a
# clearer lead, so fewer voices are named and fewer wrongly; Looser the other way.
# OpenAI's two tiers (ai.OPENAI_TIER_SETTING), with what each costs in time and money. The figures are from one
# 30-minute meeting on gpt-6.1-terra, three rounds, 16 Dec 2026 (benchmarks/README.md): the word check and then
# the summary took 25 s + 29 s on the standard tier and 9 s + 10 s on the fast one, for 2.9 and 5.8 US cents.
SPEED_CHOICES = (
    ("Standard: about 55 seconds and 3 US cents", ""),
    ("Fast: about 20 seconds and 6 US cents (3 times quicker, twice the price)", ai.OPENAI_FAST),
)
SPEED_NOTE = (
    "The time and cost of the word check and the summary together, for a 30-minute meeting on gpt-6.1-terra "
    "(tested in December 2026, at OpenAI's prices then; the wait varies from day to day). Fast asks OpenAI for "
    "its fast tier: the same model, and the summaries were as good in the test. A model with no fast tier "
    "answers at the standard speed and price."
)

NAMING_QUESTION = "How sure must Afterword be before naming a voice by itself?"
NAMING_CHOICES = (
    ("Stricter: name fewer voices, and fewer wrongly", 0.8, 0.2),
    ("Normal", MATCH_THRESHOLD, MATCH_MARGIN),
    ("Looser: name more voices, and more wrongly", 0.6, 0.1),
)

# The look (theme.THEME_SETTING): Windows' own until Light or Dark is picked.
LOOK_QUESTION = "How should Afterword look?"
LOOK_CHOICES = (("Match Windows", theme.SYSTEM), ("Light", theme.LIGHT), ("Dark", theme.DARK))


def look_choice(db: Database) -> str:
    """The saved look as one of LOOK_CHOICES' keys: theme.SYSTEM when none, or something else, is saved."""
    saved = db.get_setting(theme.THEME_SETTING)
    return saved if saved in (theme.LIGHT, theme.DARK) else theme.SYSTEM


KEEP_QUESTION = "How long should this computer keep each meeting's recording?"


def size_words(size: int) -> str:
    """A number of bytes as a person says it: 0 MB, 12 MB, 1.4 GB."""
    return f"{size / 1024**3:.1f} GB" if size >= 1024**3 else f"{max(1, round(size / 1024**2)) if size else 0} MB"


def naming_thresholds(db: Database) -> tuple[float, float]:
    """The saved match threshold and margin, or the app's own where one is missing or not a number."""
    pair = []
    for key, default in (("match_threshold", MATCH_THRESHOLD), ("match_margin", MATCH_MARGIN)):
        try:
            pair.append(float(db.get_setting(key, default)))
        except (TypeError, ValueError):
            pair.append(default)
    return pair[0], pair[1]


def _same_pair(first, second) -> bool:
    return all(abs(a - b) < 0.005 for a, b in zip(first, second))


def choose_update_file(parent: QWidget) -> str:
    """Ask which zip to install; "" when the user cancels (tests replace this)."""
    downloads = Path.home() / "Downloads"
    path, _ = QFileDialog.getOpenFileName(
        parent,
        "Choose the Afterword update",
        str(downloads if downloads.is_dir() else Path.home()),
        "Afterword update (Afterword-*.zip);;Zip files (*.zip)",
    )
    return path


class SettingsDialog(QDialog):
    NARROW = 560  # narrower than this, the list of pages becomes a drop-down above the page
    _last_page = 0  # the page shown last, opened again the next time in this run

    def __init__(self, db: Database, parent: QWidget | None = None, busy=None, library_status: str = "", preview_look=None):
        """`busy` says why the app cannot restart to update just now (a meeting is being recorded, say), or None.
        `library_status` is how keeping in step with the shared library stands (app/library_sync.py).
        `preview_look`, given a look picked here (a key of LOOK_CHOICES), shows the app in it at once; the
        main window puts the saved look back once Settings closes, so Cancel undoes it."""
        super().__init__(parent)
        self._db = db
        self._busy = busy or (lambda: None)
        self._preview_look = preview_look
        # Set by Restart to update: (the downloaded zip, its version), for the main window to install once Settings closes.
        self.update_to_install: tuple[Path, str] | None = None
        self.setWindowTitle("Settings")
        self.setObjectName("settings")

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
            self._check_row(self._detect, "When a Teams meeting starts, record it, and stop recording when it ends"),
            self._note(
                "Recording starts by itself, and a note in the corner of the screen says so and has a Stop button. "
                "The app has to be running: open, or in the notification area by the clock."
            ),
        )
        if not teams.available():
            detect_section.hide()  # never shown here: without a parent yet, showing it would make it a window

        # The Microsoft 365 calendar: who was invited to the meeting being recorded
        self._sign_in_worker: _SignInWorker | None = None
        self._sign_in_relay = _SignInRelay(self)
        self._sign_in_relay.done.connect(self._sign_in_done)
        # A sign-in made here: its account and the (application ID, tenant) it was made with. Saved with Save,
        # with the ID and tenant, so Cancel leaves the saved settings as they were.
        self._signed_in: tuple[str, tuple[str, str]] | None = None
        self._signing_in_with = ("", "")  # the application ID and tenant of the sign-in under way
        self._client_id = QLineEdit(db.get_setting(graph_calendar.CLIENT_ID_SETTING, "") or "")
        self._client_id.setPlaceholderText("Application (client) ID from your organisation's app registration")
        self._client_id.setAccessibleName("Microsoft 365 application ID")
        self._tenant = QLineEdit(db.get_setting(graph_calendar.TENANT_SETTING, "") or "")
        self._tenant.setPlaceholderText("Directory (tenant) ID or domain, if your IT team gave one")
        self._tenant.setAccessibleName("Microsoft 365 tenant")
        self._sign_in = QPushButton("Sign in")
        self._sign_in.clicked.connect(self._start_sign_in)
        self._sign_out = QPushButton("Sign out")
        self._sign_out.clicked.connect(self._do_sign_out)
        self._calendar_status = QLabel()
        self._calendar_status.setWordWrap(True)
        calendar_buttons = FlowLayout()
        calendar_buttons.addWidget(self._sign_in)
        calendar_buttons.addWidget(self._sign_out)
        self._transcripts = QCheckBox()
        self._transcripts.setChecked(db.get_setting(graph_calendar.TRANSCRIPTS_SETTING, "0") == "1")
        calendar_section = self._section(
            "Microsoft 365 (optional)",
            self._client_id,
            self._tenant,
            calendar_buttons,
            self._calendar_status,
            self._note(
                "Afterword works without this. If you sign in, then when you press Record the people invited to the "
                "meeting in your calendar fill in the attendees, a voice is compared with the invited people first, "
                "and a call with one other person is processed faster. Only your own calendar is read, and nothing "
                "about the recording is sent. Your IT team sets up the application ID (docs/INSTALL.md)."
            ),
            self._check_row(
                self._transcripts,
                "On Teams calls, name the other people from the transcript Teams makes, and save their voices",
            ),
            self._note(
                "Teams knows who was speaking on a call. With this on, Afterword reads Teams' transcript of a meeting "
                "you recorded, uses only its names and times to name the people on the call, and saves their "
                "voiceprints so they are recognised in later meetings, including ones in a room. It needs "
                "transcription switched on in the Teams meeting, and your IT team's approval of two more "
                "permissions. Tick it, then sign in again."
            ),
        )
        self._show_calendar_status()

        # Starting on the processing during the meeting (app/pipeline/live.py)
        self._live = QCheckBox()
        self._live.setChecked(db.get_setting(LIVE_SETTING, "1") == "1")
        self._int8 = QCheckBox()
        self._int8.setChecked(db.get_setting(ENGINE_SETTING, DEFAULT_ENGINE) == "parakeet-int8")
        int8_row = self._check_row(self._int8, "Use the smaller speech model (8-bit)")
        # Which model separates the speakers (run.DIARIZERS): Nemotron unless pyannote is chosen
        self._nemotron = QCheckBox()
        self._nemotron.setChecked(chosen_diarizer(db) != "pyannote")
        # Voiceprints without pyannote, and the check's during the meeting (voiceprints.FAST_SETTING)
        self._fast_prints = QCheckBox()
        self._fast_prints.setChecked(fast_voiceprints_chosen(db))
        live_section = self._section(
            "Processing",
            self._check_row(self._live, "Start on the transcript while the meeting is still being recorded"),
            self._note(
                "The transcript is then ready sooner after the meeting. This uses some of the computer's power "
                "during the call, at low priority. Switch it off if calls stutter while you record."
            ),
            self._check_row(self._nemotron, "Separate the speakers with the newer model (Nemotron)"),
            self._note(
                "On the test recordings it was faster than the earlier model (pyannote) and put fewer words under "
                f"the wrong speaker. Pyannote is still used when more than {NEMOTRON_MAX_SPEAKERS} people spoke. "
                "With this off, pyannote is always used, and a meeting with several speakers on one track is "
                "processed only after it ends."
            ),
            int8_row,
            self._note(
                "It needs about 1.4 GB less memory and is a little faster. Its words differ from the full model's in "
                "a few places, and on the test recordings it was as accurate. Applies to meetings recorded from now on."
            ),
            self._check_row(self._fast_prints, "Use the faster voiceprint check"),
            self._note(
                "Voiceprints are made by a lighter method, most of them during the meeting. The voiceprints are "
                "the same. With this off they are all made after the meeting, the earlier way."
            ),
        )

        # How long recordings are kept on this computer (app/keep_recordings.py): for good unless a time is chosen
        self._keep = theme.DropDown()
        self._keep.setAccessibleName(KEEP_QUESTION)
        for number, label, _ in keep_recordings.CHOICES:
            self._keep.addItem(label, number)
        kept = keep_recordings.days(db)
        if self._keep.findData(kept) < 0:  # set some other way: kept as it is unless another is chosen
            self._keep.addItem(f"For {keep_recordings.described(kept)}", kept)
        self._keep.setCurrentIndex(self._keep.findData(kept))
        keep_question = QLabel(KEEP_QUESTION)
        keep_question.setWordWrap(True)
        keep_section = self._section(
            "Keeping recordings",
            keep_question,
            self._keep,
            self._note(
                "After that time a meeting's recording is deleted from this computer. Its transcript, its summary "
                "and the voices saved from it are kept, but it can no longer be played or processed again here. A "
                "meeting being recorded, processed or open keeps its recording until it is done, and a shared "
                "meeting keeps it until the processing server has it. If the server still keeps a recording, "
                "opening the meeting fetches it again."
            ),
        )

        # The AI service, for summaries and word corrections (app/ai.py): off until switched on
        self._ai_worker: _AIWorker | None = None
        self._checked_model = ""  # the model the key was last tested with
        self._ai_on = QCheckBox()
        self._ai_on.setChecked(summary.is_on(db))
        self._service = theme.DropDown()
        self._service.setAccessibleName("AI service")
        for key, service in ai.SERVICES.items():
            self._service.addItem(service.label, key)
        self._shown_service = ai.service_key(db)
        self._service.setCurrentIndex(self._service.findData(self._shown_service))
        self._typed_keys: dict[str, str] = {}  # keys pasted for each service, saved with Save
        self._models = {key: ai.model(db, key) for key in ai.SERVICES}  # the model chosen for each service
        self._address = QLineEdit(ai.base_url(db, "custom"))
        self._address.setPlaceholderText("https://… , or http://localhost:11434/v1 for Ollama on this computer")
        self._address.setAccessibleName("The service's web address")
        self._model = theme.DropDown()
        self._model.setEditable(True)
        self._model.setAccessibleName("Model")
        self._model.lineEdit().setPlaceholderText("The model's ID, or Load models to pick one")
        self._load_models = QPushButton("Load models")
        self._load_models.setToolTip("Ask the service which models this key can use")
        self._load_models.clicked.connect(self._start_model_list)
        model_row = QHBoxLayout()
        model_row.setSpacing(6)
        model_row.addWidget(self._model, 1)
        model_row.addWidget(self._load_models)
        self._service_form = QFormLayout()
        self._service_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self._service_form.setHorizontalSpacing(12)
        self._service_form.setVerticalSpacing(8)
        self._service_form.addRow("Service", self._service)
        self._service_form.addRow("Web address", self._address)
        self._service_form.addRow("Model", model_row)
        # Speed: OpenAI's standard or fast tier, with what each costs. Shown for OpenAI only (_show_service).
        self._speed = theme.DropDown()
        self._speed.setAccessibleName("Speed")
        for label, tier in SPEED_CHOICES:
            self._speed.addItem(label, tier)
        self._speed.setCurrentIndex(self._speed.findData(ai.openai_tier(db)))
        speed = QWidget()
        speed_box = QVBoxLayout(speed)
        speed_box.setContentsMargins(0, 0, 0, 0)
        speed_box.setSpacing(4)
        speed_box.addWidget(self._speed)
        speed_box.addWidget(self._note(SPEED_NOTE))
        self._service_form.addRow("Speed", speed)
        self._key = QLineEdit()
        self._key.setEchoMode(QLineEdit.EchoMode.Password)
        self._key.setAccessibleName("API key")
        self._test_key = QPushButton("Test key")
        self._test_key.clicked.connect(self._start_key_check)
        self._remove_key = QPushButton("Remove key")
        self._remove_key.clicked.connect(self._do_remove_key)
        self._key_status = QLabel()
        self._key_status.setWordWrap(True)
        key_buttons = FlowLayout()
        key_buttons.addWidget(self._test_key)
        key_buttons.addWidget(self._remove_key)
        self._privacy = self._note("")
        self._corrections = QCheckBox()
        self._corrections.setChecked(db.get_setting(corrections.ENABLED_SETTING, "1") == "1")
        self._auto_summary = QCheckBox()
        self._auto_summary.setChecked(db.get_setting(summary.AUTO_SETTING, "1") == "1")
        if not self._ai_on.isChecked():
            # Switching the service on ticks both: a Save while it was off stored them unticked.
            self._ai_on.toggled.connect(self._tick_ai_work)
        self._prompt = PromptEditor(summary.prompt(db))
        summary_section = self._section(
            "AI summaries and corrections (optional)",
            self._check_row(self._ai_on, "Use an AI service to summarise transcripts and correct misheard words"),
            self._privacy,
            self._service_form,
            self._key,
            key_buttons,
            self._key_status,
            self._check_row(self._corrections, "Correct misheard names and words"),
            self._note(
                "Corrections are made without asking. Each one is underlined on its line, with a green mark showing "
                "the old words, and Put back undoes it. Only a name or term the app knows, or a close spelling of a "
                "word, is changed; numbers, dates and \"not\" are left alone unless the speech engine was unsure of them."
            ),
            self._check_row(self._auto_summary, "Do this automatically for each new transcript, as soon as the computer is online"),
            self._note(
                "When a meeting finishes processing it is checked and summarised straight away if the computer is "
                "online, or else as soon as it next is. Windows tells Afterword when the connection changes, so "
                "nothing is sent to check. Meetings processed before this was on are done only when you ask."
            ),
            self._note("The summary prompt: what the AI is asked to do, after it reads the transcript."),
            self._prompt,
            self._note(
                "Until you write your own prompt, the app picks the layout to suit the meeting: draft minutes for a "
                "board or committee meeting (motions, who moved them, the outcome), a two-person layout when two "
                "people talked, and the prompt above for everything else. Your own prompt is used for every meeting."
            ),
        )
        self._service.currentIndexChanged.connect(self._service_changed)
        self._show_service()

        # The processing server (app/remote.py): off unless chosen
        self._server_worker: _ServerTestWorker | None = None
        self._where = theme.DropDown()
        self._where.setAccessibleName("Where meetings are processed")
        self._where.addItem("On this laptop", remote.LAPTOP)
        self._where.addItem("On my organisation's processing server", remote.SERVER)
        self._where.setCurrentIndex(self._where.findData(remote.SERVER if remote.use_server(db) else remote.LAPTOP))
        self._server_address = QLineEdit(remote.address(db))
        self._server_address.setPlaceholderText("https://… , as your IT team gives it")
        self._server_address.setAccessibleName("The processing server's web address")
        self._server_key = QLineEdit()
        self._server_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._server_key.setAccessibleName("This laptop's key for the processing server")
        self._server_fingerprint = QLineEdit(db.get_setting(remote.FINGERPRINT_SETTING, "") or "")
        self._server_fingerprint.setPlaceholderText("Only if your IT team gives one")
        self._server_fingerprint.setAccessibleName("The server certificate's fingerprint")
        self._server_fallback = theme.DropDown()
        self._server_fallback.setAccessibleName("When the processing server cannot be reached")
        self._server_fallback.addItem("Process the meeting on this laptop", remote.LAPTOP)
        self._server_fallback.addItem("Wait, and send it when the server answers", remote.WAIT)
        self._server_fallback.setCurrentIndex(self._server_fallback.findData(remote.fallback(db)))
        server_form = QFormLayout()
        server_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        server_form.setHorizontalSpacing(12)
        server_form.setVerticalSpacing(8)
        server_form.addRow("Process meetings", self._where)
        server_form.addRow("Server address", self._server_address)
        server_form.addRow("Key", self._server_key)
        server_form.addRow("Certificate fingerprint", self._server_fingerprint)
        server_form.addRow("If it cannot be reached", self._server_fallback)
        self._test_server = QPushButton("Test connection")
        self._test_server.clicked.connect(self._start_server_test)
        self._remove_server_key = QPushButton("Remove key")
        self._remove_server_key.clicked.connect(self._do_remove_server_key)
        server_buttons = FlowLayout()
        server_buttons.addWidget(self._test_server)
        server_buttons.addWidget(self._remove_server_key)
        self._server_status = QLabel()
        self._server_status.setWordWrap(True)
        # The shared library (app/library_sync.py): off unless ticked
        self._library = QCheckBox()
        self._library.setChecked(library_sync.is_on(db))
        self._library_meetings = QCheckBox()
        self._library_meetings.setChecked(library_sync.meetings_on(db))
        self._library_meetings.setEnabled(self._library.isChecked())
        self._library.toggled.connect(self._library_meetings.setEnabled)
        self._library_status = QLabel(library_status if self._library.isChecked() else "")
        self._library_status.setWordWrap(True)
        self._library_status.setVisible(bool(self._library_status.text()))
        server_section = self._section(
            "Processing server (optional)",
            self._note(
                "Afterword works without this. If your organisation runs an Afterword processing server, meetings "
                "can be turned into transcripts there, which leaves this laptop free. The recording is still made "
                "and kept on this laptop. When a meeting ends, its recording, attendee names, vocabulary and saved "
                "voiceprints are sent to the server, encrypted, and the server deletes them once the transcript "
                "is back. Your IT team gives you the address and this laptop's key."
            ),
            server_form,
            server_buttons,
            self._server_status,
            self._note(
                "Recording never depends on the server. If it cannot be reached, because it is off or you are away "
                "from the office, the meeting is processed here as before, or waits for the server, as chosen above. "
                "Processing here needs the models that the normal install includes."
            ),
            self._check_row(self._library, "Share people and voices with the other computers that use this server"),
            self._note(
                "Off unless ticked, and only if your IT team has switched on the server's shared library. Everyone "
                "this laptop knows, with their emails and voiceprints and the few seconds of speech each was made "
                "from, is then kept on the server, and everyone the other computers know comes here, so a voice "
                "named on one computer is recognised on all of them. Deleting a person or a voiceprint then deletes "
                "it on every computer. Without the server, everything works as before."
            ),
            self._check_row(self._library_meetings, "Share meetings too: their recordings, transcripts and summaries"),
            self._note(
                "Off unless ticked. This laptop's processed meetings are then kept on the server, and the meetings of "
                "the other computers come here: their transcripts at once, their recordings when you open them. A "
                "meeting deleted on one computer is deleted on all of them."
            ),
            self._library_status,
        )
        self._show_server_status()

        # Starting at login (Windows only)
        self._at_login = QCheckBox()
        self._at_login.setChecked(autostart.is_on())
        login_section = self._section(
            "Starting up",
            self._check_row(self._at_login, "Start Afterword when I log in to Windows"),
            self._note(
                "On unless you switch it off. It starts in the notification area by the clock, without opening "
                "its window, so it is ready to notice a Teams meeting."
            ),
        )
        if not autostart.available():
            login_section.hide()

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
        # The list as it was when Settings opened: a rule learned while it is open (a word check finishing)
        # is kept on Save, not wiped with the rows shown.
        self._vocabulary_opened = db.vocabulary()
        for wrong, right in self._vocabulary_opened:
            self._add_vocabulary_row(wrong, right)
        self._learn = QCheckBox()
        self._learn.setChecked(learned_words.is_on(db))
        add = QPushButton("Add")
        add.clicked.connect(self._add_blank_vocabulary_row)  # methods, not lambdas holding the dialog (see _check_row)
        remove = QPushButton("Remove selected")
        remove.clicked.connect(self._remove_vocabulary_row)
        vocabulary_buttons = FlowLayout()
        vocabulary_buttons.addWidget(add)
        vocabulary_buttons.addWidget(remove)
        vocabulary_section = self._section(
            "Vocabulary",
            self._note("Names, project names and acronyms the app gets wrong. Applied to the next meeting you process."),
            self._vocabulary,
            vocabulary_buttons,
            self._check_row(self._learn, "Learn spellings from corrections"),
            self._note(
                "When you change a word in a transcript, or the AI word check corrects one and you leave it, the app "
                "remembers it for the next meetings' word checks. A word corrected the same way in several meetings "
                "is added to this list by itself, and you are told. Numbers, dates and \"not\" are never learned."
            ),
        )

        # How sure the app must be to name a voice by itself: a plain choice over the two thresholds.
        # The saved voices themselves are on the People page.
        self._naming = theme.DropDown()
        self._naming.setAccessibleName(NAMING_QUESTION)
        for label, threshold, margin in NAMING_CHOICES:
            self._naming.addItem(label, (threshold, margin))
        saved = naming_thresholds(db)
        chosen = next((i for i, (_, *pair) in enumerate(NAMING_CHOICES) if _same_pair(pair, saved)), None)
        if chosen is None:  # set some other way, by an earlier version say: kept as it is unless another is chosen
            self._naming.addItem(f"Custom (a match of at least {saved[0]:g}, ahead of the next person by {saved[1]:g})", saved)
            chosen = self._naming.count() - 1
        self._naming.setCurrentIndex(chosen)
        naming_question = QLabel(NAMING_QUESTION)
        naming_question.setWordWrap(True)
        naming_section = self._section(
            "Automatic naming",
            naming_question,
            self._naming,
            self._note(
                "Afterword compares each voice with the voices it has saved. Stricter names fewer voices by itself, "
                "and gets fewer wrong. Looser names more, and more of them wrongly. You can always correct a name."
            ),
            self._note("The people and their saved voices are on the People page, at the bottom left of the main window."),
        )

        # Updates: from the zip file the user is sent, as the app never looks online for a new version. The
        # chosen zip is checked and copied, then installed by Restart to update (app/updates.py).
        self._prepare_worker: _PrepareWorker | None = None
        self._ready: tuple[Path, str] | None = None  # the checked copy of the zip and its version
        self._install_file = QPushButton("Install update from file…")
        self._install_file.clicked.connect(self._choose_update)
        self._restart = QPushButton("Restart to update")
        self._restart.setProperty("kind", "primary")
        self._restart.clicked.connect(self._restart_to_update)
        self._restart.hide()
        self._update_result = QLabel()
        self._update_result.setWordWrap(True)
        self._update_result.hide()
        update_buttons = FlowLayout()
        update_buttons.addWidget(self._install_file)
        update_buttons.addWidget(self._restart)
        updates_section = self._section(
            "Updates",
            QLabel(f"This is Afterword {__version__}."),
            update_buttons,
            self._update_result,
            self._note(
                "To update, choose the Afterword-<version>.zip file you were sent. Afterword checks that it is a "
                "newer version before installing it. Your recordings, transcripts and settings are kept."
            ),
        )

        # The look: shown at once when picked, kept with Save (see preview_look above).
        self._look = theme.DropDown()
        self._look.setAccessibleName(LOOK_QUESTION)
        for label, key in LOOK_CHOICES:
            self._look.addItem(label, key)
        self._look.setCurrentIndex(self._look.findData(look_choice(db)))
        self._look.currentIndexChanged.connect(self._look_picked)
        look_question = QLabel(LOOK_QUESTION)
        look_question.setWordWrap(True)
        look_section = self._section(
            "Light or dark",
            look_question,
            self._look,
            self._note(
                "Match Windows follows the light or dark mode set in Windows, also when it changes while Afterword "
                "is open. The look changes as soon as you pick one; Cancel puts it back."
            ),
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

        # The pages: a name, its icon, a line on what it holds, and its sections.
        pages = (
            ("General", "user", "Your name, starting up, and updates.", (owner_section, login_section, updates_section)),
            ("Look", "sun", "Light, dark, or matching Windows.", (look_section,)),
            (
                "Recording", "mic", "Teams meetings, how meetings are processed, and how long recordings are kept.",
                (detect_section, live_section, keep_section),
            ),
            ("Names and vocabulary", "said", "Words the app gets wrong, and when voices are named.", (vocabulary_section, naming_section)),
            ("Processing server", "server", "Optional. Make transcripts on your organisation's server.", (server_section,)),
            ("Microsoft 365", "calendar", "Optional. The people invited to a meeting, and Teams transcripts.", (calendar_section,)),
            ("AI service", "sparkle", "Optional. Summaries and corrections to misheard words.", (summary_section,)),
        )
        self._ai_page = len(pages) - 1
        self._server_page = [page[0] for page in pages].index("Processing server")
        self._recording_page = [page[0] for page in pages].index("Recording")
        self._nav = QListWidget()
        self._nav.setObjectName("settings_nav")
        self._nav.setAccessibleName("Settings pages")
        self._nav.setFixedWidth(214)
        self._nav.setIconSize(QSize(16, 16))
        self._nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # In a narrow window the list gives way to a drop-down of the same pages, above the page.
        self._picker = theme.DropDown()
        self._picker.setAccessibleName("Settings page")
        picker_bar = QWidget()
        picker_layout = QHBoxLayout(picker_bar)
        picker_layout.setContentsMargins(20, 12, 20, 0)
        picker_layout.addWidget(self._picker)
        self._picker_bar = picker_bar
        self._stack = QStackedWidget()
        self._nav_icons = [icon_name for _, icon_name, _, _ in pages]  # drawn again in a look picked here
        # Only the page Settings opens on is put together now; each other one the first time it is picked
        # (_show_page), as laying out all of them made Settings take a third of a second or more to open.
        # Until then their sections wait in a hidden holder, so the dialog still owns them.
        first = min(SettingsDialog._last_page, len(pages) - 1)
        self._waiting = QWidget(self)
        self._waiting.hide()
        self._unbuilt: dict[int, tuple] = {}
        for index, (name, icon_name, about, page_sections) in enumerate(pages):
            item = QListWidgetItem(self._nav_icon(icon_name), name)
            item.setToolTip(about)
            self._nav.addItem(item)
            self._picker.addItem(name)
            if index == first:
                self._stack.addWidget(self._page(name, about, page_sections))
            else:
                for section in page_sections:
                    section.setParent(self._waiting)
                self._unbuilt[index] = (name, about, page_sections)
                self._stack.addWidget(QWidget())
        self._nav.currentRowChanged.connect(self._show_page)
        self._picker.currentIndexChanged.connect(self._show_page)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(picker_bar)
        right.addWidget(self._stack, 1)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._nav)
        body.addLayout(right, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(top)
        layout.addLayout(body, 1)
        layout.addWidget(foot)

        self.setMinimumSize(340, 360)
        fit_to_screen(self, 800, 680)
        self._show_page(first)
        self._fit_width()

    @staticmethod
    def _page(name: str, about: str, sections) -> QScrollArea:
        """One page: its name and a line on what it holds, over its sections. It scrolls when the window is
        too short to show it all; Save and Cancel stay in view."""
        heading = QLabel(name)
        heading.setProperty("role", "title")
        inside = QWidget()
        content = QVBoxLayout(inside)
        content.setContentsMargins(20, 16, 20, 16)
        content.setSpacing(18)
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(heading)
        head.addWidget(note(about))
        content.addLayout(head)
        for section in sections:
            content.addWidget(section)
        content.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        return scroll

    @staticmethod
    def _nav_icon(name: str):
        return theme.icon(name, "ink_2", selected="accent_ink")

    def _look_picked(self) -> None:
        """Show the look picked at once, and the list of pages' pictures in its colours."""
        if self._preview_look is None:
            return
        self._preview_look(self._look.currentData())
        for row, name in enumerate(self._nav_icons):
            self._nav.item(row).setIcon(self._nav_icon(name))

    def page(self) -> int:
        """The page shown, counted from 0."""
        return self._stack.currentIndex()

    def show_ai_page(self) -> None:
        """Open on the AI service's page, as from the note that the service is off."""
        self._show_page(self._ai_page)

    def _show_page(self, index: int) -> None:
        if not 0 <= index < self._stack.count():
            return
        if index in self._unbuilt:
            stand_in = self._stack.widget(index)
            self._stack.insertWidget(index, self._page(*self._unbuilt.pop(index)))
            self._stack.removeWidget(stand_in)
            stand_in.deleteLater()
        self._stack.setCurrentIndex(index)
        for chooser, choose in ((self._nav, self._nav.setCurrentRow), (self._picker, self._picker.setCurrentIndex)):
            chooser.blockSignals(True)
            choose(index)
            chooser.blockSignals(False)
        for row in range(self._nav.count()):  # the chosen page's name in bold
            item = self._nav.item(row)
            font = item.font()
            font.setBold(row == index)
            item.setFont(font)
        SettingsDialog._last_page = index

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_width()

    def _fit_width(self) -> None:
        narrow = self.width() < self.NARROW
        self._nav.setVisible(not narrow)
        self._picker_bar.setVisible(narrow)

    _note = staticmethod(note)  # a line of small, quiet explanation

    def _check_row(self, box: QCheckBox, text: str) -> QHBoxLayout:
        """A tick box and its words. The words are a label of their own so that they wrap in a
        narrow window; clicking them ticks the box."""
        box.setAccessibleName(text)
        label = _ClickableLabel(text)
        label.setWordWrap(True)
        # A signal to the box's own slot, not a Python function holding the box or the dialog: such a
        # function made a loop of references that kept the dialog alive until Python shut down, after
        # the application, which crashed Python as the tests ended.
        label.clicked.connect(box.toggle)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(label, 1)
        return row

    _section = staticmethod(section)  # a small heading in capitals over a card

    def _add_blank_vocabulary_row(self) -> None:
        """A new row, with its first box open for typing."""
        self._add_vocabulary_row("", "")
        row = self._vocabulary.rowCount() - 1
        self._vocabulary.setCurrentCell(row, 0)
        self._vocabulary.scrollToItem(self._vocabulary.item(row, 0))
        self._vocabulary.setFocus()
        self._vocabulary.editItem(self._vocabulary.item(row, 0))

    def _remove_vocabulary_row(self) -> None:
        self._vocabulary.removeRow(self._vocabulary.currentRow())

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

    def _show_update(self, text: str) -> None:
        self._update_result.setText(text)
        self._update_result.show()

    def _choose_update(self) -> None:
        problem = updates.install_problem()
        if problem:
            self._show_update(problem)
            return
        chosen = choose_update_file(self)
        if not chosen:
            return
        self._install_file.setEnabled(False)
        self._restart.hide()
        self._ready = None
        self._show_update("Checking the file…")
        self._prepare_worker = _PrepareWorker(Path(chosen), self)
        self._prepare_worker.done.connect(self._prepare_done)
        self._prepare_worker.start()

    def _prepare_done(self, result) -> None:
        self._install_file.setEnabled(True)
        if isinstance(result, updates.UpdateError):
            self._ready = None
            self._restart.hide()
            self._show_update(str(result))
            return
        self._ready = result
        self._show_update(
            f"Afterword {result[1]} is ready to install. Restart to update: Afterword closes, installs it and opens "
            "again, usually within a few minutes. Your recordings, transcripts and settings are kept."
        )
        self._restart.show()

    def _restart_to_update(self) -> None:
        reason = self._busy()
        if reason:
            self._show_update(reason)
            return
        self.update_to_install = self._ready
        self.accept()  # the settings shown are saved first

    def _show_calendar_status(self, text: str | None = None) -> None:
        account = (self._db.get_setting(graph_calendar.ACCOUNT_SETTING, "") or "").strip()
        if self._signed_in is not None:
            status = f"Signed in as {self._signed_in[0]}. Click Save to keep it."
        else:
            status = f"Signed in as {account}." if account else "Not signed in."
        self._calendar_status.setText(text or status)
        self._sign_out.setEnabled(bool(account) or self._signed_in is not None)

    def _calendar_typed(self) -> tuple[str, str]:
        """The application ID and tenant as they are typed now."""
        return self._client_id.text().strip(), self._tenant.text().strip()

    def _start_sign_in(self) -> None:
        client_id, tenant = self._calendar_typed()
        if not client_id:
            self._show_calendar_status("Enter the application ID first.")
            return
        self._sign_in.setEnabled(False)
        self._calendar_status.setText(
            f"Finish signing in in the browser window that opens. After {graph_calendar.SIGN_IN_MINUTES} minutes it is given up."
        )
        self._signing_in_with = (client_id, tenant)
        self._sign_in_worker = _SignInWorker(
            client_id, tenant or graph_calendar.DEFAULT_TENANT, self._transcripts.isChecked(), self._sign_in_relay
        )
        self._sign_in_worker.start()

    def _sign_in_done(self, result) -> None:
        self._sign_in.setEnabled(True)
        if isinstance(result, graph_calendar.CalendarError):
            self._show_calendar_status(str(result))
        else:
            self._signed_in = (result, self._signing_in_with)
            self._show_calendar_status()

    def _do_sign_out(self) -> None:
        answer = QMessageBox.question(
            self,
            "Sign out",
            "Sign out of Microsoft 365? Afterword stops reading your calendar and Teams transcripts until you sign in again.",
            _YES_NO,
            _NO,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        graph_calendar.forget_sign_in(self._db, app_data_dir())
        self._signed_in = None
        self._show_calendar_status()

    def _save_calendar_settings(self) -> None:
        client_id, tenant = self._calendar_typed()
        changed = (client_id, tenant) != (
            (self._db.get_setting(graph_calendar.CLIENT_ID_SETTING, "") or "").strip(),
            (self._db.get_setting(graph_calendar.TENANT_SETTING, "") or "").strip(),
        )
        if self._signed_in is not None and self._signed_in[1] == (client_id, tenant):
            self._db.set_setting(graph_calendar.ACCOUNT_SETTING, self._signed_in[0])  # signed in here, with these
        elif (changed or self._signed_in is not None) and (self._db.get_setting(graph_calendar.ACCOUNT_SETTING, "") or "").strip():
            graph_calendar.forget_sign_in(self._db, app_data_dir())  # the sign-in belonged to another registration
        self._db.set_setting(graph_calendar.CLIENT_ID_SETTING, client_id)
        self._db.set_setting(graph_calendar.TENANT_SETTING, tenant)
        self._db.set_setting(graph_calendar.TRANSCRIPTS_SETTING, "1" if self._transcripts.isChecked() else "0")

    def done(self, result: int) -> None:
        # A zip still being checked finishes on its own; its answer is no longer wanted.
        if self._prepare_worker is not None and self._prepare_worker.isRunning():
            self._prepare_worker.done.disconnect()
        if self._sign_in_worker is not None:
            self._sign_in_worker.forget()  # one still waiting on the browser gives up within its time, unheard
        if self._ai_worker is not None and self._ai_worker.isRunning():
            self._ai_worker.done.disconnect()
        if self._server_worker is not None and self._server_worker.isRunning():
            self._server_worker.done.disconnect()
        super().done(result)

    # The processing server

    def _show_server_status(self, status: str | None = None) -> None:
        saved = remote.has_key(app_data_dir())
        self._server_key.setPlaceholderText(
            "A key is saved. Paste a new one here to replace it." if saved else "Paste this laptop's key (it starts with aw_)"
        )
        self._remove_server_key.setEnabled(saved)
        self._server_status.setText(
            status or ("A key is saved, encrypted for your Windows account." if saved else "No key is saved for the processing server.")
        )

    def _server_client(self) -> remote.Client:
        """A client for what is typed now. Raises ServerError, in words for the user, when something is missing."""
        address = self._server_address.text().strip()
        problem = remote.address_problem(address)
        if problem:
            raise remote.ServerError(problem)
        # A saved key only goes to the address it was saved for: typing a new address does not send it there.
        key = self._server_key.text().strip() or remote.saved_key(self._db, app_data_dir(), address)
        if not key:
            if remote.has_key(app_data_dir()):
                raise remote.ServerError("The saved key is for another server address, so it is not sent to this one. Paste the key for this address.")
            raise remote.ServerError("Paste this laptop's key first. Your IT team makes one for each laptop.")
        try:
            fingerprint = remote.normal_fingerprint(self._server_fingerprint.text())
        except ValueError as error:
            raise remote.ServerError(str(error)) from None
        return remote.Client(address, key, fingerprint)

    def _start_server_test(self) -> None:
        try:
            client = self._server_client()
        except remote.ServerError as error:
            self._server_status.setText(str(error))
            return
        self._test_server.setEnabled(False)
        self._server_status.setText("Asking the processing server…")
        self._server_worker = _ServerTestWorker(client, self)
        self._server_worker.done.connect(self._server_test_done)
        self._server_worker.start()

    def _server_test_done(self, result) -> None:
        self._test_server.setEnabled(True)
        self._server_status.setText(server_message(result))

    def _do_remove_server_key(self) -> None:
        answer = QMessageBox.question(
            self,
            "Remove key",
            "Remove the saved key for the processing server? Afterword cannot use the server until a key is added again.",
            _YES_NO,
            _NO,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        remote.forget_key(self._db, app_data_dir())
        self._server_key.clear()
        self._show_server_status("The key is removed.")

    def _server_agreed(self) -> bool:
        """Processing on the server needs its address and a key; a fingerprint, if typed, must be one."""
        try:
            remote.normal_fingerprint(self._server_fingerprint.text())
            if self._where.currentData() == remote.SERVER or self._library.isChecked():
                self._server_client()
        except (ValueError, remote.ServerError) as error:
            self._show_page(self._server_page)  # the setting that needs attention is in view behind the message
            QMessageBox.warning(self, "Processing server", f"To use the processing server: {error}")
            return False
        return True

    def _library_agreed(self) -> bool:
        return self._people_agreed() and self._meetings_agreed()

    def _meetings_agreed(self) -> bool:
        """Sharing meetings, newly ticked, is confirmed once, with how many and how much would be sent."""
        if not (self._library.isChecked() and self._library_meetings.isChecked()) or library_sync.meetings_on(self._db):
            return True
        count, size = library_meetings.upload_size(self._db)
        megabytes = size_words(size)
        answer = QMessageBox.question(
            self,
            "Share meetings",
            f"Send the {count} processed meeting{'' if count == 1 else 's'} on this laptop ({megabytes}, recordings "
            "included) to the processing server, where every computer that uses it can open them, and take theirs?\n\n"
            "Deleting a meeting will then delete it on every computer.",
            _YES_NO,
            _NO,
        )
        if answer == QMessageBox.StandardButton.Yes:
            return True
        self._show_page(self._server_page)
        self._library_meetings.setChecked(False)
        return False

    def _people_agreed(self) -> bool:
        """Sharing people and voices, newly ticked, is confirmed once: from then on deleting is for every computer."""
        if not self._library.isChecked() or library_sync.is_on(self._db):
            return True
        people = len(self._db.people())
        prints = sum(self._db.voiceprint_counts().values())
        answer = QMessageBox.question(
            self,
            "Share people and voices",
            f"Share the {people} {'person' if people == 1 else 'people'} and {prints} "
            f"voiceprint{'' if prints == 1 else 's'} on this laptop with every computer that uses the processing "
            "server, and take the ones they have?\n\nDeleting a person or a voiceprint will then delete it on every "
            "computer.",
            _YES_NO,
            _NO,
        )
        if answer == QMessageBox.StandardButton.Yes:
            return True
        self._show_page(self._server_page)
        self._library.setChecked(False)
        return False

    def _keep_agreed(self) -> bool:
        """A shorter time for keeping recordings, that would delete some at once, is confirmed first."""
        chosen, current = self._keep.currentData(), keep_recordings.days(self._db)
        if not chosen or (current and chosen >= current):
            return True
        found = keep_recordings.old_recordings(self._db, chosen)
        if not found:
            return True
        count = len(found)
        answer = QMessageBox.question(
            self,
            "Keeping recordings",
            f"Delete from this computer the recordings of the {count} meeting{'' if count == 1 else 's'} more than "
            f"{keep_recordings.described(chosen)} old ({size_words(keep_recordings.size_of(found))})?\n\nTheir "
            "transcripts, summaries and saved voices are kept, but they can no longer be played or processed again "
            "here, unless the processing server still keeps their recordings.",
            _YES_NO,
            _NO,
        )
        if answer == QMessageBox.StandardButton.Yes:
            return True
        self._show_page(self._recording_page)
        self._keep.setCurrentIndex(self._keep.findData(current))
        return False

    def _save_server_settings(self) -> None:
        address = self._server_address.text().strip()
        key = self._server_key.text().strip()
        if key:
            remote.save_key(self._db, app_data_dir(), key, address)
        self._db.set_setting(remote.WHERE_SETTING, self._where.currentData())
        self._db.set_setting(remote.ADDRESS_SETTING, address)
        self._db.set_setting(remote.FINGERPRINT_SETTING, remote.normal_fingerprint(self._server_fingerprint.text()) or "")
        self._db.set_setting(remote.FALLBACK_SETTING, self._server_fallback.currentData())
        self._db.set_setting(library_sync.ON_SETTING, "1" if self._library.isChecked() else "0")
        self._db.set_setting(
            library_meetings.MEETINGS_SETTING, "1" if self._library.isChecked() and self._library_meetings.isChecked() else "0"
        )

    # The AI service

    def _service_changed(self) -> None:
        # What was typed for the service shown until now is kept, and saved with Save.
        self._typed_keys[self._shown_service] = self._key.text().strip()
        self._models[self._shown_service] = self._model.currentText().strip()
        self._shown_service = self._service.currentData()
        self._show_service()

    def _show_service(self, status: str | None = None) -> None:
        """Show the chosen service's web address, model, key and terms."""
        service = self._shown_service
        info = ai.SERVICES[service]
        self._service_form.setRowVisible(1, service == "custom")
        self._service_form.setRowVisible(3, service == "openai")  # Speed: only OpenAI has the two tiers
        chosen =self._models.get(service) or info.model
        self._model.clear()
        self._model.addItems([model for model in dict.fromkeys([info.model, chosen]) if model])
        self._model.setCurrentText(chosen)
        self._key.setText(self._typed_keys.get(service, ""))
        saved = ai.has_key(app_data_dir(), service)
        self._key.setPlaceholderText("A key is saved. Paste a new one here to replace it." if saved else info.key_hint)
        self._remove_key.setEnabled(saved)
        self._key_status.setText(
            status or (f"A key for {info.label} is saved, encrypted for your Windows account." if saved else f"No key is saved for {info.label}.")
        )
        sent = (
            f"The transcript's text, names included, is sent to {info.company} over the internet. {info.company} does "
            "not train its models on what is sent through its API unless the account allows it."
            if info.company
            else "The transcript's text, names included, is sent to the service at the web address below. Check that "
            "service's terms for how it keeps and uses what it is sent. A service on this computer, such as Ollama, "
            "sends nothing out."
        )
        self._privacy.setText(
            f"Adds a Summary button to each transcript and, if chosen below, corrects misheard words. {sent} Recordings "
            "and voiceprints stay on this computer. Requests are charged to the API key's account: cents for a "
            "one-hour meeting."
        )

    def _current_choice(self) -> ai.Choice:
        service = self._shown_service
        address = self._address.text().strip() if service == "custom" else ai.SERVICES[service].base_url
        # A saved key for the custom service is only used at the address it was saved for: typing a new address
        # does not send the old service's key there.
        key = self._key.text().strip() or ai.saved_key(self._db, app_data_dir(), service, address)
        tier = self._speed.currentData() if service == "openai" else ""
        return ai.Choice(service, address, self._model.currentText().strip(), key, tier)

    def _missing(self, chosen: ai.Choice, need_model: bool = True) -> str | None:
        """What must be filled in before the service can be asked, in words for the user."""
        if chosen.kind == ai.COMPATIBLE and not chosen.base_url:
            return "Enter the service's web address first."
        if chosen.kind == ai.COMPATIBLE and ai.address_problem(chosen.base_url):
            return ai.address_problem(chosen.base_url)
        if not chosen.key and ai.needs_key(chosen.service, chosen.base_url):
            if chosen.service == "custom" and ai.has_key(app_data_dir(), "custom"):
                return (
                    f"The saved key is for {ai.key_address(self._db) or 'another address'}, so it is not sent to this one. "
                    "Paste the key for this address."
                )
            return "Paste an API key first."
        if need_model and not chosen.model:
            return "Choose a model first."
        return None

    def _ask(self, ask, done, busy: str) -> None:
        self._test_key.setEnabled(False)
        self._load_models.setEnabled(False)
        self._key_status.setText(busy)
        self._ai_worker = _AIWorker(ask, self)
        self._ai_worker.done.connect(done)
        self._ai_worker.start()

    def _asked(self) -> None:
        self._test_key.setEnabled(True)
        self._load_models.setEnabled(True)

    def _start_key_check(self) -> None:
        chosen = self._current_choice()
        problem = self._missing(chosen)
        if problem:
            self._key_status.setText(problem)
            return
        self._checked_model = chosen.model
        self._ask(lambda: ai.check(chosen), self._key_check_done, f"Asking {chosen.company}…")

    def _key_check_done(self, result) -> None:
        self._asked()
        self._key_status.setText(
            str(result) if isinstance(result, ai.AIError) else f"The key works, and can use {ai.model_name(self._checked_model)}."
        )

    def _start_model_list(self) -> None:
        chosen = self._current_choice()
        problem = self._missing(chosen, need_model=False)
        if problem:
            self._key_status.setText(problem)
            return
        self._ask(lambda: ai.list_models(chosen), self._models_listed, f"Asking {chosen.company} which models this key can use…")

    def _models_listed(self, result) -> None:
        self._asked()
        if isinstance(result, ai.AIError):
            self._key_status.setText(str(result))
            return
        current = self._model.currentText().strip()
        self._model.clear()
        self._model.addItems(result)
        self._model.setCurrentText(current if current in result or not result else result[0])
        self._key_status.setText(
            f"{len(result)} models are available. Pick one, then Test key." if result else "The service listed no models for this key."
        )

    def _do_remove_key(self) -> None:
        answer = QMessageBox.question(
            self, "Remove key", "Remove the saved key? Summaries and word checks stop until a key is added again.", _YES_NO, _NO
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        ai.forget_key(app_data_dir(), self._shown_service)
        if self._shown_service == "custom":
            self._db.set_setting(ai.KEY_ADDRESS_SETTING, "")
        self._typed_keys.pop(self._shown_service, None)
        self._show_service("The key is removed.")

    def _owner_agreed(self) -> bool:
        """Your name is your own person's: renaming yourself to someone else's name would mix the two up."""
        other = self._db.owner_name_taken(self._owner.text().strip())
        if other is None:
            return True
        self._show_page(0)  # the name is in view behind the message
        QMessageBox.warning(
            self,
            "Your name",
            f"Someone on the People page is already called {other.name}. Pick another name for yourself, or rename "
            "or delete the other person on the People page first.",
        )
        self._owner.setFocus()
        return False

    def _tick_ai_work(self, on: bool) -> None:
        """The service has just been switched on: each new meeting is checked and summarised unless the user unticks it."""
        if on:
            self._corrections.setChecked(True)
            self._auto_summary.setChecked(True)

    def _ai_agreed(self) -> bool:
        """The AI service needs a web address, a model and (unless it is on this computer) a key."""
        if not self._ai_on.isChecked():
            return True
        problem = self._missing(self._current_choice())
        if problem is None:
            return True
        self._show_page(self._ai_page)  # the setting that needs attention is in view behind the message
        QMessageBox.warning(self, "AI service", f"To switch on the AI service: {problem}\n\n{ai.SERVICES[self._shown_service].key_hint}.")
        self._key.setFocus()
        return False

    def _save_ai_settings(self) -> None:
        self._typed_keys[self._shown_service] = self._key.text().strip()
        self._models[self._shown_service] = self._model.currentText().strip()
        for service, key in self._typed_keys.items():
            if key:
                ai.keep_key(self._db, app_data_dir(), service, key, self._address.text())
        for service, model in self._models.items():
            # The suggested model is stored as "use the suggestion", so a better one in a later version reaches this user.
            self._db.set_setting(ai.MODEL_SETTING.format(service), "" if model == ai.SERVICES[service].model else model)
        self._db.set_setting(ai.SERVICE_SETTING, self._shown_service)
        self._db.set_setting(ai.BASE_URL_SETTING, self._address.text().strip())
        self._db.set_setting(ai.OPENAI_TIER_SETTING, self._speed.currentData())
        self._db.set_setting(summary.ENABLED_SETTING, "1" if self._ai_on.isChecked() else "0")
        self._db.set_setting(summary.AUTO_SETTING, "1" if self._auto_summary.isChecked() else "0")
        self._db.set_setting(corrections.ENABLED_SETTING, "1" if self._corrections.isChecked() else "0")
        summary.set_prompt(self._db, self._prompt.text())

    def accept(self) -> None:
        if (
            not self._owner_agreed()
            or not self._ai_agreed()
            or not self._server_agreed()
            or not self._library_agreed()
            or not self._keep_agreed()
        ):
            self.update_to_install = None  # Settings stays open; Restart to update can be clicked again
            return
        name = self._owner.text().strip()
        if name:
            self._db.set_owner(name)
        learned_meanwhile = [pair for pair in self._db.vocabulary() if pair not in self._vocabulary_opened]
        self._db.replace_vocabulary(self.vocabulary_pairs() + learned_meanwhile)
        self._db.set_setting(learned_words.ENABLED_SETTING, "1" if self._learn.isChecked() else "0")
        self._db.set_setting(teams.DETECT_SETTING, "1" if self._detect.isChecked() else "0")
        self._db.set_setting(LIVE_SETTING, "1" if self._live.isChecked() else "0")
        self._db.set_setting(keep_recordings.DAYS_SETTING, str(self._keep.currentData()))
        self._save_calendar_settings()
        self._save_ai_settings()
        self._save_server_settings()
        self._db.set_setting(ENGINE_SETTING, "parakeet-int8" if self._int8.isChecked() else DEFAULT_ENGINE)
        self._db.set_setting(DIARIZER_SETTING, DEFAULT_DIARIZER if self._nemotron.isChecked() else "pyannote")
        self._db.set_setting(FAST_SETTING, "1" if self._fast_prints.isChecked() else "0")
        threshold, margin = self._naming.currentData()
        self._db.set_setting("match_threshold", round(threshold, 2))
        self._db.set_setting("match_margin", round(margin, 2))
        if self._look.currentData() != look_choice(self._db):  # nothing saved yet still means Match Windows
            self._db.set_setting(theme.THEME_SETTING, self._look.currentData())
        if autostart.available() and self._at_login.isChecked() != autostart.is_on():
            try:
                (autostart.turn_on if self._at_login.isChecked() else autostart.turn_off)(self._db)
            except autostart.AutostartError as error:
                # The other settings are saved; this one is reported and the dialog closes as usual.
                QMessageBox.warning(self, "Starting up", f"{error}\n\nThe other settings are saved.")
        super().accept()
