"""Tests of consistency fixes: one result per cut, shared state groups, journal, checks."""

from helpers import BRM, PLYWOOD
from simbrm.checks.rules import checks_signature
from simbrm.core.job import Job, Layer, Segment
from simbrm.core.machine import (
    ADVANCING_STATES,
    CUTTING_STATES,
    IDLE_STATES,
    Machine,
    MachineState,
    RunRecord,
)
from simbrm.sim.material_model import Outcome, run_outcome, sheet_outcome
from simbrm.storage.journal import SCHEMA, Journal


def _run(layer: Layer, repeats=(1, 1), focus=True, air=True) -> RunRecord:
    return RunRecord(focus, (layer,), None, air, ((layer.index, repeats),), (0.0, 0.0))


def test_one_cut_has_one_result_everywhere():
    """Doubled strokes at 95 %, 30 mm/s: the most repeated stroke burns. The journal and the
    mission (``run_outcome``) say the same as the panel (``sheet_outcome``)."""
    run = _run(Layer(0, speed=30, power_max=95), repeats=(1, 2))
    assert run_outcome(PLYWOOD, BRM, run, 0) is Outcome.BURNT
    assert run_outcome(PLYWOOD, BRM, run, 0) is sheet_outcome(PLYWOOD, BRM, [run], 0)


def test_one_cut_without_focus_or_air():
    layer = Layer(0, speed=60, power_max=85)
    assert run_outcome(PLYWOOD, BRM, _run(layer, focus=False), 0) is Outcome.NOT_THROUGH
    assert run_outcome(PLYWOOD, BRM, _run(layer), 3) is None  # layer never cut


def test_mission_3_and_panel_agree_on_doubled_strokes():
    from simbrm.missions.mission import evaluate, machine_missions, prepare

    mission = machine_missions("brm_pro_1300")[2]
    machine = Machine(BRM)
    prepare(mission, machine)
    job = machine.job
    first = job.layer(0).segments(laser_on=True)[0]
    job.add_segment(0, Segment(first.x1, first.y1, first.x0, first.y0, True))  # doubled stroke
    job.layer(0).speed, job.layer(0).power_max = 30, 95
    machine.jog(120, 120)
    machine.press_focus()
    machine.press_enter()
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(0.5)
    check = evaluate(mission, machine).checks[0]
    assert check.detail.startswith(f"{Outcome.BURNT.value} :")


def test_state_groups_are_shared():
    """A single content per name."""
    assert IDLE_STATES == (MachineState.READY, MachineState.FINISHED)
    assert CUTTING_STATES == (MachineState.RUNNING, MachineState.PAUSED)
    assert MachineState.JOGGING in ADVANCING_STATES and MachineState.PAUSED not in ADVANCING_STATES


def test_new_journal_has_the_air_column_and_keeps_it(tmp_path):
    """The air column is created from the start; ``record_cut`` keeps it."""
    journal = Journal(tmp_path / "j.sqlite")
    journal.record_cut(
        "x", "mdf_3", Layer(0, speed=10, power_max=50), True, Outcome.BURNT, air=False
    )
    assert journal.cuts()[0].air is False
    journal.close()
    # SQLite rewrites the CREATE after an ALTER: so the schema of the code itself is checked.
    assert "air INTEGER" in SCHEMA


def test_checks_signature_follows_the_layer_settings():
    """Changing the speed of a layer changes the signature of the findings."""
    machine = Machine(BRM)
    machine.power_on()
    job = Job()
    job.add_segment(0, Segment(10, 10, 40, 10, True))
    machine.load_job(job)
    before = checks_signature(machine)
    job.layer(0).speed = 25
    assert checks_signature(machine) != before


def test_grid_dialog_proposes_the_profile_speed(app):
    """The maximum speed proposed comes from the profile."""
    from simbrm.ui.calibration import GridDialog

    dialog = GridDialog((BRM.area_x, BRM.area_y), None, 45.0)
    assert dialog.speed_max.value() == 45.0
