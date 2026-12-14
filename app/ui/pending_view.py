"""The page for a meeting that has no transcript yet because it is being processed, or waiting its turn.

Clicking such a meeting opens this page rather than doing nothing: it says which meeting it is, where
it has got to and roughly how long is left. The transcript replaces it as soon as it is ready.
"""

import json
import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.store.paths import MEETING_JSON

from .process_dialog import length_text
from .processing import estimate_text, recording_seconds
from .transcript_view import meeting_title
from .widgets import BusyBar, FlowLayout

_EDGE = 16  # as the transcript view's bars
_CARD_WIDTH = 520

STATES = {
    "processing": (
        "Being processed",
        # Not "on this laptop": with the processing server chosen in Settings, it is done there.
        "Afterword is turning this recording into a transcript. "
        "You can keep working: the transcript opens here as soon as it is ready.",
    ),
    "server-wait": (
        "Waiting for the processing server",
        "The processing server cannot be reached just now. The recording is kept on this laptop, and is sent "
        "as soon as the server answers again. Click the meeting in the list to try now.",
    ),
    "waiting": (
        "Waiting to be processed",
        "Another meeting is being processed now. This one starts as soon as that is done, "
        "and its transcript opens here when it is ready.",
    ),
    "failed": (
        "Processing failed",
        "The recording is kept. Click the meeting in the list to try again.",
    ),
}


class PendingView(QWidget):
    """A meeting still on its way to a transcript: its title, where it has got to, and how long it may take."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._folder: str | None = None
        self._state = ""
        self._began: float | None = None
        self._seconds: float | None = None

        self._title = QLabel()
        self._title.setProperty("role", "title")
        self._kind = QLabel()
        self._kind.setProperty("role", "muted")
        bar = QFrame()
        bar.setObjectName("bar")
        flow = FlowLayout(bar)
        flow.setContentsMargins(_EDGE, 10, _EDGE, 10)
        heading = QWidget()
        heading_row = QHBoxLayout(heading)
        heading_row.setContentsMargins(0, 0, 0, 0)
        heading_row.setSpacing(10)
        heading_row.addWidget(self._title)
        heading_row.addWidget(self._kind)
        flow.addWidget(heading)

        self.heading = QLabel()
        self.heading.setProperty("role", "strong")
        self.explanation = QLabel()
        self.stage = QLabel()
        self.timing = QLabel()
        self.timing.setProperty("role", "small")
        self._busy = BusyBar()
        card = QFrame()
        card.setObjectName("card")
        card.setMaximumWidth(_CARD_WIDTH)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(10)
        for label in (self.heading, self.explanation, self.stage, self.timing):
            label.setWordWrap(True)
        card_layout.addWidget(self.heading)
        card_layout.addWidget(self.explanation)
        card_layout.addWidget(self.stage)
        card_layout.addWidget(self._busy)
        card_layout.addWidget(self.timing)

        body = QVBoxLayout()
        body.setContentsMargins(_EDGE, 24, _EDGE, 24)
        body.addWidget(card)
        body.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(bar)
        layout.addLayout(body, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    @property
    def folder(self) -> str | None:
        return self._folder

    def open(self, folder: str, state: str, began: float | None = None, stage: str = "") -> None:
        """Show this meeting. `state` is "processing", "waiting" or "failed"; `began` is when processing started
        (time.monotonic()), and `stage` what it is doing now, both only while it is processing."""
        self._folder = folder
        path = Path(folder)
        meeting_path = path / MEETING_JSON
        try:
            meeting = json.loads(meeting_path.read_text(encoding="utf-8")) if meeting_path.is_file() else {}
        except (OSError, ValueError):
            meeting = {}
        when, kind = meeting_title(meeting, path)
        self._title.setText(when)
        self._kind.setText(kind)
        self._seconds = recording_seconds(folder)
        self.set_state(state, began, stage)

    def set_state(self, state: str, began: float | None = None, stage: str = "") -> None:
        self._state = state
        self._began = began if state == "processing" else None
        heading, explanation = STATES.get(state, STATES["waiting"])
        self.heading.setText(heading)
        self.explanation.setText(explanation)
        self.set_stage(stage)
        self._busy.setVisible(state == "processing")
        if self._began is not None:
            self._timer.start()
        else:
            self._timer.stop()
        self._tick()

    def set_stage(self, stage: str) -> None:
        """What the processing is doing now, as the sidebar's panel says it."""
        self.stage.setText(stage if self._state == "processing" else "")
        self.stage.setVisible(bool(self.stage.text()))

    def _tick(self) -> None:
        length = f"The recording is {length_text(self._seconds)} long. " if self._seconds else ""
        if self._began is not None:
            seconds = int(time.monotonic() - self._began)
            text = f"{length}Working for {seconds // 60} min {seconds % 60:02d} s; expect {estimate_text(self._seconds)} in total."
        elif self._state == "failed":
            text = length.strip()
        else:
            text = f"{length}Processing it takes {estimate_text(self._seconds)}."
        self.timing.setText(text)

    def hideEvent(self, event) -> None:
        self._timer.stop()  # no ticking while another view is in front
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._began is not None:
            self._timer.start()
            self._tick()
