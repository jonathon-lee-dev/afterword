"""The heading over a processed meeting: its name and details, who spoke, its two tabs, and Focus.

A processed meeting has two views, its summary (meeting_preview.py) and its transcript
(transcript_view.py). They share this heading, so the meeting's name stays put while you move
between them, and each tab is one click away. The Transcript tab says how many lines are flagged
for checking. Focus hides the calendar and the meetings list, to give the transcript the window's
width; clicking it again, or the rail's Meetings, brings them back.

It looks like the People page's profile card: a white card with round corners on the page's pale
background, a badge, the name in large type, when and how long as chips, and the people who spoke
with their badges. Each tab's tools for the whole meeting sit at the right of the tabs.
"""

import re
from pathlib import Path
from string import Template

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app.store.paths import MEETING_JSON, TRANSCRIPT_JSON
from app.store.transcript import MeetingTranscript

from . import theme
from .widgets import FlowLayout, note

SUMMARY, TRANSCRIPT = "summary", "transcript"
BADGE = 56  # the meeting's badge, as the People page's profile has a person's
PERSON = 30  # a speaker's badge in the heading

_QSS = Template("""
QFrame#meeting_header { background: $bg; border: 0; }
QFrame#meeting_card { background: $panel; border: 1px solid $line; border-radius: 12px; }
QFrame#meeting_rule { background: $line_soft; border: 0; }
QLabel#meeting_title { font-size: 15pt; font-weight: 600; }
QLabel#meeting_badge { background: $accent_soft; border-radius: 14px; }
QFrame#meeting_chip { background: $raised; border: 0; border-radius: 13px; }
QFrame#meeting_chip QLabel { color: $ink_2; }
QLabel#person_you { color: $accent_ink; font-size: 8.25pt; font-weight: 600; }
QLabel#person_known { color: $ok_ink; font-size: 8.25pt; font-weight: 600; }
QLabel#person_unknown { color: $muted; font-size: 8.25pt; }
QFrame#summary_tools { background: transparent; border: 0; }
QFrame#summary_tools QPushButton { background: transparent; border-color: transparent; }
QFrame#summary_tools QPushButton:hover { background: $raised; }
QFrame#summary_tools QPushButton:focus { border-color: $accent; }
QFrame#summary_tools QPushButton:disabled { color: $faint; }
""")


def transcript_tab_text(flagged: int) -> str:
    return f"Transcript · {flagged} to check" if flagged else "Transcript"


def detail_icon(part: str, first: bool) -> str | None:
    """The icon on a chip of the heading's details: when, how long, or where it came from."""
    if first:
        return "calendar"
    if re.search(r"\b(sec|min|mins|hour|hours|hr|hrs)\b", part):
        return "clock"
    if part.startswith("recorded on"):
        return "server"
    return None


def _stamp(path: Path) -> tuple[int, int] | None:
    """When a file was last written, and its size; None when it is not there."""
    try:
        status = path.stat()
    except OSError:
        return None
    return status.st_mtime_ns, status.st_size


def _discard(widget: QWidget) -> None:
    widget.hide()
    widget.setParent(None)
    widget.deleteLater()


def _clear(flow: FlowLayout) -> None:
    while flow.count():
        item = flow.takeAt(0)
        if item.widget():
            _discard(item.widget())
    flow.invalidate()


class _DetailChip(QFrame):
    """One of the meeting's details, such as its date or length, with its icon."""

    def __init__(self, text: str, icon: str | None):
        super().__init__()
        self.setObjectName("meeting_chip")
        self.setMinimumHeight(26)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10 if icon is None else 8, 3, 11, 3)
        layout.setSpacing(6)
        if icon is not None:
            picture = QLabel()
            picture.setPixmap(theme.icon(icon, "muted").pixmap(14, 14))
            layout.addWidget(picture)
        layout.addWidget(QLabel(text))


YOU, KNOWN, UNKNOWN = "person_you", "person_known", "person_unknown"
_LABELS = {YOU: "You", KNOWN: "Voice known", UNKNOWN: "Not recognised yet"}


def person_label(person_id: int | None, owner_id: int | None, voices: dict[int, int]) -> str | None:
    """What the People page would say of a voice's person, in a word: YOU for the owner, KNOWN when
    the app keeps a voiceprint of them, UNKNOWN when it keeps none, and None for a name typed with
    no person behind it."""
    if person_id is None:
        return None
    if person_id == owner_id:
        return YOU
    return KNOWN if voices.get(person_id) else UNKNOWN


class _Person(QWidget):
    """A voice's badge and name, as the People page shows a person, with You or Voice known under it."""

    def __init__(self, name: str, index: int, label: str | None = None):
        super().__init__()
        from .meeting_preview import avatar  # the summary page draws the same badges

        badge = QLabel()
        badge.setPixmap(avatar(name, index, PERSON))
        words = QLabel(name)
        words.setProperty("role", "strong")
        self.label = None
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(words)
        if label is not None:
            self.label = QLabel(_LABELS[label])
            self.label.setObjectName(label)
            text.addWidget(self.label)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(8)
        layout.addWidget(badge)
        layout.addLayout(text)


class MeetingHeader(QFrame):
    """`tab_picked` says which tab was clicked (SUMMARY or TRANSCRIPT); `focus_changed` whether Focus is now on."""

    tab_picked = Signal(str)
    focus_changed = Signal(bool)

    def __init__(self, db=None, parent=None):
        """`db`, the app's database, says who is the owner and whose voices are kept; without it the
        people are shown with no You or Voice known."""
        super().__init__(parent)
        self._db = db
        self.setObjectName("meeting_header")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.folder: str | None = None
        self._details = ""
        # What the chips and the people show now, so a tab switch that changes neither leaves them as they are,
        # and the voices last read from a transcript, with the files' stamps they were read at (_voices).
        self._chips_shown: list[str] | None = None
        self._people_shown: tuple | None = None
        self._voices_read: tuple = (None, None)

        self.badge = QLabel()
        self.badge.setObjectName("meeting_badge")
        self.badge.setFixedSize(BADGE, BADGE)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = QLabel()
        self.title.setObjectName("meeting_title")
        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._chips_box = QWidget()
        self._chips = FlowLayout(self._chips_box, spacing=6)
        self._people_box = QWidget()
        self._people = FlowLayout(self._people_box, spacing=10)
        self.focus_button = QPushButton("Focus")
        self.focus_button.setCheckable(True)
        self.focus_button.setToolTip("Hide the calendar and the meetings list, to give this meeting the whole window")
        self.focus_button.toggled.connect(self._focus_toggled)

        self.summary_tab = QPushButton("Summary")
        self.transcript_tab = QPushButton("Transcript")
        self._tabs = QButtonGroup(self)
        self._tabs.setExclusive(True)
        for name, tab in ((SUMMARY, self.summary_tab), (TRANSCRIPT, self.transcript_tab)):
            tab.setProperty("tab", "true")
            tab.setCheckable(True)
            tab.setProperty("name", name)
            self._tabs.addButton(tab)
            tab.clicked.connect(self._tab_clicked)
        self.summary_tab.setToolTip("Who spoke, and the summary")
        self.transcript_tab.setToolTip("Every line, to read, hear, check and correct")
        self.summary_tab.setChecked(True)

        heading = QVBoxLayout()
        heading.setSpacing(8)
        heading.addWidget(self.title)
        heading.addWidget(self._chips_box)
        heading.addSpacing(2)
        heading.addWidget(self._people_box)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(heading, 1)
        top.addWidget(self.focus_button, 0, Qt.AlignmentFlag.AlignTop)
        rule = QFrame()
        rule.setObjectName("meeting_rule")
        rule.setFixedHeight(1)
        self._tabs_row = QHBoxLayout()
        self._tabs_row.setSpacing(22)
        self._tabs_row.addWidget(self.summary_tab, 0, Qt.AlignmentFlag.AlignBottom)
        self._tabs_row.addWidget(self.transcript_tab, 0, Qt.AlignmentFlag.AlignBottom)
        self._tabs_row.addStretch()
        self._tools: dict[str, QWidget] = {}  # set_tools(): each tab's tools, shown with it
        self._tools_beside = True  # beside the tabs, or on a row of their own under them
        self._tools_row = QHBoxLayout()

        self._card = QFrame()
        self._card.setObjectName("meeting_card")
        card = QVBoxLayout(self._card)
        card.setContentsMargins(20, 18, 20, 0)
        card.setSpacing(12)
        card.addLayout(top)
        card.addWidget(rule)
        card.addLayout(self._tabs_row)
        card.addLayout(self._tools_row)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 0)  # the transcript's and the summary's cards keep 12 too, so all line up
        layout.setSpacing(0)
        layout.addWidget(self._card)
        self.restyle()

    def set_tools(self, tools: QWidget, tab: str = TRANSCRIPT) -> None:
        """Put a tab's tools for the whole meeting at the right of the tabs, shown with that tab.
        Where they would crowd the tabs, they go on a row of their own under them, and wrap there."""
        self._tools[tab] = tools
        (self._tabs_row if self._tools_beside else self._tools_row).addWidget(tools, 1)  # the spare width
        tools.setVisible(self.tab() == tab)
        self._place_tools()

    def _place_tools(self) -> None:
        shown = self._tools.get(self.tab())
        if shown is None:
            return
        buttons = [button for button in shown.findChildren(QPushButton) if not button.isHidden()]
        spacing = self._tabs_row.spacing()
        tabs = self.summary_tab.sizeHint().width() + self.transcript_tab.sizeHint().width() + spacing
        tools = sum(button.sizeHint().width() for button in buttons) + 8 * len(buttons)
        outer, inner = self.layout().contentsMargins(), self._card.layout().contentsMargins()
        room = self.width() - outer.left() - outer.right() - inner.left() - inner.right() - 2
        beside = room >= tabs + 2 * spacing + tools
        if beside == self._tools_beside:
            return
        self._tools_beside = beside
        for widget in self._tools.values():
            (self._tools_row if beside else self._tabs_row).removeWidget(widget)
            (self._tabs_row if beside else self._tools_row).addWidget(widget, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_tools()

    def show_meeting(self, folder: str, title: str, details: str, flagged: int) -> None:
        """Name the meeting shown: `title` is its subject or date, `details` the line under it (its parts
        joined by " · ", each shown as a chip), and `flagged` how many of its lines are flagged."""
        self.folder = str(folder)
        self.title.setText(title)
        self._details = details
        self._show_details()
        self.show_people()
        self.set_flagged(flagged)

    def details(self) -> list[str]:
        """The meeting's details, one for each chip, in order."""
        return [part.strip() for part in self._details.split(" · ") if part.strip()]

    def _show_details(self) -> None:
        parts = self.details()
        if parts == self._chips_shown:
            return
        self._chips_shown = parts
        _clear(self._chips)
        for index, part in enumerate(parts):
            self._chips.addWidget(_DetailChip(part, detail_icon(part, index == 0)))
        self._chips_box.setVisible(bool(parts))

    def _voices(self) -> tuple[list[str], int, dict[str, int]]:
        """The meeting's named voices, how many are not named, and the person behind each name that has one: read
        from its transcript, or kept from the last read while the transcript's files are as they were then."""
        from .meeting_preview import speakers

        folder = Path(self.folder) if self.folder else None
        stamp = None
        if folder is not None:
            stamp = (str(folder),) + tuple(_stamp(folder / name) for name in (TRANSCRIPT_JSON, MEETING_JSON))
        if stamp is not None and stamp == self._voices_read[0]:
            return self._voices_read[1]
        transcript = None
        if folder is not None and (folder / TRANSCRIPT_JSON).is_file():
            transcript = MeetingTranscript(folder)
        named, unnamed = speakers(transcript) if transcript is not None else ([], 0)
        person_of: dict[str, int] = {}  # each name shown, and the person behind it, if any
        if transcript is not None:
            names = transcript.names()
            for speaker in transcript.speakers:
                if speaker.get("name") and speaker.get("person_id") is not None:
                    person_of.setdefault(names.get(speaker["id"], speaker["name"]), speaker["person_id"])
        self._voices_read = (stamp, (named, unnamed, person_of))
        return named, unnamed, person_of

    def show_people(self) -> None:
        """The voices that spoke, named ones with their badges, read again from the meeting's transcript. Left as
        they are when nothing they show has changed: switching tabs asks again, and rebuilding them shifts the page."""
        named, unnamed, person_of = self._voices()
        owner = self._db.owner() if self._db is not None and named else None
        voices = self._db.voiceprint_counts() if self._db is not None and named else {}
        labels = [person_label(person_of.get(name), owner.id if owner else None, voices) if self._db is not None else None
                  for name in named]
        shown = (tuple(named), tuple(labels), unnamed)
        if shown == self._people_shown:
            return
        self._people_shown = shown
        _clear(self._people)
        for index, (name, label) in enumerate(zip(named, labels)):
            self._people.addWidget(_Person(name, index, label))
        if unnamed:
            more = note(f"{'and ' if named else ''}{unnamed} voice{'' if unnamed == 1 else 's'} not named yet")
            more.setWordWrap(False)
            more.setMinimumHeight(PERSON)  # the badges' height, so the words sit level with the names
            self._people.addWidget(more)
        self._people_box.setVisible(bool(named or unnamed))

    def set_flagged(self, flagged: int) -> None:
        self.transcript_tab.setText(transcript_tab_text(flagged))

    def set_tab(self, name: str) -> None:
        """Light the tab of the view in front, without asking for it to be shown."""
        (self.transcript_tab if name == TRANSCRIPT else self.summary_tab).setChecked(True)
        if self.folder is not None:
            self.show_people()  # a voice named or kept on the other tab shows here at once
        for tab, tools in self._tools.items():
            tools.setVisible(tab == name)
        self._place_tools()  # Check words may have come or gone with the AI service's settings

    def tab(self) -> str:
        return TRANSCRIPT if self.transcript_tab.isChecked() else SUMMARY

    def set_focus(self, on: bool) -> None:
        """Show Focus as on or off, without saying it changed."""
        self.focus_button.blockSignals(True)
        self.focus_button.setChecked(on)
        self.focus_button.blockSignals(False)
        self._name_focus()

    def _tab_clicked(self) -> None:
        self.tab_picked.emit(self.sender().property("name"))

    def _focus_toggled(self, on: bool) -> None:
        self._name_focus()
        self.focus_changed.emit(on)

    def _name_focus(self) -> None:
        on = self.focus_button.isChecked()
        self.focus_button.setText("Show meetings" if on else "Focus")
        self.focus_button.setIcon(theme.icon("collapse" if on else "expand", "ink_2"))
        self.focus_button.setToolTip(
            "Bring back the calendar and the meetings list" if on
            else "Hide the calendar and the meetings list, to give this meeting the whole window"
        )

    def restyle(self) -> None:
        """Redraw what takes its colours from the look: called when the look is switched."""
        self.setStyleSheet(_QSS.substitute(theme.tokens()))
        self.badge.setPixmap(theme.icon("mic", "accent_ink", size=26).pixmap(26, 26))
        self._name_focus()
        if self.folder is not None:
            self._chips_shown = self._people_shown = None  # drawn again in the new look's colours
            self._show_details()
            self.show_people()
