"""Tests of mission 2: autofocus and Frame before the cut."""

import pytest

from helpers import BRM, PANEL
from simbrm.core.machine import Machine, MachineState, TransitionError
from simbrm.missions.mission import MissionError, evaluate, load_mission, machine_missions, prepare

MISSIONS = machine_missions("brm_pro_1300")
FOCUS_FRAME = MISSIONS[1]


def _started() -> Machine:
    machine = Machine(BRM)
    prepare(FOCUS_FRAME, machine)
    return machine


def _wait(machine: Machine) -> None:
    while machine.state in (MachineState.RUNNING, MachineState.FRAMING):
        machine.tick(0.5)


def _onto_sheet(machine: Machine) -> None:
    """Head brought over the mission's sheet (corner at (90, 90))."""
    x, y = machine.head
    machine.jog(120 - x, 120 - y)


def _focus(machine: Machine) -> None:
    _onto_sheet(machine)
    machine.jog_z(-2.0)
    machine.press_focus()
    machine.press_enter()


def test_mission_2_follows_mission_1():
    assert [m.id for m in MISSIONS][:2] == ["power_on", "focus_frame"]
    assert FOCUS_FRAME.total == 15
    assert FOCUS_FRAME.start.job == "square_50mm.rd"


def test_start_is_ready_with_the_square_loaded():
    machine = _started()
    assert machine.state is MachineState.READY
    assert machine.job is not None and machine.job.name == "square_50mm.rd"
    assert machine.job.bounds() == (100.0, 100.0, 150.0, 150.0)
    assert machine.focus_done is False
    assert machine.actions == []


def test_procedure_of_the_fab_lab_gets_every_point():
    machine = _started()
    _focus(machine)
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)
    score = evaluate(FOCUS_FRAME, machine)
    assert (score.points, score.total) == (15, 15)


def test_interrupted_frame_does_not_count():
    machine = _started()
    _focus(machine)
    machine.frame()
    machine.tick(0.2)
    machine.stop()  # framing stopped before the end
    machine.start()
    _wait(machine)
    score = evaluate(FOCUS_FRAME, machine)
    assert score.points == 11
    assert any(c.startswith("Faire un Frame complet") for c in score.corrections)


def test_cutting_without_autofocus_loses_its_points():
    machine = _started()
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)
    score = evaluate(FOCUS_FRAME, machine)
    # bed_lowered, autofocus_before_start and never_without_autofocus missed
    assert score.points == 8
    assert any("obligatoire avant de lancer" in c for c in score.corrections)


def test_moving_the_bed_after_the_autofocus_loses_it():
    machine = _started()
    _focus(machine)
    machine.jog_z(-1.0)  # the bed moves: autofocus lost
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)
    score = evaluate(FOCUS_FRAME, machine)
    assert score.points == 10  # autofocus lost at start: "start run no_focus"
    corrections = score.corrections
    assert any(c.startswith("Ne jamais lancer une découpe sans autofocus") for c in corrections)


def test_stopped_cut_loses_the_end_points():
    machine = _started()
    _focus(machine)
    machine.frame()
    _wait(machine)
    machine.start()
    machine.tick(0.5)
    machine.stop()
    score = evaluate(FOCUS_FRAME, machine)
    assert score.points == 12
    assert any("aller jusqu'au bout" in c for c in score.corrections)


@pytest.mark.parametrize(
    ("start", "message"),
    [
        ("start: {power: on, job: inconnu.rd}", "travail « inconnu.rd » inconnu"),
        ("start: {power: off, switches: off, job: square_50mm.rd}", "« job » demande"),
    ],
)
def test_bad_start_job_is_refused(tmp_path, start, message):
    path = tmp_path / "m.yaml"
    path.write_text(
        "id: t\ntitle: t\nsource: s\ninstructions: i\n" + start + "\n"
        "expected:\n  - {id: a, kind: no_refusal, points: 1, correction: c}\n",
        encoding="utf-8",
    )
    with pytest.raises(MissionError, match=message):
        load_mission(path)


# --- In the window ------------------------------------------------------------------------------


def test_mission_played_with_the_panel_keys(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, None, MISSIONS)
    panel = window.missions
    panel.mission_box.setCurrentIndex(1)
    panel.start()
    assert window.bed.job_items  # the square is shown
    window.machine.jog(120, 120)  # head over the sheet (corner at (90, 90))
    for key in ("z_minus", "focus", "enter", "frame"):
        window.panel.press(key)
    while window.machine.state is MachineState.FRAMING:
        window.clock.advance(0.5)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    score = panel.finish()
    assert (score.points, score.total) == (15, 15)


# --- Further cases ------------------------------------------------------------------------------


def _ids_missed(machine: Machine) -> list[str]:
    return [c.expected.id for c in evaluate(FOCUS_FRAME, machine).checks if not c.ok]


def test_z_plus_at_the_top_stop_does_not_count_as_lowering_the_bed():
    machine = _started()
    _onto_sheet(machine)
    machine.jog_z(+1.0)  # bed at its upper limit after homing: it does not move
    assert machine.actions[-1].args == ("blocked", "1")
    machine.press_focus()
    machine.press_enter()
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)
    assert _ids_missed(machine) == ["bed_lowered"]


def test_focus_then_esc_is_no_autofocus():
    machine = _started()
    machine.jog_z(-2.0)
    machine.press_focus()
    machine.press_esc()
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)
    missed = _ids_missed(machine)
    assert missed == ["bed_lowered", "autofocus_before_start", "never_without_autofocus"]


def test_first_cut_without_autofocus_is_not_forgiven_by_a_second_one():
    machine = _started()
    machine.start()
    _wait(machine)
    _focus(machine)
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)
    assert _ids_missed(machine) == ["never_without_autofocus"]


def test_pause_and_resume_until_the_end_keep_every_point():
    machine = _started()
    _focus(machine)
    machine.frame()
    _wait(machine)
    machine.start()
    machine.tick(0.5)
    machine.start()  # pause
    machine.start()  # resume
    _wait(machine)
    assert evaluate(FOCUS_FRAME, machine).points == 15


def test_frame_during_the_pause_is_a_refusal():
    machine = _started()
    _focus(machine)
    machine.frame()
    _wait(machine)
    machine.start()
    machine.tick(0.5)
    machine.start()  # pause
    with pytest.raises(TransitionError):
        machine.frame()
    machine.start()
    _wait(machine)
    assert _ids_missed(machine) == ["no_refusal"]


def test_reference_redone_after_the_autofocus_loses_it():
    machine = _started()
    _focus(machine)
    machine.press_reset()
    machine.press_enter()  # homing done again: bed at the top, autofocus lost (assumed)
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)
    assert "never_without_autofocus" in _ids_missed(machine)


def test_emergency_stop_during_the_cut():
    machine = _started()
    _focus(machine)
    machine.frame()
    _wait(machine)
    machine.start()
    machine.tick(0.5)
    machine.press_emergency_stop()
    assert _ids_missed(machine) == ["cut_finished"]


def test_restarting_the_mission_gives_a_fresh_square():
    machine = _started()
    machine.job.layer(0).speed = 5.0  # like "Layer set"
    prepare(FOCUS_FRAME, machine)
    assert machine.job.layer(0).speed == 20.0


def _mission_file(tmp_path, start: str, expected: str):
    path = tmp_path / "m.yaml"
    path.write_text(
        """id: t
title: t
source: s
instructions: i
"""
        + start
        + """
expected:
"""
        + expected,
        encoding="utf-8",
    )
    return path


def test_never_kind_needs_its_action(tmp_path):
    path = _mission_file(tmp_path, "", "  - {id: a, kind: never, points: 1, correction: c}")
    with pytest.raises(MissionError, match="« action »"):
        load_mission(path)


def test_start_job_must_be_a_file_name(tmp_path):
    path = _mission_file(
        tmp_path,
        "start: {power: on, job: 0}",
        "  - {id: a, kind: no_refusal, points: 1, correction: c}",
    )
    with pytest.raises(MissionError, match="nom de fichier"):
        load_mission(path)
