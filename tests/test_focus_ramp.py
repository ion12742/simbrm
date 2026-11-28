"""Tests of the focus ramp."""

from dataclasses import replace

import pytest

from helpers import BRM, MATERIALS, PANEL, PLYWOOD
from simbrm.calibration.focus_ramp import (
    DEFAULT_SPOT_MM,
    RAYLEIGH_MM,
    UNFOCUSED_SHIFT_MM,
    RampError,
    RampSpec,
    build_ramp_job,
    check,
    line_width,
    read_ramp,
)
from simbrm.core.machine import MachineState


def _thinnest(reading) -> float:
    return reading.positions[reading.widths.index(min(reading.widths))]


def test_ramp_is_one_straight_line():
    job = build_ramp_job(RampSpec(length_mm=100, origin=(100, 450)))
    (line,) = job.segments(laser_on=True)
    assert (line.x0, line.y0, line.x1, line.y1) == (100, 450, 200, 450)
    layer = job.layer(0)
    assert (layer.speed, layer.power_max) == (100.0, 20.0)


def test_height_is_measured_from_the_middle_and_higher_at_the_end():
    spec = RampSpec(length_mm=100, rise_mm=10)
    assert (spec.height(0), spec.height(50), spec.height(100)) == (-5.0, 0.0, 5.0)


def test_line_width_follows_a_gaussian_beam():
    assert line_width(0.0, 0.2) == pytest.approx(0.2)
    assert line_width(RAYLEIGH_MM, 0.2) == pytest.approx(0.2 * 2**0.5)
    assert line_width(-2.0, 0.2) == line_width(2.0, 0.2)


def test_with_autofocus_the_thinnest_line_is_in_the_middle():
    reading = read_ramp(RampSpec(), PLYWOOD, focus=True)
    assert _thinnest(reading) == 50.0
    assert reading.focus_offset_mm == 0.0
    assert reading.widths[0] == reading.widths[-1] > min(reading.widths)
    answer = reading.check_answer(0.0)
    assert answer.startswith("Juste") and "mise au point est bonne" in answer


def test_without_autofocus_the_thinnest_line_moves_up_and_says_why():
    reading = read_ramp(RampSpec(), PLYWOOD, focus=False)
    assert RampSpec().height(_thinnest(reading)) == pytest.approx(UNFOCUSED_SHIFT_MM)
    assert reading.check_answer(0.0).startswith("Pas tout à fait")
    answer = reading.check_answer(3.0)
    assert answer.startswith("Juste")
    assert "3,0 mm au-dessus de la surface (le lit devrait monter de 3,0 mm)" in answer
    assert "autofocus pas fait au lancement" in answer


def test_widths_are_read_to_the_twentieth_of_a_millimetre():
    reading = read_ramp(RampSpec(), PLYWOOD, focus=True)
    assert all(round(w / 0.05, 6).is_integer() for w in reading.widths)


def test_table_gives_positions_and_widths_but_not_heights():
    table = read_ramp(RampSpec(), PLYWOOD, focus=True).table()
    assert table.startswith("Cale de 10,0 mm sous la fin de la ligne (côté X+).")
    assert "Position (mm)   Largeur du trait (mm)" in table
    assert "h = (position / longueur − ½) × cale" in table
    assert "hauteur de la plaque (mm)" not in table  # the learner computes the height


def test_focus_off_the_ramp_asks_for_a_higher_block():
    reading = read_ramp(RampSpec(length_mm=100, rise_mm=2), PLYWOOD, focus=False)
    assert reading.out_of_ramp
    answer = reading.check_answer(1.0)
    assert "hors de la rampe" in answer and not answer.startswith("Juste")


def test_tolerance_follows_the_height_step():
    reading = read_ramp(RampSpec(length_mm=100, rise_mm=10), PLYWOOD, focus=False)
    assert reading.check_answer(2.5).startswith("Juste")  # half of the 1 mm step: 0.5
    assert reading.check_answer(2.4).startswith("Pas tout à fait")


def test_material_without_kerf_uses_the_default_spot():
    reading = read_ramp(RampSpec(), replace(PLYWOOD, kerf=None), focus=True)
    assert min(reading.widths) == DEFAULT_SPOT_MM


def test_length_that_is_not_a_multiple_of_ten():
    reading = read_ramp(RampSpec(length_mm=95, rise_mm=9), PLYWOOD, focus=True)
    assert reading.positions[-1] == 90.0 and len(reading.positions) == 10


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (RampSpec(length_mm=10), "de 20 à 500"),
        (RampSpec(rise_mm=0), "de 1 à 30"),
        (RampSpec(length_mm=20, rise_mm=30), "pente trop forte"),
        (RampSpec(power=0), "puissance"),
    ],
)
def test_impossible_ramp_is_refused(spec, message):
    with pytest.raises(RampError, match=message):
        check(spec)


def test_ramp_outside_the_area_is_refused():
    with pytest.raises(RampError, match="sort de la zone de travail"):
        check(RampSpec(origin=(1250, 0)), (1300.0, 900.0))


# --- In the window ------------------------------------------------------------------------------


def _window(journal=None):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, MATERIALS, None, journal)
    for key in ("reset", "enter"):
        window.panel.press(key)
    return window


def _choose(window, material_id: str = "plywood_3_5") -> None:
    box = window.results.material_box
    box.setCurrentIndex(box.findData(material_id))


def _engrave(window, focus: bool = True) -> None:
    keys = ["z_minus", "focus", "enter"] if focus else []
    for key in keys + ["start_pause"]:
        window.panel.press(key)
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(1.0)
    window.refresh()


def test_loupe_in_the_window(app):
    window = _window()
    assert {"focus_ramp", "ramp_read"} <= set(window.actions_by_name)
    assert window.read_focus_ramp().startswith("Charger d'abord la rampe")
    assert not window._loupe.verify_button.isEnabled()  # nothing to read
    assert window.make_focus_ramp(RampSpec()) == ""
    assert window.read_focus_ramp().startswith("Graver d'abord la rampe")
    _choose(window)
    _engrave(window)
    assert window.read_focus_ramp().startswith("Cale de 10,0 mm")
    assert window.statusBar().currentMessage() == "Loupe : trouvez le trait le plus fin."
    loupe = window._loupe
    loupe.answer.setValue(0.0)
    assert loupe.verify().startswith("Juste")
    loupe.answer.setValue(2.0)
    window.read_focus_ramp()
    assert window._loupe is loupe and loupe.answer.value() == 0.0  # a single window, reset


def test_material_after_the_engraving_or_sheet_changed_are_refused(app):
    window = _window()
    window.make_focus_ramp(RampSpec())
    _engrave(window)
    assert "AVANT de graver, puis regraver la rampe" in window.read_focus_ramp()
    window.make_focus_ramp(RampSpec())
    _choose(window)
    _engrave(window)
    _choose(window, "mdf_3")
    window.refresh()
    assert window.read_focus_ramp().startswith("La plaque a changé depuis la gravure")


def test_bed_moved_after_focus_reads_as_no_autofocus(app):
    window = _window()
    window.make_focus_ramp(RampSpec())
    _choose(window)
    for key in ("z_minus", "focus", "enter", "z_minus", "start_pause"):  # bed moved: focus lost
        window.panel.press(key)
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(1.0)
    window.refresh()
    window.read_focus_ramp()
    window._loupe.answer.setValue(3.0)
    assert "autofocus pas fait au lancement" in window._loupe.verify()


def test_line_that_cuts_through_gives_a_warning(app):
    window = _window()
    window.make_focus_ramp(RampSpec(speed=20, power=80))
    _choose(window)
    _engrave(window)
    assert "Attention : la ligne a traversé" in window.read_focus_ramp()


def test_ramp_goes_to_the_journal_as_a_reading_not_as_a_cut(app, tmp_path):
    from simbrm.storage.journal import Journal, journal_text

    journal = Journal(tmp_path / "j.sqlite")
    window = _window(journal)
    window.make_focus_ramp(RampSpec())
    _choose(window)
    _engrave(window, focus=False)
    window.read_focus_ramp()
    window.read_focus_ramp()
    assert journal.cuts() == []
    (row,) = journal.ramp_reads()
    # real offset at start: bed at the top (200 mm), 3.5 mm sheet, focal point at 195 mm
    assert row[1] == "plywood_3_5" and row[4] == 0 and row[5] == pytest.approx(-8.5)
    assert "cale de 10 mm, sans autofocus : écart de mise au point -8.5 mm" in (
        journal_text(journal)
    )
    window.close()
    journal.close()


def test_ramp_outside_the_area_is_refused_in_the_window(app):
    window = _window()
    assert "sort de la zone" in window.make_focus_ramp(RampSpec(origin=(1250, 0)))
    assert "rampe impossible" in window.statusBar().currentMessage()


def test_ramp_dialog_defaults_errors_and_ok(app):
    from simbrm.ui.calibration import RampDialog

    dialog = RampDialog((1300.0, 900.0))
    assert dialog.spec() == RampSpec()
    dialog.accept()
    assert dialog.result() == dialog.DialogCode.Accepted
    dialog = RampDialog((1300.0, 900.0))
    dialog.x.setValue(1250)
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialog.error.text().startswith("Rampe impossible : la ligne")
