"""Tests of mission 5: Water Error, then emergency stop."""

import pytest

from helpers import BRM
from simbrm.core.machine import (
    CHILLER_FAULT,
    WATER_ERROR,
    Machine,
    MachineState,
    TransitionError,
)
from simbrm.missions.mission import MissionError, evaluate, load_mission, machine_missions, prepare

ALARMS = next(m for m in machine_missions("brm_pro_1300") if m.id == "alarms")


def _until_paused(machine: Machine) -> None:
    for _ in range(200):
        if machine.state is not MachineState.RUNNING:
            return
        machine.tick(0.25)
    raise AssertionError("pas de pause")


def _prepared() -> Machine:
    machine = Machine(BRM)
    prepare(ALARMS, machine)
    machine.jog(120, 120)
    machine.press_focus()
    machine.press_enter()
    machine.start()
    return machine


def test_chiller_fails_during_the_cut_once_and_is_not_the_students_action():
    machine = _prepared()
    _until_paused(machine)
    assert machine.state is MachineState.PAUSED and machine.alert == WATER_ERROR
    assert not machine.peripherals["chiller"]
    assert not any(a.name == "set_peripheral" for a in machine.actions)  # not the student
    machine.set_peripheral("chiller", True)
    machine.start()  # resume
    while machine.state is MachineState.RUNNING:
        machine.tick(0.5)
    assert machine.state is MachineState.FINISHED  # a single fault


def _full_procedure(machine: Machine) -> None:
    _until_paused(machine)
    machine.set_peripheral("chiller", True)
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(0.5)
    machine.press_emergency_stop()
    machine.release_emergency_stop()
    machine.press_power_button()
    machine.press_enter()  # clears the message
    machine.press_home()
    machine.press_enter()  # XY Axis Reset


def test_right_procedure_gets_every_point():
    machine = _prepared()
    _full_procedure(machine)
    score = evaluate(ALARMS, machine)
    assert (score.points, score.total) == (13, 13), score.corrections


def test_resume_without_water_is_refused_and_costs_points():
    machine = _prepared()
    _until_paused(machine)
    with pytest.raises(TransitionError, match="Water Error"):
        machine.start()  # resume refused: chiller off
    score = evaluate(ALARMS, machine)
    assert not score.checks[0].ok and not score.checks[-1].ok


def test_fault_needs_a_job(tmp_path):
    path = tmp_path / "m.yaml"
    path.write_text(
        "id: m\ntitle: t\nsource: s\ninstructions: i\nstart: {chiller_fault_s: 2}\n"
        "expected:\n  - {id: a, kind: no_refusal, points: 1, correction: c}\n",
        encoding="utf-8",
    )
    with pytest.raises(MissionError, match="chiller_fault_s"):
        load_mission(path)


def test_mission_5_played_in_the_window(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    box = window.missions.mission_box
    box.setCurrentIndex(box.findData("alarms"))
    window.missions.start_button.click()
    window.panel.press("z_minus")
    window.machine.jog(120, 120)
    while window.machine.state is MachineState.JOGGING:
        window.clock.advance(0.5)
    for key in ("focus", "enter", "frame"):
        assert window.panel.press(key) == "", key
    while window.machine.state is MachineState.FRAMING:
        window.clock.advance(0.5)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.25)
    chiller = window.panel.peripherals.boxes["chiller"]
    assert not chiller.isChecked()  # the check box follows the fault
    assert "Water Error" in window.panel.screen.text()
    window.panel.press("enter")  # Ok: closes the window
    chiller.setChecked(True)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    side = window.panel.side
    side.estop.click()
    side.estop.click()
    side.reset2.click()
    for key in ("enter", "home", "enter"):
        assert window.panel.press(key) == "", key
    window.missions.finish_button.click()
    assert window.missions.score.points == 13, window.missions.score.corrections
    window.clock.advance(window.machine.extraction_left + 1)
    window.close()


# --- Further cases ------------------------------------------------------------------------------


def _estop_procedure(machine: Machine) -> None:
    machine.press_emergency_stop()
    machine.release_emergency_stop()
    machine.press_power_button()
    machine.press_enter()
    machine.press_home()
    machine.press_enter()


def test_chiller_switched_by_hand_before_the_fault_does_not_count():
    """Case C: chiller switched off then on by hand, the fault never happened."""
    machine = _prepared()
    machine.tick(0.5)
    machine.start()  # pause
    machine.set_peripheral("chiller", False)
    machine.set_peripheral("chiller", True)
    machine.start()  # resume
    machine.stop()
    _estop_procedure(machine)
    assert evaluate(ALARMS, machine).points < 13


def test_emergency_stop_during_the_resumed_cut_does_not_finish_the_mission():
    """Case B: Water Error handled, then emergency stop before the end of the cut."""
    machine = _prepared()
    _until_paused(machine)
    machine.set_peripheral("chiller", True)
    machine.start()
    machine.tick(0.5)
    _estop_procedure(machine)
    score = evaluate(ALARMS, machine)
    assert not score.checks[0].ok and not score.checks[1].ok


def test_stop_at_the_water_error_does_not_count():
    """Case A: Stop when the Water Error comes, then emergency stop."""
    machine = _prepared()
    _until_paused(machine)
    machine.stop()
    _estop_procedure(machine)
    assert not evaluate(ALARMS, machine).checks[0].ok


def test_fault_is_never_skipped_at_ten_times_speed():
    machine = _prepared()
    machine.set_clock_speed(10)
    machine.tick(1.0)  # 10 simulated seconds: more than the whole cut
    assert machine.state is MachineState.PAUSED and machine.alert == WATER_ERROR
    assert machine.activity.elapsed == pytest.approx(2.0)  # at the scheduled time
    assert [a.name for a in machine.actions].count(CHILLER_FAULT) == 1


def test_fault_also_happens_step_by_step_in_pause():
    machine = _prepared()
    machine.tick(0.5)
    machine.start()  # pause
    for _ in range(500):
        if machine.alert:
            break
        machine.step()
    assert machine.alert == WATER_ERROR and machine.chiller_fault_at is None


def test_finishing_the_mission_clears_the_scheduled_fault(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    box = window.missions.mission_box
    box.setCurrentIndex(box.findData("alarms"))
    window.missions.start_button.click()
    assert window.machine.chiller_fault_at == 2
    window.missions.finish_button.click()
    assert window.machine.chiller_fault_at is None
    window.close()


def test_opening_the_lid_stops_the_cut():
    """Lid with a magnetic contact: hard stop when it opens (BRM manual p.14); the cut must
    be started again with the lid closed."""
    from simbrm.core.machine import LID_OPEN

    machine = _prepared()
    machine.tick(0.5)
    machine.set_peripheral("lid_closed", False)
    assert machine.state is MachineState.READY and machine.alert == LID_OPEN
    assert machine.activity is None and not machine.laser_on
    with pytest.raises(TransitionError, match="capot"):
        machine.start()  # restart refused while the lid is open
    machine.set_peripheral("lid_closed", True)
    machine.start()
    assert machine.state is MachineState.RUNNING
