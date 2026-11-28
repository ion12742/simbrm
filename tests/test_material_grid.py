"""Tests of the material test grid."""

import pytest

from helpers import BRM, PANEL, PLYWOOD
from simbrm.calibration.material_grid import (
    GridError,
    GridSpec,
    build_grid_job,
    check,
    grid_labels,
    grid_size,
    spread,
)
from simbrm.core.machine import Machine, MachineState
from simbrm.sim.material_model import Outcome, cut_outcome, load_materials


def test_values_are_spread_evenly():
    assert spread(10, 100, 5) == [10.0, 32.5, 55.0, 77.5, 100.0]
    assert spread(20, 100, 5) == [20.0, 40.0, 60.0, 80.0, 100.0]
    assert spread(40, 90, 1) == [40.0]


def test_one_layer_per_square_speed_in_columns_power_in_rows():
    spec = GridSpec()
    job = build_grid_job(spec)
    assert len(job.layers) == 25
    first, last = job.layer(0), job.layer(24)
    assert (first.speed, first.power_max, first.power_min) == (10.0, 20.0, 20.0)
    assert (last.speed, last.power_max) == (60.0, 100.0)  # 60 mm/s: recommended speed
    assert (job.layer(1).speed, job.layer(1).power_max) == (22.5, 20.0)  # next column
    assert (job.layer(5).speed, job.layer(5).power_max) == (10.0, 40.0)  # next row
    assert grid_size(spec) == (62.0, 62.0)


def test_each_square_is_closed_and_in_its_place():
    spec = GridSpec(cell_mm=10, gap_mm=3, origin=(100, 100))
    job = build_grid_job(spec)
    square = job.layer(6).segments(laser_on=True)  # column 1, row 1
    assert len(square) == 4 and sum(s.length for s in square) == pytest.approx(40.0)
    assert (square[0].x0, square[0].y0) == (113.0, 113.0)
    assert (square[-1].x1, square[-1].y1) == (113.0, 113.0)
    assert job.bounds() == (100.0, 100.0, 162.0, 162.0)
    assert job.cut_length == pytest.approx(25 * 40.0)


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (GridSpec(speed_count=11), "de 1 à 10"),
        (GridSpec(power_count=0), "de 1 à 10"),
        (GridSpec(speed_min=50, speed_max=10), "vitesses"),
        (GridSpec(power_max=120), "puissances"),
        (GridSpec(cell_mm=0), "taille"),
        (GridSpec(speed_min=10, speed_max=10, speed_count=5), "écart trop petit"),
        (GridSpec(power_min=1, power_max=1.5, power_count=10), "écart trop petit"),
    ],
)
def test_impossible_settings_are_refused(spec, message):
    with pytest.raises(GridError, match=message):
        check(spec)


def test_cut_grid_shows_the_three_outcomes_on_plywood():
    """With autofocus, on 3.5 mm plywood: not-through, through and burnt zones."""
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(build_grid_job(GridSpec()))
    machine.press_focus()
    machine.press_enter()
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(1.0)
    run = machine.finished_run
    outcomes = {
        layer.index: cut_outcome(PLYWOOD, BRM, layer, run.focus, run.air) for layer in run.layers
    }
    assert outcomes[4] is Outcome.NOT_THROUGH  # 60 mm/s, 20 %: 0.5 J/mm
    assert outcomes[20] is Outcome.BURNT  # 10 mm/s, 100 %: 15 J/mm
    assert outcomes[21] is Outcome.THROUGH  # 22.5 mm/s, 100 %: 6.7 J/mm
    assert set(outcomes.values()) == set(Outcome)


# --- In the window ------------------------------------------------------------------------------


def test_window_loads_the_grid_and_refuses_bad_settings(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials())
    assert window.make_material_grid(GridSpec(speed_count=3, power_count=2)) == ""
    assert len(window.machine.job.layers) == 6
    assert window.machine.job.name == "grille de test matériau"
    assert window.make_material_grid(GridSpec(speed_count=20)) != ""
    assert "grille impossible" in window.statusBar().currentMessage()
    assert len(window.machine.job.layers) == 6  # the old grid stays


def test_dialog_returns_the_typed_settings(app):
    from simbrm.ui.calibration import GridDialog

    dialog = GridDialog((1300.0, 900.0))
    dialog.speed_min.setValue(20)
    dialog.speed_count.setValue(4)
    dialog.power_max.setValue(90)
    dialog.x.setValue(200)
    spec = dialog.spec()
    assert (spec.speed_min, spec.speed_count, spec.power_max, spec.origin) == (
        20.0, 4, 90.0, (200.0, 100.0),
    )  # fmt: skip


# --- Further checks -----------------------------------------------------------------------------


def test_one_value_alone_is_allowed():
    check(GridSpec(speed_min=40, speed_max=40, speed_count=1))


def test_grid_leaving_the_work_area_is_refused():
    big = GridSpec(speed_count=10, cell_mm=100, gap_mm=50, origin=(0, 0))
    with pytest.raises(GridError, match="sort de la zone de travail 1300 × 900 mm"):
        check(big, (1300.0, 900.0))
    check(GridSpec(), (1300.0, 900.0))  # the default grid fits


def test_travel_moves_between_squares():
    job = build_grid_job(GridSpec())
    moves = job.segments(laser_on=False)
    assert len(moves) == 24
    assert (moves[0].x0, moves[0].y0, moves[0].x1, moves[0].y1) == (100.0, 100.0, 113.0, 100.0)
    assert (moves[4].x0, moves[4].y0, moves[4].x1, moves[4].y1) == (152.0, 100.0, 100.0, 113.0)


def test_labels_give_speeds_above_and_powers_left():
    labels = grid_labels(GridSpec())
    texts = [text for _, _, text in labels]
    assert texts[:6] == ["mm/s", "10", "22.5", "35", "47.5", "60"]
    assert texts[6:] == ["20 %", "40 %", "60 %", "80 %", "100 %"]
    assert all(y < 100 for _, y, _ in labels[:6])  # above the grid
    assert all(x < 100 for x, _, _ in labels[6:])  # on the left


def test_window_shows_the_labels_and_refuses_a_grid_outside(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials())
    window.make_material_grid(GridSpec())
    assert len(window.bed.label_items) == 11
    refusal = window.make_material_grid(GridSpec(speed_count=10, cell_mm=150, origin=(0, 0)))
    assert "sort de la zone" in refusal
    window.show_job(window.machine.job)  # new job: labels cleared
    assert window.bed.label_items == []


def test_dialog_defaults_and_errors_keep_it_open(app):
    from simbrm.ui.calibration import GridDialog

    dialog = GridDialog((1300.0, 900.0))
    assert dialog.spec() == GridSpec()
    dialog.speed_min.setValue(50)
    dialog.speed_max.setValue(20)
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialog.error.text().startswith("Grille impossible : vitesses")


def test_cancelled_dialog_loads_nothing(app, monkeypatch):
    from simbrm.ui.calibration import GridDialog
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials())
    monkeypatch.setattr(GridDialog, "exec", lambda self: GridDialog.DialogCode.Rejected)
    assert window.choose_material_grid() == ""
    assert window.machine.job is None


def test_many_fast_layers_give_a_single_speed_alert():
    from simbrm.checks.rules import run_checks

    machine = Machine(BRM)
    machine.power_on()
    machine.load_job(build_grid_job(GridSpec(speed_min=70, speed_max=100)))
    speed = [f.message for f in run_checks(machine) if "conseillés" in f.message]
    assert len(speed) == 1 and speed[0].startswith("calques 0, 1, 2")


def test_journal_shows_a_grid_as_one_block(tmp_path):
    from simbrm.storage.journal import Journal, journal_text

    journal = Journal(tmp_path / "j.sqlite")
    job = build_grid_job(GridSpec())
    outcomes = [cut_outcome(PLYWOOD, BRM, layer, True, True) for layer in job.layers]
    journal.record_cuts(job.name, "plywood_3_5", job.layers, True, outcomes)
    text = journal_text(journal)
    assert "grille de test matériau, contreplaqué 3,5 mm : 25 calques :" in text
    indented = [line for line in text.splitlines() if line.startswith("  ")]
    assert len(indented) == 4  # missions "(aucune)", one block, ramps and measurements "(aucune)"
    journal.close()


def test_panel_text_gives_layer_numbers_as_ranges():
    from simbrm.ui.panel import number_ranges

    assert number_ranges(list(range(25))) == "0–24"
    assert number_ranges([0, 1, 3, 4, 5, 9]) == "0, 1, 3–5, 9"
    assert number_ranges([2]) == "2"
