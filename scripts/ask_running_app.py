"""Pass a request to the copy of Afterword running for this data folder (app/single_instance.py).

    .venv\\Scripts\\python.exe scripts\\ask_running_app.py quit-if-idle

Exit code 0 when a copy was running and was told, 1 when none was listening. Whether it acted on the
request is for the caller to see: quit-if-idle is ignored while anything would be cut short.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QCoreApplication  # noqa: E402

from app import single_instance  # noqa: E402
from app.store.paths import app_data_dir  # noqa: E402

REQUESTS = {"show": single_instance.SHOW, "tray": single_instance.TRAY, "quit-if-idle": single_instance.QUIT_IF_IDLE}


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in REQUESTS:
        print(f"Usage: ask_running_app.py {'|'.join(REQUESTS)}", file=sys.stderr)
        return 2
    _app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841 (the socket needs one)
    told = single_instance.hand_over(single_instance.server_name(app_data_dir()), REQUESTS[argv[0]])
    return 0 if told else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
