"""Tests of the state machine and of the clock."""


import pytest

from helpers import BRM, S
from helpers import machine_in as _machine_in
from helpers import square_job as _square_job
from simbrm.core.job import Job, Segment
from simbrm.core.machine import Machine, TransitionError


def _ready_machine(job=None):
    """Machine powered on, homed (Reset then Enter), job loaded."""
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(job or _square_job())
    return machine


def test_start_up_sequence_of_the_fab_lab():
    """Power on → not homed → Reset → waiting for Enter → Enter → ready, head at zero."""
    machine = Machine(BRM)
    assert machine.state is S.OFF
    machine.power_on()
    assert machine.state is S.NOT_HOMED
    assert machine.head is None
    machine.press_reset()
    assert machine.state is S.AWAIT_ENTER
    machine.press_enter()
    assert machine.state is S.READY
    assert machine.head == (0.0, 0.0)


def test_no_movement_before_homing():
    """Fab Lab procedure: no movement before Reset then Enter."""
    machine = Machine(BRM)
    machine.power_on()
    machine.load_job(_square_job())
    with pytest.raises(TransitionError, match="Reset puis Enter"):
        machine.jog(10, 0)
    with pytest.raises(TransitionError):
        machine.start()
    with pytest.raises(TransitionError):
        machine.frame()
    assert machine.state is S.NOT_HOMED


def _power_button(machine):
    """Reset button no. 2, with the switches set to "on" first if the machine is off."""
    if machine.state is S.OFF:
        machine.switches = dict.fromkeys(machine.switches, True)
    machine.press_power_button()


# Actions and the states where they are allowed (everything else must be refused). During an
# arrow-key move (JOGGING), the usual actions stop it first.
ACTIONS = {
    "power_on": (lambda m: m.power_on(), {S.OFF}),
    "power_off": (lambda m: m.power_off(), set(S)),
    "press_reset": (lambda m: m.press_reset(), set(S) - {S.OFF}),
    "press_enter": (lambda m: m.press_enter(), {S.AWAIT_ENTER}),
    "load_job": (
        lambda m: m.load_job(_square_job()),
        {S.NOT_HOMED, S.AWAIT_ENTER, S.READY, S.FINISHED, S.JOGGING},
    ),
    "jog": (lambda m: m.jog(1, 1), {S.READY, S.FINISHED, S.JOGGING}),
    "frame": (lambda m: m.frame(), {S.READY, S.FINISHED, S.JOGGING}),
    "start": (lambda m: m.start(), {S.READY, S.FINISHED, S.RUNNING, S.PAUSED, S.JOGGING}),
    "stop": (lambda m: m.stop(), {S.RUNNING, S.PAUSED, S.FRAMING, S.JOGGING}),
    "step": (lambda m: m.step(), {S.RUNNING, S.PAUSED, S.FRAMING}),
    "press_home": (lambda m: m.press_home(), {S.NOT_HOMED, S.READY, S.FINISHED, S.JOGGING}),
    "press_focus": (lambda m: m.press_focus(), {S.READY, S.FINISHED, S.JOGGING}),
    "press_esc": (lambda m: m.press_esc(), {S.RUNNING, S.PAUSED, S.FRAMING, S.JOGGING}),
    "set_origin": (lambda m: m.set_origin(), {S.READY, S.FINISHED, S.JOGGING}),
    "jog_z": (lambda m: m.jog_z(1), {S.READY, S.FINISHED, S.JOGGING}),
    "press_power_button": (_power_button, {S.OFF}),
    "press_emergency_stop": (lambda m: m.press_emergency_stop(), set(S)),
    "release_emergency_stop": (lambda m: m.release_emergency_stop(), set(S)),
    "set_peripheral": (lambda m: m.set_peripheral("air", False), set(S)),
}


def _snapshot(machine):
    return (
        machine.state, machine.head, machine.activity, machine.laser_on, machine.job,
        machine.alarm_message, machine.count, machine.bed_z, machine.user_origin,
        machine.focus_done, machine.menu, machine.emergency_stop, machine.alert,
        dict(machine.switches), dict(machine.peripherals), machine._clear_only,
    )  # fmt: skip


@pytest.mark.parametrize("state", list(S), ids=lambda s: s.name)
@pytest.mark.parametrize("action", list(ACTIONS))
def test_state_action_matrix(state, action):
    """Every action in every state: allowed without error, or refused without changing a thing."""
    machine = _machine_in(state)
    do, allowed = ACTIONS[action]
    if state in allowed:
        do(machine)
        return
    before = _snapshot(machine)
    with pytest.raises(TransitionError):
        do(machine)
    assert _snapshot(machine) == before


@pytest.mark.parametrize("state", [S.RUNNING, S.PAUSED, S.FRAMING], ids=lambda s: s.name)
def test_reset_during_a_movement(state):
    """Reset stops everything and asks for Enter again; the head stays where it was."""
    machine = _machine_in(state)
    head = machine.head
    machine.press_reset()
    assert machine.state is S.AWAIT_ENTER
    assert machine.activity is None
    assert machine.laser_on is False
    assert machine.head == head


@pytest.mark.parametrize("state", [S.PAUSED, S.FRAMING], ids=lambda s: s.name)
def test_stop_from_pause_and_framing(state):
    machine = _machine_in(state)
    machine.stop()
    assert machine.state is S.READY
    assert machine.activity is None


def test_run_to_finish_with_real_time():
    """Start → cut → end; simulated time follows the clock at ×1, then ×10."""
    machine = _ready_machine()
    machine.start()
    assert machine.state is S.RUNNING
    total = machine.activity.plan.total_time
    machine.tick(1.0)
    assert machine.activity.elapsed == pytest.approx(1.0)
    machine.set_clock_speed(10)
    machine.tick(0.5)  # 0.5 s of real time at ×10 = 5 simulated seconds
    assert machine.activity.elapsed == pytest.approx(6.0)
    assert machine.activity.remaining == pytest.approx(total - 6.0)
    machine.tick(total)
    assert machine.state is S.FINISHED
    assert machine.laser_on is False
    assert machine.head == pytest.approx((100.0, 100.0))  # the square closes at its start


def test_approach_move_is_laser_off_then_cut_is_laser_on():
    machine = _ready_machine()
    machine.start()
    machine.tick(0.01)
    assert machine.laser_on is False  # move from the machine zero to (100, 100)
    approach = machine.activity.plan.motions[0].duration
    machine.tick(approach + 0.5)
    assert machine.laser_on is True


def test_pause_and_resume():
    machine = _ready_machine()
    machine.start()
    machine.tick(1.0)
    machine.start()  # Start/Pause
    assert machine.state is S.PAUSED
    head = machine.head
    machine.tick(5.0)
    assert machine.head == head  # nothing moves while paused
    machine.start()
    assert machine.state is S.RUNNING


def test_step_by_step_goes_segment_by_segment():
    machine = _ready_machine()
    machine.start()
    machine.step()  # end of the approach move
    assert machine.head == pytest.approx((100.0, 100.0))
    machine.step()  # first side
    assert machine.head == pytest.approx((150.0, 100.0))
    for _ in range(3):
        machine.step()
    assert machine.state is S.FINISHED


def test_stop_returns_to_ready():
    machine = _ready_machine()
    machine.start()
    machine.tick(2.0)
    machine.stop()
    assert machine.state is S.READY
    assert machine.activity is None


def test_frame_goes_around_and_back_without_laser():
    machine = _ready_machine()
    machine.frame()
    assert machine.state is S.FRAMING
    seen_laser = False
    for _ in range(200):
        machine.tick(0.1)
        seen_laser |= machine.laser_on
    assert not seen_laser
    assert machine.state is S.READY
    assert machine.head == pytest.approx((0.0, 0.0))  # back to the starting point


def test_frame_does_not_change_the_loaded_job():
    job = _square_job()
    machine = _ready_machine(job)
    layers_before = list(job.layers)
    machine.frame()
    machine.tick(100.0)
    assert job.layers == layers_before


def test_job_outside_work_area_raises_alarm():
    job = Job()
    job.add_segment(0, Segment(1200, 100, 1400, 100, laser_on=True))
    job.layer(0).speed = 20
    machine = _ready_machine(job)
    machine.start()
    assert machine.state is S.ALARM
    assert "hors de la zone" in machine.alarm_message
    machine.press_reset()
    machine.press_enter()
    assert machine.state is S.READY


def test_jog_outside_work_area_raises_alarm():
    machine = _ready_machine()
    machine.jog(10, 10)
    assert machine.head == (10, 10)
    machine.jog(-20, 0)
    assert machine.state is S.ALARM


def test_power_off_from_any_state():
    machine = _ready_machine()
    machine.start()
    machine.power_off()
    assert machine.state is S.OFF
    assert machine.laser_on is False


def test_invalid_clock_speed():
    with pytest.raises(ValueError, match="vitesse d'horloge"):
        Machine(BRM).set_clock_speed(3)


def test_frame_outside_work_area_raises_alarm():
    job = Job()
    job.add_segment(0, Segment(1200, 100, 1400, 100, laser_on=True))
    machine = _ready_machine(job)
    machine.frame()
    assert machine.state is S.ALARM
    assert machine.alarm_code == "out_of_area"


def test_frame_without_laser_strokes_says_so():
    job = Job()
    job.add_segment(0, Segment(0, 0, 50, 0, laser_on=False))
    machine = _ready_machine(job)
    with pytest.raises(TransitionError, match="aucun tracé à cadrer"):
        machine.frame()


@pytest.mark.parametrize("state", [S.PAUSED, S.FRAMING], ids=lambda s: s.name)
def test_step_in_pause_and_framing(state):
    """Step by step moves on by one segment; while paused, the laser stays off."""
    machine = _machine_in(state)
    elapsed = machine.activity.elapsed
    machine.step()
    assert machine.activity is None or machine.activity.elapsed > elapsed
    if state is S.PAUSED:
        assert machine.state is S.PAUSED
        assert machine.laser_on is False


def test_start_again_after_finish_counts_jobs():
    """End → Start runs the cut again; "Count" counts the finished jobs."""
    machine = _machine_in(S.FINISHED)
    assert machine.count == 1
    machine.start()
    assert machine.state is S.RUNNING
    machine.tick(1000.0)
    assert machine.count == 2
    machine.power_off()
    machine.power_on()
    assert machine.count == 0


def test_last_activity_is_kept_after_the_end():
    machine = _machine_in(S.FINISHED)
    assert machine.activity is None
    assert machine.last_activity is not None
    assert machine.last_activity.progress == 1.0


def test_laser_comes_back_on_resume():
    machine = _ready_machine()
    machine.start()
    machine.tick(machine.activity.plan.motions[0].duration + 0.5)
    assert machine.laser_on is True
    machine.start()  # pause
    assert machine.laser_on is False
    machine.start()  # resume
    assert machine.laser_on is True


def test_current_layer_is_cleared_at_start():
    """During the approach of a new job, no layer is in progress yet."""
    machine = _machine_in(S.FINISHED)
    assert machine.current_layer == 0
    machine.jog(50, 50)  # the head leaves the square's starting point: there will be an approach
    machine.start()
    machine.tick(0.01)  # approach move, outside any layer
    assert machine.current_layer is None


def test_zero_speed_layer_is_a_transition_error():
    job = Job()
    job.add_segment(0, Segment(10, 10, 20, 10, laser_on=True))
    machine = _ready_machine(job)
    with pytest.raises(TransitionError, match="vitesse 0"):
        machine.start()
    assert machine.state is S.READY


def test_power_off_from_alarm_forgets_everything():
    machine = _machine_in(S.ALARM)
    machine.power_off()
    assert machine.state is S.OFF
    assert machine.head is None
    machine.power_on()
    assert machine.alarm_message == ""
    assert machine.alarm_code == ""


@pytest.mark.parametrize("dt", [-1.0, float("nan"), float("inf")])
def test_tick_refuses_bad_durations(dt):
    machine = _machine_in(S.RUNNING)
    with pytest.raises(ValueError, match="nombre fini"):
        machine.tick(dt)
    assert machine.state is S.RUNNING


def test_loading_a_job_forgets_the_last_movement():
    """The last movement belonged to the old job: it is forgotten when a job is loaded."""
    machine = _machine_in(S.FINISHED)
    assert machine.last_activity is not None
    machine.load_job(_square_job())
    assert machine.last_activity is None


def test_home_then_enter_homes_even_without_reset():
    """HOME then Enter: homing (useful after an emergency stop, [M p.35-43])."""
    machine = Machine(BRM)
    machine.power_on()
    machine.press_home()
    assert machine.menu == "home"
    machine.press_enter()
    assert machine.state is S.READY
    assert machine.head == (0.0, 0.0)
    assert machine.bed_z is None  # "XY Axis Reset": the bed height stays unknown
    assert machine.menu == ""
    with pytest.raises(TransitionError, match="lit inconnue"):
        machine.jog_z(-1)


def test_home_from_ready_brings_the_head_back():
    machine = _ready_machine()
    machine.jog(100, 50)
    machine.press_home()
    machine.press_enter()
    assert machine.head == (0.0, 0.0)


def test_focus_then_enter_marks_the_autofocus_done():
    """Fab Lab procedure: Focus then Enter [FL]."""
    machine = _ready_machine()
    assert machine.focus_done is False
    machine.press_focus()
    assert machine.focus_done is False  # not before Enter
    machine.press_enter()
    assert machine.focus_done is True
    machine.power_off()
    machine.power_on()
    assert machine.focus_done is False


def test_focus_refused_before_homing():
    machine = Machine(BRM)
    machine.power_on()
    with pytest.raises(TransitionError, match="Reset puis Enter"):
        machine.press_focus()


def test_esc_closes_an_open_menu():
    machine = _ready_machine()
    machine.press_focus()
    machine.press_esc()
    assert machine.menu == ""
    with pytest.raises(TransitionError):
        machine.press_enter()  # nothing left to confirm
    assert machine.focus_done is False


def test_esc_stops_a_running_job():
    machine = _machine_in(S.RUNNING)
    machine.press_esc()
    assert machine.state is S.READY
    assert machine.laser_on is False


def test_origin_records_the_head_position():
    machine = _ready_machine()
    machine.jog(30, 40)
    machine.set_origin()
    assert machine.user_origin == (30, 40)


def test_bed_moves_within_its_travel():
    """Z+ / Z− raise and lower the bed [FL]; at the end of travel: limit stop, no alarm."""
    machine = _ready_machine()
    top = BRM.area_z
    assert machine.bed_z == top  # assumed: bed at the top after Reset then Enter
    machine.jog_z(-5)
    assert machine.bed_z == top - 5
    machine.jog_z(10)
    assert machine.bed_z == top  # upper limit
    machine.jog_z(-1000)
    assert machine.bed_z == 0  # lower limit
    assert machine.state is S.READY


def test_fab_lab_focus_procedure():
    """[FL]: Reset, Enter, lower the bed a little (Z−), Focus then Enter, with no alarm."""
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.jog_z(-10)
    machine.press_focus()
    machine.press_enter()
    assert machine.state is S.READY
    assert machine.focus_done is True


def test_moving_the_bed_loses_the_focus():
    machine = _ready_machine()
    machine.jog_z(-10)
    machine.press_focus()
    machine.press_enter()
    machine.jog_z(-1)
    assert machine.focus_done is False


def test_home_xy_keeps_the_bed_height():
    machine = _ready_machine()
    machine.jog_z(-30)
    machine.jog(50, 50)
    machine.press_home()
    machine.press_enter()
    assert machine.head == (0.0, 0.0)
    assert machine.bed_z == BRM.area_z - 30


@pytest.mark.parametrize(
    "action",
    [
        lambda m: m.jog(10, 0),
        lambda m: m.jog_z(-1),
        lambda m: m.frame(),
        lambda m: m.start(),
        lambda m: m.set_origin(),
    ],
    ids=["jog", "jog_z", "frame", "start", "origin"],
)
@pytest.mark.parametrize("menu_key", ["press_home", "press_focus"])
def test_open_menu_blocks_moves_until_enter_or_esc(action, menu_key):
    """Open menu: Enter or Esc first (assumed)."""
    machine = _ready_machine()
    getattr(machine, menu_key)()
    before = (machine.state, machine.head, machine.bed_z, machine.user_origin)
    with pytest.raises(TransitionError, match="menu ouvert"):
        action(machine)
    assert (machine.state, machine.head, machine.bed_z, machine.user_origin) == before
    machine.press_esc()
    action(machine)  # menu closed: allowed


def test_alarm_and_new_job_close_the_menu():
    machine = _ready_machine()
    machine.press_home()
    machine.raise_alarm("out_of_area", "essai")
    assert machine.menu == ""
    machine.press_reset()
    machine.press_enter()
    machine.press_focus()
    machine.load_job(_square_job())
    assert machine.menu == ""
