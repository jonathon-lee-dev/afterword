"""Put Afterword in the Linux applications menu, with its icon (run by scripts/install.sh).

Writes ~/.local/share/applications/afterword.desktop, which starts "Start Afterword.sh" from the
Afterword folder, and the icon as a PNG under ~/.local/share/icons, which every freedesktop.org
desktop reads. Run it again after moving the Afterword folder. NOT YET RUN ON LINUX.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.autostart import LINUX_ICON, desktop_quote  # noqa: E402
from app.store.paths import ICON_FILE, REPO_ROOT  # noqa: E402


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def save_icon(target: Path) -> None:
    """The app's icon as a 256-pixel PNG. Needs QT_QPA_PLATFORM=offscreen where there is no screen."""
    from PySide6.QtGui import QGuiApplication, QIcon

    application = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 (needed for pixmaps)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not QIcon(str(ICON_FILE)).pixmap(256, 256).save(str(target), "PNG"):
        raise OSError(f"the icon could not be saved to {target}")


def entry() -> str:
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=Afterword",
        "Comment=Record a meeting and get a transcript of who said what",
        "Exec=" + desktop_quote(str(REPO_ROOT / "Start Afterword.sh")),
        f"Path={REPO_ROOT}",
        f"Icon={LINUX_ICON}",
        "Terminal=false",
        "Categories=Office;AudioVideo;",
        "StartupWMClass=Afterword",
        "",
    ])


def main() -> int:
    save_icon(data_home() / "icons" / "hicolor" / "256x256" / "apps" / f"{LINUX_ICON}.png")
    applications = data_home() / "applications"
    applications.mkdir(parents=True, exist_ok=True)
    path = applications / "afterword.desktop"
    path.write_text(entry(), encoding="utf-8")
    path.chmod(0o755)
    print(f"Made {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
