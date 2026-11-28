"""Tests of the real BRM settings, low/high extraction outlet, 135 W air."""

import pytest

from helpers import BRM, MATERIALS
from simbrm.checks.rules import RULES, run_checks
from simbrm.core.job import CutMode, Job, Layer, Segment
from simbrm.core.machine import Machine, MachineState
from simbrm.sim.material_model import EngraveOutcome, Outcome, fill_outcome, load_materials, outcome


def test_tower_bridge_setting_cuts_coated_mdf_cleanly():
    """Tower Bridge spec sheet: coated MDF 3 mm, 20 mm/s, 60 % → cuts through without burning."""
    assert outcome(MATERIALS["mdf_3"], BRM.laser_power_w, 60, 20) is Outcome.THROUGH


def test_brm_15_years_settings_on_the_abs_plate():
    """BRM 15 years spec sheet: engraving 600 mm/s, 20 %, interval 0.04 → engraved; outline
    at 20 mm/s, 85 % → cut without burning."""
    abs_plate = MATERIALS["abs_engraving"]
    layer = Layer(0, mode=CutMode.FILL, speed=600, power_max=20)
    assert fill_outcome(abs_plate, BRM, layer, 0.04, focus=True) is EngraveOutcome.ENGRAVED
    assert outcome(abs_plate, BRM.laser_power_w, 85, 20) is Outcome.THROUGH
    assert abs_plate.label == "plaque de gravure ABS, épaisseur supposée 1,5 mm"


def test_wood_4_mm_engraving_setting():
    wood = MATERIALS["wood_4"]
    layer = Layer(0, mode=CutMode.FILL, speed=500, power_max=15)
    assert fill_outcome(wood, BRM, layer, 0.1, focus=True) is EngraveOutcome.ENGRAVED


def test_engraving_test_entries_are_checked(tmp_path):
    from simbrm.core.profile import ProfileError
    from simbrm.sim.material_model import MATERIALS_FILE

    text = MATERIALS_FILE.read_text(encoding="utf-8")
    bad = text.replace("interval_mm: 0.04, engraved: true", "interval_mm: 0.04, through: true")
    path = tmp_path / "m.yaml"
    path.write_text(bad, encoding="utf-8")
    with pytest.raises(ProfileError, match="essai de gravure"):
        load_materials(path)


def _machine_with(mode: CutMode) -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    job = Job(name="t")
    job.add_segment(0, Segment(10, 10, 20, 10, True))
    job.layer(0).mode = mode
    machine.job = job
    return machine


def _outlet_messages(machine):
    rule = next(r for r in RULES if r.id == "extraction_outlet")
    return [f.message for f in run_checks(machine, (rule,))]


def test_extraction_outlet_follows_the_job():
    """Installation manual: low outlet for cutting, high outlet for engraving."""
    cut = _machine_with(CutMode.LINE)
    assert _outlet_messages(cut) == []  # at the start: low outlet, cutting
    cut.set_peripheral("extraction_high", True)
    assert "ouvrir la sortie basse" in _outlet_messages(cut)[0]
    engraving = _machine_with(CutMode.FILL)
    assert "ouvrir la sortie haute" in _outlet_messages(engraving)[0]
    engraving.set_peripheral("extraction_high", True)
    assert _outlet_messages(engraving) == []


def test_mixed_job_says_nothing_about_the_outlet():
    machine = _machine_with(CutMode.LINE)
    machine.job.add_segment(1, Segment(10, 20, 20, 20, True))
    machine.job.layer(1).mode = CutMode.FILL
    assert _outlet_messages(machine) == []
    assert machine.state is MachineState.NOT_HOMED


def test_peripheral_tooltips_give_the_real_figures(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    boxes = window.panel.peripherals.boxes
    assert "135 W" in boxes["air"].toolTip()
    assert "sortie haute" in boxes["extraction_high"].toolTip()
    assert not boxes["extraction_high"].isChecked()
    window.close()


def test_engraved_without_interval_is_refused(tmp_path):
    from simbrm.core.profile import ProfileError
    from simbrm.sim.material_model import MATERIALS_FILE

    text = MATERIALS_FILE.read_text(encoding="utf-8")
    tower = "source: \"fiche de réglages du projet BRM (non fournie), Tower"
    bad = text.replace(f"through: true, burnt: false, {tower}",
                       f"through: true, engraved: true, {tower}")
    path = tmp_path / "m.yaml"
    path.write_text(bad, encoding="utf-8")
    with pytest.raises(ProfileError, match="« engraved » demande « interval_mm »"):
        load_materials(path)


def test_mission_4_tells_to_open_the_high_outlet():
    from simbrm.missions.mission import machine_missions

    mission = next(m for m in machine_missions("brm_pro_1300") if m.id == "square_engraving")
    assert "aspiration haute (gravure)" in mission.instructions
    assert "sortie haute" in mission.exam_instructions
