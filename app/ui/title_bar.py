"""The title bar Windows draws over each window, dark in the dark look and light in the light one.

Windows 10 (from 20H1) and 11 draw it in either colour when asked (DWMWA_USE_IMMERSIVE_DARK_MODE), one
window at a time. Each window is asked as it is shown, and every open one again when the look changes.
Qt's own reading of Windows' light or dark setting is left alone, so "Match Windows" still notices
when Windows changes. On a Mac or Linux there is nothing to do: the system draws its own bar.
"""

import sys

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QWidget

_DARK_MODE = 20  # DWMWA_USE_IMMERSIVE_DARK_MODE
_REDRAW_FRAME = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020  # SWP_NOSIZE, NOMOVE, NOZORDER, NOACTIVATE, FRAMECHANGED
_WINDOWS = (Qt.WindowType.Window, Qt.WindowType.Dialog)  # not menus, drop-down lists or tips: they have no bar

_dark = False
_watcher: QObject | None = None


def _ask_windows(widget: QWidget) -> None:
    """Tell Windows which colour this window's bar is; it redraws the bar at once."""
    try:
        import ctypes

        hwnd = int(widget.winId())
        value = ctypes.c_int(1 if _dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, _DARK_MODE, ctypes.byref(value), ctypes.sizeof(value))
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, _REDRAW_FRAME)
    except (AttributeError, OSError):
        pass  # an older Windows without the setting keeps its usual bar


def _has_bar(widget: QWidget) -> bool:
    return widget.isWindow() and widget.windowType() in _WINDOWS


class _Watcher(QObject):
    """Asks for each window's bar colour as the window is shown."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget) and _has_bar(watched):
            _ask_windows(watched)
        return False


def use(application: QApplication, dark: bool) -> None:
    """Draw every window's title bar dark or light, now and as windows are shown."""
    global _dark, _watcher
    if sys.platform != "win32" or application is None or application.platformName() != "windows":
        return  # also not when Qt draws off screen, as in the tests: there are no real windows
    _dark = dark
    if _watcher is None:
        _watcher = _Watcher(application)
        application.installEventFilter(_watcher)
        # Windows switching between light and dark makes Qt set every bar to match it: put the look's back,
        # for Light or Dark picked in Settings, after Qt has done so.
        application.styleHints().colorSchemeChanged.connect(lambda *_: QTimer.singleShot(0, _ask_open_windows))
    # Once Qt has handled the new palette: it sets the open windows' bars itself as it does.
    QTimer.singleShot(0, _ask_open_windows)


def _ask_open_windows() -> None:
    application = QApplication.instance()
    for widget in application.topLevelWidgets() if application is not None else ():
        if widget.isVisible() and _has_bar(widget):
            _ask_windows(widget)
