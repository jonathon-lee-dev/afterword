"""Start the app:  python -m app.main"""

import sys
import traceback
from datetime import datetime

from PySide6.QtWidgets import QApplication, QMessageBox

from app.store.paths import app_data_dir
from app.ui.main_window import MainWindow

LOG_FILE = "afterword.log"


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


def main() -> int:
    sys.excepthook = _report_crash
    application = QApplication(sys.argv)
    application.setApplicationName("Afterword")
    window = MainWindow()
    window.show()
    window.ensure_owner()
    window.watch_meetings()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
