"""Panel screen drawn like the main screen of the manual [M p.34].

Layout of p.34:

- on the left, the job **preview** on a white background, drawn in the colour of each layer.
  Assumed: the preview shows the whole bed (in the picture, the square is small, top left);
- on the right, a **cyan column**: ``File:`` (three-digit number), ``Spd:`` (mm/s), ``Pow:``
  (two percentages, in the order "max %/min %" of the manual [M p.34]; assumed: the
  picture "12.3%/22.3%" suggests the reverse, to be confirmed on the machine), ``X:`` ``Y:``
  ``Z:`` in narrower fields, followed by "mm"; then a **white layer area**: number and bar of
  the layer colour (assumed: numbered from 0 as in the file; the picture shows "1");
- at the bottom, the light blue **status bar**, black text: state and "Count: n" on the left;
  time above the date on the right. Assumed: the time and the date are those of the PC (p.34
  shows the controller clock); the network icon is not drawn; approximate proportions.

A menu, a dialog or an alarm is shown as a window on top of the whole screen, except the
status bar (assumed: the style of the real windows, p.35 to 43, is not reproduced).

Speed: the preview is drawn once into an image in memory, redone only if the job or the size
changes; at each animation frame, only the head cross is redrawn on top.

The tests always read the screen text through ``text()``: it comes from the same data as the
drawing (``screen_data`` in ui/panel.py).
"""

import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from simbrm.core.job import Job
from simbrm.ui.bed import ruida_color

SCREEN_BG = QColor("#ffffff")
COLUMN_BG = QColor("#8ff0f7")  # cyan of the right column (p.34)
STATUS_BG = QColor("#63a5fc")  # light blue of the status bar (measured on the picture p.34)
STATUS_TEXT = QColor("#000000")
FIELD_BG = QColor("#ffffff")
TEXT = QColor("#000000")
OVERLAY_BG = QColor("#13233a")
OVERLAY_TEXT = QColor("#d8f0ff")
SELECTED_BG = QColor("#ffe082")  # chosen layer, highlighted
OVERLAY_LINE = 15  # height of a window line (px)


def _fit_font(base: QFont, text: str, width: float) -> QFont:
    """Font reduced until ``text`` fits in ``width`` (6 points at least)."""
    font = QFont(base)
    while font.pointSizeF() > 6 and QFontMetricsF(font).horizontalAdvance(text) > width:
        font.setPointSizeF(font.pointSizeF() - 0.5)
    return font


# Fields of the right column, from top to bottom [M p.34].
FIELDS = ("File", "Spd", "Pow", "X", "Y", "Z")


class PanelScreen(QWidget):
    """Graphic screen of the panel; ``set_content`` gives it what to draw."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(300, 200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._lines: list[str] = []
        self._fields: dict[str, str] = {}
        self._status = ""
        self._overlay: list[str] = []
        self._job: Job | None = None
        self._head: tuple[float, float] | None = None
        self._area = (1.0, 1.0)  # bed size (mm)
        # Preview flipped according to the corner of the machine zero, like the bed.
        # Assumed: nothing says that the Ruida screen flips its preview (the picture p.34 shows
        # a square at the top left, on a machine whose zero is not known).
        self.mirror = (False, False)
        self._off = True
        self._selected: int | None = None  # layer chosen on the panel
        self._preview: QPixmap | None = None  # preview kept in memory
        self._preview_key: tuple | None = None
        # The status bar time moves on even when nothing else moves.
        self._clock = QTimer(self)
        self._clock.setInterval(30_000)
        self._clock.timeout.connect(self.update)
        self._clock.start()

    # --- Content ----------------------------------------------------------------------------------

    def set_content(
        self,
        data,
        job: Job | None,
        head: tuple[float, float] | None,
        area: tuple[float, float],
    ) -> None:
        """Content to display: ``data`` (ScreenData of ui/panel.py: lines, fields, status bar,
        window on top), the job, the head and the bed size (mm)."""
        grow = len(data.overlay) != len(self._overlay)
        self._lines = data.lines
        self._fields = data.fields
        self._status = data.status
        self._overlay = data.overlay
        self._job = job
        self._head = head
        self._area = area
        self._off = not data.lines
        self._selected = data.selected_layer
        if grow:
            self.updateGeometry()  # the size hint depends on the open window
        self.update()

    def text(self) -> str:
        """Screen text (same data as the drawing): useful for the tests and for accessibility."""
        return "\n".join(self._lines)

    def sizeHint(self) -> QSize:  # size hint: high enough for the open window
        return QSize(400, max(300, OVERLAY_LINE * len(self._overlay) + 70))

    # --- Drawing ----------------------------------------------------------------------------------

    def _layout(self) -> tuple[QRectF, QRectF, QRectF, QRectF]:
        """Screen areas: all, preview, column, status bar."""
        outer = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        status_h = max(28.0, outer.height() * 0.13)
        column_w = max(130.0, outer.width() * 0.36)
        body_h = outer.height() - status_h
        preview = QRectF(outer.left(), outer.top(), outer.width() - column_w, body_h)
        column = QRectF(preview.right(), outer.top(), column_w, body_h)
        status = QRectF(outer.left(), outer.top() + body_h, outer.width(), status_h)
        return outer, preview, column, status

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (name imposed by Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        outer, preview, column, status = self._layout()
        painter.setPen(QPen(QColor("#555"), 2))
        if self._off:
            painter.setBrush(QColor("#222"))  # machine powered off: screen off
            painter.drawRect(outer)
            painter.end()
            return
        painter.setBrush(SCREEN_BG)
        painter.drawRect(outer)
        painter.drawPixmap(preview.topLeft(), self._preview_pixmap(preview))
        self._draw_head(painter, preview)
        self._draw_column(painter, column)
        self._draw_status(painter, status)
        if self._overlay:
            body = QRectF(outer.left(), outer.top(), outer.width(), status.top() - outer.top())
            self._draw_overlay(painter, body.adjusted(6, 6, -6, -6))
        painter.end()

    def _to_preview(self, area: QRectF):
        """Function (x, y) mm → preview point, whole bed to scale."""
        width, height = self._area
        margin = 8
        scale = min((area.width() - 2 * margin) / width, (area.height() - 2 * margin) / height)

        mirror_x, mirror_y = self.mirror

        def at(x: float, y: float) -> QPointF:
            x, y = (width - x if mirror_x else x), (height - y if mirror_y else y)
            return QPointF(area.left() + margin + x * scale, area.top() + margin + y * scale)

        return at

    def _preview_pixmap(self, area: QRectF) -> QPixmap:
        """Job preview in memory; redone only if the job or the size changes."""
        job = self._job
        key = (id(job), len(job.strokes) if job else 0, int(area.width()), int(area.height()))
        if self._preview is not None and key == self._preview_key:
            return self._preview
        pixmap = QPixmap(max(1, int(area.width())), max(1, int(area.height())))
        pixmap.fill(Qt.GlobalColor.transparent)
        if job is not None:
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            at = self._to_preview(QRectF(0, 0, area.width(), area.height()))
            colors = {layer.index: ruida_color(layer.color) for layer in job.layers}
            for stroke in job.strokes:
                if not stroke.laser_on:
                    continue
                painter.setPen(QPen(colors.get(stroke.layer, TEXT), 1.2))
                for seg in stroke.segments:
                    painter.drawLine(at(seg.x0, seg.y0), at(seg.x1, seg.y1))
            painter.end()
        self._preview, self._preview_key = pixmap, key
        return pixmap

    def _draw_head(self, painter: QPainter, area: QRectF) -> None:
        """Red cross at the head position (redrawn at each frame)."""
        if self._head is None:
            return
        point = self._to_preview(area)(*self._head)
        painter.setPen(QPen(QColor("#c62828"), 1.5))
        painter.drawLine(point + QPointF(-4, 0), point + QPointF(4, 0))
        painter.drawLine(point + QPointF(0, -4), point + QPointF(0, 4))

    @staticmethod
    def _row_height(area: QRectF) -> float:
        return min(24.0, area.height() / 9)

    def field_at(self, pos: QPointF) -> str:
        """Name of the column field under ``pos`` ("Spd", "Pow"…), or "": used by the context
        help (right click). Same geometry as the drawing. An open window (menu, dialog,
        alarm) hides the column: "" (``overlay_line_at``)."""
        if self._off or self._overlay:
            return ""
        column = self._layout()[2]
        row_h = self._row_height(column)
        for index, label in enumerate(FIELDS):
            top = column.top() + 4 + index * row_h
            if QRectF(column.left(), top, column.width(), row_h).contains(pos):
                return label
        return ""

    def overlay_line_at(self, pos: QPointF) -> str:
        """Line of the open window under ``pos`` ("Speed: 40 mm/s"…), or ""; same geometry as
        ``_draw_overlay`` (context help)."""
        if self._off or not self._overlay:
            return ""
        outer, _, _, status = self._layout()
        body = QRectF(outer.left(), outer.top(), outer.width(), status.top() - outer.top())
        area = body.adjusted(6, 6, -6, -6)
        y = area.top() + 4
        for line in self._overlay:
            if y + OVERLAY_LINE > area.bottom():
                break
            if QRectF(area.left(), y, area.width(), OVERLAY_LINE).contains(pos):
                return line
            y += OVERLAY_LINE
        return ""

    def _draw_column(self, painter: QPainter, area: QRectF) -> None:
        """Cyan column: fields in white boxes, then the white layer area."""
        painter.setPen(QPen(QColor("#555"), 1))
        painter.setBrush(COLUMN_BG)
        painter.drawRect(area)
        base = QFont("Consolas", 9)
        row_h = self._row_height(area)
        y = area.top() + 4
        label_w = 40
        for label in FIELDS:
            value = self._fields.get(label, "")
            painter.setFont(base)
            painter.setPen(TEXT)
            painter.drawText(
                QRectF(area.left() + 4, y, label_w, row_h), Qt.AlignmentFlag.AlignVCenter,
                f"{label}:",
            )  # fmt: skip
            axis = label in ("X", "Y", "Z")
            full = area.width() - label_w - 10
            # p.34: X Y Z in narrower boxes, value on the left, "mm" after it.
            box_w = full * 0.55 if axis else full
            box = QRectF(area.left() + label_w + 4, y + 2, box_w, row_h - 4)
            painter.setBrush(FIELD_BG)
            painter.setPen(QPen(QColor("#333"), 1))
            painter.drawRect(box)
            inner = box.adjusted(3, 0, -3, 0)
            painter.setFont(_fit_font(base, value, inner.width()))
            painter.setPen(TEXT)
            align = Qt.AlignmentFlag.AlignVCenter | (
                Qt.AlignmentFlag.AlignLeft if axis else Qt.AlignmentFlag.AlignRight
            )
            painter.drawText(inner, align, value)
            if axis:
                painter.setFont(base)
                painter.drawText(
                    QRectF(box.right() + 4, y, 30, row_h), Qt.AlignmentFlag.AlignVCenter, "mm"
                )
            y += row_h
        self._draw_layers(painter, QRectF(area.left() + 4, y + 4, area.width() - 8,
                                          area.bottom() - y - 8), row_h)  # fmt: skip

    def _draw_layers(self, painter: QPainter, area: QRectF, row_h: float) -> None:
        """White bordered area: layer number and bar of its colour (p.34)."""
        painter.setBrush(FIELD_BG)
        painter.setPen(QPen(QColor("#333"), 1))
        painter.drawRect(area)
        job = self._job
        if job is None or area.height() < row_h:
            return
        painter.setFont(QFont("Consolas", 9))
        fits = max(0, int(area.height() // row_h))
        layers = job.layers
        shown = layers if len(layers) <= fits else layers[: max(0, fits - 1)]
        y = area.top()
        for layer in shown:
            if layer.index == self._selected:  # chosen layer: highlighted
                painter.setBrush(SELECTED_BG)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRect(QRectF(area.left() + 1, y, area.width() - 2, row_h))
            painter.setPen(TEXT)
            painter.drawText(
                QRectF(area.left() + 4, y, 26, row_h), Qt.AlignmentFlag.AlignVCenter,
                str(layer.index),
            )  # fmt: skip
            bar = QRectF(area.left() + 34, y + 3, area.width() - 40, row_h - 6)
            painter.setBrush(ruida_color(layer.color))
            painter.setPen(QPen(QColor("#333"), 1))
            painter.drawRect(bar)
            y += row_h
        if len(shown) < len(layers):
            painter.setPen(TEXT)
            painter.drawText(
                QRectF(area.left() + 4, y, area.width() - 8, row_h),
                Qt.AlignmentFlag.AlignVCenter, f"+ {len(layers) - len(shown)} calque(s)",
            )  # fmt: skip

    def _draw_status(self, painter: QPainter, area: QRectF) -> None:
        """Light blue status bar: state and Count on the left; time, then date, on the right."""
        painter.setPen(QPen(QColor("#555"), 1))
        painter.setBrush(STATUS_BG)
        painter.drawRect(area)
        painter.setFont(QFont("Consolas", 9))
        painter.setPen(STATUS_TEXT)
        painter.drawText(area.adjusted(6, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self._status)
        now = time.localtime()  # assumed: PC clock
        clock = f"{now.tm_hour:02d}:{now.tm_min:02d}\n{now.tm_year}.{now.tm_mon}.{now.tm_mday}"
        painter.drawText(
            area.adjusted(0, 1, -6, -1),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            clock,
        )

    def _draw_overlay(self, painter: QPainter, area: QRectF) -> None:
        """Window of a menu, a dialog or an alarm, on top of the screen."""
        painter.setPen(QPen(QColor("#999"), 1))
        painter.setBrush(OVERLAY_BG)
        painter.drawRect(area)
        base = QFont("Consolas", 9)
        painter.setPen(OVERLAY_TEXT)
        y = area.top() + 4
        width = area.width() - 12
        for line in self._overlay:
            if y + OVERLAY_LINE > area.bottom():
                break
            painter.setFont(_fit_font(base, line, width))
            painter.drawText(QRectF(area.left() + 6, y, width, OVERLAY_LINE), 0, line)
            y += OVERLAY_LINE
