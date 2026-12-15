"""Start the app:  python -m app.main  (add --tray to start with the window hidden)"""

import sys
import traceback
from datetime import datetime

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from app import autostart, single_instance, updates
from app.store.paths import ICON_FILE, app_data_dir
from app.ui import tray
from app.ui.main_window import MainWindow

LOG_FILE = "afterword.log"
WINDOWS_APP_ID = "Afterword.Desktop"


def use_own_icon(application: QApplication) -> None:
    """Show Afterword's icon in the title bar, on the taskbar and in the Mac dock.

    The app runs inside Python's own program, so Windows would group it with every other
    Python program and show Python's icon. Giving the process its own ID stops that; it
    has to happen before the first window opens.
    """
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_ID)
    application.setWindowIcon(QIcon(str(ICON_FILE)))


def _report_crash(kind, error, trace) -> None:
    """Started from "Start Afterword" there is no console, so an unexpected error would vanish.

    Write it to a log in the app's data folder and tell the user where it is.
    """
    details = "".join(traceback.format_exception(kind, error, trace))
    log = app_data_dir() / LOG_FILE
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as file:
            file.write(f"\n{datetime.now().isoformat(timespec='seconds')}\n{details}")
    except OSError:
        pass
    if QApplication.instance() is not None:
        QMessageBox.critical(
            None,
            "Afterword",
            f"Something went wrong: {error}\n\nYour recordings are safe. The details were saved to:\n{log}",
        )


def main(argv: list[str] | None = None) -> int:
    """`--tray`: start with the window hidden, as at login (app/autostart.py)."""
    argv = sys.argv if argv is None else argv
    hidden = autostart.TRAY_ARGUMENT in argv
    sys.excepthook = _report_crash
    application = QApplication(argv)
    application.setApplicationName("Afterword")
    name = single_instance.server_name(app_data_dir())
    running = single_instance.claim(app_data_dir())  # noqa: F841 (held for the app's life)
    if running is None:
        # Already running; it shows its window if asked to. It may still be opening, so it is given a moment.
        single_instance.hand_over_patiently(name, single_instance.TRAY if hidden else single_instance.SHOW)
        return 0
    use_own_icon(application)
    window = MainWindow()
    listener = single_instance.Listener(name, window.handle_request)  # noqa: F841 (kept for the app's life)
    if tray.available():
        # Closing the window hides it; the app ends from the icon's menu.
        application.setQuitOnLastWindowClosed(False)
        window.use_tray(tray.Tray(window))
    else:
        hidden = False  # nowhere to hide it
    application.aboutToQuit.connect(window.shut_down)  # also when Windows ends the session
    if not hidden or window.db.owner() is None:
        window.show()
    window.ensure_owner()
    window.report_update(updates.take_result())  # the update that started this run, if one did
    window.watch_meetings()
    try:
        autostart.keep_current(window.db)
    except autostart.AutostartError:
        pass  # the switch in Settings shows it is off, and turning it on again says why
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
