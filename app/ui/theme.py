"""The app's two looks, light and dark: the typeface, the colours, the Qt palette and the stylesheet built from them.

The window follows the computer's own light or dark setting until the user picks
one with the switch at the top left; the choice is then kept in the settings.

Every control is drawn from the one stylesheet here, so buttons, drop-downs and
text boxes share a height, a corner and a border.
"""

import tempfile
from pathlib import Path
from string import Template

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QComboBox, QFrame, QMenu, QWidget

from app.store.paths import FONTS_DIR

from . import title_bar

THEME_SETTING = "theme"
DARK, LIGHT = "dark", "light"
SYSTEM = "system"  # stored in THEME_SETTING: the look follows Windows' own setting, as it does until one is picked
# Windows' own typeface, as in Outlook and Teams: Segoe UI Variable on Windows 11, Segoe UI on Windows 10.
# Its licence does not let it be bundled, so where neither is installed (Mac, Linux) the app uses Inter,
# whose files are in app/assets/fonts under the SIL Open Font License. One typeface for every page:
# widgets take it from the application's font, and the few that pick a family ask font_family().
# "Segoe UI Variable", not "Segoe UI Variable Text": Qt finds only Regular and Bold under the latter,
# so its semibold headings came out bold.
FONT_FAMILIES = ("Segoe UI Variable", "Segoe UI", "Inter")
FONT_POINTS = 9.75  # 13 pixels on a screen at normal scaling

THEMES: dict[str, dict[str, str]] = {
    # Graphite: neutral greys with no blue cast, as in Windows 11's dark mode, and its light blue accent.
    # Each surface a clear step lighter than the one under it: the page, the panels, then the controls.
    DARK: {
        "bg": "#1C1C1C", "panel": "#242424", "raised": "#2E2E2E", "field": "#1F1F1F",
        "pane": "#202020",  # the calendar's column, as Outlook's folder pane: a shade off the meetings list
        "line": "#3B3B3B", "line_soft": "#2B2B2B",
        "ink": "#F5F5F5", "ink_2": "#D9D9D9", "muted": "#ADADAD", "faint": "#7C7C7C",
        "accent": "#60CDFF", "on_accent": "#00131F", "accent_ink": "#99DCFF",
        "accent_soft": "#11303E", "accent_line": "#2E6B86",
        "ok_ink": "#6CCB5F", "ok_bg": "#1B3320",  # green, for something finished and fine; the accent is blue
        "danger": "#E5484D", "on_danger": "#FFFFFF",  # the fill of a button that deletes something
        "select_wash": "#2860CDFF", "select_bar": "#60CDFF",  # the selected transcript line: a see-through wash and an edge
        # The three flags: red, amber and yellow are theirs alone, never a voice's. The unsure words in a
        # line are highlighted in the same yellow as their badge, so the two read as a pair.
        "doubt_bg": "#3E1F21", "doubt_ink": "#FF9BA2",
        "cross_bg": "#3B2A16", "cross_ink": "#FCC57E",
        "unsure_bg": "#413616", "unsure_ink": "#F5D061",
        "info_bg": "#11303E", "info_ink": "#99DCFF", "chip_bg": "#333333",
        "notice_bg": "#2F2914",  # the transcript's strip saying how many lines are flagged: a quieter yellow than a badge
        "rec": "#E5484D", "rec_ring": "#4A2326",
        "wave_mic": "#60CDFF", "wave_sys": "#9FE3C6", "wave_idle": "#3B3B3B",
    },
    LIGHT: {
        "bg": "#EDF3FB", "panel": "#FFFFFF", "raised": "#E4ECF7", "field": "#FFFFFF",  # light blue page, white panels
        "pane": "#F5F8FC",
        "line": "#CCD8E8", "line_soft": "#DDE6F2",
        "ink": "#151A21", "ink_2": "#3A4350", "muted": "#566170", "faint": "#9AA3AF",
        "accent": "#1A62C7", "on_accent": "#FFFFFF", "accent_ink": "#1557B0",
        "accent_soft": "#E3EDFC", "accent_line": "#9DBFF0",
        "ok_ink": "#0B6B41", "ok_bg": "#DDF3E8",
        "danger": "#C4262E", "on_danger": "#FFFFFF",
        "select_wash": "#1A1A62C7", "select_bar": "#1A62C7",
        "doubt_bg": "#FBE6E4", "doubt_ink": "#A3231C",
        "cross_bg": "#FDEFD9", "cross_ink": "#7A4300",
        "unsure_bg": "#FFEDB0", "unsure_ink": "#6B5200",
        "info_bg": "#E2ECFB", "info_ink": "#174EA6", "chip_bg": "#DDE6F2",
        "notice_bg": "#FFF6DB",
        "rec": "#E5484D", "rec_ring": "#F8D4D5",
        "wave_mic": "#1A62C7", "wave_sys": "#1F7F99", "wave_idle": "#CCD8E8",
    },
}

# One colour per voice, so a name is easy to follow down the transcript: blue, violet, teal, green,
# plum and slate. Cool and neutral hues only, so a person never wears a flag's red, amber or yellow.
SPEAKER_COLOURS = {
    DARK: ["#7CC8FF", "#C3A6FF", "#5FD6CF", "#86D89B", "#EE9FD9", "#B4BCC8"],
    LIGHT: ["#2563C9", "#7149C6", "#0E7C86", "#2F7D4F", "#9B3F8F", "#56657A"],
}
# The same voices as the fill of a round badge with white initials: deep enough in both looks for white to read.
AVATAR_COLOURS = {
    DARK: ["#2F6BD0", "#7752CC", "#11828C", "#348457", "#A04594", "#5D6C82"],
    LIGHT: ["#2563C9", "#7149C6", "#0E7C86", "#2F7D4F", "#9B3F8F", "#56657A"],
}

# Two surfaces: the page ($bg) holds the content, and the bars and side panels ($panel) sit around it.
# Every control is 34 pixels high with a 4 pixel corner and a 1 pixel border, as in Windows 11.
_QSS = Template("""
QMainWindow, QDialog { background: $bg; }
QToolTip { background: $raised; color: $ink; border: 1px solid $line; border-radius: 4px; padding: 5px 8px; }
QSplitter::handle { background: $line; }
QScrollArea { background: transparent; border: 0; }
QScrollArea > QWidget > QWidget { background: transparent; }

QFrame#sidebar, QFrame#stage { background: $panel; }
QFrame#bar { border: 0; border-bottom: 1px solid $line; }

/* The transcript page, in the People page's look: white cards with round corners on the light blue page. */
QSplitter#transcript_split::handle { background: transparent; }
QFrame#transcript_card, QFrame#check_card { background: $panel; border: 1px solid $line; border-radius: 8px; }
QFrame#transcript_card QFrame#bar { border: 0; }
QFrame#flagbar { background: transparent; border: 0; border-radius: 4px; }
QFrame#flagbar[flagged="true"] { background: $notice_bg; }
QFrame#flagbar[flagged="true"] QLabel { color: $unsure_ink; }
QScrollArea#naming QFrame#card { background: $panel; border-radius: 8px; }
QFrame#check_item { background: $panel; border: 1px solid $line_soft; border-radius: 4px; }
QFrame#check_item:hover { border-color: $line; }
QFrame#check_item[selected="true"] { background: $accent_soft; border-color: $accent_line; }
QLabel[role="count"] { background: $unsure_bg; color: $unsure_ink; border-radius: 9px; padding: 1px 8px; font-size: 9pt; font-weight: 600; }
/* A line's tools over the transcript: flat until pointed at, so a row of them reads as one quiet bar. */
QPushButton[kind="tool"] { background: transparent; border-color: transparent; padding: 7px 7px; }
QPushButton[kind="tool"]:hover { background: $raised; border-color: transparent; }
QPushButton[kind="tool"]:focus { border-color: $accent; }
QPushButton[kind="tool"][danger="true"] { color: $doubt_ink; }
QPushButton[kind="tool"]:disabled { background: transparent; color: $faint; }
QFrame#stage { border: 0; border-left: 1px solid $line; }
QFrame#stage[stacked="true"] { border-left: 0; border-bottom: 1px solid $line; }
QFrame#card { background: $raised; border: 1px solid $line; border-radius: 8px; }
QFrame#rule { background: $line; border: 0; }

QLabel#summary { color: $muted; font-size: 9pt; padding: 10px 16px; border-top: 1px solid $line; }
QLabel[role="appname"] { font-size: 11.25pt; font-weight: 700; }
QLabel[role="title"] { font-size: 12pt; font-weight: 700; }
QLabel[role="caption"] { color: $ink; font-weight: 600; }  /* a small heading, in sentence case as in Outlook */
QLabel[role="strong"] { font-weight: 600; }
QLabel[role="field"] { color: $muted; font-weight: 600; }
QLabel[role="muted"] { color: $muted; }
QLabel[role="small"] { color: $muted; font-size: 9pt; }
QLabel[role="warn"] { color: $cross_ink; font-size: 9pt; }
QLabel[role="ok"] { color: $ok_ink; font-size: 9pt; }

/* As Windows 11 draws a button: a 4 pixel corner and a faint edge, a shade darker along the bottom. */
QPushButton {
    background: $raised; color: $ink; border: 1px solid $line_soft; border-bottom-color: $line; border-radius: 4px;
    padding: 7px 10px; min-height: 18px; font-weight: 500;
}
QPushButton:hover { border-color: $line; border-bottom-color: $faint; }
QPushButton:pressed { background: $line; }
QPushButton:focus { border-color: $accent; }
QPushButton:disabled { color: $faint; }
QFrame#card QPushButton { background: $panel; }
QPushButton[kind="primary"], QFrame#card QPushButton[kind="primary"] {
    background: $accent; color: $on_accent; border-color: $accent; font-weight: 600;
}
QPushButton[kind="primary"]:disabled { background: $line; color: $faint; border-color: $line; }
QPushButton[kind="accent"] { background: $accent_soft; color: $accent_ink; border-color: $accent_line; font-weight: 600; }
QPushButton[kind="accent"]:hover { border-color: $accent; }
QPushButton[kind="accent"]:disabled { background: $raised; color: $faint; border-color: $line; }
QPushButton[kind="outline"] { background: transparent; color: $accent_ink; border-color: $accent; font-weight: 600; }
QPushButton[kind="outline"]:disabled { color: $faint; border-color: $line; }
QPushButton[kind="danger"] { color: $doubt_ink; }
QPushButton[kind="danger"]:disabled { color: $faint; }
QPushButton[kind="ghost"] { background: transparent; }
QPushButton[kind="plain"] { background: $panel; }
QPushButton[small="true"] { padding: 5px 10px; min-height: 18px; }
/* A button that stays down while what it shows is on (the transcript's Show changes). */
QPushButton[toggle="true"]:checked { background: $accent_soft; color: $accent_ink; border-color: $accent_line; font-weight: 600; }
QPushButton[nav="true"] { padding: 0; min-width: 24px; max-width: 24px; min-height: 28px; max-height: 28px; }

/* A meeting's Summary and Transcript tabs (meeting_header.py): words with a line under the one in front. */
QFrame#meeting_header { background: $panel; border: 0; border-bottom: 1px solid $line; }
QFrame#meeting_tools { background: transparent; border: 0; }
QPushButton[tab="true"] {
    background: transparent; color: $muted; border: 0; border-bottom: 2px solid transparent; border-radius: 0;
    padding: 6px 2px 8px 2px; font-weight: 600;
}
QPushButton[tab="true"]:hover { color: $ink; }
QPushButton[tab="true"]:focus { background: $raised; }
QPushButton[tab="true"]:checked { color: $accent_ink; border-bottom-color: $accent; }

QPushButton[segmented="true"] { background: $field; color: $ink_2; }
QPushButton[segmented="true"]:checked { background: $accent_soft; color: $accent_ink; border-color: $accent_line; font-weight: 600; }
QPushButton[segmented="true"]:disabled { color: $faint; }
QPushButton[segmented="true"]:checked:disabled { color: $accent_ink; }
QPushButton[seg="left"] { border-top-right-radius: 0; border-bottom-right-radius: 0; }
QPushButton[seg="right"] { border-top-left-radius: 0; border-bottom-left-radius: 0; border-left: 0; }
QPushButton[seg="top"] { border-bottom-left-radius: 0; border-bottom-right-radius: 0; text-align: left; }
QPushButton[seg="bottom"] { border-top-left-radius: 0; border-top-right-radius: 0; border-top: 0; text-align: left; }

/* Text boxes as in Windows 11: a faint edge with a darker line along the bottom, which turns into a blue
   line 2 pixels deep while you type. One pixel less padding under it then, so the words do not move.
   A drop-down is edged like a button, and goes blue all round while it has the focus. */
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QDoubleSpinBox {
    background: $field; color: $ink; border: 1px solid $line_soft; border-bottom-color: $faint; border-radius: 4px;
    selection-background-color: $accent; selection-color: $on_accent;
}
QComboBox { border-bottom-color: $line; }
QLineEdit, QComboBox, QDoubleSpinBox { padding: 7px 10px; min-height: 18px; }
QPlainTextEdit, QTextEdit { padding: 6px 8px; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QDoubleSpinBox:focus { border-bottom: 2px solid $accent; }
QLineEdit:focus, QDoubleSpinBox:focus { padding-bottom: 6px; }
QPlainTextEdit:focus, QTextEdit:focus { padding-bottom: 5px; }
QComboBox:focus, QComboBox:on { border-color: $accent; }
QComboBox:disabled, QLineEdit:disabled, QDoubleSpinBox:disabled { color: $faint; background: $raised; }
QComboBox QLineEdit { background: transparent; border: 0; padding: 0; min-height: 0; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 30px; border: 0; }
QComboBox::down-arrow { image: url($down); width: 12px; height: 12px; }
/* A drop-down's list opens below the box, not over it (Fusion's own popup sits on top of the chosen
   item), and its items look like those in a meeting's menu. */
QComboBox { combobox-popup: 0; }
QComboBox QAbstractItemView {
    background: $panel; color: $ink; border: 1px solid $line; border-radius: 8px; outline: 0; padding: 4px;
}
QComboBox QAbstractItemView::item { padding: 6px 8px; border-radius: 4px; color: $ink; }
QComboBox QAbstractItemView::item:selected, QComboBox QAbstractItemView::item:hover { background: $raised; color: $ink; }
/* The window a list sits in is see-through (see_through), so only the list's rounded panel and its shadow show. */
QComboBoxPrivateContainer { background: transparent; border: 0; }

/* Every menu, as in Windows 11: a meeting's ⋯ menu, the tray icon's, a text box's right-click menu and
   the calendar's months. A panel with round corners, and round items with a soft wash under the pointer,
   like a drop-down's list; never Fusion's square menu with a solid blue bar. The margin is the see-through
   room for its shadow (SHADOW, see_through). */
QMenu { background: $panel; color: $ink; border: 1px solid $line; border-radius: 8px; padding: 4px; margin: 12px; }
QMenu::item { background: transparent; padding: 6px 24px 6px 10px; border-radius: 4px; }
QMenu::item:selected { background: $raised; color: $ink; }
QMenu::item:disabled { background: transparent; color: $faint; }
QMenu::icon { padding-left: 8px; }
QMenu::indicator { width: 16px; height: 16px; padding-left: 6px; }
QMenu::indicator:checked { image: url($menu_tick); }
QMenu::right-arrow { image: url($right); width: 12px; height: 12px; padding-right: 6px; }
QMenu::separator { height: 1px; background: $line_soft; margin: 4px 6px; }
/* Also the calendar's year box (a QSpinBox), shown after a click on the year: the theme's arrows, not Fusion's buttons. */
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button, QSpinBox::up-button, QSpinBox::down-button { border: 0; background: transparent; width: 22px; }
QDoubleSpinBox::up-arrow, QSpinBox::up-arrow { image: url($up); width: 10px; height: 10px; }
QDoubleSpinBox::down-arrow, QSpinBox::down-arrow { image: url($down); width: 10px; height: 10px; }

QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid $muted; border-radius: 4px; background: $field; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: url($tick); }

QFrame#sidebar QListWidget { background: transparent; border: 0; outline: 0; }
QFrame#date_popup { background: $panel; border: 1px solid $line; border-radius: 8px; }
QFrame#calendar_pane { background: $pane; border: 0; border-right: 1px solid $line_soft; }
QCalendarWidget#meeting_calendar QWidget#qt_calendar_navigationbar { background: $panel; }
QCalendarWidget#meeting_calendar[surface="pane"] QWidget#qt_calendar_navigationbar { background: $pane; }
QCalendarWidget#meeting_calendar[surface="pane"] QAbstractItemView { background: $pane; }
/* The column's rows, as Outlook's folders: flat until pointed at; the one shown washed pale blue (with a
   bar at its edge, drawn by ViewRow). Its count sits at the right in a quieter grey. */
QPushButton[navrow="true"] {
    background: transparent; color: $ink; border: 1px solid transparent; border-radius: 4px;
    padding: 0; min-height: 32px; max-height: 32px; font-weight: 400;
}
QPushButton[navrow="true"]:hover { background: $raised; border-color: transparent; }
QPushButton[navrow="true"]:focus { border-color: $accent; }
QPushButton[navrow="true"][current="true"] { background: $accent_soft; }
QPushButton[navrow="true"] QLabel { background: transparent; color: $ink; }
QFrame#calendar_pane QLabel#count { background: transparent; color: $muted; font-size: 9pt; }
QFrame#calendar_pane QWidget#room { background: transparent; }
QPushButton[sectionhead="true"] {
    background: transparent; color: $ink_2; border: 1px solid transparent; border-radius: 4px;
    padding: 4px 6px; min-height: 0; text-align: left; font-weight: 600;
}
QPushButton[sectionhead="true"]:hover { background: $raised; border-color: transparent; }
QPushButton[sectionhead="true"]:focus { border-color: $accent; }
QCalendarWidget#meeting_calendar QToolButton {
    background: transparent; color: $ink; border: 0; border-radius: 4px; padding: 4px 6px; font-weight: 600;
}
QCalendarWidget#meeting_calendar QToolButton:hover { background: $raised; }
QCalendarWidget#meeting_calendar QToolButton::menu-indicator { image: none; width: 0; }
QCalendarWidget#meeting_calendar QAbstractItemView {
    background: $panel; border: 0; outline: 0; selection-background-color: transparent; selection-color: $ink;
}
QCalendarWidget#meeting_calendar QSpinBox { background: $field; color: $ink; border: 1px solid $line; border-radius: 4px; padding: 2px 4px; }
QTableWidget { background: $bg; border: 0; outline: 0; }
QHeaderView { background: $bg; }
QHeaderView::section {
    background: $bg; color: $muted; border: 0; border-bottom: 1px solid $line;
    padding: 9px 10px; font-size: 9pt; font-weight: 500;
}
QHeaderView::section:vertical { padding: 0; border: 0; }
QTableWidget#transcript, QTableWidget#transcript QHeaderView, QTableWidget#transcript QHeaderView::section { background: $panel; }
QTableWidget#transcript QHeaderView::section { border-bottom-color: $line_soft; }
QTableWidget#transcript QHeaderView::section:first { padding-left: 16px; }
QTableWidget#transcript QHeaderView::section:last { padding-right: 16px; }
QDialog#settings, QDialog#export, QDialog#process, QDialog#meetingsummary, QDialog#split, QDialog#message { background: $panel; }
/* Every dialog's buttons sit on one band at the bottom, a shade off the white, as in the People page's look
   (message_box.py). Plain buttons on it are white; the main one is blue, or red when it deletes something. */
QFrame#footer, QFrame#message_footer { background: $bg; border: 0; border-top: 1px solid $line_soft; }
QFrame#footer QPushButton, QFrame#message_footer QPushButton { background: $panel; }
QFrame#footer QPushButton:pressed, QFrame#message_footer QPushButton:pressed { background: $raised; }
QFrame#footer QPushButton[kind="primary"], QFrame#message_footer QPushButton[kind="primary"] { background: $accent; }
QFrame#footer QPushButton[kind="primary"]:disabled { background: $line; }
QFrame#message_footer QPushButton { min-width: 64px; padding: 7px 14px; }
QFrame#message_footer QPushButton[kind="destructive"] { background: $danger; color: $on_danger; border-color: $danger; font-weight: 600; }
QFrame#message_footer QPushButton[kind="primary"]:focus, QFrame#message_footer QPushButton[kind="destructive"]:focus { border-color: $ink; }
QLabel#message_heading { color: $ink; font-size: 11.25pt; font-weight: 600; }
QLabel#message_body { color: $ink_2; }
QLabel#message_note { color: $muted; font-size: 9pt; }
QLabel#message_field { color: $muted; font-weight: 600; font-size: 9pt; }
QFrame#message_card { background: $bg; border: 1px solid $line_soft; border-radius: 8px; }
QFrame#message_chip { background: $panel; border: 1px solid $line_soft; border-radius: 12px; }
QFrame#message_chip QLabel { font-size: 9pt; }
QListWidget#message_choices { background: transparent; border: 0; outline: 0; }
QListWidget#message_choices::item { border: 1px solid $line_soft; border-radius: 4px; margin-bottom: 4px; color: $ink; }
QListWidget#message_choices::item:hover { border-color: $line; }
QListWidget#message_choices::item:selected { background: $accent_soft; border-color: $accent_line; color: $ink; }
QListWidget#settings_nav { background: $panel; border: 0; border-right: 1px solid $line; outline: 0; padding: 12px 8px; }
QListWidget#settings_nav::item { color: $ink_2; padding: 8px 10px; margin-bottom: 2px; border: 0; border-radius: 4px; }
QListWidget#settings_nav::item:hover { background: $raised; }
QListWidget#settings_nav::item:selected { background: $accent_soft; color: $accent_ink; }
QFrame#card QListWidget, QFrame#card QTableWidget { background: $field; border: 1px solid $line; border-radius: 4px; outline: 0; }
QFrame#card QListWidget { padding: 4px; }
QFrame#card QListWidget::item { padding: 6px 8px; border-radius: 4px; }
QFrame#card QTableWidget::item { padding: 0 10px; border-bottom: 1px solid $line_soft; }
QFrame#card QListWidget::item:selected, QFrame#card QTableWidget::item:selected { background: $accent_soft; color: $ink; }
QFrame#card QHeaderView, QFrame#card QHeaderView::section { background: $field; }
QFrame#card QTableWidget QLineEdit { border: 1px solid $accent; border-radius: 0; padding: 0 9px; min-height: 0; }

/* Thin scroll bars, as in Windows 11: a narrow handle that grows wider under the pointer. The bar keeps
   its width, so the list beside it never moves; only the handle's margin changes. */
QScrollBar:vertical { background: transparent; width: 8px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 0; }
QScrollBar::handle { background: $faint; }
QScrollBar::handle:vertical { min-height: 28px; margin: 2px 2px 2px 3px; border-radius: 1px; }
QScrollBar::handle:horizontal { min-width: 28px; margin: 3px 2px 2px 2px; border-radius: 1px; }
QScrollBar::handle:vertical:hover, QScrollBar::handle:vertical:pressed { margin: 1px; border-radius: 3px; background: $muted; }
QScrollBar::handle:horizontal:hover, QScrollBar::handle:horizontal:pressed { margin: 1px; border-radius: 3px; background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
""")

# The dark look only, after the rules above: flatter, so it reads sharp rather than boxed in. Buttons are a fill
# with no edge until they have the keyboard's focus; cards stand apart from the page by their shade, with a faint
# edge; the transcript's things to check are tiles; and its flagged strip is amber words, not a coloured band.
_DARK_QSS = Template("""
QPushButton { border-color: transparent; }
QPushButton:hover { background: $line; border-color: transparent; }
QPushButton:pressed { background: $line_soft; }
QPushButton:focus { border-color: $accent; }
QFrame#card QPushButton { background: $line; }  /* a step lighter than the card it sits on */
QFrame#card QPushButton:hover { border-color: $faint; }
QPushButton[kind="outline"] { border-color: $accent_line; }
QPushButton[kind="accent"] { border-color: transparent; }
QPushButton[kind="tool"]:hover { background: $raised; }
QPushButton[kind="primary"]:hover { background: $accent_ink; border-color: $accent_ink; }
QSplitter::handle { background: $line_soft; }
QFrame#bar { border-bottom: 1px solid $line_soft; }
QFrame#transcript_card, QFrame#check_card { border-color: $line_soft; }
QFrame#check_item { background: $raised; border-color: transparent; }
QFrame#check_item:hover { border-color: $line; }
QFrame#check_item[selected="true"] { background: $accent_soft; border-color: $accent; }
QFrame#flagbar[flagged="true"] { background: transparent; }
""")

_current = DARK
_prepared = False
_families: set[str] = set()  # the typefaces loaded from app/assets/fonts
_family = FONT_FAMILIES[0]  # the one in use, settled when the app starts (_prepare)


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


def avatar_colour(index: int) -> QColor:
    colours = AVATAR_COLOURS[_current]
    return QColor(colours[index % len(colours)])


def tabular(font: QFont) -> QFont:
    """The same font with every digit one width, so times line up in a column without a second typeface."""
    font = QFont(font)
    font.setFeature(QFont.Tag("tnum"), 1)
    return font


def system_theme() -> str:
    """What the computer itself is set to; dark when it does not say."""
    scheme = QGuiApplication.styleHints().colorScheme()
    return LIGHT if scheme == Qt.ColorScheme.Light else DARK


def chosen_look(setting: str | None) -> str:
    """The look to use for what is stored in THEME_SETTING: LIGHT or DARK, or Windows' own for SYSTEM or nothing."""
    return setting if setting in (LIGHT, DARK) else system_theme()


def font_family() -> str:
    """The typeface the whole app is set in: the first of FONT_FAMILIES this computer has."""
    return _family


def mono(points: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    """For the clock and the times: the app's own typeface with every digit one width, so they line up and do not jitter."""
    font = tabular(QApplication.font())
    font.setPointSizeF(points)
    font.setWeight(weight)
    return font


def _palette(t: dict[str, str]) -> QPalette:
    """What the stylesheet does not reach (dialog text, placeholders, links) takes its colours from this."""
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
        palette.setColor(QPalette.ColorGroup.Disabled, which, QColor(t["faint"]))
    return palette


def _prepare(application: QApplication) -> None:
    """Once per run: Qt's own cross-platform style, and the app's typeface."""
    # Fusion draws the same controls on Windows and Mac, coloured by the palette and the stylesheet.
    application.setStyle("Fusion")
    application.installEventFilter(_round_popups)
    global _family
    for file in sorted(FONTS_DIR.glob("*.ttf")):
        _families.update(QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(file))))
    installed = set(QFontDatabase.families())
    _family = next((family for family in FONT_FAMILIES if family in installed), _family)
    font = QFont(application.font())
    if _family in installed:  # with none of them, the computer's own font is used
        font.setFamily(_family)
    font.setPointSizeF(FONT_POINTS)
    if _family in _families:
        # Inter, from the app's files: drawn as designed, smoothed, not snapped to the pixel grid, where
        # snapping makes small text look uneven. Segoe is made for Windows' own snapping, so it keeps it.
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    application.setFont(font)


def apply(application: QApplication, name: str) -> None:
    """Switch the whole app to the light or the dark look."""
    global _current, _prepared
    _current = name if name in THEMES else DARK
    if not _prepared:
        _prepare(application)
        _prepared = True
    application.setPalette(_palette(tokens()))
    pictures = {
        key: _picture_file(key, name, colour_name)
        for key, name, colour_name in (
            ("tick", "tick", "on_accent"), ("down", "down", "muted"), ("up", "up", "muted"),
            ("menu_tick", "tick", "ink"), ("right", "next", "muted"),  # a menu's tick, on the panel, and a submenu's arrow
        )
    }
    if application.styleSheet():
        # Clear the old sheet first: Qt then restyles each widget once. Swapping one sheet straight for
        # another restyles a widget once for every widget it sits inside, about twice the wait here.
        application.setStyleSheet("")
    sheet = _QSS.substitute(tokens(), **pictures)
    if _current == DARK:
        sheet += _DARK_QSS.substitute(tokens())
    application.setStyleSheet(sheet)
    title_bar.use(application, _current == DARK)  # the bar Windows draws over each window


def _picture_file(key: str, name: str, colour_name: str) -> str:
    """A tick or an arrow for the stylesheet, which can only take a picture from a file: kept in the temp folder."""
    path = Path(tempfile.gettempdir()) / f"afterword-{key}-{_current}.png"
    _draw(name, colour_name, 16, scale=2).save(str(path))
    return path.as_posix()


def restyle(widget: QWidget, **properties) -> None:
    """Set the properties the stylesheet looks at, and redraw the widget with them."""
    for name, value in properties.items():
        widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class DropDown(QComboBox):
    """A drop-down whose list opens just clear of the box, below it (or above when there is no room),
    so the box and its border stay in view, and has round corners like the box. The stylesheet does
    the rest of its look."""

    GAP = 4

    def showPopup(self) -> None:
        popup = self.view().window()
        see_through(popup)  # as every drop-down's list is when it is first shown; done here too in case it was shown before
        super().showPopup()
        top = self.mapToGlobal(QPoint(0, 0)).y()
        popup.move(popup.x(), popup.y() + (self.GAP if popup.y() >= top else -self.GAP))


SHADOW = 12  # the see-through room round a popup's panel, where its soft shadow is drawn (also QMenu's margin)
_SHADOW_DROP = 3  # the shadow falls this far below the panel, as if lit from above
_SHADOW_ALPHA = {LIGHT: 46, DARK: 120}  # how dark the shadow is right under the panel's edge, out of 255


def see_through(window: QWidget) -> None:
    """Make a popup's window see-through, with no frame or shadow of its own, so only the rounded panel
    the stylesheet draws in it shows, with a soft shadow round it (_PopupShadow). Must be done before
    the window is first shown."""
    if window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
        return
    window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    # Frameless too: without it Windows keeps a frame it never shows, and the window's corners outside the
    # rounded panel come out black, not see-through. Added to the flags it has: PySide's
    # setWindowFlag(NoDropShadowWindowHint) leaves the hint out, so Windows drew a square shadow.
    window.setWindowFlags(window.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
    if isinstance(window, QFrame) and not isinstance(window, QMenu):
        window.setFrameShape(QFrame.Shape.NoFrame)  # a drop-down's list window
        if window.layout() is not None:
            window.layout().setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)  # a menu's room is its stylesheet margin
    window.installEventFilter(_popup_shadow)


def _is_popup(widget: QObject) -> bool:
    """A menu, or the window a drop-down's list opens in."""
    return isinstance(widget, QMenu) or widget.metaObject().className() == "QComboBoxPrivateContainer"


def _panel(window: QWidget) -> QRect:
    """Where the popup's rounded panel is drawn: its window less the room for the shadow."""
    return window.rect().adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)


def _paint_shadow(window: QWidget) -> None:
    """A soft shadow round the panel, fading out over the room left for it: rings of a faint shade, one a
    pixel wider than the last, so it is darkest at the panel's edge. The panel is drawn over its middle."""
    painter = QPainter(window)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    rings = SHADOW - _SHADOW_DROP
    shade = QColor(0, 0, 0, max(1, _SHADOW_ALPHA.get(_current, 60) // rings))
    painter.setBrush(shade)
    radius = window.property("panel_radius") or 8  # the panel's own corner: a menu's and a drop-down list's
    panel = QRectF(_panel(window)).translated(0, _SHADOW_DROP)
    for spread in range(rings, 0, -1):
        painter.drawRoundedRect(panel.adjusted(-spread, -spread, spread, spread), radius + spread, radius + spread)
    painter.end()


class _PopupShadow(QObject):
    """Watches each popup made see-through: draws its shadow, keeps its panel where Qt meant the whole
    window to go, and closes it on a click in the shadow, as a click anywhere outside the panel does."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.Paint:
            _paint_shadow(watched)
        elif kind == QEvent.Type.Show:
            self._place(watched)
        elif kind == QEvent.Type.MouseButtonPress and self._in_shadow(watched, event.position().toPoint()):
            watched.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)  # the shadow may lie over the box it opened from
            watched.close()
            return True
        return False

    @staticmethod
    def _in_shadow(window: QWidget, point: QPoint) -> bool:
        """A click in the window but outside its panel. A click outside the window is left to Qt, which
        closes the popup without passing the click on when it lands on the drop-down's own box (or the
        button a menu opened from): a click on an open drop-down closes it, not closes and reopens it."""
        return window.rect().contains(point) and not _panel(window).contains(point)

    @staticmethod
    def _place(window: QWidget) -> None:
        if window.property("places_itself"):
            return  # a popup of the app's own (shadowed), which leaves room for the shadow where it opens
        if isinstance(window, QMenu):
            # Qt puts the window's corner where the panel's should be: move the window out by the room
            # round the panel, towards where the menu opened from (a menu near a screen edge opens up or left).
            point, middle = QCursor.pos(), window.geometry().center()
            window.move(window.x() + (-SHADOW if middle.x() >= point.x() else SHADOW),
                        window.y() + (-SHADOW if middle.y() >= point.y() else SHADOW))
        else:
            # Qt sizes a drop-down's list window to the list alone: widen it by the room on every side.
            window.setGeometry(window.geometry().adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW))


_popup_shadow = _PopupShadow()


def shadowed(window: QWidget, radius: int) -> None:
    """Give a popup window of the app's own the same soft shadow as the menus and drop-down lists. Its
    layout must leave SHADOW pixels on every side of its rounded panel (corner `radius`), and it must
    place itself with that room allowed for: see the date picker's open_under."""
    window.setProperty("panel_radius", radius)
    window.setProperty("places_itself", True)
    window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    window.setWindowFlags(window.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
    window.installEventFilter(_popup_shadow)


class _RoundPopups(QObject):
    """Makes every menu and drop-down list in the app see-through as it is first made ready to show,
    including ones Qt makes itself (a text box's right-click menu, a question's drop-down), so the
    stylesheet's round corners and the shadow show everywhere, not only in the app's own DropDown."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Polish and isinstance(watched, QWidget) and _is_popup(watched):
            see_through(watched)
        return False


_round_popups = _RoundPopups()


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
    elif name == "close":  # a cross, as Windows' Dismiss: clears a filter
        lines(4, 4, 12, 12, 12, 4, 4, 12)
    elif name == "back":
        lines(10, 3, 5, 8, 5, 8, 10, 13)
    elif name == "next":
        lines(6, 3, 11, 8, 11, 8, 6, 13)
    elif name == "search":
        painter.drawEllipse(QPointF(7, 7), 4.2, 4.2)
        lines(10.2, 10.2, 13.5, 13.5)
    elif name == "play":
        painter.setBrush(colour(colour_name))
        triangle = QPainterPath(QPointF(5, 3.5))
        triangle.lineTo(12.5, 8)
        triangle.lineTo(5, 12.5)
        triangle.closeSubpath()
        painter.drawPath(triangle)
    elif name == "down":
        lines(4, 6, 8, 10, 8, 10, 12, 6)
    elif name == "up":
        lines(4, 10, 8, 6, 8, 6, 12, 10)
    elif name == "tick":
        pen.setWidthF(2.0)
        painter.setPen(pen)
        lines(3.5, 8.5, 6.8, 11.5, 6.8, 11.5, 12.5, 5)
    elif name == "clock":
        painter.drawEllipse(QPointF(8, 8), 6, 6)
        lines(8, 4.8, 8, 8, 8, 8, 10.2, 9.4)
    elif name == "user":
        painter.drawEllipse(QPointF(8, 5.4), 2.6, 2.6)
        path = QPainterPath(QPointF(3, 13.6))
        path.cubicTo(QPointF(3.6, 11), QPointF(5.6, 9.5), QPointF(8, 9.5))
        path.cubicTo(QPointF(10.4, 9.5), QPointF(12.4, 11), QPointF(13, 13.6))
        painter.drawPath(path)
    elif name == "said":  # a speech bubble
        path = QPainterPath(QPointF(3, 3))
        path.lineTo(13, 3)
        path.quadTo(14, 3, 14, 4)
        path.lineTo(14, 10.2)
        path.quadTo(14, 11.2, 13, 11.2)
        path.lineTo(7.2, 11.2)
        path.lineTo(4, 13.6)
        path.lineTo(4, 11.2)
        path.lineTo(3, 11.2)
        path.quadTo(2, 11.2, 2, 10.2)
        path.lineTo(2, 4)
        path.quadTo(2, 3, 3, 3)
        painter.drawPath(path)
    elif name == "mic":
        painter.drawRoundedRect(QRectF(6, 1.8, 4, 8.4), 2, 2)
        holder = QPainterPath(QPointF(3.5, 7.5))
        holder.arcTo(QRectF(3.5, 3, 9, 9), 180, 180)
        painter.drawPath(holder)
        lines(8, 12, 8, 14.2, 5.6, 14.2, 10.4, 14.2)
    elif name == "calendar":
        painter.drawRoundedRect(QRectF(2.5, 3.5, 11, 10.5), 1.6, 1.6)
        lines(2.5, 6.8, 13.5, 6.8, 5.5, 2, 5.5, 4.8, 10.5, 2, 10.5, 4.8)
    elif name == "sparkle":  # a four-pointed star and a small one: the AI service
        star = QPainterPath(QPointF(7, 3.5))
        for control, point in (((7.6, 8.4), (12.5, 9)), ((7.6, 9.6), (7, 14.5)), ((6.4, 9.6), (1.5, 9)), ((6.4, 8.4), (7, 3.5))):
            star.quadTo(QPointF(*control), QPointF(*point))
        painter.drawPath(star)
        lines(12.5, 1.5, 12.5, 5.5, 10.5, 3.5, 14.5, 3.5)
    elif name == "server":  # two stacked units of a server, each with its light: the processing server
        for top in (2.5, 8.5):
            painter.drawRoundedRect(QRectF(2.5, top, 11, 5), 1.4, 1.4)
            lines(5.2, top + 2.5, 5.4, top + 2.5)
    elif name == "expand":  # four corners pointing out: Focus, to give a view the whole window
        lines(2.5, 6, 2.5, 2.5, 2.5, 2.5, 6, 2.5, 10, 2.5, 13.5, 2.5, 13.5, 2.5, 13.5, 6,
              13.5, 10, 13.5, 13.5, 13.5, 13.5, 10, 13.5, 6, 13.5, 2.5, 13.5, 2.5, 13.5, 2.5, 10)
    elif name == "collapse":  # four corners pointing in: back from Focus
        lines(6, 2.5, 6, 6, 6, 6, 2.5, 6, 10, 2.5, 10, 6, 10, 6, 13.5, 6,
              13.5, 10, 10, 10, 10, 10, 10, 13.5, 2.5, 10, 6, 10, 6, 10, 6, 13.5)
    elif name == "stop":
        painter.setBrush(colour(colour_name))
        painter.drawRoundedRect(QRectF(4.5, 4.5, 7, 7), 1.2, 1.2)
    elif name == "pencil":  # Edit words
        path = QPainterPath(QPointF(3, 13))
        for point in ((3.4, 10.4), (10.6, 3.2), (12.8, 5.4), (5.6, 12.6), (3, 13)):
            path.lineTo(QPointF(*point))
        painter.drawPath(path)
        lines(9.2, 4.6, 11.4, 6.8)
    elif name == "split":  # Split line: a line cut in two
        lines(2.5, 8, 6, 8, 10, 8, 13.5, 8, 8, 3, 8, 13)
    elif name == "trash":  # Delete line
        lines(3, 4.5, 13, 4.5, 6.5, 4.5, 6.5, 2.8, 6.5, 2.8, 9.5, 2.8, 9.5, 2.8, 9.5, 4.5)
        path = QPainterPath(QPointF(4.4, 4.5))
        for point in ((5.2, 13.5), (10.8, 13.5), (11.6, 4.5)):
            path.lineTo(QPointF(*point))
        painter.drawPath(path)
    elif name in ("info", "question", "done"):  # in a ring: a note, a question, and something done
        painter.drawEllipse(QPointF(8, 8), 6, 6)
        if name == "info":
            lines(8, 7.4, 8, 11, 8, 4.9, 8, 5)
        elif name == "question":
            path = QPainterPath(QPointF(6.2, 6.4))
            path.cubicTo(QPointF(6.2, 4), QPointF(9.8, 4), QPointF(9.8, 6.2))
            path.cubicTo(QPointF(9.8, 7.6), QPointF(8, 7.8), QPointF(8, 9.4))
            painter.drawPath(path)
            lines(8, 11.3, 8, 11.4)
        else:
            lines(5.4, 8.2, 7.3, 10.1, 7.3, 10.1, 10.8, 6)
    elif name == "alert":  # a warning triangle
        path = QPainterPath(QPointF(8, 2.4))
        for point in ((14, 13), (2, 13), (8, 2.4)):
            path.lineTo(QPointF(*point))
        painter.drawPath(path)
        lines(8, 6.6, 8, 9.2, 8, 11.1, 8, 11.2)
    elif name == "share":  # a cloud with an arrow going up into it: sending to the processing server
        path = QPainterPath(QPointF(4.6, 12.5))
        path.cubicTo(QPointF(1.6, 12.5), QPointF(1.6, 8), QPointF(4.4, 7.8))
        path.cubicTo(QPointF(4.8, 3.6), QPointF(10.6, 3.2), QPointF(11.4, 7))
        path.cubicTo(QPointF(14.6, 7.2), QPointF(14.6, 12.5), QPointF(11.4, 12.5))
        painter.drawPath(path)
        lines(8, 13.5, 8, 8.5, 6.2, 10.2, 8, 8.5, 8, 8.5, 9.8, 10.2)
    elif name == "key":
        painter.drawEllipse(QPointF(5, 8), 2.6, 2.6)
        lines(7.6, 8, 14, 8, 12, 8, 12, 10.2, 14, 8, 14, 9.8)
    elif name == "update":  # an arrow down onto a line: a new version
        lines(8, 2.5, 8, 10.5, 4.8, 7.4, 8, 10.6, 8, 10.6, 11.2, 7.4, 3, 13.5, 13, 13.5)
    elif name == "flag":
        lines(4, 14, 4, 2.6)
        path = QPainterPath(QPointF(4, 3))
        for point in ((11.6, 3), (10, 5.8), (11.6, 8.6), (4, 8.6)):
            path.lineTo(QPointF(*point))
        painter.drawPath(path)
    painter.end()
    return pixmap


def icon(name: str, colour_name: str = "ink", checked: str | None = None, size: int = 16, selected: str | None = None) -> QIcon:
    """A small line drawing in one of the look's colours; `checked` is the colour while the button is on,
    `selected` the colour while its item is the chosen one in a list."""
    result = QIcon()
    result.addPixmap(_draw(name, colour_name, size), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(_draw(name, checked or colour_name, size), QIcon.Mode.Normal, QIcon.State.On)
    if selected:
        result.addPixmap(_draw(name, selected, size), QIcon.Mode.Selected, QIcon.State.Off)
    return result
