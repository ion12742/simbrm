"""Tests of the kerf comb and of the kerf computation."""

from dataclasses import replace

import pytest

from helpers import BRM, MATERIALS, PANEL, PLYWOOD
from simbrm.calibration.kerf import (
    BURNT_KERF_FACTOR,
    KerfError,
    KerfSpec,
    build_kerf_job,
    check,
    kerf_from_measure,
    measure,
)
from simbrm.core.job import CutMode, Layer
from simbrm.core.machine import MachineState
from simbrm.sim.material_model import Outcome

GOOD = Layer(0, speed=40, power_max=95)


def test_kerf_formula():
    assert kerf_from_measure(100.0, 98.0, 10) == pytest.approx(0.2)
    with pytest.raises(KerfError):
        kerf_from_measure(100.0, 98.0, 0)


def test_comb_cuts_the_inner_lines_first_then_the_outline():
    spec = KerfSpec(pieces=10, piece_mm=10, height_mm=30, origin=(100, 300))
    job = build_kerf_job(spec)
    cuts = job.segments(laser_on=True)
    assert len(cuts) == 9 + 4
    inner, outline = cuts[:9], cuts[9:]
    assert [s.x0 for s in inner] == [110.0 + 10 * i for i in range(9)]
    # back and forth: the first line goes down, the next one goes up
    assert (inner[0].y0, inner[0].y1) == (300, 330)
    assert (inner[1].y0, inner[1].y1) == (330, 300)
    assert (outline[0].x0, outline[0].y0, outline[-1].x1, outline[-1].y1) == (100, 300, 100, 300)
    assert job.bounds() == (100.0, 300.0, 200.0, 330.0)
    assert job.cut_length == pytest.approx(2 * (100 + 30) + 9 * 30)
    layer = job.layer(0)
    assert (layer.speed, layer.power_max, layer.power_min) == (40.0, 95.0, 95.0)


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (KerfSpec(pieces=1), "de 2 à 50"),
        (KerfSpec(piece_mm=1), "au moins 2 mm"),
        (KerfSpec(height_mm=0), "longueur positive"),
        (KerfSpec(pieces=20, piece_mm=10), "course du pied à coulisse"),
        (KerfSpec(speed=0), "vitesse positive"),
        (KerfSpec(power=120), "puissance"),
    ],
)
def test_impossible_comb_is_refused(spec, message):
    with pytest.raises(KerfError, match=message):
        check(spec)


def test_comb_outside_the_area_is_refused():
    with pytest.raises(KerfError, match="sort de la zone de travail"):
        check(KerfSpec(origin=(1250, 0)), (1300.0, 900.0))
    with pytest.raises(KerfError, match="sort de la zone de travail"):
        check(KerfSpec(origin=(-1, 0)), (1300.0, 900.0))


def test_good_cut_gives_a_reading_and_the_answer_says_it_is_assumed():
    spec = KerfSpec()
    result = measure(spec, PLYWOOD, BRM, GOOD, focus=True)
    assert result.outcome is Outcome.THROUGH
    assert result.measured_mm == pytest.approx(100.0 - 10 * PLYWOOD.kerf)
    assert result.kerf_mm == pytest.approx(PLYWOOD.kerf)
    reading = result.reading(spec)
    assert "98,00 mm au pied à coulisse" in reading and "Calculez le kerf" in reading
    assert "Kerf =" not in reading  # the learner computes it
    answer = result.answer(spec)
    assert "Kerf = (100 − 98,00) / 10 = 0,200 mm" in answer and "supposée" in answer
    assert result.check_answer(spec, 0.2).startswith("Juste")
    assert result.check_answer(spec, 0.02).startswith("Pas tout à fait")


def test_caliper_resolution_shows_when_the_kerf_does_not_fall_exactly():
    spec = KerfSpec(pieces=3, piece_mm=10)
    material = replace(PLYWOOD, kerf=0.175)
    result = measure(spec, material, BRM, GOOD, focus=True)
    assert result.measured_mm == 29.48  # 30 − 0.525 read to 1/100
    assert result.kerf_mm == pytest.approx(0.52 / 3)


def test_burnt_edges_give_a_wider_kerf():
    result = measure(KerfSpec(), PLYWOOD, BRM, Layer(0, speed=10, power_max=100), focus=True)
    assert result.outcome is Outcome.BURNT
    assert result.kerf_mm == pytest.approx(PLYWOOD.kerf * BURNT_KERF_FACTOR)
    assert "Bords brûlés" in result.reading(KerfSpec())


@pytest.mark.parametrize(
    ("layer", "focus", "cause"),
    [
        (Layer(0, speed=60, power_max=85), True, "énergie trop faible"),
        (GOOD, False, "autofocus pas fait au lancement"),
        (Layer(0, speed=1, power_max=10), True, "puissance trop faible pour traverser"),
    ],
)
def test_strips_that_do_not_come_apart_say_why(layer, focus, cause):
    result = measure(KerfSpec(), PLYWOOD, BRM, layer, focus)
    assert result.measured_mm is None and result.kerf_mm is None
    text = result.reading(KerfSpec())
    assert text.startswith("Les bandes ne se détachent pas") and cause in text


def test_material_without_kerf_or_fill_layer_cannot_be_measured():
    with pytest.raises(KerfError, match="kerf inconnu"):
        measure(KerfSpec(), replace(PLYWOOD, kerf=None), BRM, GOOD, focus=True)
    fill = Layer(0, mode=CutMode.FILL, speed=40, power_max=95)
    with pytest.raises(KerfError, match="calque Fill"):
        measure(KerfSpec(), PLYWOOD, BRM, fill, focus=True)


def test_materials_file_gives_a_kerf_to_each_material():
    assert all(m.kerf is not None and 0 < m.kerf < 1 for m in MATERIALS.values())


# --- In the window ------------------------------------------------------------------------------


def _window(journal=None):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, MATERIALS, None, journal)
    for key in ("reset", "enter"):
        window.panel.press(key)
    return window


def _choose(window, material_id: str) -> None:
    box = window.results.material_box
    box.setCurrentIndex(box.findData(material_id))


def _cut(window) -> None:
    for key in ("z_minus", "focus", "enter", "start_pause"):
        window.panel.press(key)
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(1.0)
    window.refresh()


def test_caliper_in_the_window(app):
    window = _window()
    assert {"kerf_comb", "kerf_measure"} <= set(window.actions_by_name)
    assert window.measure_kerf_comb().startswith("Charger d'abord le peigne")
    assert window.make_kerf_comb(KerfSpec()) == ""
    assert window.measure_kerf_comb().startswith("Découper d'abord le peigne")
    _choose(window, "plywood_3_5")
    _cut(window)
    reading = window.measure_kerf_comb()
    assert "98,00 mm au pied à coulisse" in reading
    caliper = window._caliper
    caliper.answer.setValue(0.2)
    assert caliper.verify().startswith("Juste")
    window.measure_kerf_comb()
    assert window._caliper is caliper  # a single window


def test_material_chosen_after_the_cut_is_refused(app):
    window = _window()
    window.make_kerf_comb(KerfSpec())
    _cut(window)
    assert "AVANT de découper" in window.measure_kerf_comb()
    _choose(window, "plywood_3_5")  # new sheet: the cut is gone
    assert "AVANT de découper" in window.measure_kerf_comb()


def test_sheet_changed_after_the_cut_is_refused(app):
    window = _window()
    window.make_kerf_comb(KerfSpec())
    _choose(window, "plywood_3_5")
    _cut(window)
    _choose(window, "mdf_3")
    window.refresh()
    assert window.measure_kerf_comb().startswith("La plaque a changé")


def test_burnt_comb_in_the_window(app):
    window = _window()
    window.make_kerf_comb(KerfSpec(speed=10, power=100))
    _choose(window, "plywood_3_5")
    _cut(window)
    assert "97,00 mm au pied à coulisse" in window.measure_kerf_comb()


def test_another_comb_needs_cutting_again(app):
    window = _window()
    window.make_kerf_comb(KerfSpec())
    _choose(window, "plywood_3_5")
    _cut(window)
    window.make_kerf_comb(KerfSpec(pieces=5))  # new comb, not cut yet
    assert window.measure_kerf_comb().startswith("Découper d'abord le peigne")


def test_comb_outside_the_area_is_refused_in_the_window(app):
    window = _window()
    assert "sort de la zone" in window.make_kerf_comb(KerfSpec(origin=(1250, 0)))
    assert "peigne impossible" in window.statusBar().currentMessage()


def test_measure_is_recorded_once_in_the_journal(app, tmp_path):
    from simbrm.storage.journal import Journal, journal_text

    journal = Journal(tmp_path / "j.sqlite")
    window = _window(journal)
    window.make_kerf_comb(KerfSpec())
    _choose(window, "plywood_3_5")
    _cut(window)
    window.measure_kerf_comb()
    window.measure_kerf_comb()
    (row,) = journal.kerf_measures()
    assert (
        row[1] == "plywood_3_5" and row[8] == pytest.approx(98.0) and row[9] == pytest.approx(0.2)
    )
    assert "10 bandes de 10 mm, 40 mm/s, 95 % : 98.00 mm mesurés, kerf 0.200 mm" in (
        journal_text(journal)
    )
    window.close()
    journal.close()


def test_kerf_dialog_defaults_errors_and_ok(app):
    from simbrm.ui.calibration import KerfDialog

    dialog = KerfDialog((1300.0, 900.0))
    assert dialog.spec() == KerfSpec()
    dialog.accept()
    assert dialog.result() == dialog.DialogCode.Accepted
    dialog = KerfDialog((1300.0, 900.0))
    dialog.piece.setValue(30)  # 10 × 30 = 300 mm: too long for the caliper
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialog.error.text().startswith("Peigne impossible : bandes serrées de 300 mm")
