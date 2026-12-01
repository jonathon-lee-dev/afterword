"""Small widgets the views share: a wrapping row, the level trace, the round Record button and the busy bar."""

from collections import deque

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QLayout, QPushButton, QSizePolicy, QWidget

from . import theme


class FlowLayout(QLayout):
    """Lays widgets out left to right and starts a new line when the row is full, like words in a paragraph.

    Toolbars use it so their buttons wrap in a narrow window instead of forcing it wider.
    """

    def __init__(self, parent: QWidget | None = None, spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def _arrange(self, rect: QRect, move: bool) -> int:
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        # Break the items into lines first, so each line's items can be centred on its tallest one.
        lines, line, x = [], [], area.x()
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint().boundedTo(QSize(max(area.width(), 1), 16_777_215))
            if line and x + hint.width() > area.right() + 1:
                lines.append(line)
                line, x = [], area.x()
            line.append((item, hint))
            x += hint.width() + self.spacing()
        if line:
            lines.append(line)

        y = area.y()
        for line in lines:
            height = max(hint.height() for _, hint in line)
            x = area.x()
            for item, hint in line:
                if move:
                    item.setGeometry(QRect(QPoint(x, y + (height - hint.height()) // 2), hint))
                x += hint.width() + self.spacing()
            y += height + self.spacing()
        return y - (self.spacing() if lines else 0) - rect.y() + margins.bottom()


class LevelTrace(QWidget):
    """One track's sound level over the last few seconds, newest on the right.

    It shows at a glance that the track is being heard, which a single bar that
    happens to be at rest does not.
    """

    BARS = 56

    def __init__(self, colour_name: str, maximum: int, parent: QWidget | None = None):
        super().__init__(parent)
        self._colour_name, self._maximum = colour_name, maximum
        self._values: deque[int] = deque(maxlen=self.BARS)
        self.setMinimumSize(120, 44)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(280, 60)

    def value(self) -> int:
        return self._values[-1] if self._values else 0

    def setValue(self, value: int) -> None:
        self._values.append(max(0, min(self._maximum, int(value))))
        self.update()

    def clear(self) -> None:
        self._values.clear()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(theme.colour("line"), 1))
        painter.setBrush(theme.colour("bg"))
        painter.drawRoundedRect(frame, 8, 8)

        inner = frame.adjusted(10, 6, -10, -6)
        step = inner.width() / self.BARS
        bar_width = min(4.0, max(1.5, step - 3))
        empty = self.BARS - len(self._values)
        painter.setPen(Qt.PenStyle.NoPen)
        for slot in range(self.BARS):
            heard = slot >= empty
            level = self._values[slot - empty] if heard else 0
            height = 3 + (inner.height() - 3) * level / self._maximum
            painter.setBrush(theme.colour(self._colour_name if heard else "wave_idle"))
            x = inner.left() + slot * step + (step - bar_width) / 2
            painter.drawRoundedRect(QRectF(x, inner.center().y() - height / 2, bar_width, height), 1.5, 1.5)


class RecordButton(QPushButton):
    """The round Record and Stop button: a dot while waiting, a square while recording."""

    SIZE = 76

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setAccessibleName(text)
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(self.SIZE, self.SIZE)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.5)
        circle = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        ring = theme.colour("accent" if self.hasFocus() else "rec_ring")
        painter.setPen(QPen(ring, 5))
        fill = theme.colour("rec")
        painter.setBrush(fill.darker(115) if self.isDown() else fill)
        painter.drawEllipse(circle)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(Qt.GlobalColor.white)
        centre = circle.center()
        if self.text() == "Stop":
            painter.drawRoundedRect(QRectF(centre.x() - 11, centre.y() - 11, 22, 22), 4, 4)
        else:
            painter.drawEllipse(centre, 11, 11)


class BusyBar(QWidget):
    """A thin bar with a sliding block: work is under way, with no percentage to show."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._offset = 0.0
        self.setFixedHeight(6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._step)

    def showEvent(self, event) -> None:
        self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()

    def _step(self) -> None:
        self._offset = (self._offset + 0.012) % 1.0
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        track = QRectF(self.rect())
        painter.setBrush(theme.colour("line"))
        painter.drawRoundedRect(track, 3, 3)
        painter.setClipRect(track)
        block = track.width() * 0.38
        x = -block + (track.width() + block) * self._offset
        painter.setBrush(theme.colour("accent"))
        painter.drawRoundedRect(QRectF(x, 0, block, track.height()), 3, 3)
