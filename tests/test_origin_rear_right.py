"""Tests for the machine zero at the rear right (official LightBurn BRM profile).

Machine coordinates are unchanged (those of the .rd files); what changes: X grows to the left
on screen (bed and panel screen preview mirrored in X), the X arrows show where the head goes,
and mission 6 places its square from the bottom-left corner on screen.
"""

import pytest

from helpers import BRM
from simbrm.core.machine import Machine, MachineState
from simbrm.core.profile import ProfileError, profile_from_dict, read_yaml
from simbrm.protocols.ruida.samples import text_brm


def test_brm_profile_has_its_origin_at_the_rear_right():
    assert BRM.origin == "rear_right"
    assert (BRM.mirror_x, BRM.mirror_y) == (True, False)


def test_origin_field_is_checked_and_optional():
    from simbrm.core.profile import MACHINES_DIR

    data = read_yaml(MACHINES_DIR / "brm_pro_1300" / "profile.yaml")
    data["origin"] = "milieu"
    with pytest.raises(ProfileError, match="origin « milieu » inconnue"):
        profile_from_dict(data)
    del data["origin"]
    old = profile_from_dict(data)
    assert (old.origin, old.mirror_x, old.mirror_y) == ("rear_left", False, False)
    data["origin"] = "front_right"
    assert profile_from_dict(data).mirror_y


def _view(app):
    from simbrm.ui.bed import BedView

    view = BedView(BRM)
    view.resize(800, 600)
    view.show()
    view.fit_all()
    app.processEvents()
    return view


def test_bed_shows_x_growing_to_the_left_and_the_rear_on_top(app):
    view = _view(app)
    zero, far_x, far_y = (view.mapFromScene(x, y) for x, y in ((0, 0), (1300, 0), (0, 900)))
    assert zero.x() > far_x.x()  # machine zero on the right
    assert zero.y() < far_y.y()  # rear at the top, Y towards the front (the bottom)
    assert view.zoom_factor() > 0
    view.zoom(2)
    assert view.zoom_factor() > 0 and view.transform().m11() < 0  # still mirrored
    view.fit_all()
    assert view.transform().m11() < 0
    view.close()


def test_labels_stay_readable_and_in_place(app):
    view = _view(app)
    view.show_labels([(100.0, 50.0, "60 mm/s")])
    item = view.label_items[0]
    on_screen = item.deviceTransform(view.viewportTransform())
    assert on_screen.m11() > 0 and on_screen.m22() > 0  # neither mirrored nor upside down
    box = item.sceneBoundingRect()
    assert box.left() == pytest.approx(100.0) and box.top() == pytest.approx(50.0)
    view.close()


def test_panel_screen_preview_is_mirrored_too():
    from PySide6.QtCore import QRectF

    from simbrm.ui.screen import PanelScreen

    screen = PanelScreen()
    screen._area = (BRM.area_x, BRM.area_y)
    screen.mirror = (BRM.mirror_x, BRM.mirror_y)
    at = screen._to_preview(QRectF(0, 0, 400, 300))
    assert at(0, 0).x() > at(BRM.area_x, 0).x()
    assert at(0, 0).y() < at(0, BRM.area_y).y()


def test_panel_screen_follows_the_machine_profile(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    assert window.panel.screen.mirror == (True, False)
    window.close()


def test_x_arrows_point_where_the_head_goes():
    """X+ makes X grow: the head goes to the left; its key is the left triangle."""
    from simbrm.core.panel import load_panel

    panel = load_panel("brm_pro_1300")
    assert panel.key("x_plus").shape == "triangle_left"
    assert panel.key("x_minus").shape == "triangle_right"


def test_after_homing_the_head_is_at_the_right_and_x_minus_goes_out():
    """Homing: head at the machine zero (rear right). X− from there leaves the work area."""
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    while machine.state is not MachineState.READY:
        machine.tick(0.5)
    assert machine.head == (0.0, 0.0)
    machine.jog(-10, 0)
    assert machine.state is MachineState.ALARM


def test_brm_text_sample_reads_right_with_x_to_the_left():
    """The « BRM » sample is written as LightBurn would write it for the BRM: mirrored in X
    inside its box. The stem of the B (first line) is on the right edge of the box, so on
    the left on screen; the box does not change."""
    paths = text_brm()[0].paths
    xs = [x for path in paths for x, _ in path]
    assert (min(xs), max(xs)) == (100.0, 138.0)
    assert {x for x, _ in paths[0]} == {138.0}


# --- View resizing and zoom -------------------------------------------------------------------


def test_shrinking_view_keeps_the_machine_zero_visible(app):
    """Shrunk view (widened dock): the machine zero, on the right, stays visible."""
    view = _view(app)
    view.resize(500, 600)
    app.processEvents()
    zero = view.mapFromScene(0, 0)
    assert 0 <= zero.x() <= view.viewport().width()


def test_after_a_zoom_the_view_no_longer_follows_the_window(app):
    view = _view(app)
    view.zoom(2)
    zoom = view.zoom_factor()
    view.resize(500, 600)
    app.processEvents()
    assert view.zoom_factor() == pytest.approx(zoom)
    view.fit_all()  # "fit all": the view follows the window again
    view.resize(800, 600)
    app.processEvents()
    assert view.zoom_factor() != pytest.approx(zoom)
