"""The calendar and meetings columns sliding away and back, instead of vanishing in one frame.

Switching between a meeting's Summary and Transcript tabs, or turning Focus on or off, hides or shows the
columns left of the meeting. Laying the page out again at every step of a slide would be too slow: on an hour's
meeting the transcript takes a fifth of a second or more to fit its lines to a new width. So the page takes its
new layout at once, and a picture slides over it instead. The picture shows the columns as they were (or as they
will be), moving left (or in from the left). Right of the columns' moving edge is always the page as it is now, in
its final place, so the old page and the new one are never seen side by side; while the columns slide back in,
the strip they have not yet covered is the meeting's own left margin, drawn wider. When the slide ends the picture
goes, and the real columns are where it left them.

The picture paints every pixel it covers (so the widgets under it are not painted again at each step), and the
clock starts once the first frame is on screen: the new page's first paint can take a while, and a slide timed
from before it would jump most of the way in its first frame.

Windows' "Animation effects" switch (Settings, Accessibility, Visual effects) turns the slide off.
"""

import sys

from PySide6.QtCore import QEasingCurve, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget

DURATION_MS = 220
_MARGIN_SAMPLE = 3  # how far into the meeting the column drawn wider is taken from, clear of any edge line
MARGIN_ROOM = _MARGIN_SAMPLE + 1  # how much of the meeting a picture of the page after a show must take in
_LONGEST_MS = 2000  # a slide that has not ended by then (its window hidden before it was drawn, say) ends anyway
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

    `wide` is the left of the page with the columns shown, as wide as they are; `now` the same stretch of the
    page as it is now, after the change. The columns move `distance` pixels: the picture of `wide` is drawn that
    much further left at the end of a hide, and at the start of a show. Right of the columns' moving edge `now`
    shows through. On a hide that is the page's new left, uncovered as the columns go. On a show `now` has the
    columns themselves there, so instead the meeting's left margin (a column of `now` just inside the meeting)
    is drawn across the strip still to be covered."""

    ended = Signal()

    def __init__(self, parent: QWidget, at: QRect, wide: QPixmap, now: QPixmap, distance: int, showing: bool):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setGeometry(at)
        self._wide, self._now = wide, now
        self._showing = showing
        self._shift = float(distance if showing else 0)
        self._started = False
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(DURATION_MS)
        # Easing in at both ends: an ease that starts at full speed covers a fifth of the way in its first frame,
        # which reads as a jump rather than a slide.
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._animation.setStartValue(self._shift)
        self._animation.setEndValue(0.0 if showing else float(distance))
        self._animation.valueChanged.connect(self._moved)
        self._animation.finished.connect(self.end)
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self.end)
        self._watchdog.start(_LONGEST_MS)
        self.raise_()
        self.show()

    def _start(self) -> None:
        if not self.isHidden() and self._animation.state() != QVariantAnimation.State.Running:
            self._animation.start()

    def _moved(self, value: float) -> None:
        # Whole device pixels, so the picture is never resampled (and blurred) at 125% or 150% scaling.
        ratio = self.devicePixelRatioF() or 1.0
        self._shift = round(value * ratio) / ratio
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
        if not self._started:
            self._started = True
            QTimer.singleShot(0, self._start)  # time the slide from the first frame on screen
        painter = QPainter(self)
        width, height = float(self.width()), float(self.height())
        edge = width - self._shift  # where the columns' right-hand edge is now
        if edge < width:
            painter.setClipRect(QRectF(edge, 0, width - edge, height))
            if self._showing:
                # The columns are in `now` here already: draw the meeting's left margin across the strip instead.
                ratio = self._now.devicePixelRatio() or 1.0
                sample = min(int(width * ratio) + _MARGIN_SAMPLE, self._now.width() - 1)
                painter.drawPixmap(QRectF(edge, 0, width - edge, height), self._now, QRectF(sample, 0, 1, height * ratio))
            else:
                painter.drawPixmap(0, 0, self._now)
        painter.setClipRect(QRectF(0, 0, edge, height))
        painter.drawPixmap(QRectF(-self._shift, 0, width, height), self._wide,
                           QRectF(0, 0, width * self._wide.devicePixelRatio(), height * self._wide.devicePixelRatio()))
