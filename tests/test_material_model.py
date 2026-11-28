"""Tests of the material model v0."""

# BRM data licence: the MDF settings marked "bibliothèque BRM" (90 % and 100 %) come from the
# BRM material library for LightBurn (.clb), by BRM, under CC BY-NC 4.0
# (https://creativecommons.org/licenses/by-nc/4.0/); see the head of materials/materials.yaml.

import copy

import pytest
import yaml

from helpers import BRM, MATERIALS
from simbrm.core.profile import ProfileError
from simbrm.sim.material_model import (
    MATERIALS_FILE,
    Outcome,
    energy_per_mm,
    layer_outcome,
    load_materials,
    outcome,
)


def test_energy_per_mm_by_hand():
    """150 W at 85 % and 60 mm/s: 150 × 0.85 / 60 = 2.125 J/mm."""
    assert energy_per_mm(150, 85, 60) == pytest.approx(2.125)
    assert energy_per_mm(150, 95, 40) == pytest.approx(3.5625)
    with pytest.raises(ValueError, match="vitesse"):
        energy_per_mm(150, 50, 0)


def test_brm_tube_is_150_w():
    assert BRM.laser_power_w == 150


@pytest.mark.parametrize(
    ("material_id", "test_index"),
    [(m.id, i) for m in MATERIALS.values() for i in range(len(m.tests))],
)
def test_every_recorded_test_is_found_again(material_id, test_index):
    """Every measurement (tests on the real BRM, BRM library, BRM sheets) is found again by
    the model: cut (through, burnt edges) or Fill engraving (engraved)."""
    from simbrm.core.job import CutMode, Layer
    from simbrm.sim.material_model import EngraveOutcome, fill_outcome

    material = MATERIALS[material_id]
    test = material.tests[test_index]
    if test.interval is not None:
        layer = Layer(0, mode=CutMode.FILL, speed=test.speed, power_max=test.power_percent)
        result = fill_outcome(material, BRM, layer, test.interval, focus=True)
        assert (result is EngraveOutcome.ENGRAVED) is test.engraved, test.source
        return
    result = outcome(material, BRM.laser_power_w, test.power_percent, test.speed)
    assert (result is not Outcome.NOT_THROUGH) is test.through, test.source
    if test.burnt is not None:
        assert (result is Outcome.BURNT) is test.burnt, test.source


def test_measured_plywood_tests():
    """3.5 mm plywood: 60 mm/s at 85 % does not cut through; 40 mm/s at 95 % does."""
    plywood = MATERIALS["plywood_3_5"]
    assert outcome(plywood, 150, 85, 60) is Outcome.NOT_THROUGH
    assert outcome(plywood, 150, 95, 40) is Outcome.THROUGH
    assert plywood.label == "contreplaqué 3,5 mm"


def test_too_much_energy_burns():
    plywood = MATERIALS["plywood_3_5"]
    assert outcome(plywood, 150, 100, 5) is Outcome.BURNT  # 30 J/mm


def test_every_material_cites_sources():
    for material in MATERIALS.values():
        assert material.tests, material.id
        assert all(test.source for test in material.tests)


def _broken(tmp_path, change):
    data = yaml.safe_load(MATERIALS_FILE.read_text(encoding="utf-8"))
    data = copy.deepcopy(data)
    change(data)
    path = tmp_path / "materials.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["materials"][0].update(burn_j_per_mm=1.0), "doit dépasser"),
        (lambda d: d["materials"][0].update(through_j_per_mm=0), "nombre > 0"),
        (lambda d: d["materials"][0].update(colour="bleu"), "inconnu"),
        (lambda d: d["materials"][1].update(id="plywood_3_5"), "deux fois"),
        (lambda d: d["materials"][0]["tests"][0].pop("source"), "source"),
        (lambda d: d["materials"][0]["tests"][0].update(through="oui"), "true ou false"),
        (lambda d: d.update(materials={}), "liste"),
        (lambda d: d.update(materials=[]), "vide"),
        (lambda d: d["materials"][0].update(burn_j_per_mm=float("inf")), "nombre > 0"),
        (lambda d: d["materials"][0]["tests"][0].update(power_percent=250), "au plus 100"),
        (lambda d: d["materials"][0].update(tests={}), "liste d'essais"),
    ],
)
def test_invalid_materials_file(tmp_path, change, message):
    with pytest.raises(ProfileError, match=message):
        load_materials(_broken(tmp_path, change))


def test_thresholds_are_inclusive():
    """Exactly the "through" threshold: through; exactly the "burn" one: burnt."""
    plywood = MATERIALS["plywood_3_5"]
    assert outcome(plywood, 150, 100, 150 / plywood.through_energy) is Outcome.THROUGH
    assert outcome(plywood, 150, 100, 150 / plywood.burn_energy) is Outcome.BURNT
    assert Outcome.BURNT.value == "traversé, bords brûlés"


def test_layer_outcome_uses_speed_power_max_and_the_tube():
    from simbrm.core.job import Layer

    plywood = MATERIALS["plywood_3_5"]
    layer = Layer(0, speed=40, power_min=10, power_max=95)
    assert layer_outcome(plywood, BRM, layer) is Outcome.THROUGH
    layer.speed = 60
    layer.power_max = 85
    assert layer_outcome(plywood, BRM, layer) is Outcome.NOT_THROUGH


def test_mdf_library_range_90_to_100_percent():
    mdf = MATERIALS["mdf_3"]
    # 90 and 100 %: BRM library; 60 %: Tower Bridge sheet.
    assert [t.power_percent for t in mdf.tests] == [90, 100, 60]


# --- Passes and minimum power (assumed) ---------------------------------------------------------


def test_passes_add_their_energy():
    """Two passes at 60 mm/s and 85 %: 2 × 2.125 = 4.25 J/mm → through (assumed)."""
    plywood = MATERIALS["plywood_3_5"]
    assert outcome(plywood, 150, 85, 60, passes=1) is Outcome.NOT_THROUGH
    assert outcome(plywood, 150, 85, 60, passes=2) is Outcome.THROUGH


def test_below_the_minimum_power_never_cuts_through():
    """10 mm/s at 10 %: 1.5 J/mm × 2 passes = 3 J/mm, but 10 % < 15 % → not through."""
    plywood = MATERIALS["plywood_3_5"]
    assert plywood.min_power == 15
    assert outcome(plywood, 150, 10, 10, passes=2) is Outcome.NOT_THROUGH
    assert outcome(plywood, 150, 20, 10) is Outcome.THROUGH  # 3 J/mm, 20 % ≥ 15 %


def test_layer_passes_are_used():
    from simbrm.core.job import Layer

    layer = Layer(0, speed=60, power_max=85, passes=2)
    assert layer_outcome(MATERIALS["plywood_3_5"], BRM, layer) is Outcome.THROUGH


def test_min_power_out_of_range_is_refused(tmp_path):
    path = _broken(tmp_path, lambda d: d["materials"][0].update(min_power_percent=150))
    with pytest.raises(ProfileError, match="min_power_percent"):
        load_materials(path)


def test_below_the_minimum_power_never_burns_through_either():
    """10 % at 2 mm/s (7.5 J/mm) is neither through nor "burnt" through."""
    plywood = MATERIALS["plywood_3_5"]
    assert outcome(plywood, 150, 10, 2) is Outcome.NOT_THROUGH
    assert outcome(plywood, 150, 14, 3) is Outcome.NOT_THROUGH
    assert outcome(plywood, 150, 10, 10, passes=5) is Outcome.NOT_THROUGH
