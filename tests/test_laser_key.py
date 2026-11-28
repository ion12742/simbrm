"""Tests of the Laser key, of the marks and of the red pointer."""

import pytest

from helpers import BRM, PANEL
from helpers import machine_in as _machine_in
from simbrm.core.machine import LASER_PULSE_S, Machine, MachineState, TransitionError
from simbrm.sim.material_model import load_materials


def _ready() -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.jog(100, 50)
    return machine


def test_shot_leaves_a_mark_under_the_head():
    machine = _ready()
    machine.fire_laser(30)
    (mark,) = machine.marks
    assert (mark.x, mark.y, mark.power, mark.focus) == (100, 50, 30, False)
    assert machine.laser_time == pytest.approx(LASER_PULSE_S)
    assert machine.actions[-1].name == "fire_laser" and machine.actions[-1].ok


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        (lambda m: m.press_focus(), "menu"),
        (lambda m: m.set_peripheral("chiller", False), "refroidisseur éteint"),
    ],
)
def test_shot_is_refused_when_unsafe(setup, message):
    machine = _ready()
    setup(machine)
    with pytest.raises(TransitionError, match=message):
        machine.fire_laser(30)
    assert machine.marks == []


def test_shot_is_refused_before_homing_and_with_no_power():
    machine = Machine(BRM)
    machine.power_on()
    with pytest.raises(TransitionError, match="Reset puis Enter"):
        machine.fire_laser(30)
    machine = _ready()
    with pytest.raises(TransitionError, match="puissance 0"):
        machine.fire_laser(0)


def test_shot_stops_an_arrow_move_first():
    machine = _ready()
    machine.jog(100, 0, speed=20)
    machine.tick(0.3)
    machine.fire_laser(30)
    assert machine.state is not MachineState.JOGGING
    assert machine.marks[0].x == pytest.approx(machine.head[0])


def test_mission_reset_forgets_the_marks():
    machine = _ready()
    machine.fire_laser(30)
    machine.reset_for_mission()
    assert machine.marks == []


# --- In the window ------------------------------------------------------------------------------


def _window():
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials())
    for key in ("reset", "enter"):
        window.panel.press(key)
    return window


def test_laser_key_uses_the_max_power_setting(app):
    window = _window()
    window.panel.state.manual_power_max = 42.0
    window.panel.press("laser")
    assert window.machine.marks[-1].power == 42.0


def test_marks_are_drawn_and_erased_with_a_new_sheet(app):
    window = _window()
    window.panel.press("laser")
    window.machine.jog(10, 0)
    window.panel.press("laser")
    window.refresh()
    assert len(window.bed.mark_items) == 2
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))  # new sheet
    window.refresh()
    assert window.machine.marks == [] and window.bed.mark_items == []


def test_red_pointer_follows_the_head(app):
    window = _window()
    window.machine.jog(120, 80)
    window.refresh()
    pointer = window.bed.pointer_item
    assert pointer.isVisible()
    assert (pointer.pos().x(), pointer.pos().y()) == (120, 80)
    window.machine.power_off()
    window.refresh()
    assert not pointer.isVisible()


# --- Edge cases --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "state", [MachineState.RUNNING, MachineState.PAUSED, MachineState.FRAMING, MachineState.ALARM],
    ids=lambda s: s.name,
)  # fmt: skip
def test_shot_is_refused_while_busy_or_in_alarm(state):
    machine = _machine_in(state)
    with pytest.raises(TransitionError):
        machine.fire_laser(30)
    assert machine.actions[-1].name == "fire_laser" and not machine.actions[-1].ok


def test_shot_after_emergency_stop_is_refused():
    machine = _ready()
    machine.press_emergency_stop()
    with pytest.raises(TransitionError):
        machine.fire_laser(30)


def test_lid_open_blocks_the_shot_and_the_cut_but_not_the_extractor():
    """Lid open: shot and cut refused (assumed)."""
    machine = _ready()
    machine.set_peripheral("extractor", False)
    machine.fire_laser(30)  # the extractor being off does not block the shot
    machine.set_peripheral("lid_closed", False)
    with pytest.raises(TransitionError, match="capot ouvert"):
        machine.fire_laser(30)
    from simbrm.core.job import Job, Segment

    job = Job()
    job.add_segment(0, Segment(10, 10, 20, 10, laser_on=True))
    job.layer(0).speed = 50
    machine.load_job(job)
    with pytest.raises(TransitionError, match="« Start » impossible : capot ouvert"):
        machine.start()
    machine.set_peripheral("lid_closed", True)
    machine.start()
    machine.tick(0.05)
    machine.start()  # pause
    machine.set_peripheral("lid_closed", False)
    with pytest.raises(TransitionError, match="capot ouvert"):
        machine.start()  # resume refused with the lid open
    assert len(machine.marks) == 1


def test_power_limits():
    machine = _ready()
    machine.fire_laser(100)
    with pytest.raises(TransitionError, match="puissance 101"):
        machine.fire_laser(101)


def test_marks_stay_after_a_power_cycle_and_clear_bumps_the_version():
    machine = _ready()
    machine.fire_laser(30)
    machine.power_off()
    machine.power_on()
    assert len(machine.marks) == 1
    version = machine.marks_version
    machine.clear_marks()
    assert machine.marks == [] and machine.marks_version == version + 1


def test_refused_shot_costs_the_no_refusal_points_of_a_mission():
    from simbrm.missions.mission import evaluate, machine_missions, prepare

    mission = machine_missions("brm_pro_1300")[1]
    machine = Machine(BRM)
    prepare(mission, machine)
    machine.press_focus()
    with pytest.raises(TransitionError):
        machine.fire_laser(30)  # Focus menu open
    check = next(c for c in evaluate(mission, machine).checks if c.expected.id == "no_refusal")
    assert not check.ok


def test_mark_shade_darkens_with_power():
    from simbrm.ui.bed import mark_color

    assert mark_color(100).lightness() < mark_color(50).lightness() < mark_color(1).lightness()


def test_marks_are_visible_at_any_zoom_and_above_the_head(app):
    from PySide6.QtWidgets import QGraphicsItem

    from simbrm.ui.bed import MARK_PX, Z_HEAD

    window = _window()
    window.panel.press("laser")
    window.refresh()
    (item,) = window.bed.mark_items
    assert item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations
    assert item.rect().width() == MARK_PX
    assert item.zValue() > Z_HEAD


def test_layer_setting_change_keeps_the_marks_but_a_mission_clears_them(app):
    from simbrm.core.job import Job, Segment
    from simbrm.missions.mission import machine_missions
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials(), machine_missions("brm_pro_1300"))
    for key in ("reset", "enter"):
        window.panel.press(key)
    job = Job(name="trait")
    job.add_segment(0, Segment(10, 10, 30, 10, laser_on=True))
    job.layer(0).speed = 50
    window.show_job(job)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    window.panel.press("laser")
    window.refresh()
    job.layer(0).speed = 20  # setting changed after the cut: new sheet, marks kept
    window.refresh()
    assert len(window.bed.mark_items) == 1
    window.missions.start()
    window.refresh()
    assert window.bed.mark_items == []
