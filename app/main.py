"""Start the app:  python -m app.main"""

import sys

from PySide6.QtWidgets import QApplication

from app.ui.main_window import MainWindow


def main() -> int:
    application = QApplication(sys.argv)
    application.setApplicationName("Afterword")
    window = MainWindow()
    window.show()
    window.ensure_owner()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
