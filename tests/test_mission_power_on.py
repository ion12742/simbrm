"""Tests of mission 1: power the machine on and home it."""

from pathlib import Path

import pytest

from helpers import BRM, PANEL
from simbrm.core.job import Job, Segment
from simbrm.core.machine import Machine, MachineState, TransitionError
from simbrm.missions.mission import MissionError, evaluate, load_mission, machine_missions, prepare

MISSIONS = machine_missions("brm_pro_1300")
POWER_ON = MISSIONS[0]


def _started() -> Machine:
    machine = Machine(BRM)
    prepare(POWER_ON, machine)
    return machine


def test_mission_1_is_the_first_mission_of_the_brm():
    assert POWER_ON.id == "power_on"
    assert POWER_ON.total == 15
    assert "[FL] guide de formation du fab lab §4" in POWER_ON.source


def test_start_is_off_with_the_emergency_stop_pressed():
    machine = _started()
    assert machine.state is MachineState.OFF
    assert machine.emergency_stop is True
    assert not any(machine.switches.values())


def test_procedure_of_the_fab_lab_gets_every_point():
    machine = _started()
    machine.release_emergency_stop()
    machine.set_switch("key_1", True)
    machine.set_switch("key_3", True)
    machine.set_switch("switch_4", True)
    machine.press_power_button()
    machine.press_reset()
    machine.press_enter()
    score = evaluate(POWER_ON, machine)
    assert (score.points, score.total) == (15, 15)


def test_mistakes_cost_points_with_their_correction():
    machine = _started()
    with pytest.raises(TransitionError):
        machine.press_power_button()  # emergency stop still pressed
    machine.release_emergency_stop()
    machine.set_switch("key_3", True)  # before key no. 1
    machine.set_switch("key_1", True)
    machine.set_switch("switch_4", True)
    machine.press_power_button()
    machine.press_reset()
    machine.press_enter()
    score = evaluate(POWER_ON, machine)
    assert score.points == 11
    assert score.corrections[0].startswith("La clé n° 1 se tourne avant la clé n° 3")
    assert "1 refus, dont : bouton reset n° 2 sans effet" in score.corrections[1]


def test_stopping_before_homing_loses_the_end_points():
    machine = _started()
    machine.release_emergency_stop()
    for key in ("key_1", "key_3", "switch_4"):
        machine.set_switch(key, True)
    machine.press_power_button()
    score = evaluate(POWER_ON, machine)
    assert score.points == 9  # emergency stop, key no. 1, no refusal
    assert any("Reset puis Enter" in c for c in score.corrections)


def test_power_on_with_emergency_stop_pressed_is_refused(tmp_path):
    text = (Path(__file__).parent / "fixtures" / "missions" / "example.yaml").read_text(
        encoding="utf-8"
    )
    path = tmp_path / "m.yaml"
    path.write_text(
        text.replace("  power: off\n", "  power: on\n").replace(
            "  switches: off\n", "  emergency_stop: on\n"
        ),
        encoding="utf-8",
    )
    with pytest.raises(MissionError, match="arrêt d'urgence enfoncé"):
        load_mission(path)


# --- In the window ------------------------------------------------------------------------------


def _window():
    from simbrm.ui.main_window import MainWindow

    return MainWindow(BRM, PANEL, None, MISSIONS)


def test_mission_played_with_the_mouse_in_the_window(app):
    window = _window()
    panel = window.missions
    panel.start()
    assert "Mission 1" in panel.instructions.text()
    side = window.panel.side
    assert "ENFONCÉ" in side.estop.text()
    side.estop.click()  # released
    for key in ("key_1", "key_3", "switch_4"):
        side.switches[key].setChecked(True)
    side.reset2.click()
    window.panel.press("reset")
    window.panel.press("enter")
    score = panel.finish()
    assert (score.points, score.total) == (15, 15)
    items = [panel.result_list.item(i).text() for i in range(panel.result_list.count())]
    assert items == ["Score : 15 / 15", "Tout est juste."]
    assert not panel.finish_button.isEnabled()


def test_starting_a_mission_removes_the_loaded_job(app):
    window = _window()
    for key in ("reset", "enter"):
        window.panel.press(key)
    job = Job(name="ancien")
    job.add_segment(0, Segment(10, 10, 50, 10, laser_on=True))
    job.layer(0).speed = 50
    window.show_job(job)
    assert window.bed.job_items
    window.missions.start()
    assert window.machine.job is None
    assert window.bed.job_items == []
    assert window.machine.state is MachineState.OFF


def test_window_without_missions_has_no_mission_panel(app):
    from simbrm.ui.main_window import MainWindow

    assert MainWindow(BRM, PANEL).missions is None


# --- Further cases ------------------------------------------------------------------------------


def _procedure(machine: Machine) -> None:
    machine.release_emergency_stop()
    for key in ("key_1", "key_3", "switch_4"):
        machine.set_switch(key, True)
    machine.press_power_button()
    machine.press_reset()
    machine.press_enter()


def test_doing_nothing_scores_nothing():
    score = evaluate(POWER_ON, _started())
    assert score.points == 0
    assert any(c.detail == "aucune action faite" for c in score.checks)


def test_keys_before_releasing_the_emergency_stop_lose_its_points():
    machine = _started()
    for key in ("key_1", "key_3", "switch_4"):
        machine.set_switch(key, True)
    machine.release_emergency_stop()
    machine.press_power_button()
    machine.press_reset()
    machine.press_enter()
    score = evaluate(POWER_ON, machine)
    assert score.points == 12
    assert score.corrections[0].startswith("Déverrouiller d'abord l'arrêt d'urgence")


def test_home_and_enter_instead_of_reset_and_enter():
    machine = _started()
    machine.release_emergency_stop()
    for key in ("key_1", "key_3", "switch_4"):
        machine.set_switch(key, True)
    machine.press_power_button()
    machine.press_home()
    machine.press_enter()
    score = evaluate(POWER_ON, machine)
    assert score.points == 12
    assert any("Reset puis Enter" in c for c in score.corrections)


def test_switch_turned_off_at_the_end_loses_the_ready_points():
    machine = _started()
    _procedure(machine)
    machine.set_switch("key_3", False)
    score = evaluate(POWER_ON, machine)
    assert score.points == 12
    assert any("état final : hors tension" in c for c in score.corrections)


def test_power_cycle_then_redo_gets_every_point():
    machine = _started()
    _procedure(machine)
    machine.set_switch("key_1", False)
    machine.set_switch("key_1", True)
    machine.press_power_button()
    machine.press_reset()
    machine.press_enter()
    assert evaluate(POWER_ON, machine).points == 15


def test_student_sees_the_correction_and_the_detail_as_tooltip(app):
    window = _window()
    panel = window.missions
    panel.start()
    window.panel.side.estop.click()
    for key in ("key_3", "key_1", "switch_4"):
        window.panel.side.switches[key].setChecked(True)
    panel.finish()
    items = [panel.result_list.item(i) for i in range(panel.result_list.count())]
    text = "• La clé n° 1 se tourne avant la clé n° 3 (procédure du Fab Lab)."
    item = next(i for i in items if i.text() == text)
    assert "set_switch key_3 on" in item.toolTip()
    assert "Mission corrigée" in window.statusBar().currentMessage()


def test_mission_list_is_locked_during_a_mission_and_restart_is_clean(app):
    window = _window()
    panel = window.missions
    panel.start()
    assert not panel.mission_box.isEnabled()
    window.panel.side.estop.click()
    panel.finish()
    assert panel.mission_box.isEnabled()
    panel.start()  # start again
    assert window.machine.actions == []
    assert panel.result_list.count() == 0
    assert panel.finish_button.isEnabled()


def test_fast_clock_is_kept_when_a_mission_starts(app):
    window = _window()
    window.actions_by_name["fast"].setChecked(True)
    window.missions.start()
    assert window.machine.clock_speed == 10.0


def test_starting_a_mission_during_a_cut_stops_everything(app):
    window = _window()
    for key in ("reset", "enter"):
        window.panel.press(key)
    job = Job(name="trait")
    for x in range(10, 400, 5):  # short segments: the cut line is drawn quickly
        job.add_segment(0, Segment(x, 10, x + 5, 10, laser_on=True))
    job.layer(0).speed = 20
    window.show_job(job)
    window.panel.press("start_pause")
    window.clock.advance(1.0)
    window.refresh()
    assert window.bed.trace_items
    window.missions.start()
    assert window.machine.activity is None
    assert not window.bed.trace_items


def test_job_opened_while_the_machine_is_off_counts_as_a_refusal(app):
    """Assumed: a refusal costs the "no refusal" points."""
    window = _window()
    window.missions.start()
    window.show_job(Job(name="trop tôt"))
    score = evaluate(POWER_ON, window.machine)
    no_refusal = next(c for c in score.checks if c.expected.id == "no_refusal")
    assert not no_refusal.ok


def test_mission_that_cannot_start_says_why(app, tmp_path):
    from simbrm.ui.missions import MissionPanel

    item = (
        "  - {id: a, kind: attribute, name: switches.key_9, value: true, points: 1, correction: c}"
    )
    path = tmp_path / "m.yaml"
    path.write_text(
        "id: t\ntitle: t\nsource: s\ninstructions: i\nexpected:\n" + item + "\n",
        encoding="utf-8",
    )
    panel = MissionPanel(Machine(BRM), [load_mission(path)], lambda mission: None)
    panel.start()
    assert panel.instructions.text().startswith("Mission impossible à commencer")
    assert not panel.finish_button.isEnabled()
