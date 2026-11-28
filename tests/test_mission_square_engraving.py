"""Tests of mission 4 and of the Fill engraving model."""

import pytest

from helpers import BRM, PLYWOOD
from simbrm.core.job import Layer
from simbrm.core.machine import Machine, MachineState
from simbrm.missions.mission import MissionError, evaluate, load_mission, machine_missions, prepare
from simbrm.sim.material_model import (
    EngraveOutcome,
    fill_outcome,
    load_materials,
    surface_energy,
)

SQUARE_ENGRAVING = next(m for m in machine_missions("brm_pro_1300") if m.id == "square_engraving")


def test_surface_energy_and_thresholds():
    light = Layer(3, speed=300, power_max=20)  # reference: 1 J/mm² at 0.1 mm
    assert surface_energy(BRM, light, 0.1) == pytest.approx(1.0)
    assert fill_outcome(PLYWOOD, BRM, light, 0.1, True) is EngraveOutcome.ENGRAVED
    assert fill_outcome(PLYWOOD, BRM, light, 0.5, True) is EngraveOutcome.LIGHT  # 0.2 J/mm²
    strong = Layer(3, speed=100, power_max=60)  # 9 J/mm²
    assert fill_outcome(PLYWOOD, BRM, strong, 0.1, True) is EngraveOutcome.BURNT
    assert fill_outcome(PLYWOOD, BRM, strong, 0.1, False) is EngraveOutcome.LIGHT  # out of focus
    assert fill_outcome(PLYWOOD, BRM, light, None, True) is None  # unknown interval


def _play(
    settings: tuple[float, float] | None, focus: bool = True, frame: bool = True,
    high_outlet: bool = True,
):
    machine = Machine(BRM)
    prepare(SQUARE_ENGRAVING, machine)
    # High outlet of the extraction for engraving.
    machine.set_peripheral("extraction_high", high_outlet)
    layer = machine.job.layer(3)
    if settings is not None:
        layer.speed, layer.power_max = settings
    machine.jog(110, 30)  # above the square, over the sheet
    if focus:
        machine.press_focus()
        machine.press_enter()
    if frame:
        machine.frame()
        while machine.state is MachineState.FRAMING:
            machine.tick(0.5)
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(1.0)
    return evaluate(SQUARE_ENGRAVING, machine)


def test_starting_settings_burn():
    check = _play(None).checks[0]
    assert not check.ok and check.detail.startswith("gravé, brûlé :")


def test_right_settings_get_every_point():
    score = _play((300, 20))
    assert (score.points, score.total) == (17, 17)
    assert score.checks[0].detail == "gravé : 300 mm/s, 20 %, intervalle 0.1 mm"


def test_without_autofocus_it_is_barely_marked():
    score = _play((300, 20), focus=False)
    assert not score.checks[0].ok and score.checks[0].detail.endswith("sans autofocus")


def test_fill_outcome_needs_a_material(tmp_path):
    path = tmp_path / "m.yaml"
    path.write_text(
        "id: m\ntitle: t\nsource: s\ninstructions: i\nstart: {}\n"
        "expected:\n  - {id: g, kind: fill_outcome, layer: 3, value: ENGRAVED, points: 1, "
        "correction: c}\n",
        encoding="utf-8",
    )
    with pytest.raises(MissionError, match="fill_outcome"):
        load_mission(path)


def test_unknown_engraving_result_is_refused(tmp_path):
    path = tmp_path / "m.yaml"
    path.write_text(
        "id: m\ntitle: t\nsource: s\ninstructions: i\nstart: {material: plywood_3_5}\n"
        "expected:\n  - {id: g, kind: fill_outcome, layer: 3, value: THROUGH, points: 1, "
        "correction: c}\n",
        encoding="utf-8",
    )
    with pytest.raises(MissionError, match="LIGHT"):
        load_mission(path)


# --- Further cases ------------------------------------------------------------------------------


def test_another_job_loaded_after_the_engraving_does_not_change_the_grade():
    """The interval is the one of the engraving done, kept when it started; grading does not
    touch the job loaded afterwards."""
    from simbrm.missions.mission import sample_job

    machine = Machine(BRM)
    prepare(SQUARE_ENGRAVING, machine)
    layer = machine.job.layer(3)
    layer.speed, layer.power_max = 300, 20
    machine.jog(110, 30)
    machine.press_focus()
    machine.press_enter()
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(1.0)
    machine.load_job(sample_job("square_50mm.rd"))
    before = [x.index for x in machine.job.layers]
    check = evaluate(SQUARE_ENGRAVING, machine).checks[0]
    assert check.ok and "intervalle 0.1 mm" in check.detail
    assert [x.index for x in machine.job.layers] == before  # no layer created


def test_why_there_is_no_result():
    from dataclasses import replace

    from simbrm.sim.material_model import fill_problem

    layer = Layer(3, speed=300, power_max=20)
    assert fill_problem(PLYWOOD, layer, 0.1) == ""
    assert fill_problem(PLYWOOD, layer, None).startswith("intervalle inconnu")
    assert fill_problem(PLYWOOD, layer, 0.0).startswith("intervalle inconnu")
    assert fill_problem(PLYWOOD, Layer(3, speed=0), 0.1).startswith("calque pas gravé")
    bare = replace(PLYWOOD, engrave_mark=None, engrave_burn=None)
    assert fill_problem(bare, layer, 0.1).startswith("seuils de gravure inconnus")
    assert fill_outcome(bare, BRM, layer, 0.1, True) is None


def test_passes_add_up_and_the_threshold_is_not_missed_by_rounding():
    two = Layer(3, speed=300, power_max=20, passes=2)
    assert surface_energy(BRM, two, 0.1) == pytest.approx(2.0)
    edge = Layer(3, speed=750, power_max=20)  # 0.39999… J/mm² without rounding
    assert fill_outcome(PLYWOOD, BRM, edge, 0.1, True) is EngraveOutcome.ENGRAVED


def test_line_layer_is_not_an_engraving():
    from simbrm.missions.mission import Expected, _check_fill

    machine = Machine(BRM)
    prepare(next(m for m in machine_missions("brm_pro_1300") if m.id == "square_cut"),
            machine)  # fmt: skip
    machine.jog(120, 120)
    machine.press_focus()
    machine.press_enter()
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(1.0)
    expected = Expected("g", "fill_outcome", 1, "c", value="ENGRAVED", layer=0)
    assert _check_fill(expected, machine, PLYWOOD).detail.startswith("calque découpé (Line)")


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ("engrave_mark_j_per_mm2: 0.4", "les deux seuils"),
        ("engrave_mark_j_per_mm2: 4\n    engrave_burn_j_per_mm2: 0.4", "doit dépasser"),
    ],
)
def test_badly_written_engraving_thresholds_are_refused(tmp_path, extra, message):
    from simbrm.core.profile import ProfileError

    path = tmp_path / "materials.yaml"
    path.write_text(
        "materials:\n  - id: x\n    name: x\n    thickness_mm: 3\n    through_j_per_mm: 1\n"
        f"    burn_j_per_mm: 2\n    min_power_percent: 10\n    {extra}\n",
        encoding="utf-8",
    )
    with pytest.raises(ProfileError, match=message):
        load_materials(path)


def test_mission_4_played_in_the_window(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    box = window.missions.mission_box
    box.setCurrentIndex(box.findData("square_engraving"))
    window.missions.start_button.click()
    keys = ["enter", "enter", "cl", "d3", "d0", "d0", "z_plus", "cl", "d2", "d0", "enter", "esc"]
    for key in keys:
        assert window.panel.press(key) == "", key
    window.panel.press("z_minus")
    window.panel.peripherals.boxes["extraction_high"].setChecked(True)  # high outlet
    window.machine.jog(110, 30)
    while window.machine.state is MachineState.JOGGING:
        window.clock.advance(0.5)
    for key in ("focus", "enter", "frame"):
        assert window.panel.press(key) == "", key
    while window.machine.state is MachineState.FRAMING:
        window.clock.advance(0.5)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(1.0)
    window.refresh()
    lines = [window.results.result_list.item(i).text()
             for i in range(window.results.result_list.count())]  # fmt: skip
    assert lines == ["calque 3 : Fill, intervalle 0.1 mm, 300 mm/s, 20 % → gravé"]
    window.missions.finish_button.click()
    assert window.missions.score.points == window.missions.score.total == 17
    window.clock.advance(window.machine.extraction_left + 1)
    window.close()


def test_low_outlet_loses_the_extraction_points():
    """The high outlet of the extraction is checked."""
    score = _play((300, 20), high_outlet=False)
    assert [c.expected.id for c in score.checks if not c.ok] == ["extraction_high"]


def test_outlet_ticked_after_the_engraving_does_not_count():
    """The extraction outlet is read at start: ticking it afterwards does not count."""
    machine = Machine(BRM)
    prepare(SQUARE_ENGRAVING, machine)
    layer = machine.job.layer(3)
    layer.speed, layer.power_max = 300, 20
    machine.jog(110, 30)
    machine.press_focus()
    machine.press_enter()
    machine.frame()
    while machine.state is MachineState.FRAMING:
        machine.tick(0.5)
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(1.0)
    machine.set_peripheral("extraction_high", True)  # after the engraving
    score = evaluate(SQUARE_ENGRAVING, machine)
    assert [c.expected.id for c in score.checks if not c.ok] == ["extraction_high"]
