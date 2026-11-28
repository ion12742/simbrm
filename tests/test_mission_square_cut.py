"""Tests of mission 3: cut a square out of 3.5 mm plywood."""

import pytest

from helpers import BRM, PANEL
from simbrm.core.machine import Machine, MachineState
from simbrm.missions.mission import MissionError, evaluate, load_mission, machine_missions, prepare

MISSIONS = machine_missions("brm_pro_1300")
SQUARE_CUT = MISSIONS[2]


def _started() -> Machine:
    machine = Machine(BRM)
    prepare(SQUARE_CUT, machine)
    return machine


def _wait(machine: Machine) -> None:
    while machine.state in (MachineState.RUNNING, MachineState.FRAMING):
        machine.tick(0.5)


def _cut(machine: Machine, speed: float | None = None, power: float | None = None) -> None:
    """Set the layer (like "Layer set"), autofocus, Frame, Start, through to the end."""
    layer = machine.job.layer(0)
    if speed is not None:
        layer.speed = speed
    if power is not None:
        layer.power_max = power
    if not machine.focus_done:
        x, y = machine.head
        machine.jog(120 - x, 120 - y)  # head over the sheet (corner at (90, 90))
        machine.jog_z(-2.0)
        machine.press_focus()
        machine.press_enter()
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)


def _missed(machine: Machine) -> list[str]:
    return [c.expected.id for c in evaluate(SQUARE_CUT, machine).checks if not c.ok]


def test_mission_3_starts_with_the_failed_real_test():
    assert [m.id for m in MISSIONS][:3] == ["power_on", "focus_frame", "square_cut"]
    assert SQUARE_CUT.total == 15
    machine = _started()
    layer = machine.job.layer(0)
    assert (layer.speed, layer.power_max) == (60.0, 85.0)
    assert layer.power_min == pytest.approx(60.0, abs=0.01)  # the file's value, unchanged
    assert machine.finished_run is None


def test_right_settings_get_every_point():
    machine = _started()
    _cut(machine, speed=40, power=95)  # 3.56 J/mm: cuts through (test on the real BRM)
    score = evaluate(SQUARE_CUT, machine)
    assert (score.points, score.total) == (15, 15)


def test_starting_settings_do_not_cut_through():
    machine = _started()
    _cut(machine)
    assert _missed(machine) == ["cut_through"]
    check = evaluate(SQUARE_CUT, machine).checks[0]
    assert check.detail == "pas traversé : 60 mm/s, 85 %"


def test_too_much_energy_burns_the_edges():
    machine = _started()
    _cut(machine, speed=10, power=60)  # 9 J/mm: burnt edges
    assert _missed(machine) == ["cut_through"]
    assert evaluate(SQUARE_CUT, machine).checks[0].detail.startswith("traversé, bords brûlés")


def test_the_last_finished_cut_counts():
    machine = _started()
    _cut(machine)  # first try: does not cut through
    _cut(machine, speed=40, power=95)  # second try: cuts through
    assert _missed(machine) == []


def test_settings_changed_after_the_cut_do_not_count():
    machine = _started()
    _cut(machine)
    machine.job.layer(0).speed = 40  # changed afterwards, without cutting again
    machine.job.layer(0).power_max = 95
    assert "cut_through" in _missed(machine)


def test_stopped_cut_is_not_evaluated():
    machine = _started()
    _cut(machine)  # finished try, not through
    machine.job.layer(0).speed = 40
    machine.job.layer(0).power_max = 95
    machine.frame()
    _wait(machine)
    machine.start()
    machine.tick(0.5)
    machine.stop()  # the right setting did not go through to the end
    assert "cut_through" in _missed(machine)


def test_changing_power_min_loses_its_points():
    machine = _started()
    machine.job.layer(0).power_min = 20
    _cut(machine, speed=40, power=95)
    assert _missed(machine) == ["power_min_unchanged"]


def test_cut_without_autofocus_does_not_go_through():
    machine = _started()
    machine.job.layer(0).speed = 40
    machine.job.layer(0).power_max = 95
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)
    missed = _missed(machine)
    assert missed == ["cut_through", "never_without_autofocus"]
    assert evaluate(SQUARE_CUT, machine).checks[0].detail.endswith("sans autofocus")


def test_nothing_cut_gets_nothing_for_the_result():
    machine = _started()
    check = evaluate(SQUARE_CUT, machine).checks[0]
    assert not check.ok and check.detail == "aucune découpe allée jusqu'au bout"


# --- Format: "material" and "settings" at start, layer kinds -----------------------------------

HEAD = """id: t
title: t
source: s
instructions: i
"""


def _file(tmp_path, start: str, expected: str):
    path = tmp_path / "m.yaml"
    path.write_text(HEAD + start + "\nexpected:\n" + expected + "\n", encoding="utf-8")
    return path


OUTCOME = "  - {id: a, kind: layer_outcome, layer: 0, value: THROUGH, points: 1, correction: c}"
REFUSAL = "  - {id: a, kind: no_refusal, points: 1, correction: c}"


@pytest.mark.parametrize(
    ("start", "expected", "message"),
    [
        ("start: {power: on, job: square_50mm.rd}", OUTCOME, "demande « material »"),
        ("start: {power: on, material: bois}", REFUSAL, "matériau « bois » inconnu"),
        ("start: {power: on, settings: {0: {speed: 10}}}", REFUSAL, "« settings » demande"),
        (
            "start: {power: on, job: square_50mm.rd, settings: {0: {speed: 0}}}",
            REFUSAL,
            "vitesse doit être positive",
        ),
        (
            "start: {power: on, job: square_50mm.rd, settings: {0: {power_max: 120}}}",
            REFUSAL,
            "entre 0 et 100",
        ),
        (
            "start: {power: on, job: square_50mm.rd, settings: {0: {passes: 2}}}",
            REFUSAL,
            "inconnue",
        ),
        (
            "start: {power: on, job: square_50mm.rd, material: plywood_3_5}",
            OUTCOME.replace("THROUGH", "MELTED"),
            "résultat « MELTED »",
        ),
        (
            "start: {power: on}",
            "  - {id: a, kind: layer_setting, layer: 0, name: speed, points: 1, correction: c}",
            "« min » ou « max »",
        ),
        (
            "start: {power: on}",
            "  - {id: a, kind: layer_setting, layer: 0, name: focus, min: 1, points: 1, "
            "correction: c}",
            "réglage « focus »",
        ),
        (
            "start: {power: on}",
            "  - {id: a, kind: layer_setting, name: speed, min: 1, points: 1, correction: c}",
            "« layer »",
        ),
    ],
)
def test_badly_written_layer_mission_is_refused(tmp_path, start, expected, message):
    with pytest.raises(MissionError, match=message):
        load_mission(_file(tmp_path, start, expected))


def test_settings_for_a_missing_layer_are_refused_by_prepare(tmp_path):
    path = _file(
        tmp_path, "start: {power: on, job: square_50mm.rd, settings: {5: {speed: 10}}}", REFUSAL
    )
    with pytest.raises(MissionError, match="calque 5 absent"):
        prepare(load_mission(path), Machine(BRM))


# --- In the window ------------------------------------------------------------------------------


def test_mission_puts_the_material_on_the_plate(app):
    from simbrm.sim.material_model import load_materials
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials(), MISSIONS)
    window.missions.mission_box.setCurrentIndex(2)
    window.missions.start()
    assert window.results.material_box.currentData() == "plywood_3_5"
    assert window.machine.job.layer(0).speed == 60.0


# --- Further cases ------------------------------------------------------------------------------


def _window():
    from simbrm.sim.material_model import load_materials
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials(), MISSIONS)
    window.missions.mission_box.setCurrentIndex(2)
    window.missions.start()
    return window


def _results(window) -> list[str]:
    box = window.results.result_list
    return [box.item(i).text() for i in range(box.count())]


def _play_with_the_keys(window) -> None:
    """The student's path: Layer set on the panel (40 mm/s, 95 %), Esc, Z−, Focus, Enter,
    Frame, Start/Pause."""
    keys = ["enter", "enter", "cl", "d4", "d0", "z_plus", "cl", "d9", "d5", "enter", "esc"]
    for key in keys:
        window.panel.press(key)
    window.machine.jog(120, 120)  # head over the sheet (corner at (90, 90))
    for key in ["z_minus", "focus", "enter", "frame"]:
        window.panel.press(key)
    while window.machine.state is MachineState.FRAMING:
        window.clock.advance(0.5)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    window.refresh()


def test_mission_played_with_the_panel_keys(app):
    window = _window()
    _play_with_the_keys(window)
    assert window.machine.job.layer(0).speed == 40.0
    assert "calque 0 : 40 mm/s, 95 % → traversé" in _results(window)
    score = window.missions.finish()
    assert (score.points, score.total) == (15, 15)


def test_panel_and_mission_agree_after_moving_the_bed(app):
    """Z− after the cut: what was cut does not change, neither on the panel nor in the mission."""
    window = _window()
    _play_with_the_keys(window)
    window.panel.press("z_minus")
    window.refresh()
    assert "calque 0 : 40 mm/s, 95 % → traversé" in _results(window)
    assert not any("Autofocus non fait" in line for line in _results(window))
    assert window.missions.finish().points == 15


def test_material_is_locked_during_the_mission(app):
    window = _window()
    window.refresh()
    assert not window.results.material_box.isEnabled()
    window.missions.finish()
    assert window.results.material_box.isEnabled()


def test_corrections_without_any_cut_say_so(app):
    window = _window()
    score = window.missions.finish()
    assert score.points == 0
    texts = [
        window.missions.result_list.item(i).text()
        for i in range(window.missions.result_list.count())
    ]
    assert texts[1] == "• Aucune découpe allée jusqu'au bout."
    assert texts[2] == "• Aucune découpe allée jusqu'au bout."  # Power Min: not "changed"


def test_failed_cut_correction_shows_the_settings_used(app):
    window = _window()
    window.machine.jog(120, 120)  # head over the sheet (corner at (90, 90))
    for key in ("z_minus", "focus", "enter", "frame"):
        window.panel.press(key)
    while window.machine.state is MachineState.FRAMING:
        window.clock.advance(0.5)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    window.missions.finish()
    text = window.missions.result_list.item(1).text()
    assert text.endswith("(pas traversé : 60 mm/s, 85 %)")


def test_power_min_read_from_a_file_is_accepted():
    machine = _started()
    machine.job.layer(0).power_min = 60.001  # like a .rd sent by LightBurn
    _cut(machine, speed=40, power=95)
    assert _missed(machine) == []


def test_fill_layer_never_counts_as_cut_through():
    from simbrm.core.job import CutMode

    machine = _started()
    machine.job.layer(0).mode = CutMode.FILL
    _cut(machine, speed=40, power=95)
    check = evaluate(SQUARE_CUT, machine).checks[0]
    assert not check.ok and check.detail == "calque gravé (Fill), pas découpé"


def test_never_gives_nothing_when_no_cut_was_started():
    machine = _started()
    never = next(c for c in evaluate(SQUARE_CUT, machine).checks if c.expected.kind == "never")
    assert not never.ok and "jamais fait" in never.detail


def test_settings_text_shows_passes():
    from simbrm.core.job import Layer
    from simbrm.sim.material_model import settings_text

    assert settings_text(Layer(0, speed=40, power_max=95.4)) == "40 mm/s, 95 %"
    assert settings_text(Layer(0, speed=40, power_max=95, passes=2)) == (
        "40 mm/s, 95 %, × 2 passages"
    )


def test_after_is_only_for_never(tmp_path):
    item = "  - {id: a, kind: no_refusal, after: start, points: 1, correction: c}"
    with pytest.raises(MissionError, match="« after »"):
        load_mission(_file(tmp_path, "start: {power: on}", item))
