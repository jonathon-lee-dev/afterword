"""The app's two looks, light and dark: the colours, the Qt palette and the stylesheet built from them.

The window follows the computer's own light or dark setting until the user picks
one with the switch at the top left; the choice is then kept in the settings.
"""

import tempfile
from pathlib import Path
from string import Template

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

THEME_SETTING = "theme"
DARK, LIGHT = "dark", "light"

THEMES: dict[str, dict[str, str]] = {
    DARK: {
        "bg": "#0F1318", "panel": "#161B22", "raised": "#1D232C", "field": "#0F1318",
        "line": "#2A323D", "line_soft": "#1D232C",
        "ink": "#E6EAF0", "ink_2": "#C7CEDA", "muted": "#9AA5B4",
        "accent": "#3DD68C", "on_accent": "#06281A", "accent_ink": "#7BE7B3",
        "accent_soft": "#17261F", "accent_line": "#2F6B50",
        "doubt_bg": "#3A1F22", "doubt_ink": "#FF9A91",
        "cross_bg": "#33261A", "cross_ink": "#FFC078",
        "word": "#F2C14E", "unsure_ink": "#F2C14E",
        "info_bg": "#1B2A40", "info_ink": "#8CBEFF", "chip_bg": "#262D38",
        "rec": "#E5484D", "rec_ring": "#4A2326",
        "wave_mic": "#3DD68C", "wave_sys": "#7CC7D8", "wave_idle": "#2A323D",
    },
    LIGHT: {
        "bg": "#F4F6F9", "panel": "#FFFFFF", "raised": "#EEF1F5", "field": "#FFFFFF",
        "line": "#D5DAE2", "line_soft": "#E6EAF0",
        "ink": "#151A21", "ink_2": "#3A4350", "muted": "#566170",
        "accent": "#0E7A4B", "on_accent": "#FFFFFF", "accent_ink": "#0B6B41",
        "accent_soft": "#E3F4EB", "accent_line": "#8CCDAB",
        "doubt_bg": "#FBE6E4", "doubt_ink": "#A3231C",
        "cross_bg": "#FDEFD9", "cross_ink": "#7A4300",
        "word": "#FFE07A", "unsure_ink": "#6B5200",
        "info_bg": "#E2ECFB", "info_ink": "#174EA6", "chip_bg": "#E6EAF0",
        "rec": "#E5484D", "rec_ring": "#F8D4D5",
        "wave_mic": "#0E7A4B", "wave_sys": "#1F7F99", "wave_idle": "#D5DAE2",
    },
}

# One colour per voice, so a name is easy to follow down the transcript.
SPEAKER_COLOURS = {
    DARK: ["#8CBEFF", "#D4B0FF", "#7BE7B3", "#FFC078", "#FF9EC4", "#7CD6E0"],
    LIGHT: ["#174EA6", "#6A2FB0", "#0B6B41", "#8A4B00", "#A8235F", "#0F6B78"],
}

_QSS = Template("""
QMainWindow, QDialog { background: $bg; }
QToolTip { background: $raised; color: $ink; border: 1px solid $line; padding: 4px 6px; }
QSplitter::handle { background: $line; }
QScrollArea { background: transparent; border: 0; }
QScrollArea > QWidget > QWidget { background: transparent; }

QFrame#sidebar, QFrame#stage, QFrame#flagbar, QScrollArea#naming { background: $panel; }
QFrame#bar, QFrame#flagbar { border: 0; border-bottom: 1px solid $line; }
QFrame#card { background: $raised; border: 1px solid $line; border-radius: 8px; }

QLabel#summary { color: $muted; padding: 8px 16px; border-top: 1px solid $line; }
QLabel[role="appname"] { font-size: 11pt; font-weight: 700; }
QLabel[role="title"] { font-size: 12pt; font-weight: 700; }
QLabel[role="caption"] { color: $muted; font-size: 8pt; font-weight: 700; }
QLabel[role="strong"] { font-weight: 600; }
QLabel[role="muted"] { color: $muted; }
QLabel[role="warn"] { color: $cross_ink; }
QLabel[role="doubt"] { color: $doubt_ink; font-weight: 600; }
QLabel[role="clock"] { font-family: "Cascadia Mono", "Consolas", "Menlo", monospace; font-size: 34pt; font-weight: 600; }
QLabel[role="pill"] { color: $muted; font-weight: 600; }
QLabel[role="pill"][state="recording"] { color: $doubt_ink; }

QPushButton {
    background: $raised; color: $ink; border: 1px solid $line; border-radius: 6px;
    padding: 6px 12px; min-height: 20px;
}
QPushButton:hover { border-color: $muted; }
QPushButton:pressed { background: $line; }
QPushButton:focus { border-color: $accent; }
QPushButton:disabled { color: $muted; background: transparent; }
QPushButton[kind="primary"] { background: $accent; color: $on_accent; border-color: $accent; font-weight: 700; }
QPushButton[kind="primary"]:disabled { background: $line; color: $muted; border-color: $line; }
QPushButton[kind="accent"] { background: $accent_soft; color: $accent_ink; border-color: $accent; font-weight: 600; }
QPushButton[kind="accent"]:disabled { background: transparent; color: $muted; border-color: $line; }
QPushButton[kind="danger"] { color: $doubt_ink; }
QPushButton[kind="danger"]:disabled { color: $muted; }
QPushButton[kind="ghost"] { background: transparent; }
QPushButton[small="true"] { padding: 3px 8px; min-height: 18px; }

QPushButton[segmented="true"] { background: transparent; color: $ink_2; }
QPushButton[segmented="true"]:checked { background: $accent_soft; color: $accent_ink; font-weight: 600; }
QPushButton[seg="left"] { border-top-right-radius: 0; border-bottom-right-radius: 0; }
QPushButton[seg="right"] { border-top-left-radius: 0; border-bottom-left-radius: 0; border-left: 0; }
QPushButton[seg="top"] { border-bottom-left-radius: 0; border-bottom-right-radius: 0; text-align: left; }
QPushButton[seg="bottom"] { border-top-left-radius: 0; border-top-right-radius: 0; border-top: 0; text-align: left; }

QLineEdit, QPlainTextEdit {
    background: $field; color: $ink; border: 1px solid $line; border-radius: 6px; padding: 6px 8px;
    selection-background-color: $accent; selection-color: $on_accent;
}
QLineEdit:focus, QPlainTextEdit:focus { border-color: $accent; }
QComboBox QLineEdit { background: transparent; border: 0; padding: 0; }
QComboBox, QDoubleSpinBox { min-height: 30px; }

QFrame#sidebar QListWidget { background: transparent; border: 0; outline: 0; }
QGroupBox QListWidget, QGroupBox QTableWidget { border: 1px solid $line; border-radius: 6px; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid $muted; border-radius: 4px; background: $field; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: url($check); }
QTableWidget { background: $field; border: 0; outline: 0; }
QHeaderView::section {
    background: $field; color: $muted; border: 0; border-bottom: 1px solid $line;
    padding: 8px 10px; font-size: 8pt; font-weight: 700;
}
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle { background: $line; border-radius: 4px; margin: 1px; }
QScrollBar::handle:vertical { min-height: 28px; }
QScrollBar::handle:horizontal { min-width: 28px; }
QScrollBar::handle:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QGroupBox { border: 1px solid $line; border-radius: 8px; margin-top: 12px; padding: 12px 8px 8px 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: $muted; }
""")

_current = DARK
_fusion = False


def current() -> str:
    return _current


def tokens() -> dict[str, str]:
    """The colours of the look in use, by name."""
    return THEMES[_current]


def colour(name: str) -> QColor:
    return QColor(THEMES[_current][name])


def speaker_colour(index: int) -> QColor:
    colours = SPEAKER_COLOURS[_current]
    return QColor(colours[index % len(colours)])


def system_theme() -> str:
    """What the computer itself is set to; dark when it does not say."""
    scheme = QGuiApplication.styleHints().colorScheme()
    return LIGHT if scheme == Qt.ColorScheme.Light else DARK


def _palette(t: dict[str, str]) -> QPalette:
    """The standard controls (lists, drop-downs, tick boxes, dialogs) take their colours from this."""
    role = QPalette.ColorRole
    palette = QPalette()
    for which, name in (
        (role.Window, "bg"), (role.WindowText, "ink"), (role.Base, "field"), (role.AlternateBase, "raised"),
        (role.Text, "ink"), (role.Button, "raised"), (role.ButtonText, "ink"), (role.BrightText, "on_accent"),
        (role.Highlight, "accent"), (role.HighlightedText, "on_accent"), (role.ToolTipBase, "raised"),
        (role.ToolTipText, "ink"), (role.PlaceholderText, "muted"), (role.Link, "accent_ink"),
        (role.Light, "raised"), (role.Midlight, "raised"), (role.Mid, "line"), (role.Dark, "line"), (role.Shadow, "bg"),
    ):
        palette.setColor(which, QColor(t[name]))
    for which in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, which, QColor(t["muted"]))
    return palette


def apply(application: QApplication, name: str) -> None:
    """Switch the whole app to the light or the dark look."""
    global _current, _fusion
    _current = name if name in THEMES else DARK
    if not _fusion:
        # Qt's own cross-platform style: the same controls on Windows and Mac, coloured by the palette.
        application.setStyle("Fusion")
        _fusion = True
    application.setPalette(_palette(tokens()))
    application.setStyleSheet(_QSS.substitute(tokens(), check=_tick_file()))


def _tick_file() -> str:
    """The tick drawn inside a ticked box. A stylesheet can only take it from a file, so it is kept in the temp folder."""
    path = Path(tempfile.gettempdir()) / f"afterword-tick-{_current}.png"
    _draw("tick", "on_accent", 16, scale=1).save(str(path))
    return path.as_posix()


def restyle(widget: QWidget, **properties) -> None:
    """Set the properties the stylesheet looks at, and redraw the widget with them."""
    for name, value in properties.items():
        widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _draw(name: str, colour_name: str, size: int, scale: int = 3) -> QPixmap:
    # Drawn large and shown small by default, so it stays sharp on a high-resolution screen.
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 16, size / 16)  # every icon is drawn on a 16 by 16 grid
    pen = QPen(colour(colour_name), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    def lines(*points: float) -> None:
        for i in range(0, len(points), 4):
            painter.drawLine(QPointF(points[i], points[i + 1]), QPointF(points[i + 2], points[i + 3]))

    if name == "plus":
        pen.setWidthF(2.0)
        painter.setPen(pen)
        lines(8, 3, 8, 13, 3, 8, 13, 8)
    elif name == "sun":
        painter.drawEllipse(QPointF(8, 8), 3, 3)
        lines(8, 1.5, 8, 3, 8, 13, 8, 14.5, 1.5, 8, 3, 8, 13, 8, 14.5, 8,
              3.4, 3.4, 4.4, 4.4, 11.6, 11.6, 12.6, 12.6, 3.4, 12.6, 4.4, 11.6, 11.6, 4.4, 12.6, 3.4)
    elif name == "moon":
        path = QPainterPath(QPointF(13.5, 9.6))
        path.arcTo(QRectF(2.4, 2.4, 11.2, 11.2), -17, -252)
        path.quadTo(QPointF(7.2, 8.8), QPointF(13.5, 9.6))
        painter.drawPath(path)
    elif name == "settings":
        lines(2, 5, 8, 5, 12, 5, 14, 5, 2, 11, 4, 11, 8, 11, 14, 11)
        painter.drawEllipse(QPointF(10, 5), 1.8, 1.8)
        painter.drawEllipse(QPointF(6, 11), 1.8, 1.8)
    elif name == "back":
        lines(10, 3, 5, 8, 5, 8, 10, 13)
    elif name == "tick":
        pen.setWidthF(2.0)
        painter.setPen(pen)
        lines(3.5, 8.5, 6.8, 11.5, 6.8, 11.5, 12.5, 5)
    painter.end()
    return pixmap


def icon(name: str, colour_name: str = "ink", checked: str | None = None, size: int = 16) -> QIcon:
    """A small line drawing in one of the look's colours; `checked` is the colour while the button is on."""
    result = QIcon()
    result.addPixmap(_draw(name, colour_name, size), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(_draw(name, checked or colour_name, size), QIcon.Mode.Normal, QIcon.State.On)
    return result
