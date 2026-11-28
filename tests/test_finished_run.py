"""Tests of the cut snapshot (current_run, finished_run)."""

from helpers import BRM
from simbrm.core.job import Job, Segment, StartFrom
from simbrm.core.machine import Machine, MachineState


def _ready(start_from: StartFrom = StartFrom.ABSOLUTE) -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    job = Job(start_from=start_from)
    for x in range(10, 60, 5):
        job.add_segment(0, Segment(x, 10, x + 5, 10, laser_on=True))
    layer = job.layer(0)
    layer.speed, layer.power_max, layer.power_min = 40.0, 95.0, 60.0
    machine.load_job(job)
    return machine


def _wait(machine: Machine) -> None:
    while machine.state in (MachineState.RUNNING, MachineState.FRAMING):
        machine.tick(0.5)


def test_snapshot_is_taken_at_start_and_kept_at_the_end():
    machine = _ready()
    machine.press_focus()
    machine.press_enter()
    machine.start()
    assert machine.current_run is not None and machine.current_run.focus
    assert machine.finished_run is None  # not finished yet
    _wait(machine)
    assert machine.finished_run is machine.current_run
    assert machine.finished_run.layer(0).speed == 40.0
    assert machine.finished_run.layer(0).strokes == []  # settings only


def test_settings_changed_after_the_cut_do_not_change_the_snapshot():
    machine = _ready()
    machine.start()
    _wait(machine)
    machine.job.layer(0).speed = 5.0
    assert machine.finished_run.layer(0).speed == 40.0
    assert machine.finished_run.layer(5) is None


def test_pause_and_resume_keep_the_same_run():
    machine = _ready()
    machine.start()
    run = machine.current_run
    machine.tick(0.2)
    machine.start()  # pause
    machine.start()  # resume
    _wait(machine)
    assert machine.finished_run is run


def test_stop_or_emergency_stop_keep_the_previous_finished_run():
    machine = _ready()
    machine.start()
    _wait(machine)
    first = machine.finished_run
    machine.job.layer(0).speed = 10.0
    machine.start()
    machine.tick(0.2)
    machine.stop()
    assert machine.finished_run is first
    machine.start()
    machine.tick(0.2)
    machine.press_emergency_stop()
    assert machine.finished_run is first


def test_new_job_forgets_the_current_run_but_not_the_finished_one():
    machine = _ready()
    machine.start()
    _wait(machine)
    finished = machine.finished_run
    machine.load_job(Job(name="autre"))
    assert machine.current_run is None
    assert machine.finished_run is finished


def test_reset_for_mission_forgets_both():
    machine = _ready()
    machine.start()
    _wait(machine)
    machine.reset_for_mission()
    assert machine.current_run is None and machine.finished_run is None


def test_snapshot_with_user_origin_keeps_the_settings():
    machine = _ready(StartFrom.USER_ORIGIN)
    machine.jog(100.0, 50.0)
    machine.set_origin()
    machine.start()
    _wait(machine)
    assert machine.finished_run.layer(0).power_max == 95.0
