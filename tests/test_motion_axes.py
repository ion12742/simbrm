"""Tests of the faithful motion: acceleration per axis, arrows at the speed of the Speed key."""

from dataclasses import replace

import pytest

from helpers import BRM, PANEL
from simbrm.core.job import Segment
from simbrm.core.machine import Machine, MachineState, TransitionError
from simbrm.core.motion import axis_limited_acceleration, plan_travel
from simbrm.core.profile import MACHINES_DIR, profile_from_dict, read_yaml

# --- Acceleration per axis ----------------------------------------------------------------------


def test_axis_acceleration_bounds_the_path_acceleration():
    along_x = Segment(0, 0, 100, 0, False)
    along_y = Segment(0, 0, 0, 100, False)
    diagonal = Segment(0, 0, 100, 100, False)
    assert axis_limited_acceleration(along_x, 2000, 1000, 500) == 1000
    assert axis_limited_acceleration(along_y, 2000, 1000, 500) == 500
    assert axis_limited_acceleration(diagonal, 2000, 1000, 500) == pytest.approx(500 * 2**0.5)
    assert axis_limited_acceleration(along_y, 2000, None, None) == 2000  # no limit


def test_slower_y_axis_makes_a_y_move_longer():
    heavy_y = replace(BRM, axis_acceleration_x=2000.0, axis_acceleration_y=200.0)
    fast = plan_travel([(0, 0), (0, 300)], BRM).total_time
    slow = plan_travel([(0, 0), (0, 300)], heavy_y).total_time
    assert slow > fast
    assert plan_travel([(0, 0), (300, 0)], heavy_y).total_time == pytest.approx(
        plan_travel([(0, 0), (300, 0)], BRM).total_time
    )


def test_brm_profile_gives_axis_accelerations_and_they_are_optional():
    assert (BRM.axis_acceleration_x, BRM.axis_acceleration_y) == (2000.0, 2000.0)  # assumed
    data = read_yaml(MACHINES_DIR / "brm_pro_1300" / "profile.yaml")
    del data["axis_acceleration_mm_s2"]
    profile = profile_from_dict(data)
    assert (profile.axis_acceleration_x, profile.axis_acceleration_y) == (None, None)


# --- Arrows at the speed of the Speed key ---------------------------------------------------------


def _ready() -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.jog(100, 100)  # far from the edges (direct call: immediate)
    return machine


def _wait(machine: Machine) -> float:
    elapsed = 0.0
    while machine.state is MachineState.JOGGING:
        machine.tick(0.05)
        elapsed += 0.05
    return elapsed


def test_arrow_moves_at_the_speed_setting_with_accelerations():
    machine = _ready()
    machine.jog(10, 0, speed=50)
    assert machine.state is MachineState.JOGGING
    assert machine.head == (100, 100)  # not moving yet
    machine.tick(0.05)
    assert 100 < machine.head[0] < 110
    elapsed = _wait(machine)
    assert machine.state is MachineState.READY
    assert machine.head == pytest.approx((110, 100))
    assert 0.05 + elapsed >= 10 / 50  # at least the time at 50 mm/s


def test_slower_speed_setting_takes_longer():
    fast, slow = _ready(), _ready()
    fast.jog(10, 0, speed=100)
    slow.jog(10, 0, speed=10)
    assert _wait(slow) > _wait(fast)


def test_pressing_again_while_moving_extends_the_target():
    machine = _ready()
    machine.jog(10, 0, speed=50)
    machine.tick(0.05)
    machine.jog(10, 0, speed=50)  # key held: the target moves 10 mm further
    _wait(machine)
    assert machine.head == pytest.approx((120, 100))


@pytest.mark.parametrize("action", ["stop", "press_esc"])
def test_stop_or_esc_stops_the_arrow_move(action):
    machine = _ready()
    machine.jog(100, 0, speed=20)
    machine.tick(0.5)
    getattr(machine, action)()
    assert machine.state is MachineState.READY
    x = machine.head[0]
    assert 100 < x < 200
    machine.jog(5, 0, speed=20)  # the next arrow starts from where the head stopped
    _wait(machine)
    assert machine.head[0] == pytest.approx(x + 5)


def test_arrow_out_of_the_area_raises_the_alarm_at_once():
    machine = _ready()
    machine.jog(-200, 0, speed=50)
    assert machine.state is MachineState.ALARM


def test_arrow_with_a_zero_speed_is_refused():
    machine = _ready()
    with pytest.raises(TransitionError, match="vitesse 0"):
        machine.jog(10, 0, speed=0)


def test_arrow_move_counts_the_distance():
    machine = _ready()
    before = machine.distance_x
    machine.jog(10, 0, speed=50)
    _wait(machine)
    assert machine.distance_x - before == pytest.approx(10)


def test_panel_arrow_uses_the_speed_key_setting(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL)
    for key in ("reset", "enter"):
        window.panel.press(key)
    window.panel.press("x_plus")
    assert window.machine.state is MachineState.JOGGING
    window.clock.advance(1.0)
    assert window.machine.head == pytest.approx((PANEL.jog_step, 0.0))
    assert "Move" not in window.panel.screen.text()  # finished: "Idle"


def test_bed_stays_within_its_travel():
    machine = _ready()
    machine.jog_z(-500)
    assert machine.bed_z == 0  # lower limit
    machine.jog_z(+500)
    assert machine.bed_z == BRM.area_z == 200  # upper limit, 200 mm travel [FL]


# --- Further cases ------------------------------------------------------------------------------


def test_arrow_move_is_not_logged_as_a_frame():
    machine = _ready()
    machine.jog(10, 0, speed=100)
    _wait(machine)
    assert not any(a.name == "frame_done" for a in machine.actions)


def test_held_key_keeps_the_target_close_to_the_head():
    """Key held: one press every 30 ms; the target stays within two steps of the head."""
    machine = _ready()
    for _ in range(33):  # one second
        machine.jog(10, 0, speed=100)
        machine.tick(0.03)
        assert machine._jog_target[0] - machine.head[0] <= 20 + 1e-9  # two steps at most
    released = _wait(machine)
    assert released < 0.5  # the head stops quickly once the key is released
    assert machine.state is MachineState.READY


def test_held_key_stops_at_the_edge_without_alarm():
    machine = _ready()
    machine.jog(-95, 0)  # x = 5: close to the edge
    machine.jog(-4, 0, speed=100)  # first press: x = 1
    for _ in range(20):  # key held: the extended target is brought back to the edge
        if machine.state is not MachineState.JOGGING:
            break  # at the edge; a new press here would raise the alarm (assumed)
        machine.jog(-4, 0, speed=100)
        machine.tick(0.03)
        assert machine.state is not MachineState.ALARM
    _wait(machine)
    assert machine.state is MachineState.READY
    assert machine.head[0] == pytest.approx(0.0)


def test_direct_jog_during_an_arrow_move_stops_it_first():
    machine = _ready()
    machine.jog(100, 0, speed=20)
    machine.tick(0.5)
    x = machine.head[0]
    before = machine.distance_x
    machine.jog(10, 0)  # direct call: immediate, from where the head stopped
    assert machine.state is MachineState.READY
    assert machine.head[0] == pytest.approx(x + 10)
    machine.tick(1.0)
    assert machine.head[0] == pytest.approx(x + 10)  # no return to the old plan
    assert machine.distance_x - before == pytest.approx(10)


def test_finished_cut_stays_finished_after_an_arrow_move():
    from simbrm.core.job import Job

    machine = _ready()
    job = Job()
    job.add_segment(0, Segment(100, 100, 120, 100, laser_on=True))
    job.layer(0).speed = 50
    machine.load_job(job)
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(0.5)
    last = machine.last_activity
    machine.jog(10, 0, speed=100)
    _wait(machine)
    assert machine.state is MachineState.FINISHED
    assert machine.last_activity is last  # "Fin : durée …" stays shown


@pytest.mark.parametrize("action", ["jog_z", "set_origin", "frame", "press_focus", "load_job"])
def test_actions_during_an_arrow_move_stop_it_first(action):
    from simbrm.core.job import Job

    machine = _ready()
    job = Job()
    job.add_segment(0, Segment(100, 100, 120, 100, laser_on=True))
    job.layer(0).speed = 50
    machine.load_job(job)
    machine.jog(100, 0, speed=20)
    machine.tick(0.3)
    call = {
        "jog_z": lambda: machine.jog_z(-1), "set_origin": machine.set_origin,
        "frame": machine.frame, "press_focus": machine.press_focus,
        "load_job": lambda: machine.load_job(job),
    }[action]  # fmt: skip
    call()  # no refusal
    assert machine.state is not MachineState.JOGGING
    assert all(a.ok for a in machine.actions)


@pytest.mark.parametrize("action", ["press_emergency_stop", "power_off", "press_reset"])
def test_emergency_stop_power_off_and_reset_during_an_arrow_move(action):
    machine = _ready()
    machine.jog(100, 0, speed=20)
    machine.tick(0.3)
    getattr(machine, action)()
    assert machine.state is not MachineState.JOGGING
    assert machine.activity is None


def test_layer_choice_stays_while_an_arrow_moves(app):
    from simbrm.core.job import Job
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL)
    for key in ("reset", "enter"):
        window.panel.press(key)
    job = Job(name="carre")
    job.add_segment(0, Segment(100, 100, 120, 100, laser_on=True))
    job.layer(0).speed = 50
    window.show_job(job)
    window.panel.press("enter")  # layer choice
    assert window.panel.state.selected_layer == 0
    window.panel.press("x_plus")
    window.clock.advance(0.1)
    assert window.panel.state.selected_layer == 0


def test_progress_line_says_moving():
    from simbrm.ui.simulation import progress_text

    machine = _ready()
    machine.jog(50, 0, speed=20)
    machine.tick(0.2)
    assert progress_text(machine).startswith("Déplacement :")
