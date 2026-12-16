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


def test_popups_are_frameless_so_windows_leaves_their_corners_clear_not_black(look):
    # Without FramelessWindowHint, Windows filled the corners outside the rounded panel with black.
    box = QComboBox()
    for window in (QMenu(), box.view().window()):
        window.ensurePolished()
        assert window.windowFlags() & Qt.WindowType.FramelessWindowHint


def test_a_menu_has_a_soft_shadow_below_its_panel_and_clear_corners(look):
    menu = QMenu()
    menu.addAction("Open transcript")
    menu.addAction("Delete meeting…")
    menu.ensurePolished()
    menu.adjustSize()
    shot = menu.grab().toImage()
    below = shot.pixelColor(shot.width() // 2, shot.height() - theme.SHADOW + 2)  # just under the panel
    assert 0 < below.alpha() < 255
    assert below.red() == below.green() == below.blue() == 0  # a shade of black, not a colour
    assert shot.pixelColor(0, 0).alpha() == 0


def test_a_drop_downs_list_window_has_room_for_the_shadow_round_a_list_as_wide_as_the_box(look):
    box = theme.DropDown()
    box.addItems(["Match Windows", "Light", "Dark"])
    box.resize(300, 34)
    box.show()
    box.showPopup()
    window = box.view().window()
    try:
        assert box.view().geometry().topLeft().toTuple() == (theme.SHADOW, theme.SHADOW)
        assert box.view().width() == box.width()
        assert window.width() == box.width() + 2 * theme.SHADOW
    finally:
        box.hidePopup()
        box.close()


def test_a_click_in_a_popups_shadow_closes_it(look):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    box = theme.DropDown()
    box.addItems(["Match Windows", "Light", "Dark"])
    box.show()
    box.showPopup()
    window = box.view().window()
    assert window.isVisible()
    point = QPointF(2, window.height() / 2)
    QApplication.sendEvent(window, QMouseEvent(
        QEvent.Type.MouseButtonPress, point, window.mapToGlobal(point),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    ))
    assert not window.isVisible()
    box.close()


def test_a_click_on_an_open_drop_downs_box_closes_it_without_opening_it_again(look):
    # Qt closes the list and, as the click is on the box it opened from, marks the click not to be passed
    # on; were the click passed on, the box would open its list again at once, a glitchy flicker.
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    box = theme.DropDown()
    box.addItems(["Standard", "Fast"])
    box.resize(300, 34)
    box.show()
    for x in (box.width() - 12, box.width() // 2):  # the arrow, and the middle of the box
        box.showPopup()
        window = box.view().window()
        point = window.mapFromGlobal(box.mapToGlobal(QPoint(x, box.height() // 2)))
        QTest.mousePress(window.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        assert not window.isVisible()
        assert window.testAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
    box.close()


def test_a_click_on_the_calendar_button_closes_the_open_date_picker_without_reopening_it(look):
    from datetime import date

    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton

    from app.ui.meeting_list import DatePopup

    button = QPushButton("Calendar")
    button.resize(120, 34)
    button.show()
    popup = DatePopup()
    popup.open_under(button, {date(2026, 12, 1)}, None)
    point = popup.mapFromGlobal(button.mapToGlobal(QPoint(20, 8)))  # clear of the shadow's reach
    assert not popup.rect().contains(point)
    QTest.mousePress(popup.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    assert not popup.isVisible()
    assert popup.testAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
    button.close()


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
