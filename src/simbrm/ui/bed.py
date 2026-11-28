"""Bed view: the work area to scale and the job drawn on it.

One scene unit = 1 mm, in machine coordinates (those of the .rd files). The view shows the
bed seen from the front, the back at the top. The corner of the machine zero comes from the
profile (``MachineProfile.origin``): on the BRM, back right, so X grows to the left; the view
is then flipped in X (``mirror_x``), so that the drawing reads as in LightBurn. The texts
placed on the bed are flipped a second time, to stay readable.

Interaction: wheel = zoom around the pointer; drag = move the view; double click (or
``fit_all()``) = whole bed visible. A file dropped on the bed is announced by the
``file_dropped`` signal (the window opens it).
"""

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

from simbrm.core.job import Job, Segment
from simbrm.core.motion import MotionPlan
from simbrm.core.profile import MachineProfile
from simbrm.texts import tr

PLATE_COLOR_HEX = "#f2efe8"
PLATE_COLOR = QColor(PLATE_COLOR_HEX)  # bed background, light
GRID_COLOR = QColor("#d8d3c8")
BORDER_COLOR = QColor("#7a7466")
TRAVEL_COLOR = QColor(120, 120, 120, 110)  # moves with the laser off, discreet
POINTER_COLOR = QColor("#e53935")  # red pointer
MARK_COLOR = QColor("#6b2f0f")  # burn of a Laser key shot
LABEL_COLOR = QColor("#333333")  # texts placed on the bed (grid numbers…)
MARK_PX = 6  # size of a mark on screen, whatever the zoom


def mark_color(power: float) -> QColor:
    """Colour of a mark: from pale brown (low power) to dark brown (100 %), a blend of the
    brown and the bed background (assumed)."""
    t = 0.3 + 0.7 * max(0.0, min(power, 100.0)) / 100
    base = QColor(PLATE_COLOR_HEX)
    return QColor(
        round(base.red() + (MARK_COLOR.red() - base.red()) * t),
        round(base.green() + (MARK_COLOR.green() - base.green()) * t),
        round(base.blue() + (MARK_COLOR.blue() - base.blue()) * t),
    )
HEAD_COLOR = QColor("#3a6ea5")  # head, laser off
LASER_ON_COLOR = QColor("#e8202a")  # head, laser on
# Before the cut, the job is drawn pale; the cut line is opaque and thicker.
PREVIEW_ALPHA = 90
TRACE_WIDTH = 2.5
HEAD_RADIUS_PX = 5  # head radius on screen, whatever the zoom
# The cut line is split into chunks of 500 segments at most: Qt only redraws the chunk that
# grows, not the whole line (smoothness on a large job).
TRACE_CHUNK = 500

GRID_STEP_MM = 100
# Margin around the bed (mm), to see its edges and be able to drag it a little.
SCENE_MARGIN_MM = 50

# Zoom = screen pixels per mm. 0.05: 1300 mm fit in 65 px; 200: 1 mm = 200 px.
ZOOM_STEP = 1.25
ZOOM_MIN, ZOOM_MAX = 0.05, 200.0

# Stacking order (larger = in front): bed, moves, cuts, cut line, head.
Z_PLATE, Z_TRAVEL, Z_CUT, Z_TRACE, Z_HEAD = 0, 1, 2, 3, 4
Z_SHEET = 0.5  # material sheet: on the bed, under the job
SHEET_COLOR = QColor("#d9b98c")  # light wood, half transparent (assumed)
SHEET_COLOR.setAlpha(150)


def ruida_color(value: int) -> QColor:
    """Ruida colour (R | G<<8 | B<<16, docs/RUIDA_PROTOCOL.md §4) → Qt colour."""
    return QColor(value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF)


class SheetItem(QGraphicsRectItem):
    """Material sheet on the bed: Ctrl + drag moves it (without Ctrl, dragging scrolls the
    view); it stays inside the bed while dragged."""

    def __init__(self, view: "BedView") -> None:
        super().__init__()
        self._view = view
        self._placing = False
        self._pressed_at = None
        self.setBrush(QBrush(SHEET_COLOR))
        self.setPen(QPen(SHEET_COLOR.darker(160), 0))
        self.setZValue(Z_SHEET)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def place(self, x: float, y: float) -> None:
        """Places the sheet without reporting a mouse move."""
        self._placing = True
        self.setPos(x, y)
        self._placing = False

    def itemChange(self, change, value):
        """While dragged, the sheet stays inside the bed."""
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and not self._placing:
            area = self._view.plate_item.rect()
            x = min(max(value.x(), 0.0), max(0.0, area.width() - self.rect().width()))
            y = min(max(value.y(), 0.0), max(0.0, area.height() - self.rect().height()))
            return QPointF(x, y)
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        """Ctrl + click: the sheet is picked up; without Ctrl, the event goes to the view
        (scrolling)."""
        if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            event.ignore()
            return
        self._pressed_at = self.pos()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        """End of the drag: the window receives the new corner, only if it changed."""
        super().mouseReleaseEvent(event)
        if self._pressed_at is not None and self.pos() != self._pressed_at:
            self._view.sheet_moved.emit(self.pos().x(), self.pos().y())
        self._pressed_at = None


class BedView(QGraphicsView):
    """The machine bed, with the loaded job."""

    # Path of a file dropped on the bed (a single local file at a time).
    sheet_moved = Signal(float, float)  # sheet corner after a drag
    file_dropped = Signal(str)

    def __init__(self, profile: MachineProfile, parent=None) -> None:
        super().__init__(parent)
        self.profile = profile
        self.setScene(QGraphicsScene(self))
        # View flipped according to the corner of the machine zero; fitInView and zoom()
        # keep this flip (they multiply the scale, without resetting it).
        self._flip = (-1.0 if profile.mirror_x else 1.0, -1.0 if profile.mirror_y else 1.0)
        self.setTransform(QTransform.fromScale(*self._flip))
        # "Show all" followed on resize as long as the view has been neither zoomed nor
        # dragged: otherwise Qt keeps the left edge of the screen, which is now the side of
        # the largest X, and the machine zero (head, sheets) would leave the view.
        self._auto_fit = True
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        # No scroll bars: the view is moved by dragging it, and "show all" really fills the
        # window (otherwise the bars appear after the fit and crop it).
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # The fixed point of the zoom is computed by zoom() itself (see below).
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setBackgroundBrush(QBrush(QColor("#ffffff")))
        self.setAcceptDrops(True)
        self.job_items = []
        self.label_items: list[QGraphicsSimpleTextItem] = []  # labels that are not cut
        self._layer_colors: dict[int, QColor] = {}
        self._job_rect: QRectF | None = None  # bounds of the displayed job (without offset)
        self._job_offset = (0.0, 0.0)  # preview offset (job origin)
        self._draw_plate()
        # Animation: line already cut, current segment, head.
        # Per layer: the chunks of the cut line, the last one being the one that grows.
        self.trace_items: dict[int, list[QGraphicsPathItem]] = {}
        self._trace_counts: dict[int, int] = {}  # segments in the last chunk
        self._head_laser_on: bool | None = None
        # Colour of the cut line per layer when a material is chosen; otherwise, the layer
        # colour.
        self._trace_colors: dict[int, QColor] = {}
        self._trace_last_point: dict[int, tuple[float, float]] = {}
        self._trace_plan: MotionPlan | None = None
        self._trace_done = 0
        self._trace_elapsed = 0.0
        self.partial_item = self.scene().addLine(0, 0, 0, 0)
        self.partial_item.setZValue(Z_TRACE)
        self.partial_item.hide()
        self._make_head()

    # --- Drawing ------------------------------------------------------------------------------

    def _cosmetic_pen(self, color: QColor, width: float = 1.0) -> QPen:
        """Pen with a constant width on screen, whatever the zoom."""
        pen = QPen(color, width)
        pen.setCosmetic(True)
        return pen

    def _draw_plate(self) -> None:
        """Draws the bed (rectangle to scale) and its 100 mm grid."""
        scene = self.scene()
        w, h = self.profile.area_x, self.profile.area_y
        self.plate_item = scene.addRect(
            QRectF(0, 0, w, h), self._cosmetic_pen(BORDER_COLOR, 2), QBrush(PLATE_COLOR)
        )
        self.plate_item.setZValue(Z_PLATE)
        grid = self._cosmetic_pen(GRID_COLOR)
        for x in range(GRID_STEP_MM, int(w), GRID_STEP_MM):
            scene.addLine(x, 0, x, h, grid).setZValue(Z_PLATE)
        for y in range(GRID_STEP_MM, int(h), GRID_STEP_MM):
            scene.addLine(0, y, w, y, grid).setZValue(Z_PLATE)
        self._update_scene_rect()

    def _update_scene_rect(self, job: Job | None = None) -> None:
        """Area that can be browsed: the bed, the job if it goes beyond it, and the margin.

        A path outside the bed (the "out of area" alarm case) thus stays reachable.
        """
        area = self.plate_item.rect()
        if job is not None:
            self._job_rect = None
            for laser_on in (True, False):
                bounds = job.bounds(laser_on=laser_on)
                if bounds is not None:
                    x0, y0, x1, y1 = bounds
                    rect = QRectF(x0, y0, x1 - x0, y1 - y0)
                    self._job_rect = rect if self._job_rect is None else self._job_rect.united(rect)
        if self._job_rect is not None:
            area = area.united(self._job_rect.translated(*self._job_offset))
        m = SCENE_MARGIN_MM
        self.scene().setSceneRect(area.adjusted(-m, -m, m, m))

    def show_labels(self, labels: list[tuple[float, float, str]], size_mm: float = 3.0) -> None:
        """Labels placed on the bed, never cut (test grid): (x, y, text) in mm; cleared with
        the job."""
        font = QFont("Arial")
        font.setPixelSize(10)
        for x, y, text in labels:
            item = QGraphicsSimpleTextItem(text)
            item.setFont(font)
            item.setScale(size_mm / 10)  # 10 font pixels = size_mm on the bed
            item.setBrush(QBrush(LABEL_COLOR))
            # Flipped view: the text is flipped a second time (readable) and keeps the same
            # place on the bed, from x to x + width (its left edge on screen is then x + width).
            item.setTransform(QTransform.fromScale(*self._flip))
            width = item.boundingRect().width() * item.scale()
            height = item.boundingRect().height() * item.scale()
            item.setPos(
                x + width if self._flip[0] < 0 else x, y + height if self._flip[1] < 0 else y
            )
            item.setZValue(Z_CUT)
            self.scene().addItem(item)
            self.label_items.append(item)

    def clear_job(self) -> None:
        """Clears the displayed job and its labels (the bed stays)."""
        for item in self.label_items:
            self.scene().removeItem(item)
        self.label_items = []
        self._job_rect = None
        for item in self.job_items:
            self.scene().removeItem(item)
        self.job_items = []
        self._update_scene_rect()

    def show_job(self, job: Job) -> None:
        """Draws the job: one pale path per layer (its colour), moves in grey."""
        self.clear_job()
        self.clear_trace()
        self._job_offset = (0.0, 0.0)  # new items at their place; the window offsets them
        colors = {layer.index: ruida_color(layer.color) for layer in job.layers}
        self._layer_colors = colors
        paths: dict[int | None, QPainterPath] = {}
        for stroke in job.strokes:
            if not stroke.segments:
                continue  # empty stroke: nothing to draw
            key = stroke.layer if stroke.laser_on else None
            path = paths.setdefault(key, QPainterPath())
            first = stroke.segments[0]
            path.moveTo(first.x0, first.y0)
            for segment in stroke.segments:
                path.lineTo(segment.x1, segment.y1)
        for key, path in paths.items():
            if key is None:
                pen = self._cosmetic_pen(TRAVEL_COLOR)
                pen.setStyle(Qt.PenStyle.DashLine)
            else:
                color = QColor(colors.get(key, QColor("black")))
                color.setAlpha(PREVIEW_ALPHA)
                pen = self._cosmetic_pen(color, 1.5)
            item = self.scene().addPath(path, pen)
            item.setZValue(Z_TRAVEL if key is None else Z_CUT)
            # The preview does not change during the cut: Qt keeps its image in memory instead
            # of drawing it again at each animation frame.
            item.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
            self.job_items.append(item)
        self._update_scene_rect(job)

    # --- Animation --------------------------------------------------------------------------

    def _make_head(self) -> None:
        """The head: a small disc of fixed size on screen (red if the laser fires)."""
        r = HEAD_RADIUS_PX
        self.pointer_item = self.scene().addEllipse(-2.5, -2.5, 5, 5)  # red pointer
        self.pointer_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.pointer_item.setBrush(QBrush(POINTER_COLOR))
        self.pointer_item.setPen(QPen(Qt.PenStyle.NoPen))
        self.pointer_item.setZValue(Z_HEAD + 1)
        self.pointer_item.hide()
        self.mark_items: list = []  # marks of the Laser key
        self.sheet_item: SheetItem | None = None  # material sheet
        self._marks_version = 0
        self.head_item = self.scene().addEllipse(-r, -r, 2 * r, 2 * r)
        self.head_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.head_item.setZValue(Z_HEAD)
        self.head_item.hide()

    def set_job_offset(self, offset: tuple[float, float]) -> None:
        """Places the job preview shifted by ``offset`` mm (job origin); the browsable area
        follows (a job placed outside the bed stays reachable)."""
        if offset == self._job_offset:
            return
        self._job_offset = offset
        for item in self.job_items:
            item.setPos(*offset)
        self._update_scene_rect()

    def show_sheet(self, sheet) -> None:
        """Draws the sheet (or removes it if ``None``); it is moved by dragging it:
        ``sheet_moved`` then gives its new corner (mm)."""
        if sheet is None:
            if self.sheet_item is not None:
                self.scene().removeItem(self.sheet_item)
                self.sheet_item = None
            return
        if self.sheet_item is None:
            self.sheet_item = SheetItem(self)
            self.scene().addItem(self.sheet_item)
        item = self.sheet_item
        item.setRect(0, 0, sheet.width, sheet.height)
        item.setToolTip(
            tr(
                "Plaque : {name}, {width:g} × {height:g} mm — Ctrl + glisser pour la déplacer",
                name=sheet.label or sheet.material_id, width=sheet.width, height=sheet.height,
            )
        )
        item.place(sheet.x, sheet.y)

    def set_sheet_movable(self, movable: bool) -> None:
        """The sheet can be moved with the mouse, or not (during a cut)."""
        if self.sheet_item is not None:
            self.sheet_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, movable)

    def show_marks(self, marks: list, version: int = 0) -> None:
        """Marks of the Laser key shots: one brown dot per shot, at least ``MARK_PX`` pixels
        whatever the zoom, above the head and the pointer; darker if the power is high
        (assumed). Only the new ones are added; a change of ``version`` (cleared by the
        machine) starts again from zero."""
        if version != self._marks_version or len(marks) < len(self.mark_items):
            self.clear_marks()
            self._marks_version = version
        for mark in marks[len(self.mark_items) :]:
            item = self.scene().addEllipse(-MARK_PX / 2, -MARK_PX / 2, MARK_PX, MARK_PX)
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            item.setBrush(QBrush(mark_color(mark.power)))
            item.setPen(QPen(Qt.PenStyle.NoPen))
            item.setPos(mark.x, mark.y)
            item.setZValue(Z_HEAD + 2)  # visible even under the head
            self.mark_items.append(item)

    def clear_marks(self) -> None:
        """Clears the marks (fresh sheet)."""
        for item in self.mark_items:
            self.scene().removeItem(item)
        self.mark_items = []

    def show_head(self, position: tuple[float, float] | None, laser_on: bool) -> None:
        """Places the head (mm) and the red pointer under it; ``None`` hides them (position
        unknown before homing)."""
        if position is None:
            self.head_item.hide()
            self.pointer_item.hide()
            return
        # Red pointer: assumed aligned with the beam and always on.
        self.pointer_item.setPos(*position)
        self.pointer_item.show()
        if laser_on != self._head_laser_on:  # colour changed only when needed
            color = LASER_ON_COLOR if laser_on else HEAD_COLOR
            self.head_item.setBrush(QBrush(color))
            self.head_item.setPen(self._cosmetic_pen(color.darker(150)))
            self._head_laser_on = laser_on
        self.head_item.setPos(*position)
        self.head_item.show()

    def clear_trace(self) -> None:
        """Clears the line already cut."""
        for chunks in self.trace_items.values():
            for item in chunks:
                self.scene().removeItem(item)
        self.trace_items = {}
        self._trace_counts = {}
        self._trace_last_point = {}
        self.partial_item.hide()
        self._trace_plan = None
        self._trace_done = 0

    def _trace_color(self, layer: int) -> QColor:
        if layer in self._trace_colors:
            return self._trace_colors[layer]
        return self._layer_colors.get(layer, QColor("black"))

    def set_trace_colors(self, colors: dict[int, QColor]) -> None:
        """Colours of the cut line per layer (result on the sheet); {} = layer colours. The
        chunks already drawn are recoloured."""
        if colors == self._trace_colors:
            return
        self._trace_colors = dict(colors)
        for layer, chunks in self.trace_items.items():
            pen = self._cosmetic_pen(self._trace_color(layer), TRACE_WIDTH)
            for item in chunks:
                item.setPen(pen)

    def _trace_path_item(self, layer: int) -> QGraphicsPathItem:
        """Chunk of the line that grows for this layer; a new one when it is full."""
        chunks = self.trace_items.setdefault(layer, [])
        if not chunks or self._trace_counts[layer] >= TRACE_CHUNK:
            color = self._trace_color(layer)
            item = self.scene().addPath(QPainterPath(), self._cosmetic_pen(color, TRACE_WIDTH))
            item.setZValue(Z_TRACE)
            chunks.append(item)
            self._trace_counts[layer] = 0
            self._trace_last_point.pop(layer, None)  # a new chunk starts with a moveTo
        return chunks[-1]

    def trace_rect(self, layer: int) -> QRectF:
        """Rectangle that bounds the cut line of a layer (empty if there is none)."""
        rect = QRectF()
        for item in self.trace_items.get(layer, []):
            rect = rect.united(item.path().boundingRect())
        return rect

    def _add_to_trace(self, segment: Segment, layer: int) -> None:
        """Adds a fully cut segment to the line of its layer."""
        item = self._trace_path_item(layer)
        path = item.path()
        start = (segment.x0, segment.y0)
        if self._trace_last_point.get(layer) != start:
            path.moveTo(*start)
        path.lineTo(segment.x1, segment.y1)
        item.setPath(path)
        self._trace_counts[layer] += 1
        self._trace_last_point[layer] = (segment.x1, segment.y1)

    def show_trace(self, plan: MotionPlan | None, elapsed: float) -> None:
        """Draws what is already cut at time ``elapsed`` of the plan (laser on only).

        The line grows over time: finished segments are added only once, the current segment
        is a line updated up to the head.
        """
        if plan is None or not plan.motions:
            self.clear_trace()
            return
        if plan is not self._trace_plan or elapsed < self._trace_elapsed:
            self.clear_trace()
            self._trace_plan = plan
        self._trace_elapsed = elapsed
        finished = elapsed >= plan.total_time
        state = plan.state_at(elapsed)
        done = len(plan.motions) if finished else state.index
        for motion in plan.motions[self._trace_done:done]:
            if motion.segment.laser_on and motion.layer >= 0:
                self._add_to_trace(motion.segment, motion.layer)
        self._trace_done = max(self._trace_done, done)
        current = None if finished else plan.motions[state.index]
        if current is not None and state.laser_on and current.layer >= 0:
            seg = current.segment
            color = self._trace_color(current.layer)
            self.partial_item.setPen(self._cosmetic_pen(color, TRACE_WIDTH))
            self.partial_item.setLine(seg.x0, seg.y0, state.x, state.y)
            self.partial_item.show()
        else:
            self.partial_item.hide()

    # --- View ---------------------------------------------------------------------------------

    def fit_all(self) -> None:
        """Adjusts the zoom to see the whole bed (and the job if it goes beyond it); the view
        then follows the window size, until the next zoom or drag."""
        self._auto_fit = True
        self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event) -> None:
        """Window resized: the whole bed stays visible if the view has been neither zoomed
        nor dragged since the last "show all"."""
        super().resizeEvent(event)
        if self._auto_fit:
            self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Dragging the view (left button): it no longer follows the window size."""
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._auto_fit = False
        super().mouseMoveEvent(event)

    def zoom_factor(self) -> float:
        """Current zoom, in pixels per mm (2 = 2 pixels per mm)."""
        return abs(self.transform().m11())  # positive, view flipped or not

    def zoom(self, factor: float, anchor: QPoint | None = None) -> None:
        """Multiplies the zoom by ``factor``, staying between ZOOM_MIN and ZOOM_MAX.

        ``anchor``: point of the view (pixels) that stays still, the centre by default. The
        wheel passes the pointer position: the targeted point stays under the mouse.
        If the current zoom is already out of bounds (small window after "show all"), zooming
        in the direction that brings it back is still possible.
        """
        current = self.zoom_factor()
        if (factor > 1 and current >= ZOOM_MAX) or (factor < 1 and current <= ZOOM_MIN):
            return
        target = min(ZOOM_MAX, max(ZOOM_MIN, current * factor))
        # Never in the wrong direction: zooming in cannot shrink, and the reverse.
        target = max(target, current) if factor > 1 else min(target, current)
        if target == current:
            return
        self._auto_fit = False  # zoom chosen: kept if the window changes size
        # Exact centre of the view (the one of centerOn), in real numbers to avoid drifting.
        port = self.viewport()
        port_center = QPointF(port.width() / 2, port.height() / 2)
        anchor = QPointF(anchor) if anchor is not None else port_center
        fixed = self._to_scene(anchor)  # scene point that must stay under ``anchor``
        self.scale(target / current, target / current)
        # After the scale change, recentre to bring ``fixed`` back under ``anchor``.
        moved = self._to_scene(anchor)
        self.centerOn(self._to_scene(port_center) + (fixed - moved))

    def _to_scene(self, point: QPointF) -> QPointF:
        """View point (pixels, real numbers) → scene point (mm).

        mapToScene only accepts integer pixels; here the decimals are kept.
        """
        inverse, _ = self.viewportTransform().inverted()
        return inverse.map(point)

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Wheel: zoom in or out around the pointer."""
        pointer = event.position().toPoint()
        if event.angleDelta().y() > 0:
            self.zoom(ZOOM_STEP, pointer)
        elif event.angleDelta().y() < 0:
            self.zoom(1 / ZOOM_STEP, pointer)
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Double click: whole bed visible."""
        self.fit_all()
        event.accept()

    # --- Drag and drop ------------------------------------------------------------------------
    # The view handles the drop itself: by default, QGraphicsView would hand it to the scene,
    # which would refuse it without passing it on to the window.

    @staticmethod
    def _dropped_path(event: QDropEvent | QDragEnterEvent | QDragMoveEvent) -> str | None:
        """Path of the dropped file, if it is a single local .rd file; otherwise None.

        Refusing right at the entry shows on the pointer that the drop is impossible.
        """
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            path = urls[0].toLocalFile()
            if path.lower().endswith(".rd"):
                return path
        return None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """A file arrives above the bed: accepted if it is single, local and .rd."""
        if self._dropped_path(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self._dropped_path(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        """File released: the window is told through ``file_dropped``."""
        path = self._dropped_path(event)
        if path is None:
            event.ignore()
            return
        event.acceptProposedAction()
        self.file_dropped.emit(path)
