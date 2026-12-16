"""Start the app:  python -m app.main  (add --tray to start with the window hidden)"""

import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

# Only these of the app's own files are read before an update left half done is undone (update_in_the_way):
# the rest may be a mix of two versions until then.
from app import update_runner
from app.store.paths import ICON_FILE, REPO_ROOT, app_data_dir

LOG_FILE = "afterword.log"
WINDOWS_APP_ID = "Afterword.Desktop"
UPDATING = "Afterword is being updated. It will open by itself when the update is done."
UNDONE_LOG = "update/undone.log"  # in the app's data folder: an update cut short, undone as Afterword started
BUSY, PUT_BACK = "busy", "put back"
# How long an update by an older runner, which takes no lock, is taken to be still at work (update_in_the_way).
OLDER_RUNNER_MINUTES = 30
# How long after starting the app takes up meetings left unfinished (MainWindow.process_unfinished).
UNFINISHED_AFTER_MS = 10_000


def _minutes_since(path: Path) -> float:
    try:
        return (time.time() - path.stat().st_mtime) / 60
    except OSError:
        return 0.0


def update_in_the_way(root: Path = REPO_ROOT, log: Path | None = None) -> str | None:
    """Whether an update stands in the way of starting: BUSY while the update runner is at work on this
    folder (it starts Afterword when it is done), PUT_BACK when an update was cut short (the computer
    turned off, say) and its files have just been put back as they were, so the app must start afresh
    from them. None, the usual answer, after looking for a few files. Raises OSError when the files
    cannot be put back."""
    if update_runner.running(root):
        return BUSY
    if not update_runner.left_over(root):
        return None
    cut_short = (root / update_runner.NAMES).exists()  # otherwise the update had finished: only tidying is left
    if cut_short and not (root / update_runner.RUNNING).exists() and _minutes_since(root / update_runner.NAMES) < OLDER_RUNNER_MINUTES:
        # An update by the runner of a version from before the lock (0.2.36 and earlier), which never makes
        # .update-running: it may well still be at work (installing the libraries takes minutes), and undoing
        # its files under it would leave a mix of both versions. Only once it is clearly over is it undone.
        return BUSY
    undo_log = update_runner.Log(str(log) if log and cut_short else None)
    try:
        update_runner.undo_leftovers(root, undo_log)
    finally:
        undo_log.close()
    return PUT_BACK if cut_short else None


def start_again() -> None:
    """Start Afterword again as it was started, in a process of its own, with the files as they are now."""
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([sys.executable, *sys.orig_argv[1:]], cwd=str(REPO_ROOT), creationflags=flags, close_fds=True)
    else:  # a session of its own, so it outlives this one and the terminal that started it
        subprocess.Popen([sys.executable, *sys.orig_argv[1:]], cwd=str(REPO_ROOT), start_new_session=True, close_fds=True)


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
        answer = QMessageBox.critical(
            None,
            "Afterword",
            f"Something went wrong: {error}\n\nYour recordings are safe. The details were saved to:\n{log}",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Open,
        )
        if answer == QMessageBox.StandardButton.Open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(log)))  # the log, in the program that opens text files


def main(argv: list[str] | None = None) -> int:
    """`--tray`: start with the window hidden, as at login (app/autostart.py)."""
    argv = sys.argv if argv is None else argv
    sys.excepthook = _report_crash
    application = QApplication(argv)
    application.setApplicationName("Afterword")
    try:
        in_the_way = update_in_the_way(log=app_data_dir() / UNDONE_LOG)
    except OSError as error:
        QMessageBox.critical(None, "Afterword", (
            f"Afterword's last update did not finish, and its files could not be put back ({error}). Another "
            "program may have one open: restart the computer and open Afterword again. If that does not help, "
            "unzip Afterword's latest release and run scripts\\silent_install.cmd from it, which puts every file "
            f'in place again (add -Destination "{REPO_ROOT}" if Afterword is not in the usual folder).'
        ))
        return 1
    if in_the_way == BUSY:
        QMessageBox.information(None, "Afterword", UPDATING)
        return 0
    if in_the_way == PUT_BACK:
        start_again()  # the modules read so far may be the half-installed version's
        return 0

    from app import autostart, single_instance, updates
    from app.ui import tray
    from app.ui.main_window import MainWindow

    hidden = autostart.TRAY_ARGUMENT in argv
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
    # Meetings an earlier run left unfinished (a crash, a power cut, Windows restarting mid-meeting) are
    # processed without being asked, once the window is up and the start-up work is out of the way.
    QTimer.singleShot(UNFINISHED_AFTER_MS, window.process_unfinished)
    try:
        autostart.switch_on_once(window.db)  # a copy installed before starting at login was the default
        autostart.keep_current(window.db)
    except autostart.AutostartError:
        pass  # the switch in Settings shows it is off, and turning it on again says why
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
