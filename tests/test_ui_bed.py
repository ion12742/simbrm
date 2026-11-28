"""Tests of the bed view and the window, offscreen (see conftest.py)."""


import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QGraphicsPathItem

from helpers import BRM, FIXTURES
from simbrm.core.job import Job, Segment, Stroke
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.ui.bed import ZOOM_MIN, BedView, ruida_color
from simbrm.ui.main_window import MainWindow

SOLID, DASH = Qt.PenStyle.SolidLine, Qt.PenStyle.DashLine


def _job(name):
    data = (FIXTURES / name).read_bytes()
    return job_from_ruida(parse_scrambled(data).commands, name=name)


def _items(view, style):
    return [item for item in view.job_items if item.pen().style() == style]


def _wheel(view, delta, at=None):
    pos = QPointF(at if at is not None else view.viewport().rect().center())
    return QWheelEvent(
        pos, view.mapToGlobal(pos.toPoint()), QPoint(0, 0), QPoint(0, delta),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip


def _mouse(kind, pos, buttons):
    point = QPointF(pos)
    return QMouseEvent(
        kind, point, point, Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier
    )


def _shown_view(app, width=800, height=600):
    view = BedView(BRM)
    view.resize(width, height)
    view.show()
    view.fit_all()
    app.processEvents()
    return view


def test_ruida_color_order_is_r_g_b():
    """R | G<<8 | B<<16: 0xFF is red, 0xFF<<16 is blue."""
    assert ruida_color(0xFF) == QColor(255, 0, 0)
    assert ruida_color(0xFF << 16) == QColor(0, 0, 255)
    assert ruida_color(0) == QColor(0, 0, 0)


def test_plate_is_to_scale(app):
    """The bed is 1300 × 900 scene units (1 unit = 1 mm)."""
    view = BedView(BRM)
    plate = view.plate_item.rect()
    assert (plate.left(), plate.top(), plate.width(), plate.height()) == (0, 0, 1300, 900)
    assert view.scene().sceneRect().contains(plate)


@pytest.mark.parametrize("name", ["square_50mm.rd", "circle_30mm.rd", "text_brm.rd"])
def test_one_path_per_layer_with_its_color(app, name):
    """One solid path per cut layer, in the colour of its layer."""
    view = BedView(BRM)
    job = _job(name)
    view.show_job(job)
    solid = _items(view, SOLID)
    cut_layers = {s.layer for s in job.strokes if s.laser_on}
    assert len(solid) == len(cut_layers)
    colors = {item.pen().color().rgb() for item in solid}
    assert colors == {ruida_color(job.layer(i).color).rgb() for i in cut_layers}
    assert all(isinstance(item, QGraphicsPathItem) for item in view.job_items)


def test_travel_is_dashed_grey_and_behind_the_cuts(app):
    job = Job()
    job.add_segment(0, Segment(0, 0, 100, 100, laser_on=False))
    job.add_segment(0, Segment(100, 100, 200, 100, laser_on=True))
    view = BedView(BRM)
    view.show_job(job)
    (travel,) = _items(view, DASH)
    (cut,) = _items(view, SOLID)
    assert travel.pen().color().red() == travel.pen().color().blue()  # grey
    assert travel.zValue() < cut.zValue()
    assert view.plate_item.zValue() < travel.zValue()


def test_square_is_drawn_where_it_is(app):
    """The 50 mm square covers (100, 100)–(150, 150) in the scene."""
    view = BedView(BRM)
    view.show_job(_job("square_50mm.rd"))
    rect = _items(view, SOLID)[0].path().boundingRect()
    assert (rect.left(), rect.top(), rect.right(), rect.bottom()) == (100, 100, 150, 150)


def test_empty_job_layer_without_stroke_and_empty_stroke(app):
    """Empty job, layer without a path, stroke without a segment: nothing breaks."""
    view = BedView(BRM)
    view.show_job(Job())
    assert view.job_items == []
    job = Job()
    job.layer(3)  # layer created, without a path
    job.strokes.append(Stroke(0, True))  # empty stroke (the model allows it)
    view.show_job(job)
    assert view.job_items == []


def test_job_outside_the_plate_stays_reachable(app):
    """A path outside the bed enlarges the area one can scroll through."""
    job = Job()
    job.add_segment(0, Segment(1200, 100, 1600, 100, laser_on=True))
    view = BedView(BRM)
    view.show_job(job)
    assert view.scene().sceneRect().right() >= 1600
    view.clear_job()
    assert view.scene().sceneRect().right() < 1600


def test_show_job_replaces_the_previous_one(app):
    view = BedView(BRM)
    view.show_job(_job("square_50mm.rd"))
    before = len(view.scene().items())
    view.show_job(_job("square_50mm.rd"))
    assert len(view.scene().items()) == before
    view.clear_job()
    assert view.job_items == []


def test_wheel_zooms_in_and_out(app):
    view = BedView(BRM)
    view.resize(800, 600)
    start = view.zoom_factor()
    view.wheelEvent(_wheel(view, 120))
    assert view.zoom_factor() == pytest.approx(start * 1.25)
    view.wheelEvent(_wheel(view, -120))
    assert view.zoom_factor() == pytest.approx(start)


def test_wheel_zoom_keeps_the_point_under_the_pointer(app):
    view = _shown_view(app)
    pointer = QPoint(200, 150)
    port = view.viewport()
    before = view.mapToScene(pointer)
    for _ in range(3):
        app.sendEvent(port, _wheel(view, 120, at=pointer))
    # The target point stays under the pointer, up to rounding (integer positions: < 1 px
    # per notch).
    now = view.mapFromScene(before)
    assert abs(now.x() - pointer.x()) <= 3
    assert abs(now.y() - pointer.y()) <= 3
    view.close()


def test_zoom_is_bounded(app):
    view = BedView(BRM)
    for _ in range(200):
        view.zoom(1.25)
    assert view.zoom_factor() == pytest.approx(200)
    for _ in range(400):
        view.zoom(0.8)
    assert view.zoom_factor() == pytest.approx(ZOOM_MIN)


def test_zoom_in_still_works_below_the_minimum(app):
    """Small view: "fit all" goes below ZOOM_MIN; zooming in must remain possible."""
    view = _shown_view(app, 60, 50)
    start = view.zoom_factor()
    assert start < ZOOM_MIN
    view.zoom(1.25)
    assert view.zoom_factor() > start
    view.zoom(0.8)  # zoom out, out of bounds: refused
    assert view.zoom_factor() >= ZOOM_MIN
    view.close()


def test_fit_all_shows_the_whole_plate(app):
    view = _shown_view(app)
    visible = view.mapToScene(view.viewport().rect()).boundingRect()
    assert visible.contains(view.scene().sceneRect().adjusted(1, 1, -1, -1))
    view.close()


def test_double_click_fits_all(app):
    view = _shown_view(app)
    fitted = view.zoom_factor()
    view.zoom(4)
    view.mouseDoubleClickEvent(
        _mouse(QEvent.Type.MouseButtonDblClick, QPoint(10, 10), Qt.MouseButton.LeftButton)
    )
    assert view.zoom_factor() == pytest.approx(fitted)
    view.close()


def test_drag_moves_the_view(app):
    """Dragging to the left shows a part of the bed further right on screen, so smaller X
    (machine zero at the back right, X towards the left)."""
    view = _shown_view(app)
    view.zoom(4)
    view.centerOn(650, 450)
    app.processEvents()
    before = view.mapToScene(view.viewport().rect().center())
    port = view.viewport()
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    app.sendEvent(port, _mouse(QEvent.Type.MouseButtonPress, QPoint(400, 300), left))
    app.sendEvent(port, _mouse(QEvent.Type.MouseMove, QPoint(300, 300), left))
    app.sendEvent(port, _mouse(QEvent.Type.MouseButtonRelease, QPoint(300, 300), none))
    after = view.mapToScene(view.viewport().rect().center())
    assert after.x() < before.x() - 10
    assert after.y() == pytest.approx(before.y(), abs=1)
    view.close()


def test_main_window_fits_only_at_first_show(app):
    """First show: the whole bed; afterwards the chosen zoom is kept."""
    window = MainWindow(BRM)
    window.show()
    app.processEvents()
    fitted = window.bed.zoom_factor()
    window.bed.zoom(4)
    window.hide()
    window.show()
    app.processEvents()
    assert window.bed.zoom_factor() == pytest.approx(fitted * 4)
    window.close()


def test_main_window_title_and_capture(app, tmp_path):
    """The window opens, is captured as PNG (offscreen) and closes."""
    window = MainWindow(BRM)
    window.show_job(_job("text_brm.rd"))
    window.show()
    app.processEvents()
    assert "BRM Pro 1300" in window.windowTitle()
    target = tmp_path / "window.png"
    assert window.grab().save(str(target))
    assert target.stat().st_size > 0
    window.close()
    assert not window.isVisible()


def test_command_line_opens_the_window(app, monkeypatch):
    """``python -m simbrm`` without options opens a visible window (closed here at once)."""
    from simbrm import __main__ as entry

    shown = []

    def fake_exec(self):
        shown.extend(
            w for w in QApplication.topLevelWidgets()
            if isinstance(w, MainWindow) and w.isVisible()
        )  # fmt: skip
        for window in shown:
            window.close()
        return 0

    monkeypatch.setattr(QApplication, "exec", fake_exec)
    assert entry.main([]) == 0
    assert len(shown) == 1
