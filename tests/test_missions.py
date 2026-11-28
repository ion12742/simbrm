"""Tests of the mission engine and of the action log."""

from pathlib import Path

import pytest

from helpers import BRM
from simbrm.core.job import Job, Segment
from simbrm.core.machine import Machine, MachineState, TransitionError
from simbrm.missions.mission import (
    KINDS,
    MissionError,
    evaluate,
    load_mission,
    load_missions,
    prepare,
)

MISSIONS = Path(__file__).parent / "fixtures" / "missions"
EXAMPLE = load_mission(MISSIONS / "example.yaml")


def _started() -> Machine:
    machine = Machine(BRM)
    prepare(EXAMPLE, machine)
    return machine


def _yaml(start: str = "start: {power: off}", expected: str | None = None) -> str:
    """Small hand-written mission for the error cases."""
    expected = expected or (
        "expected:\n  - {id: a, kind: state, value: READY, points: 1, correction: c}\n"
    )
    return "id: test\ntitle: t\nsource: s\ninstructions: i\n" + start + "\n" + expected


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "m.yaml"
    path.write_text(text, encoding="utf-8")
    return path


# --- Action log ---------------------------------------------------------------------------------


def test_actions_are_logged_with_their_arguments_and_state():
    machine = _started()
    machine.set_switch("key_1", True)
    (action,) = machine.actions
    assert (action.name, action.args, action.ok, action.state) == (
        "set_switch",
        ("key_1", "on"),
        True,
        "OFF",
    )
    assert action.matches("set_switch key_1") and action.matches("set_switch")
    assert not action.matches("set_switch key_3")


def test_refused_action_is_logged_with_its_reason():
    machine = _started()
    with pytest.raises(TransitionError):
        machine.press_power_button()  # switches off
    (action,) = machine.actions
    assert not action.ok
    assert "mettre sur « on »" in action.message


def test_inner_call_is_not_logged_twice():
    """Reset button no. 2 calls power_on: a single entry in the log."""
    machine = _started()
    machine.switches = dict.fromkeys(machine.switches, True)
    machine.press_power_button()
    assert [a.name for a in machine.actions] == ["press_power_button"]


def test_job_argument_is_logged_by_name():
    machine = _started()
    machine.switches = dict.fromkeys(machine.switches, True)
    machine.press_power_button()
    machine.load_job(Job(name="carre.rd"))
    assert machine.actions[-1].args == ("carre.rd",)


# --- Reading and preparation ----------------------------------------------------------------


def test_example_mission_is_read():
    assert EXAMPLE.id == "example"
    assert EXAMPLE.total == 10
    kinds = [e.kind for e in EXAMPLE.expected]
    assert kinds == ["actions_in_order", "state", "attribute", "no_refusal"]
    assert load_missions(MISSIONS) == [EXAMPLE]
    assert load_missions(MISSIONS / "absent") == []


def test_prepare_sets_the_start_and_empties_the_log():
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    prepare(EXAMPLE, machine)
    assert machine.state is MachineState.OFF
    assert not any(machine.switches.values())
    assert machine.actions == []


def test_prepare_powered_and_homed(tmp_path):
    start = "start: {power: on, homed: true, peripherals: {chiller: off}}"
    machine = Machine(BRM)
    prepare(load_mission(_write(tmp_path, _yaml(start=start))), machine)
    assert machine.state is MachineState.READY
    assert machine.peripherals["chiller"] is False
    assert machine.actions == []


# --- Grading and score ------------------------------------------------------------------------


def test_right_procedure_gets_every_point():
    machine = _started()
    for key in ("key_1", "key_3", "switch_4"):
        machine.set_switch(key, True)
    machine.press_power_button()
    machine.press_reset()
    machine.press_enter()
    score = evaluate(EXAMPLE, machine)
    assert (score.points, score.total) == (10, 10)
    assert score.corrections == []


def test_wrong_order_and_refusal_lose_points_with_corrections():
    machine = _started()
    with pytest.raises(TransitionError):
        machine.press_power_button()  # too early: refused
    machine.set_switch("key_3", True)
    machine.set_switch("key_1", True)  # wrong order
    machine.set_switch("switch_4", True)
    machine.press_power_button()
    score = evaluate(EXAMPLE, machine)
    assert score.points == 1  # only the chiller is right
    corrections = score.corrections
    assert corrections[0].startswith("Ordre du Fab Lab")
    assert "manque ou hors d'ordre : set_switch key_3 on" in corrections[0]
    assert "état final : référence non faite" in corrections[1]
    assert "1 refus, dont : allumage impossible" in corrections[2]


def test_actions_may_be_interleaved_with_others():
    machine = _started()
    machine.set_switch("key_1", True)
    machine.set_switch("key_1", False)  # hesitation: does not break the order
    machine.set_switch("key_1", True)
    machine.set_switch("key_3", True)
    machine.set_switch("switch_4", True)
    machine.press_power_button()
    machine.press_reset()
    machine.press_enter()
    assert evaluate(EXAMPLE, machine).points == 10


def test_action_done_kind(tmp_path):
    text = _yaml(
        start="start: {power: on, homed: true}",
        expected=(
            "expected:\n  - {id: f, kind: action_done, action: frame, points: 2, correction: c}\n"
        ),
    )
    mission = load_mission(_write(tmp_path, text))
    machine = Machine(BRM)
    prepare(mission, machine)
    assert evaluate(mission, machine).points == 0
    job = Job()
    job.add_segment(0, Segment(10, 10, 20, 10, laser_on=True))
    job.layer(0).speed = 50
    machine.load_job(job)
    machine.frame()
    assert evaluate(mission, machine).points == 2


# --- Badly written files ----------------------------------------------------------------------

_ITEM = "  - {id: a, kind: %s, points: %s, correction: c%s}\n"


@pytest.mark.parametrize(
    ("expected", "message"),
    [
        ("expected: []\n", "liste non vide"),
        ("expected:\n" + _ITEM % ("magic", 1, ""), "genre"),
        ("expected:\n" + _ITEM % ("state", 0, ", value: READY"), "entier positif"),
        ("expected:\n" + _ITEM % ("state", 1, ", value: FLYING"), "état « FLYING »"),
        ("expected:\n" + _ITEM % ("attribute", 1, ", value: true"), "« name »"),
        ("expected:\n" + _ITEM % ("actions_in_order", 1, ""), "« actions »"),
        ("expected:\n" + _ITEM % ("action_done", 1, ""), "« action »"),
        ("expected:\n" + _ITEM % ("no_refusal", 1, ", extra: 1"), "inconnue"),
        ("expected:\n" + _ITEM % ("no_refusal", 1, "") * 2, "en double"),
    ],
)
def test_badly_written_mission_is_refused(tmp_path, expected, message):
    with pytest.raises(MissionError, match=message):
        load_mission(_write(tmp_path, _yaml(expected=expected)))


@pytest.mark.parametrize(
    ("start", "message"),
    [
        ("start: {power: off, homed: true}", "« homed » demande"),
        ("start: {power: maybe}", "on ou off"),
        ("start: {power: on, homed: oui}", "« homed » doit valoir"),
        ("start: {lights: on}", r"clé\(s\) inconnue\(s\) : lights"),
        ("start: {peripherals: {laser_tube: on}}", "périphérique inconnu"),
        ("start: {power: on, switches: off}", "coupe tout"),
    ],
)
def test_bad_start_is_refused_when_read(tmp_path, start, message):
    with pytest.raises(MissionError, match=message):
        load_mission(_write(tmp_path, _yaml(start=start)))


@pytest.mark.parametrize(
    ("item", "message"),
    [
        (_ITEM % ("attribute", 1, ", name: laser_tube, value: true"), "fait « laser_tube »"),
        (_ITEM % ("attribute", 1, ", name: peripherals.laser, value: true"), "fait"),
        (_ITEM % ("attribute", 1, ", name: focus_done, value: 'true'"), "true ou false"),
        (_ITEM % ("action_done", 1, ", action: press_enterr"), "« press_enterr » inconnue"),
        (_ITEM % ("actions_in_order", 1, ", actions: [frame, strat]"), "« strat » inconnue"),
    ],
)
def test_badly_named_fact_or_action_is_refused_when_read(tmp_path, item, message):
    with pytest.raises(MissionError, match=message):
        load_mission(_write(tmp_path, _yaml(expected="expected:\n" + item)))


def test_unknown_switch_is_refused_by_prepare_before_any_change(tmp_path):
    item = _ITEM % ("attribute", 1, ", name: switches.key_9, value: true")
    mission = load_mission(_write(tmp_path, _yaml(expected="expected:\n" + item)))
    machine = Machine(BRM)
    machine.power_on()
    with pytest.raises(MissionError, match="interrupteur « key_9 »"):
        prepare(mission, machine)
    assert machine.state is MachineState.NOT_HOMED  # nothing has changed


def test_load_missions_fails_on_a_badly_written_file(tmp_path):
    _write(tmp_path, "id: x\n")
    with pytest.raises(MissionError):
        load_missions(tmp_path)


# --- Further cases --------------------------------------------------------------------------


def _homed_with_job() -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    job = Job(name="trait")
    job.add_segment(0, Segment(10, 10, 20, 10, laser_on=True))
    job.layer(0).speed = 50
    machine.load_job(job)
    return machine


@pytest.mark.parametrize("situation", ["alarm", "running", "framing", "emergency"])
def test_prepare_starts_from_a_clean_machine(situation):
    machine = _homed_with_job()
    machine.press_focus()
    machine.press_enter()
    if situation == "alarm":
        machine.jog(-5, 0)
    elif situation == "running":
        machine.start()
        machine.tick(0.1)
    elif situation == "framing":
        machine.frame()
    else:
        machine.press_emergency_stop()
    runs = machine.total_runs
    prepare(EXAMPLE, machine)
    assert machine.job is None and machine.memory == []
    assert machine.alarm_code == "" and machine.alarm_message == ""
    assert machine.focus_done is False and machine.emergency_stop is False
    assert machine.state is MachineState.OFF and machine.actions == []
    assert machine.total_runs == runs  # lifetime counters kept


def test_action_that_raises_an_alarm_counts_as_failed():
    machine = _homed_with_job()
    machine.jog(-5, 0)  # out of the area: alarm
    action = machine.actions[-1]
    assert (action.name, action.ok, action.state) == ("jog", False, "ALARM")
    assert action.message == machine.alarm_message
    machine.press_emergency_stop()
    assert machine.actions[-1].ok  # the purpose of the emergency stop is the alarm


def test_frame_out_of_area_does_not_count_as_frame_done():
    machine = _homed_with_job()
    machine.job.add_segment(0, Segment(20, 10, BRM.area_x + 50, 10, laser_on=True))
    machine.frame()
    while machine.state is MachineState.FRAMING:
        machine.tick(0.5)
    assert machine.state is MachineState.ALARM
    frame = next(a for a in machine.actions if a.name == "frame")
    assert not frame.ok
    assert not any(a.name == "frame_done" for a in machine.actions)


def test_value_error_is_not_logged_and_logging_goes_on():
    machine = Machine(BRM)
    with pytest.raises(ValueError):
        machine.set_switch("key_9", True)
    assert machine.actions == []
    assert machine._in_action is False
    machine.set_switch("key_1", True)
    assert len(machine.actions) == 1


def test_start_notes_run_pause_resume_and_the_end():
    machine = _homed_with_job()
    machine.start()
    machine.start()
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(0.5)
    notes = [a.args for a in machine.actions if a.name == "start"]
    assert notes == [("run", "no_focus"), ("pause",), ("resume",)]
    assert machine.actions[-1].name == "job_done"


def test_frame_done_only_when_the_frame_ends():
    machine = _homed_with_job()
    machine.frame()
    machine.stop()  # framing interrupted
    assert not any(a.name == "frame_done" for a in machine.actions)
    machine.frame()
    while machine.state is MachineState.FRAMING:
        machine.tick(0.5)
    assert machine.actions[-1].name == "frame_done"


def test_enter_notes_what_it_validated():
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.press_focus()
    machine.press_enter()
    machine.press_home()
    machine.press_enter()
    notes = [a.args for a in machine.actions if a.name == "press_enter"]
    assert notes == [("reference",), ("focus",), ("home", "XY")]


def test_numbers_and_keyword_arguments_are_logged_plainly():
    machine = _homed_with_job()
    machine.jog(10.0, 0)
    machine.jog_z(dz=-1.5)
    assert machine.actions[-2].args == ("10", "0")
    assert machine.actions[-1].args == ("down", "-1.5")


def test_no_refusal_detail_is_empty_when_everything_was_accepted():
    machine = _started()
    machine.set_switch("key_1", True)
    check = evaluate(EXAMPLE, machine).checks[-1]
    assert check.ok and check.detail == ""


def test_kinds_are_a_closed_list():
    assert KINDS == {
        "state",
        "attribute",
        "actions_in_order",
        "action_done",
        "never",
        "no_refusal",
        "layer_outcome",
        "layer_setting",
        "fill_outcome",
        "cut_on_sheet",
        "frame_after_origin",
    }
