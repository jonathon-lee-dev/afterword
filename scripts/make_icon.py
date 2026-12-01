"""Draw the app icon and write app/assets/afterword.ico. Run again after changing a colour.

    python scripts/make_icon.py [--preview sheet.png]

The icon is two speech bubbles, one per recorded track: the call behind, the laptop's
owner in front. The small sizes are drawn separately on their own pixel grid, without
the text lines, because a scaled-down large drawing turns to mush at 16 pixels.
--preview also writes every size, enlarged, to one picture for checking.
"""

import argparse
import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.store.paths import ICON_FILE  # noqa: E402

TILE = "#1D2B4F"
OWNER = "#FFFFFF"
CALL = "#F1C40F"  # the transcript view's highlight for an unsure word

# Windows uses 16 to 32 in title bars, 24 to 48 on the taskbar and the rest in Explorer.
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def _rect(x, y, w, h, r, fill) -> str:
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"/>'


def _triangle(points, fill) -> str:
    return f'<polygon points="{points}" fill="{fill}"/>'


def _small(back, back_tail, front, front_tail, tile_radius, size) -> str:
    """Two plain bubbles on whole pixels. `back` and `front` are x, y, width, height, corner radius."""
    x, y, w, h, r = front
    return "".join([
        _rect(0, 0, size, size, tile_radius, TILE),
        _rect(*back, CALL),
        _triangle(back_tail, CALL),
        _rect(x - 1, y - 1, w + 2, h + 2, r + 1, TILE),  # a one-pixel gap around the front bubble
        _rect(*front, OWNER),
        _triangle(front_tail, OWNER),
    ])


SMALL = {
    16: _small((6, 2, 8, 6, 2), "11,7 13,7 13,10", (2, 7, 8, 6, 2), "3,12 3,15 6,12", 3.5, 16),
    20: _small((8, 2, 10, 7, 2.5), "14,8 17,8 17,12", (2, 8, 10, 7, 2.5), "4,14 4,18 8,14", 4.5, 20),
    24: _small((9, 3, 12, 9, 3), "17,11 20,11 20,15", (3, 10, 12, 9, 3), "5,18 5,22 9,18", 5.5, 24),
}

# The full drawing, on a 64-unit square. Even numbers land on whole pixels at 32.
_FRONT = "M16 26h18a8 8 0 0 1 8 8v8a8 8 0 0 1-8 8H25L15 58v-8a8 8 0 0 1-7-8v-8a8 8 0 0 1 8-8Z"
LARGE = "".join([
    _rect(24, 8, 32, 24, 8, CALL),
    _triangle("45,30 53,30 51,40", CALL),
    f'<path d="{_FRONT}" fill="{TILE}" stroke="{TILE}" stroke-width="8" stroke-linejoin="round"/>',
    f'<path d="{_FRONT}" fill="{OWNER}"/>',
    _rect(14, 32, 22, 4, 2, TILE),
    _rect(14, 40, 14, 4, 2, TILE),
])


def svg(size: int) -> str:
    if size in SMALL:
        body = SMALL[size]
    else:
        # The tile keeps a margin of whole pixels, so its edge stays sharp at every size.
        margin = max(1, round(size / 64))
        tile = _rect(margin, margin, size - 2 * margin, size - 2 * margin, round(size * 0.22), TILE)
        body = f'{tile}<g transform="scale({size / 64})">{LARGE}</g>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}">{body}</svg>'


def draw(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg(size).encode())).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return image


def _png(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def write_ico(path: Path, images: list[QImage]) -> None:
    """One .ico holding every size, each stored as a PNG (Windows Vista and later, and Qt, read these)."""
    pictures = [(image.width(), _png(image)) for image in images]
    offset = 6 + 16 * len(pictures)
    entries = b""
    for size, data in pictures:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)  # 0 means 256
        offset += len(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<HHH", 0, 1, len(pictures)) + entries + b"".join(data for _, data in pictures))


def write_preview(path: Path, images: list[QImage]) -> None:
    """Every size at its real size, and enlarged without smoothing, on a light and a dark taskbar."""
    shown = 128
    cell = shown + 16
    sheet = QImage(cell * len(images), 2 * (cell + 72), QImage.Format.Format_ARGB32)
    painter = QPainter(sheet)
    for row, ground in enumerate(("#EEF0F4", "#1E1F23")):
        top = row * (cell + 72)
        painter.fillRect(0, top, sheet.width(), cell + 72, QColor(ground))
        for column, image in enumerate(images):
            left = column * cell + 8
            painter.drawImage(left, top + 8, image if image.width() <= 64 else image.scaledToWidth(64, Qt.TransformationMode.SmoothTransformation))
            smoothing = Qt.TransformationMode.FastTransformation if image.width() < shown else Qt.TransformationMode.SmoothTransformation
            painter.drawImage(left, top + 80, image.scaledToWidth(shown, smoothing))
    painter.end()
    sheet.save(str(path))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--preview", type=Path, help="also write every size, enlarged, to this picture")
    arguments = parser.parse_args()
    application = QGuiApplication(sys.argv)  # noqa: F841  (Qt needs one to draw)
    images = [draw(size) for size in SIZES]
    write_ico(ICON_FILE, images)
    print(ICON_FILE)
    if arguments.preview:
        write_preview(arguments.preview, images)
        print(arguments.preview)
    return 0


if __name__ == "__main__":
    sys.exit(main())
