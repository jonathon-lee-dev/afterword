"""Menus and drop-down lists the app does not make itself still wear the theme's look."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QMenu, QTextBrowser

from app.ui import theme


@pytest.fixture(params=[theme.LIGHT, theme.DARK])
def look(request):
    application = QApplication.instance() or QApplication([])
    theme.apply(application, request.param)
    return request.param


def _corner_is_clear(widget) -> bool:
    widget.ensurePolished()
    widget.adjustSize()
    return widget.grab().toImage().pixelColor(0, 0).alpha() == 0


def test_every_menu_has_round_corners_and_the_themes_wash_not_fusions_blue_bar(look):
    # A text box's right-click menu: Qt makes it, the app never styles it by hand.
    edit = QLineEdit("words")
    menu = edit.createStandardContextMenu()
    menu.setActiveAction(menu.actions()[0])
    menu.ensurePolished()
    assert menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert menu.windowFlags() & Qt.WindowType.NoDropShadowWindowHint
    assert _corner_is_clear(menu)
    assert menu.palette().color(menu.backgroundRole()).name().upper() == theme.THEMES[look]["panel"].upper()


def test_the_tray_menu_is_see_through_at_the_corners(look):
    menu = QMenu()  # as the tray makes it: no parent
    menu.addAction("Open Afterword")
    assert _corner_is_clear(menu)


def test_a_plain_drop_downs_list_is_see_through_like_the_apps_own(look):
    # QInputDialog.getItem's drop-down is a plain QComboBox, not theme.DropDown.
    box = QComboBox()
    box.addItems(["Speaker 1", "Speaker 2"])
    window = box.view().window()
    window.ensurePolished()
    assert window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert window.windowFlags() & Qt.WindowType.NoDropShadowWindowHint


def test_a_text_browser_has_the_same_rounded_box_as_a_text_box(look):
    # The live notes, the draft and the summary: a text box's edge with a round corner, as Windows 11
    # draws it (faint, a darker line along the bottom), not Fusion's square sunken frame.
    browser, field = QTextBrowser(), QLineEdit()
    for widget in (browser, field):
        widget.resize(200, 80)
        widget.ensurePolished()
    shot, field_shot = browser.grab().toImage(), field.grab().toImage()
    assert shot.pixelColor(100, 0).name().upper() == theme.THEMES[look]["line_soft"].upper()  # the top edge
    assert shot.pixelColor(100, 79).name().upper() == theme.THEMES[look]["faint"].upper()  # the bottom edge
    assert shot.pixelColor(0, 0) == field_shot.pixelColor(0, 0)  # the corner, as a text box's
    assert shot.pixelColor(100, 40) == field_shot.pixelColor(100, 40)  # the inside, the field colour
