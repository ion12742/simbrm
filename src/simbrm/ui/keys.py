"""A panel key drawn as on the machine: shape, colour, border.

A ``KeyButton`` is an ordinary Qt button (click, tooltip, keyboard, tests) whose drawing
alone changes: rounded rectangle, circle, or triangle (arrows), with the fill and the border
given by ``panel.yaml`` (picture of the manual [M p.32]). Pressed, the key darkens;
disabled, it fades; selected with the keyboard (Tab), it has a dotted outline. Only a
click inside the shape counts (not in the corners of a circle or a triangle).
"""

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QPushButton, QWidget

from simbrm.core.panel import PanelKey
from simbrm.ui.theme import readable_text

DEFAULT_FILL = QColor("#f7f7f7")  # white keys of the panel
DEFAULT_BORDER = QColor("#8a8fb0")  # grey-blue border
TEXT_COLOR = QColor("#1d1d1d")  # text on light keys


def key_text_color(fill: QColor) -> QColor:
    """Text of a key: dark on a light key, white on a dark key
    (contrast of at least 4.5 to 1)."""
    return TEXT_COLOR if readable_text(fill) == QColor("#000000") else QColor("#ffffff")


class KeyButton(QPushButton):
    """A panel key, drawn according to its shape."""

    def __init__(self, key: PanelKey, parent: QWidget | None = None) -> None:
        super().__init__(key.label, parent)
        self.key = key
        self.fill = QColor(key.fill) if key.fill else DEFAULT_FILL
        self.border = QColor(key.border) if key.border else DEFAULT_BORDER
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)

    def sizeHint(self) -> QSize:  # size suggested to the layout
        if self.key.shape == "rect":
            return QSize(64, 34)
        return QSize(40, 40)

    def minimumSizeHint(self) -> QSize:
        return QSize(34, 30)

    def _outline(self, area: QRectF) -> QPolygonF | None:
        """Outline of the arrows (triangles), in a centred square; None for the others."""
        side = min(area.width(), area.height())
        square = QRectF(0, 0, side, side)
        square.moveCenter(area.center())
        area = square
        left, right, top, bottom = area.left(), area.right(), area.top(), area.bottom()
        mid_x, mid_y = area.center().x(), area.center().y()
        points = {
            "triangle_up": [(mid_x, top), (right, bottom), (left, bottom)],
            "triangle_down": [(left, top), (right, top), (mid_x, bottom)],
            "triangle_left": [(left, mid_y), (right, top), (right, bottom)],
            "triangle_right": [(left, top), (right, mid_y), (left, bottom)],
        }.get(self.key.shape)
        if points is None:
            return None
        return QPolygonF([QPointF(x, y) for x, y in points])

    def _shape_path(self) -> QPainterPath:
        """Shape of the key (used for drawing and for the click area)."""
        area = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        path = QPainterPath()
        outline = self._outline(area)
        if outline is not None:
            path.addPolygon(outline)
            path.closeSubpath()
        elif self.key.shape == "circle":
            side = min(area.width(), area.height())
            circle = QRectF(0, 0, side, side)
            circle.moveCenter(area.center())
            path.addEllipse(circle)
        else:
            path.addRoundedRect(area, 7, 7)
        return path

    def hitButton(self, pos: QPoint) -> bool:  # noqa: N802 (name imposed by Qt)
        """A click counts only inside the drawn shape."""
        return self._shape_path().contains(QPointF(pos))

    def _text_area(self) -> QRectF:
        """Label area: inside the shape (wide side of the triangles)."""
        area = self._shape_path().boundingRect()
        w, h = area.width(), area.height()
        offsets = {
            "triangle_up": area.adjusted(w * 0.2, h * 0.4, -w * 0.2, 0),
            "triangle_down": area.adjusted(w * 0.2, 0, -w * 0.2, -h * 0.4),
            "triangle_left": area.adjusted(w * 0.4, h * 0.2, 0, -h * 0.2),
            "triangle_right": area.adjusted(0, h * 0.2, -w * 0.4, -h * 0.2),
        }
        return offsets.get(self.key.shape, area)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (name imposed by Qt)
        """Draws the key: filled shape, border, focus, then the label."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = self.fill.darker(120) if self.isDown() else self.fill
        if not self.isEnabled():
            fill = fill.lighter(115)
        thick = 3 if self.key.border else 1.5  # coloured borders stand out, as on p.32
        painter.setPen(QPen(self.border, thick))
        painter.setBrush(fill)
        path = self._shape_path()
        painter.drawPath(path)
        if self.hasFocus():  # key selected with the keyboard: dotted outline
            focus_pen = QPen(QColor("#1f5f99"), 2, Qt.PenStyle.DashLine)
            painter.setPen(focus_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        font = QFont(self.font())
        if self.key.shape != "rect" and len(self.text()) > 2:
            font.setPointSizeF(max(6.0, font.pointSizeF() * 0.8))  # "HOME" fits in the circle
        painter.setFont(font)
        # Disabled (never happens today): the text also follows the lightened background.
        painter.setPen(key_text_color(fill))
        flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
        painter.drawText(self._text_area(), flags, self.text())
        painter.end()
