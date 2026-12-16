"""The calendar and meetings columns sliding away and back, instead of vanishing in one frame.

Switching between a meeting's Summary and Transcript tabs, or turning Focus on or off, hides or shows the
columns left of the meeting. Laying the page out again at every step of a slide would be too slow: on an hour's
meeting the transcript takes a fifth of a second or more to fit its lines to a new width. So the page takes its
new layout at once, and a picture slides over it instead. The picture shows the columns as they were (or as they
will be), moving left (or in from the left), and under the columns' moving edge the page as it is now. When the
slide ends the picture goes, and the real columns are where it left them.

Windows' "Animation effects" switch (Settings, Accessibility, Visual effects) turns the slide off.
"""

import sys

from PySide6.QtCore import QEasingCurve, QRect, QVariantAnimation, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget

DURATION_MS = 180
_SPI_GETCLIENTAREAANIMATION = 0x1042


def motion_on() -> bool:
    """False when Windows is set to show no animations; True elsewhere, and when the setting can't be read."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        on = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(_SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(on), 0):
            return bool(on.value)
    except (AttributeError, OSError):
        pass
    return True


class ColumnSlide(QWidget):
    """A picture of the left of the page, over it while the columns slide.

    `wide` is the left of the page with the columns shown, as wide as they are; `narrow` the same stretch of the
    page with them gone (or fewer of them). The columns move `distance` pixels: the picture of `wide` is drawn that
    much further left at the end of a hide, and at the start of a show. Right of the columns' moving edge, `narrow`
    shows through, so the page under the columns is never seen in its new place before its time."""

    ended = Signal()

    def __init__(self, parent: QWidget, at: QRect, wide: QPixmap, narrow: QPixmap, distance: int, showing: bool):
        super().__init__(parent)
        self.setGeometry(at)
        self._wide, self._narrow = wide, narrow
        self._distance = distance
        self._shift = distance if showing else 0
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(DURATION_MS)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.setStartValue(float(self._shift))
        self._animation.setEndValue(0.0 if showing else float(distance))
        self._animation.valueChanged.connect(self._moved)
        self._animation.finished.connect(self.end)
        self.raise_()
        self.show()
        self._animation.start()

    def _moved(self, value: float) -> None:
        self._shift = round(value)
        self.update()

    def end(self) -> None:
        """Stop where the slide was going: the real columns are already there."""
        if self.isHidden():
            return
        self._animation.stop()
        self.hide()
        self.deleteLater()
        self.ended.emit()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        edge = self.width() - self._shift  # where the columns' right-hand edge is now
        painter.setClipRect(QRect(edge, 0, self.width() - edge, self.height()))
        painter.drawPixmap(0, 0, self._narrow)
        painter.setClipRect(QRect(0, 0, edge, self.height()))
        painter.drawPixmap(-self._shift, 0, self._wide)
