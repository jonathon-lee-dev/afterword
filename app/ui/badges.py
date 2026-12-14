"""Badges: a word or two in a small rounded box, filled with one colour, with an optional drawn icon.

One painter for every badge in the app, so they look the same wherever they appear: 6 pixel corners,
a soft fill of the badge's colour mixed into the panel colour, no edge, and the words in that colour,
in sentence case.

The icon is optional. The meeting list and the transcript's flags use one, because several states
need more than colour to tell apart; each has its own shape. Icons are drawn rather than taken from a
font, so they are crisp at any size and the same in every look.
"""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

from . import theme

RADIUS = 6  # the corners
WASH = 0.14  # how much of the badge's colour tints its background: enough to read as a shape without an edge
PAD_X = 8  # the space either side of the words (and of the icon, when there is one)
ICON_GAP = 5  # between the icon and the words
ICON_SHARE = 0.62  # the icon's size, against the height of a line of the badge's words

# The meeting list's states, then the transcript's flags: a voice in doubt, people talking over each
# other, and words the speech engine was unsure of.
ICONS = ("dot", "ring", "clock", "spinner", "check", "alert", "server", "user", "people", "help", "pencil")
ANIMATED_ICONS = {"dot", "spinner"}  # the two that move: give them a phase that runs from 0 to 1


def tint(base: QColor, accent: QColor, share: float) -> QColor:
    """Mix a little of `accent` into `base` (the panel), so the wash works in the light and dark looks."""
    mix = lambda a, b: round(a + (b - a) * share)  # noqa: E731
    return QColor(mix(base.red(), accent.red()), mix(base.green(), accent.green()), mix(base.blue(), accent.blue()))


def _icon_size(metrics: QFontMetricsF) -> int:
    return math.ceil(metrics.height() * ICON_SHARE)


def badge_height(font: QFont) -> int:
    """The usual height: a line of the badge's words and two pixels above and below."""
    return round(QFontMetricsF(font).height()) + 4


def badge_width(text: str, font: QFont, icon: str | None = None) -> int:
    """Whole pixels, so the words always fit and the 1 pixel edge stays sharp."""
    metrics = QFontMetricsF(font)
    width = math.ceil(metrics.horizontalAdvance(text)) + 2 * PAD_X
    if icon:
        width += _icon_size(metrics) + ICON_GAP
    return width


def draw_badge(
    painter: QPainter,
    left: float,
    top: float,
    text: str,
    font: QFont,
    ink: str | QColor,
    icon: str | None = None,
    *,
    phase: float = 0.0,
    height: float | None = None,
    max_right: float | None = None,
    wash: str | QColor | None = None,
) -> QRectF:
    """Draw one badge with its top left corner at (left, top), and return the box it fills.

    `ink` is the badge's colour, as a theme colour name or a QColor: the words, the icon and the
    edge are drawn in it, and the background is the panel with a little of it mixed in, unless
    `wash` (a theme colour name or a QColor) gives the background its own colour. `icon` is
    one of ICONS, or None for words alone. `phase` (0 to 1) moves the "dot" and "spinner" icons.
    `height` defaults to badge_height(font). `max_right` keeps the badge short of that edge,
    shortening the words with "…" if they do not fit.
    """
    metrics = QFontMetricsF(font)
    colour = theme.colour(ink) if isinstance(ink, str) else QColor(ink)
    height = round(height) if height else badge_height(font)
    width = badge_width(text, font, icon)
    if max_right is not None:
        width = max(height, min(width, math.floor(max_right - left)))

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # On whole pixels, so the straight sides are sharp.
    box = QRectF(round(left), round(top), width, height)
    painter.setPen(Qt.PenStyle.NoPen)
    if wash is None:
        painter.setBrush(tint(theme.colour("panel"), colour, WASH))
    else:
        painter.setBrush(theme.colour(wash) if isinstance(wash, str) else QColor(wash))
    painter.drawRoundedRect(box, RADIUS, RADIUS)

    text_left = round(left) + PAD_X
    if icon:
        size = _icon_size(metrics)
        draw_icon(painter, icon, QPointF(text_left + size / 2, box.center().y()), size, colour, phase)
        text_left += size + ICON_GAP
    room = round(left) + width - PAD_X - text_left
    if metrics.horizontalAdvance(text) > room:
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, room)
    if text:
        painter.setFont(font)
        painter.setPen(colour)
        area = QRectF(text_left, round(top), room + 1, height)
        align = Qt.AlignmentFlag.AlignCenter if not icon else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(area, align, text)
    painter.restore()
    return QRectF(round(left), round(top), width, height)


def draw_icon(painter: QPainter, icon: str, centre: QPointF, size: float, ink: QColor, phase: float = 0.0) -> None:
    """One icon, `size` across, centred on `centre`. `phase` (0 to 1) moves the dot and the spinner."""
    r = size / 2
    pen = QPen(ink, max(1.4, size / 6.5))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    half = pen.widthF() / 2
    box = QRectF(centre.x() - r, centre.y() - r, size, size)
    inner = box.adjusted(half, half, -half, -half)

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(pen)
    if icon == "dot":
        # A recording light that breathes: a soft halo grows and fades around a solid dot.
        halo = QColor(ink)
        halo.setAlphaF(0.4 * (1 - phase))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        grow = r * (0.6 + 0.4 * phase)
        painter.drawEllipse(centre, grow, grow)
        painter.setBrush(ink)
        painter.drawEllipse(centre, r * 0.55, r * 0.55)
    elif icon == "ring":
        painter.drawEllipse(inner)
    elif icon == "clock":
        painter.drawEllipse(inner)
        painter.drawPolyline([QPointF(centre.x(), centre.y() - r * 0.5), centre, QPointF(centre.x() + r * 0.38, centre.y() + r * 0.22)])
    elif icon == "spinner":
        faint = QColor(ink)
        faint.setAlphaF(0.25)
        painter.setPen(QPen(faint, pen.widthF()))
        painter.drawEllipse(inner)
        painter.setPen(pen)
        painter.drawArc(inner, int((90 - phase * 360) * 16), -110 * 16)  # sixteenths of a degree, clockwise
    elif icon == "check":
        painter.drawPolyline([
            QPointF(box.left() + size * 0.12, centre.y() + size * 0.02),
            QPointF(box.left() + size * 0.40, box.top() + size * 0.78),
            QPointF(box.left() + size * 0.90, box.top() + size * 0.22),
        ])
    elif icon == "alert":
        painter.drawEllipse(inner)
        painter.drawLine(QPointF(centre.x(), centre.y() - r * 0.45), QPointF(centre.x(), centre.y() + r * 0.05))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        dot = pen.widthF() * 0.6
        painter.drawEllipse(QPointF(centre.x(), centre.y() + r * 0.45), dot, dot)
    elif icon == "server":  # two stacked units of a server, each with its light: waiting for the processing server
        gap = size * 0.12
        unit_height = (inner.height() - gap) / 2
        for top in (inner.top(), inner.top() + unit_height + gap):
            unit = QRectF(inner.left(), top, inner.width(), unit_height)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(unit, size * 0.1, size * 0.1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink)
            light = pen.widthF() * 0.55
            painter.drawEllipse(QPointF(unit.left() + unit.width() * 0.28, unit.center().y()), light, light)
    elif icon == "user":  # a head and shoulders: whose voice it is
        head = r * 0.34
        painter.drawEllipse(QPointF(centre.x(), centre.y() - r * 0.42), head, head)
        shoulders = QRectF(centre.x() - r * 0.82, centre.y() + r * 0.2, r * 1.64, r * 1.6)
        painter.drawArc(shoulders, 0, 180 * 16)  # the top half of an oval
    elif icon == "people":  # two voices at once: one person outlined behind, one solid in front
        # Solid in front, so at badge size it reads as two people and not as the outlined "user" above.
        back = r * 0.45
        painter.drawEllipse(QPointF(centre.x() + back, centre.y() - r * 0.5), r * 0.24, r * 0.24)
        painter.drawArc(QRectF(centre.x() + back - r * 0.55, centre.y() + r * 0.05, r * 1.1, r * 1.5), 0, 180 * 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        front = -r * 0.3
        painter.drawEllipse(QPointF(centre.x() + front, centre.y() - r * 0.38), r * 0.34, r * 0.34)
        painter.drawChord(QRectF(centre.x() + front - r * 0.7, centre.y() + r * 0.15, r * 1.4, r * 1.7), 0, 180 * 16)
    elif icon == "help":  # a question mark: words to check. Bare, so it is big enough to read at badge size
        mark = QFont(painter.font())
        mark.setPixelSize(max(round(size * 1.2), 8))
        mark.setWeight(QFont.Weight.Bold)
        painter.setFont(mark)
        painter.drawText(box.adjusted(-size, -size, size, size), Qt.AlignmentFlag.AlignCenter, "?")
    elif icon == "pencil":  # words the AI suggests writing differently: a pencil, point down to the left
        along, across = QPointF(0.7071, -0.7071), QPointF(0.7071, 0.7071)  # up the pencil, and across it
        tip = QPointF(box.left() + size * 0.1, box.bottom() - size * 0.1)
        width = size * 0.26

        def at(up: float, side: float) -> QPointF:
            return tip + along * (size * up) + across * (width * side)

        painter.drawPolygon([tip, at(0.32, 0.5), at(1.0, 0.5), at(1.0, -0.5), at(0.32, -0.5)])
    painter.restore()
