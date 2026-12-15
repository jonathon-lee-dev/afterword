"""The page for a meeting that has no transcript yet because it is being processed, or waiting its turn.

Clicking such a meeting opens this page rather than doing nothing: it says which meeting it is, where
it has got to and roughly how long is left. The transcript replaces it as soon as it is ready.

While it is processed, the page lists the steps (processing.STEPS): each one ticked as it is done, with
the time it took, and a bar under the one under way. The bar fills where the pipeline says how much of
the step is done (speech to text, and the check of the voices), and slides where it cannot.

Below that is the draft the live worker made while the meeting was recorded (pieces.save_draft): what
was said, by speakers numbered as the first speaker pass heard them. Who said what can still change,
and the last moments of the meeting are not in it yet.
"""

import json
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.pipeline.pieces import DRAFT_FILE, load_draft
from app.store.paths import LIVE_DIR, MEETING_JSON

from . import theme
from .process_dialog import length_text
from .processing import STEPS, TRACK_NAMES, Steps, draft_lines, estimate_text, last_error, recording_seconds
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
        "as soon as the server answers again.",
    ),
    "waiting": (
        "Waiting to be processed",
        "Another meeting is being processed now. This one starts as soon as that is done, "
        "and its transcript opens here when it is ready.",
    ),
    "failed": (
        "Processing failed",
        "The recording is kept, so you can try again.",
    ),
    "recorded": (
        "Not processed yet",
        "This recording has no transcript yet. The recording is kept until you process it.",
    ),
    "interrupted": (
        "Interrupted",
        "Afterword closed before this meeting was finished. The recording is kept, so you can process it now.",
    ),
}

# The page's button in each state: its words. Clicking it emits `action` with the state, and the
# main window does what the words say (asking first before it stops a meeting being processed).
ACTIONS = {
    "processing": "Stop processing",
    "waiting": "Remove from the queue",
    "server-wait": "Try now",
    "failed": "Try again",
    "recorded": "Process…",
    "interrupted": "Process…",
}


def duration_text(seconds: float) -> str:
    """How long a step took: "4 s", "1 min 05 s"."""
    seconds = int(seconds)
    return f"{seconds} s" if seconds < 60 else f"{seconds // 60} min {seconds % 60:02d} s"


def _round_pen(colour_name: str) -> QPen:
    pen = QPen(theme.colour(colour_name), 2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


class StepMark(QWidget):
    """The round mark before a step: ticked when done, an open ring while under way, a plain ring
    for one to come, and a ring with a dash for one this meeting did not need."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.state = "to do"
        self.setFixedSize(18, 18)

    def set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ring = QRectF(2, 2, 14, 14)
        if self.state == "done":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.colour("ok_ink"))
            painter.drawEllipse(ring)
            painter.setPen(_round_pen("panel"))
            painter.drawPolyline([QPointF(5.5, 9), QPointF(8, 11.5), QPointF(12.5, 6.5)])
            return
        if self.state == "now":
            painter.setPen(_round_pen("accent"))
            painter.drawArc(ring, 90 * 16, -300 * 16)
            return
        painter.setPen(QPen(theme.colour("line"), 2))
        painter.drawEllipse(ring)
        if self.state == "skipped":
            painter.setPen(_round_pen("faint"))
            painter.drawLine(QPointF(6, 9), QPointF(12, 9))


class FillBar(QWidget):
    """A thin bar filled to a fraction: as BusyBar, for work that can say how much is done."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.fraction = 0.0
        self.setFixedHeight(6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_fraction(self, fraction: float) -> None:
        fraction = max(0.0, min(1.0, fraction))
        if fraction != self.fraction:
            self.fraction = fraction
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        track = QRectF(self.rect())
        painter.setBrush(theme.colour("line"))
        painter.drawRoundedRect(track, 3, 3)
        if self.fraction > 0:
            painter.setBrush(theme.colour("accent"))
            painter.drawRoundedRect(QRectF(0, 0, max(track.height(), track.width() * self.fraction), track.height()), 3, 3)


class StepList(QWidget):
    """The processing steps as a checklist (processing.STEPS), drawn from a processing.Steps."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self.rows = []
        for index, (name, _) in enumerate(STEPS):
            mark = StepMark()
            label = QLabel(name)
            label.setWordWrap(True)
            took = QLabel()
            took.setProperty("role", "small")
            took.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            busy, fill = BusyBar(), FillBar()
            count = QLabel()
            count.setProperty("role", "small")
            under = QWidget()
            under_layout = QVBoxLayout(under)
            under_layout.setContentsMargins(0, 0, 0, 4)
            under_layout.setSpacing(4)
            for widget in (busy, fill, count):
                under_layout.addWidget(widget)
            grid.addWidget(mark, 2 * index, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(label, 2 * index, 1)
            grid.addWidget(took, 2 * index, 2)
            grid.addWidget(under, 2 * index + 1, 1, 1, 2)
            self.rows.append({"mark": mark, "label": label, "took": took, "under": under, "busy": busy, "fill": fill, "count": count})
        self._roles = [None] * len(STEPS)

    def show_steps(self, steps: Steps) -> None:
        for index, row in enumerate(self.rows):
            state = steps.state(index)
            row["mark"].set_state(state)
            role = {"now": "strong", "done": ""}.get(state, "muted")
            if role != self._roles[index]:
                self._roles[index] = role
                theme.restyle(row["label"], role=role)
            seconds = steps.seconds(index)
            if state == "skipped":
                row["took"].setText("Not needed")
            else:
                row["took"].setText(duration_text(seconds) if seconds is not None else "")
            row["under"].setVisible(state == "now")
            if state != "now":
                continue
            fraction = steps.fraction()
            row["busy"].setVisible(fraction is None)
            row["fill"].setVisible(fraction is not None)
            if fraction is not None:
                row["fill"].set_fraction(fraction)
            if steps.count is not None:
                track, done, of = steps.count
                where = TRACK_NAMES.get(track, "")
                row["count"].setText(f"{where}: {done:,} of {of:,}" if where else f"{done:,} of {of:,}")
            row["count"].setVisible(steps.count is not None)


class PendingView(QWidget):
    """A meeting still on its way to a transcript: its title, where it has got to, and how long it may take.
    `action` carries the meeting's folder and the page's state when its button is clicked (ACTIONS)."""

    action = Signal(str, str)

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
        # Why processing failed, in the words kept with the meeting (processing.last_error).
        self.reason = QLabel()
        self.reason.setProperty("role", "warn")
        self.reason.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.reason.hide()
        self.steps = StepList()
        self._steps: Steps | None = None
        self.timing = QLabel()
        self.timing.setProperty("role", "small")
        self.button = QPushButton()
        self.button.clicked.connect(self._act)
        card = QFrame()
        card.setObjectName("card")
        card.setMaximumWidth(_CARD_WIDTH)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(10)
        for label in (self.heading, self.explanation, self.reason, self.timing):
            label.setWordWrap(True)
        card_layout.addWidget(self.heading)
        card_layout.addWidget(self.explanation)
        card_layout.addWidget(self.reason)
        card_layout.addSpacing(4)
        card_layout.addWidget(self.steps)
        card_layout.addWidget(self.timing)
        card_layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)

        self.draft_heading = QLabel("So far")
        self.draft_heading.setProperty("role", "strong")
        self.draft_note = QLabel(
            "A draft made during the meeting. Who said what can still change, and the last moments are still being worked on."
        )
        self.draft_note.setProperty("role", "small")
        self.draft_note.setWordWrap(True)
        self.draft = QTextBrowser()
        self.draft.setOpenLinks(False)
        self._draft_stamp: tuple | None = None
        self._owner = ""

        body = QVBoxLayout()
        body.setContentsMargins(_EDGE, 24, _EDGE, 24)
        body.addWidget(card)
        body.addSpacing(16)
        body.addWidget(self.draft_heading)
        body.addWidget(self.draft_note)
        body.addWidget(self.draft, 1)
        self._space = QWidget()  # takes the room when there is no draft, so the card stays at the top
        body.addWidget(self._space, 1)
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

    @property
    def state(self) -> str:
        return self._state

    def open(self, folder: str, state: str, began: float | None = None, steps: Steps | None = None) -> None:
        """Show this meeting. `state` is one of STATES; `began` is when processing started
        (time.monotonic()), and `steps` how far it has got (processing.Steps), both only while it is processing."""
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
        self._owner = meeting.get("owner") or "You"
        self._draft_stamp = None
        self._show_draft()
        self.set_state(state, began, steps)

    def set_state(self, state: str, began: float | None = None, steps: Steps | None = None) -> None:
        self._state = state
        self._began = began if state == "processing" else None
        self._steps = steps if state == "processing" else None
        heading, explanation = STATES.get(state, STATES["waiting"])
        self.heading.setText(heading)
        self.explanation.setText(explanation)
        reason = last_error(self._folder) if state == "failed" and self._folder else ""
        self.reason.setText(reason)
        self.reason.setVisible(bool(reason))
        words = ACTIONS.get(state, "")
        self.button.setText(words)
        self.button.setVisible(bool(words))
        theme.restyle(self.button, kind="primary" if state in ("failed", "server-wait", "recorded", "interrupted") else "")
        self.steps.setVisible(self._steps is not None)
        self.show_steps()
        if self._began is not None:
            self._timer.start()
        else:
            self._timer.stop()
        self._tick()

    def _act(self) -> None:
        if self._folder:
            self.action.emit(self._folder, self._state)

    def show_steps(self) -> None:
        """Bring the checklist up to date with the processing's latest report."""
        if self._steps is not None:
            self.steps.show_steps(self._steps)

    def _show_draft(self) -> None:
        """Show the worker's draft, when there is one and it has changed since it was last shown."""
        path = Path(self._folder or "") / LIVE_DIR / DRAFT_FILE
        try:
            info = path.stat()
            stamp = (info.st_mtime_ns, info.st_size)
        except OSError:
            stamp = None
        if stamp == self._draft_stamp and stamp is not None:
            return
        self._draft_stamp = stamp
        turns = load_draft(Path(self._folder)) if stamp is not None else None
        for widget in (self.draft_heading, self.draft_note, self.draft):
            widget.setVisible(bool(turns))
        self._space.setVisible(not turns)
        if not turns:
            return
        place = self.draft.verticalScrollBar().value()  # an update keeps the reader where they are
        self.draft.setPlainText("\n\n".join(draft_lines(turns, self._owner)))
        self.draft.verticalScrollBar().setValue(place)

    def _tick(self) -> None:
        self._show_draft()
        self.show_steps()  # the time the step under way has taken so far
        length = f"The recording is {length_text(self._seconds)} long. " if self._seconds else ""
        if self._began is not None:
            seconds = int(time.monotonic() - self._began)
            text = f"{length}Working for {seconds // 60} min {seconds % 60:02d} s; expect {estimate_text(self._seconds)} in total."
        elif self._state in ("failed", "recorded", "interrupted"):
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