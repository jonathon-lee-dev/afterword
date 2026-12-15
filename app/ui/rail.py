"""The rail down the window's left edge, as in Outlook: the app's mark, its two pages (Meetings and
People), and at the foot the look and Settings."""

from string import Template

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QButtonGroup, QFrame, QLabel, QToolButton, QVBoxLayout

from . import theme

WIDTH = 68  # room for a word under each picture
COMPACT_WIDTH = 52  # a narrow window: the pictures alone, the words in the tooltips

_QSS = Template("""
QFrame#rail { background: $panel; border: 0; border-right: 1px solid $line; }
QLabel[role="rail_mark"] { background: $accent; color: $on_accent; border-radius: 10px; font-size: 12pt; font-weight: 700; }
QToolButton[rail="true"] {
    background: transparent; color: $ink_2; border: 0; border-radius: 8px; padding: 6px 2px;
    font-size: 8.25pt; font-weight: 500;
}
QToolButton[rail="true"]:hover { background: $raised; }
QToolButton[rail="true"]:focus { border: 1px solid $accent; }
QToolButton[rail="true"]:checked { background: $accent_soft; color: $accent_ink; font-weight: 600; }
""")


class Rail(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("rail")
        self._compact = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 14, 6, 12)
        layout.setSpacing(4)

        self.mark = QLabel("A")
        self.mark.setProperty("role", "rail_mark")
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mark.setFixedSize(36, 36)
        self.mark.setAccessibleName("Afterword")
        self.mark.setToolTip("Afterword")

        self.meetings = self._button("Meetings", "Your meetings and their summaries")
        self.people = self._button("People", "The people the app knows, and their saved voices")
        pages = QButtonGroup(self)  # one page is always the one in front
        pages.setExclusive(True)
        for button in (self.meetings, self.people):
            button.setCheckable(True)
            pages.addButton(button)
        self.meetings.setChecked(True)
        self.look = self._button("Look", "")  # opens Match Windows, Light and Dark: see restyle()
        self.settings = self._button("Settings", "Microphones, the AI service, Microsoft 365 and updates")

        layout.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(12)
        for button in (self.meetings, self.people):
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        for button in (self.look, self.settings):
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
        self.set_compact(False)
        self.restyle()

    def _button(self, text: str, tip: str) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.setAccessibleName(text)
        if tip:
            button.setToolTip(tip)
        button.setProperty("rail", "true")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _buttons(self) -> tuple[QToolButton, ...]:
        return self.meetings, self.people, self.look, self.settings

    def show_page(self, people: bool) -> None:
        """Mark the page in front: People, or Meetings for everything else."""
        (self.people if people else self.meetings).setChecked(True)

    def set_compact(self, compact: bool) -> None:
        """A narrow window keeps the pictures and drops the words under them."""
        self._compact = compact
        self.setFixedWidth(COMPACT_WIDTH if compact else WIDTH)
        style = Qt.ToolButtonStyle.ToolButtonIconOnly if compact else Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        for button in self._buttons():
            button.setToolButtonStyle(style)
            button.setFixedSize(*((40, 40) if compact else (56, 52)))
        self.mark.setFixedSize(*((32, 32) if compact else (36, 36)))

    @property
    def compact(self) -> bool:
        return self._compact

    def restyle(self, choice: str | None = None) -> None:
        """Pictures in the look's colours. The look button shows the look in use, and says what was
        chosen: theme.LIGHT, theme.DARK, or theme.SYSTEM (or None) to match Windows."""
        self.setStyleSheet(_QSS.substitute(theme.tokens()))
        self.meetings.setIcon(theme.icon("calendar", "ink_2", checked="accent_ink", size=18))
        self.people.setIcon(theme.icon("user", "ink_2", checked="accent_ink", size=18))
        self.settings.setIcon(theme.icon("settings", "ink_2", size=18))
        now = "light" if theme.current() == theme.LIGHT else "dark"
        said = f"Look: {now}" + ("" if choice in (theme.LIGHT, theme.DARK) else ", matching Windows")
        self.look.setText("Look")
        self.look.setAccessibleName(said)
        self.look.setToolTip(f"{said}. Click to choose light, dark, or to match Windows.")
        self.look.setIcon(theme.icon("sun" if now == "light" else "moon", "ink_2", size=18))
        for button in self._buttons():
            button.setIconSize(QSize(18, 18))
