"""The heading over a processed meeting: its name and details, its two tabs, and Focus.

A processed meeting has two views, its summary (meeting_preview.py) and its transcript
(transcript_view.py). They share this heading, so the meeting's name stays put while you move
between them, and each tab is one click away. The Transcript tab says how many lines are flagged
for checking. Focus hides the calendar and the meetings list, to give the transcript the window's
width; clicking it again, or the rail's Meetings, brings them back.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import theme

SUMMARY, TRANSCRIPT = "summary", "transcript"


def transcript_tab_text(flagged: int) -> str:
    return f"Transcript · {flagged} to check" if flagged else "Transcript"


class MeetingHeader(QFrame):
    """`tab_picked` says which tab was clicked (SUMMARY or TRANSCRIPT); `focus_changed` whether Focus is now on."""

    tab_picked = Signal(str)
    focus_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("meeting_header")
        self.folder: str | None = None

        self.title = QLabel()
        self.title.setProperty("role", "title")
        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details = QLabel()
        self.details.setProperty("role", "muted")
        self.details.setWordWrap(True)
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
        heading.setSpacing(2)
        heading.addWidget(self.title)
        heading.addWidget(self.details)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addLayout(heading, 1)
        top.addWidget(self.focus_button, 0, Qt.AlignmentFlag.AlignTop)
        self._tabs_row = QHBoxLayout()
        self._tabs_row.setSpacing(22)
        self._tabs_row.addWidget(self.summary_tab, 0, Qt.AlignmentFlag.AlignBottom)
        self._tabs_row.addWidget(self.transcript_tab, 0, Qt.AlignmentFlag.AlignBottom)
        self._tabs_row.addStretch()
        self._tools: QWidget | None = None  # set_tools()
        self._tools_beside = True  # beside the tabs, or on a row of their own under them
        self._tools_row = QHBoxLayout()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 14, 24, 0)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addLayout(self._tabs_row)
        layout.addLayout(self._tools_row)
        self.restyle()

    def set_tools(self, tools: QWidget) -> None:
        """Put the transcript's tools for the whole meeting at the right of the tabs, shown with its tab.
        Where they would crowd the tabs, they go on a row of their own under them, and wrap there."""
        self._tools = tools
        self._tabs_row.addWidget(tools, 1)  # the row's spare width, so its buttons stay on one line
        tools.setVisible(self.tab() == TRANSCRIPT)
        self._place_tools()

    def _place_tools(self) -> None:
        if self._tools is None:
            return
        buttons = [button for button in self._tools.findChildren(QPushButton) if not button.isHidden()]
        spacing = self._tabs_row.spacing()
        tabs = self.summary_tab.sizeHint().width() + self.transcript_tab.sizeHint().width() + spacing
        tools = sum(button.sizeHint().width() for button in buttons) + 8 * len(buttons)
        margins = self.layout().contentsMargins()
        beside = self.width() - margins.left() - margins.right() >= tabs + 2 * spacing + tools
        if beside == self._tools_beside:
            return
        self._tools_beside = beside
        (self._tools_row if beside else self._tabs_row).removeWidget(self._tools)
        (self._tabs_row if beside else self._tools_row).addWidget(self._tools, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_tools()

    def show_meeting(self, folder: str, title: str, details: str, flagged: int) -> None:
        """Name the meeting shown: `title` is its subject or date, `details` the line under it, and
        `flagged` how many of its lines are flagged for checking."""
        self.folder = str(folder)
        self.title.setText(title)
        self.details.setText(details)
        self.set_flagged(flagged)

    def set_flagged(self, flagged: int) -> None:
        self.transcript_tab.setText(transcript_tab_text(flagged))

    def set_tab(self, name: str) -> None:
        """Light the tab of the view in front, without asking for it to be shown."""
        (self.transcript_tab if name == TRANSCRIPT else self.summary_tab).setChecked(True)
        if self._tools is not None:
            self._tools.setVisible(name == TRANSCRIPT)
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
        self._name_focus()
