"""Tests of the virtual sheets."""

import pytest

from helpers import BRM, PANEL
from simbrm.checks.rules import checks_signature, run_checks
from simbrm.core.job import Job, Segment
from simbrm.core.machine import Machine
from simbrm.core.sheet import DEFAULT_SIZE, Sheet, SheetError, make_sheet
from simbrm.sim.material_model import load_materials

AREA = (BRM.area_x, BRM.area_y)


def test_default_sheet_is_at_the_origin():
    sheet = make_sheet("plywood_3_5", 3.5, AREA)
    assert (sheet.x, sheet.y, sheet.width, sheet.height) == (0, 0, *DEFAULT_SIZE)


def test_sheet_contains_a_box():
    sheet = Sheet("mdf_3", 3.0, 100, 100, 200, 100)
    assert sheet.contains_box(100, 100, 300, 200)
    assert not sheet.contains_box(90, 100, 300, 200)
    assert not sheet.contains_box(100, 100, 300, 201)


def test_sheet_moved_stays_on_the_bed():
    sheet = make_sheet("mdf_3", 3.0, AREA)
    assert (sheet.placed(-50, -10, AREA).x, sheet.placed(-50, -10, AREA).y) == (0, 0)
    far = sheet.placed(5000, 5000, AREA)
    assert (far.x, far.y) == (AREA[0] - 600, AREA[1] - 400)


@pytest.mark.parametrize(
    ("size", "message"),
    [((5, 100), "au moins"), ((2000, 100), "plus grande que le plateau")],
)
def test_impossible_sheet_is_refused(size, message):
    with pytest.raises(SheetError, match=message):
        make_sheet("mdf_3", 3.0, AREA, size)


# --- Error checker -----------------------------------------------------------------------------


def _machine_with(job: Job, sheet: Sheet | None) -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(job)
    machine.sheet = sheet
    return machine


def _square(x0: float, y0: float, side: float = 50) -> Job:
    job = Job()
    corners = [(x0, y0), (x0 + side, y0), (x0 + side, y0 + side), (x0, y0 + side), (x0, y0)]
    for (ax, ay), (bx, by) in zip(corners, corners[1:], strict=False):
        job.add_segment(0, Segment(ax, ay, bx, by, laser_on=True))
    job.layer(0).speed = 20
    return job


def _off_sheet(machine: Machine) -> list[str]:
    return [f.message for f in run_checks(machine) if "hors de la plaque" in f.message]


def test_job_on_the_sheet_is_fine_and_off_it_is_reported():
    sheet = Sheet("plywood_3_5", 3.5, 0, 0, 600, 400)
    assert _off_sheet(_machine_with(_square(100, 100), sheet)) == []
    (message,) = _off_sheet(_machine_with(_square(580, 100), sheet))
    assert message.startswith("travail hors de la plaque : (580 ; 100) – (630 ; 150) mm")


def test_no_sheet_means_no_off_sheet_warning():
    assert _off_sheet(_machine_with(_square(1000, 700), None)) == []


def test_sheet_change_changes_the_check_signature():
    machine = _machine_with(_square(100, 100), Sheet("mdf_3", 3.0))
    before = checks_signature(machine)
    machine.sheet = Sheet("mdf_3", 3.0, x=10)
    assert checks_signature(machine) != before


# --- In the window ------------------------------------------------------------------------------


def _window(missions=None):
    from simbrm.ui.main_window import MainWindow

    return MainWindow(BRM, PANEL, load_materials(), missions)


def _choose(window, material_id):
    box = window.results.material_box
    box.setCurrentIndex(box.findData(material_id))


def test_choosing_a_material_puts_a_sheet_on_the_bed(app):
    window = _window()
    assert window.machine.sheet is None and window.bed.sheet_item is None
    _choose(window, "plywood_3_5")
    sheet = window.machine.sheet
    assert (sheet.material_id, sheet.thickness) == ("plywood_3_5", 3.5)
    assert window.bed.sheet_item.rect().width() == DEFAULT_SIZE[0]
    window.move_sheet(200, 100)
    _choose(window, "mdf_3")  # other material: same size, same place
    assert (window.machine.sheet.material_id, window.machine.sheet.x) == ("mdf_3", 200)
    _choose(window, None)
    assert window.machine.sheet is None and window.bed.sheet_item is None


def test_dragging_the_sheet_moves_it_and_stays_on_the_bed(app):
    window = _window()
    _choose(window, "plywood_3_5")
    window.bed.sheet_moved.emit(900.0, 700.0)  # end of a mouse drag
    sheet = window.machine.sheet
    assert (sheet.x, sheet.y) == (BRM.area_x - 600, BRM.area_y - 400)
    pos = window.bed.sheet_item.pos()
    assert (pos.x(), pos.y()) == (sheet.x, sheet.y)


def test_sheet_geometry_from_the_menu(app):
    window = _window()
    assert "Choisir d'abord le matériau" in window.set_sheet_geometry(0, 0, 300, 200)
    _choose(window, "mdf_3")
    assert window.set_sheet_geometry(50, 60, 300, 200) == ""
    sheet = window.machine.sheet
    assert (sheet.x, sheet.y, sheet.width, sheet.height) == (50, 60, 300, 200)
    assert "plus grande" in window.set_sheet_geometry(0, 0, 3000, 200)


def test_off_sheet_warning_appears_in_the_window(app):
    window = _window()
    for key in ("reset", "enter"):
        window.panel.press(key)
    window.show_job(_square(700, 100))
    _choose(window, "plywood_3_5")
    alerts = [
        window.results.alert_list.item(i).text() for i in range(window.results.alert_list.count())
    ]
    assert any("hors de la plaque" in a for a in alerts)
    window.move_sheet(650, 50)
    alerts = [
        window.results.alert_list.item(i).text() for i in range(window.results.alert_list.count())
    ]
    assert not any("hors de la plaque" in a for a in alerts)


def test_sheet_dialog_values(app):
    from simbrm.ui.calibration import SheetDialog

    dialog = SheetDialog(Sheet("mdf_3", 3.0, 10, 20, 300, 200), AREA)
    assert dialog.values() == (10, 20, 300, 200)
    assert dialog.width() > 0  # "width" is still the Qt method


def test_mission_with_a_material_puts_the_sheet_under_the_square(app):
    from simbrm.missions.mission import machine_missions

    window = _window(machine_missions("brm_pro_1300"))
    window.missions.mission_box.setCurrentIndex(2)
    window.missions.start()
    sheet = window.machine.sheet
    assert sheet is not None and sheet.material_id == "plywood_3_5"
    assert sheet.contains_box(100, 100, 150, 150)


# --- Missions, cuts in progress, clamping, drag ------------------------------------------------


def _homed(window):
    for key in ("reset", "enter"):
        window.panel.press(key)


def test_mission_puts_the_sheet_back_even_with_the_same_material(app):
    from simbrm.missions.mission import machine_missions

    window = _window(machine_missions("brm_pro_1300"))
    _choose(window, "plywood_3_5")
    window.missions.mission_box.setCurrentIndex(2)  # requires this same plywood
    window.missions.start()
    assert window.machine.sheet is not None
    window.move_sheet(10, 10)
    assert (window.machine.sheet.x, window.machine.sheet.y) == (10, 10)


def test_sheet_cannot_move_during_a_cut(app):
    window = _window()
    _homed(window)
    window.show_job(_square(100, 100))
    _choose(window, "plywood_3_5")
    window.panel.press("start_pause")
    window.clock.advance(0.5)
    assert "pendant une découpe" in window.move_sheet(500, 300)
    assert (window.machine.sheet.x, window.machine.sheet.y) == (0, 0)
    assert "pendant une découpe" in window.set_sheet_geometry(0, 0, 300, 200)
    window.refresh()
    assert not window.actions_by_name["sheet"].isEnabled()


def test_moving_the_sheet_after_a_cut_is_a_new_sheet(app):
    window = _window()
    _homed(window)
    window.show_job(_square(100, 100))
    _choose(window, "plywood_3_5")
    window.panel.press("start_pause")
    while window.machine.state.name == "RUNNING":
        window.clock.advance(0.5)
    window.panel.press("laser")
    window.refresh()
    assert window.bed.trace_items
    window.move_sheet(50, 50)
    window.refresh()
    assert not window.bed.trace_items and window.machine.marks == []


def test_default_calibration_pieces_fit_on_the_default_sheet():
    from simbrm.calibration.focus_ramp import RampSpec, build_ramp_job
    from simbrm.calibration.kerf import KerfSpec, build_kerf_job
    from simbrm.calibration.material_grid import GridSpec, build_grid_job

    sheet = make_sheet("plywood_3_5", 3.5, AREA)
    for job in (
        build_grid_job(GridSpec()), build_kerf_job(KerfSpec()), build_ramp_job(RampSpec())
    ):  # fmt: skip
        assert sheet.contains_box(*job.bounds()), job.name


def test_corner_clamped_by_the_menu_is_announced(app):
    window = _window()
    _choose(window, "mdf_3")
    window.set_sheet_geometry(1000, 0, 600, 400)
    assert window.machine.sheet.x == BRM.area_x - 600
    assert "coin ramené à (700 ; 0)" in window.statusBar().currentMessage()


def test_sheet_shows_the_material_name(app):
    window = _window()
    _choose(window, "plywood_3_5")
    assert window.machine.sheet.label == "contreplaqué 3,5 mm"
    assert "contreplaqué 3,5 mm" in window.bed.sheet_item.toolTip()
    assert "Ctrl + glisser" in window.bed.sheet_item.toolTip()


def test_menu_is_disabled_without_a_sheet(app):
    window = _window()
    window.refresh()
    assert not window.actions_by_name["sheet"].isEnabled()
    _choose(window, "mdf_3")
    window.refresh()
    assert window.actions_by_name["sheet"].isEnabled()


def test_drag_needs_ctrl_and_stays_on_the_bed(app):
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QGraphicsItem

    window = _window()
    _choose(window, "plywood_3_5")
    item = window.bed.sheet_item
    item.setPos(QPointF(5000, -100))  # dragged too far: kept on the bed
    assert (item.pos().x(), item.pos().y()) == (BRM.area_x - 600, 0)
    assert item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable


def test_off_sheet_rule_follows_current_position():
    from simbrm.core.job import StartFrom

    job = _square(0, 0)
    job.start_from = StartFrom.CURRENT_POSITION
    machine = _machine_with(job, Sheet("plywood_3_5", 3.5, 0, 0, 600, 400))
    assert _off_sheet(machine) == []
    machine.jog(580, 100)  # the square starts at the head: it overflows on the right
    assert len(_off_sheet(machine)) == 1
