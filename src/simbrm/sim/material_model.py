"""Material model v0: does the cut go through, or does it burn?

Idea: what matters is the **energy deposited per millimetre** of line,
E (J/mm) = tube power (W) × percentage / speed (mm/s). Each material, for a given
thickness, has two thresholds (``materials/materials.yaml``):

- below ``through_j_per_mm``: the line does not go through;
- between the two: it goes through cleanly;
- from ``burn_j_per_mm``: it goes through, but the edges burn.

Assumed (v0): the result is computed **per layer**, with its speed and its Power Max
(``cut_outcome`` for settings, ``run_outcome`` for a started cut, ``sheet_outcome`` for
the sheet after several cuts). Assumed: Power Min is only used in corners where the head
slows down, the usual behaviour of Ruida controllers, not checked on the BRM; acceleration
is not taken into account. Also assumed:

- the energy of several passes adds up: E × number of passes of the layer. Limit: a
  LightBurn .rd file probably repeats the geometry instead of giving a number of passes
  (``Layer.passes`` is then 1); these repeated lines are counted by ``sheet_outcome``;
- each material has a **minimum power to go through** (``min_power_percent``): below it,
  never "through", whatever the speed (otherwise very slow and very weak settings would
  "go through").

The model will be calibrated on tests on the real BRM.
"""

from dataclasses import dataclass, replace
from enum import Enum
from math import isfinite
from pathlib import Path

from simbrm.core.job import Layer
from simbrm.core.profile import MachineProfile, ProfileError, read_yaml
from simbrm.texts import DEFAULT_LANGUAGE, N_, language, pick, tr

MATERIALS_FILE = Path(__file__).resolve().parent.parent / "materials" / "materials.yaml"

_MATERIAL_FIELDS = {
    "id", "name", "thickness_mm", "through_j_per_mm", "burn_j_per_mm", "min_power_percent",
    "tests", "kerf_mm", "engrave_mark_j_per_mm2", "engrave_burn_j_per_mm2",
}  # fmt: skip
# Cut test: "through" (and optional "burnt"); Fill engraving test: "interval_mm" and
# "engraved" (true: engraved, neither barely marked nor burnt).
_TEST_FIELDS = {
    "speed_mm_s", "power_percent", "through", "burnt", "interval_mm", "engraved", "source",
}  # fmt: skip


class Outcome(Enum):
    """Result of a line on the sheet; the value is the French label."""

    NOT_THROUGH = N_("pas traversé")
    THROUGH = N_("traversé")
    BURNT = N_("traversé, bords brûlés")  # too much energy: goes through, but burns


@dataclass(frozen=True)
class MaterialTest:
    """A real test or a reference value: speed, power, result, source.

    Cut: ``through`` (goes through or not), ``burnt`` (burnt edges, or None: not stated).
    Fill engraving: ``interval`` (mm) and ``engraved``; ``through`` is None.
    """

    speed: float  # mm/s
    power_percent: float
    through: bool | None
    source: str
    burnt: bool | None = None
    interval: float | None = None
    engraved: bool | None = None


@dataclass(frozen=True)
class Material:
    """A material of a given thickness and its energy thresholds (J/mm)."""

    id: str
    name: str
    thickness: float  # mm
    through_energy: float
    burn_energy: float
    min_power: float = 0.0  # % below which the cut never goes through
    tests: tuple[MaterialTest, ...] = ()
    kerf: float | None = None  # mm of material removed by the beam, or unknown
    # Fill engraving: energy thresholds per area (J/mm²), or unknown.
    engrave_mark: float | None = None  # below: barely marked
    engrave_burn: float | None = None  # from there: burnt engraving

    @property
    def label(self) -> str:
        """Readable name, with the decimal comma in French: "contreplaqué 3,5 mm" (in
        English, the point: "3.5 mm")."""
        text = f"{self.name} {self.thickness:g} mm"
        return text.replace(".", ",") if language() == DEFAULT_LANGUAGE else text


def energy_per_mm(laser_power_w: float, percent: float, speed: float) -> float:
    """Energy deposited per millimetre (J/mm): power × percentage / speed."""
    if speed <= 0:
        raise ValueError(f"vitesse {speed:g} mm/s : il faut une vitesse positive")
    return laser_power_w * percent / 100 / speed


def outcome(
    material: Material, laser_power_w: float, percent: float, speed: float, passes: int = 1
) -> Outcome:
    """Expected result of a line on this material (energy of the passes added up)."""
    if percent < material.min_power:
        return Outcome.NOT_THROUGH  # too weak: never through (assumed)
    energy = energy_per_mm(laser_power_w, percent, speed) * max(1, passes)
    if energy >= material.burn_energy:
        return Outcome.BURNT
    if energy >= material.through_energy:
        return Outcome.THROUGH
    return Outcome.NOT_THROUGH


def layer_outcome(material: Material, profile: MachineProfile, layer: Layer) -> Outcome:
    """Result of a layer on this material: its speed, its Power Max, the profile tube."""
    return outcome(material, profile.laser_power_w, layer.power_max, layer.speed, layer.passes)


# Air assist off: the edges burn sooner; "burn" threshold multiplied by this factor
# (assumed, no measurement).
AIR_OFF_BURN_FACTOR = 0.6


def _burn_threshold(material: Material, air: bool) -> float:
    """Burn threshold (J/mm): lowered without air assist, never below the through threshold."""
    if air:
        return material.burn_energy
    return max(material.through_energy, material.burn_energy * AIR_OFF_BURN_FACTOR)


def cut_outcome(
    material: Material, profile: MachineProfile, layer: Layer, focus: bool, air: bool
) -> Outcome:
    """Result of layer settings, without overlapping lines: that of the layer, but nothing
    goes through without autofocus at start (assumed: blurred beam); without air assist, the
    edges burn sooner ("burn" threshold × ``AIR_OFF_BURN_FACTOR``, assumed).
    For a started cut (overlapping lines included), see ``run_outcome``."""
    if not focus:
        return Outcome.NOT_THROUGH
    if layer.passes < 1:
        layer = replace(layer, passes=1)
    material = replace(material, burn_energy=_burn_threshold(material, air))
    return layer_outcome(material, profile, layer)


def run_outcome(material: Material, profile: MachineProfile, run, index: int) -> Outcome | None:
    """Result of a single started cut (``RunRecord``) for a layer: the same rule as the
    sheet (``sheet_outcome``), on this cut alone. The journal and mission 3 use it (they used
    to read only the least repeated line, even for burning). None if the layer was not
    cut."""
    return sheet_outcome(material, profile, [run], index)


def sheet_outcome(
    material: Material, profile: MachineProfile, runs: list, index: int
) -> Outcome | None:
    """Result on the sheet of a layer after several cuts (assumed): the energy per
    millimetre of each cut adds up (passes and overlapping lines included). A cut without
    autofocus or below the minimum power of the material adds nothing (blurred beam, or
    never through); a single cut without air assist is enough to lower the "burn"
    threshold. None if the layer was cut in no cut."""
    low, high, cut, air = 0.0, 0.0, False, True
    for run in runs:
        layer = run.layer(index)
        if layer is None or layer.speed <= 0:
            continue
        cut = True
        if run.focus and layer.power_max >= material.min_power:
            air = air and run.air  # only the cuts that count
            per_pass = energy_per_mm(profile.laser_power_w, layer.power_max, layer.speed)
            fewest, most = run.repeat(index)
            low += per_pass * max(1, layer.passes) * fewest
            high += per_pass * max(1, layer.passes) * most
    if not cut:
        return None
    burn = _burn_threshold(material, air)
    # Burnt if the most repeated line exceeds the threshold; through only if the least
    # repeated one goes through (the part only falls if the whole outline goes through).
    if high >= burn:
        return Outcome.BURNT
    if low >= material.through_energy:
        return Outcome.THROUGH
    return Outcome.NOT_THROUGH


class EngraveOutcome(Enum):
    """Result of a Fill engraving (assumed), text shown to the student."""

    LIGHT = N_("à peine marqué")
    ENGRAVED = N_("gravé")
    BURNT = N_("gravé, brûlé")


def surface_energy(profile: MachineProfile, layer: Layer, interval: float) -> float:
    """Energy per area of a scan (J/mm²): energy per millimetre of line, divided by the
    interval between two lines (assumed: passes added up as for cutting)."""
    per_mm = energy_per_mm(profile.laser_power_w, layer.power_max, layer.speed)
    return per_mm * max(1, layer.passes) / interval


def fill_problem(material: Material, layer: Layer, interval: float | None) -> str:
    """Why a Fill engraving has no result ("" if it has one)."""
    if material.engrave_mark is None:
        return tr("seuils de gravure inconnus pour « {material} »", material=material.label)
    if interval is None or interval <= 0:
        return tr("intervalle inconnu (pas de lignes de balayage)")
    if layer.speed <= 0:
        return tr("calque pas gravé (vitesse nulle)")
    return ""


def fill_outcome(
    material: Material, profile: MachineProfile, layer: Layer, interval: float | None,
    focus: bool,
) -> EngraveOutcome | None:
    """Result of a Fill engraving (assumed): according to the energy per area and the
    material thresholds. Without autofocus, the engraving is blurred: barely marked
    (assumed). Assumed limits: air assist is not taken into account for engraving, and two
    successive engravings at the same place do not add up (each is judged alone).
    None if the result cannot be computed (``fill_problem`` says why)."""
    if fill_problem(material, layer, interval):
        return None
    assert interval is not None
    if not focus:
        return EngraveOutcome.LIGHT
    # Rounding: 750 mm/s at 20 % gives 0.39999… for a threshold of 0.4.
    energy = round(surface_energy(profile, layer, interval), 9)
    if energy >= material.engrave_burn:
        return EngraveOutcome.BURNT
    if energy >= material.engrave_mark:
        return EngraveOutcome.ENGRAVED
    return EngraveOutcome.LIGHT


def settings_text(layer: Layer) -> str:
    """Settings of a layer as short text, the same everywhere: "40 mm/s, 95 %"."""
    text = f"{layer.speed:g} mm/s, {layer.power_max:.0f} %"
    return text + (tr(", × {passes} passages", passes=layer.passes) if layer.passes > 1 else "")


# --- File reading ---------------------------------------------------------------------------------


def _number(raw: dict, key: str, where: str, source: str) -> float:
    value = raw.get(key)
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not isfinite(value)
        or not value > 0
    ):
        raise ProfileError(
            tr(
                "{source} : {where} : « {key} » doit être un nombre > 0 (lu : {value!r})",
                source=source, where=where, key=key, value=value,
            )
        )  # fmt: skip
    return float(value)


def _percent(raw: dict, key: str, where: str, source: str) -> float:
    """Percentage from 0 to 100 (optional: 0 if missing)."""
    value = raw.get(key, 0)
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 100:
        raise ProfileError(
            tr(
                "{source} : {where} : « {key} » doit valoir de 0 à 100 (lu : {value!r})",
                source=source, where=where, key=key, value=value,
            )
        )  # fmt: skip
    return float(value)


def _test(raw: object, where: str, source: str) -> MaterialTest:
    if not isinstance(raw, dict):
        raise ProfileError(
            tr(
                "{source} : {where} : chaque essai doit être un bloc de champs",
                source=source, where=where,
            )
        )  # fmt: skip
    extra = sorted(str(k) for k in raw if k not in _TEST_FIELDS)
    if extra:
        raise ProfileError(
            tr(
                "{source} : {where} : champ(s) inconnu(s) : {fields}",
                source=source, where=where, fields=", ".join(extra),
            )
        )  # fmt: skip
    engraving = "interval_mm" in raw
    if engraving:
        if "through" in raw or "burnt" in raw or not isinstance(raw.get("engraved"), bool):
            raise ProfileError(
                tr(
                    "{source} : {where} : un essai de gravure donne « interval_mm » et "
                    "« engraved » (true ou false), sans « through » ni « burnt »",
                    source=source, where=where,
                )
            )  # fmt: skip
    elif "engraved" in raw:
        raise ProfileError(
            tr(
                "{source} : {where} : « engraved » demande « interval_mm » (essai de gravure)",
                source=source, where=where,
            )
        )  # fmt: skip
    elif not isinstance(raw.get("through"), bool):
        raise ProfileError(
            tr(
                "{source} : {where} : « {key} » doit valoir true ou false",
                source=source, where=where, key="through",
            )
        )  # fmt: skip
    if "burnt" in raw and not isinstance(raw["burnt"], bool):
        raise ProfileError(
            tr(
                "{source} : {where} : « {key} » doit valoir true ou false",
                source=source, where=where, key="burnt",
            )
        )  # fmt: skip
    if not isinstance(raw.get("source"), str) or not raw["source"].strip():
        raise ProfileError(
            tr("{source} : {where} : chaque essai doit citer sa source", source=source, where=where)
        )
    percent = _number(raw, "power_percent", where, source)
    if percent > 100:
        raise ProfileError(
            tr(
                "{source} : {where} : « power_percent » doit valoir au plus 100",
                source=source, where=where,
            )
        )  # fmt: skip
    return MaterialTest(
        _number(raw, "speed_mm_s", where, source), percent,
        None if engraving else raw["through"], raw["source"], raw.get("burnt"),
        _number(raw, "interval_mm", where, source) if engraving else None,
        raw.get("engraved"),
    )  # fmt: skip


def _material(raw: object, number: int, source: str) -> Material:
    where = tr("matériau n° {number}", number=number)
    if not isinstance(raw, dict):
        raise ProfileError(
            tr("{source} : {where} doit être un bloc de champs", source=source, where=where)
        )
    extra = sorted(str(k) for k in raw if k not in _MATERIAL_FIELDS)
    if extra:
        raise ProfileError(
            tr(
                "{source} : {where} : champ(s) inconnu(s) : {fields}",
                source=source, where=where, fields=", ".join(extra),
            )
        )  # fmt: skip
    name = raw.get("name")
    if (
        isinstance(name, dict) and "fr" in name and set(name) <= {"fr", "en"}
        and all(isinstance(text, str) and text.strip() for text in name.values())
    ):  # fmt: skip
        name = pick(name)  # name in two languages, read in the current language
    for key, value in (("id", raw.get("id")), ("name", name)):
        if not isinstance(value, str) or not value.strip():
            raise ProfileError(
                tr(
                    "{source} : {where} : « {name} » doit être un texte non vide",
                    source=source, where=where, name=key,
                )
            )  # fmt: skip
    tests = raw.get("tests", [])
    if not isinstance(tests, list):
        raise ProfileError(
            tr(
                "{source} : {where} : « tests » doit être une liste d'essais",
                source=source, where=where,
            )
        )  # fmt: skip
    material = Material(
        raw["id"],
        name,
        _number(raw, "thickness_mm", where, source),
        _number(raw, "through_j_per_mm", where, source),
        _number(raw, "burn_j_per_mm", where, source),
        _percent(raw, "min_power_percent", where, source),
        tuple(
            _test(test, tr("{where}, essai n° {number}", where=where, number=i), source)
            for i, test in enumerate(tests, start=1)
        ),
        _number(raw, "kerf_mm", where, source) if "kerf_mm" in raw else None,
        _number(raw, "engrave_mark_j_per_mm2", where, source)
        if "engrave_mark_j_per_mm2" in raw else None,
        _number(raw, "engrave_burn_j_per_mm2", where, source)
        if "engrave_burn_j_per_mm2" in raw else None,
    )  # fmt: skip
    if (material.engrave_mark is None) != (material.engrave_burn is None):
        raise ProfileError(
            tr(
                "{source} : {where} : donner les deux seuils de gravure, ou aucun",
                source=source, where=where,
            )
        )  # fmt: skip
    if material.engrave_mark is not None and material.engrave_burn <= material.engrave_mark:
        raise ProfileError(
            tr(
                "{source} : {where} : le seuil « gravure brûlée » doit dépasser « marqué »",
                source=source, where=where,
            )
        )  # fmt: skip
    if material.burn_energy <= material.through_energy:
        raise ProfileError(
            tr(
                "{source} : {where} : le seuil « brûle » doit dépasser le seuil « traverse »",
                source=source, where=where,
            )
        )  # fmt: skip
    return material


def load_materials(path: Path = MATERIALS_FILE) -> dict[str, Material]:
    """Read the materials file; return the materials by identifier."""
    data = read_yaml(path, "matériaux")
    if not isinstance(data, dict) or not isinstance(data.get("materials"), list):
        raise ProfileError(tr("{path} : il faut une liste « materials »", path=path))
    if not data["materials"]:
        raise ProfileError(tr("{path} : la liste « materials » est vide", path=path))
    materials: dict[str, Material] = {}
    for number, raw in enumerate(data["materials"], start=1):
        material = _material(raw, number, str(path))
        if material.id in materials:
            raise ProfileError(
                tr("{path} : matériau « {id} » décrit deux fois", path=path, id=material.id)
            )
        materials[material.id] = material
    return materials
