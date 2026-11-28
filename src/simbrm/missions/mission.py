"""Missions: YAML format, machine preparation, correction and score.

A mission is a YAML file, stored with its machine (``machines/<machine>/missions/``):

    id: power_on                     # identifier (lower case, digits, "_")
    title: "Power on the machine"    # short title
    source: "[FL] fab lab training guide §4"   # where the requested procedure comes from
    instructions: |                  # instructions shown to the student
      ...
    exam_instructions: "..."         # short exam instructions: the goal only
    exam_title: "Mission 1"          # title shown in the exam, neutral (default: title)
    assumed: "..."                   # assumed gestures of the mission, shown to the student
    in_exam: false                   # left out of the exam (default: true)
    start:                           # start state; each line is optional
      power: off                     # on / off (default: on): machine powered or not
      switches: off                  # on / off (default: on): keys and switch
      homed: false                   # true / false (default: false): homing done
      peripherals: {chiller: on}     # on / off per peripheral (default: all on,
                                     # except extraction_high)
      emergency_stop: on             # on = emergency stop pressed (default: off)
      job: square_50mm.rd            # job loaded at start: a synthetic sample
                                     # (protocols/ruida/samples.py) or a real project from
                                     # the machines/<machine>/projects/ folder;
                                     # requires "power: on"
      material: plywood_3_5          # material on the bed (materials/materials.yaml)
      sheet_corner: [90, 90]         # sheet corner (mm, with material; default: zero)
      sheet_size: [600, 400]         # sheet size (mm, with material; default:
                                     # 600 × 400)
      chiller_fault_s: 2             # chiller fault after 2 s of cutting (requires job)
      start_from: user_origin        # job in User Origin, drawing moved to the origin (job)
      settings:                      # start settings of the job layers (requires job)
        0: {speed: 60, power_max: 85}   # speed (mm/s), power_max, power_min (%)
    expected:                        # expectations: each one scores its points if met
      - id: order
        kind: actions_in_order       # see KINDS
        actions: ["set_switch key_1 on", "press_power_button"]
        points: 4
        correction: "..."            # shown if the expectation is not met

Start state rules: "homed" requires "power: on"; "power: on" with "switches: off" or with
the emergency stop pressed is refused (the machine would be off).

The BRM missions are in ``machines/brm_pro_1300/missions/`` (``machine_missions``), one file
per mission, in file name order (01_…, 02_…).

Kinds of expectations (``KINDS``), checked on the machine at the end and on its log
(``Machine.actions``):

- ``state``: the final state of the machine (``value``: READY, FINISHED…);
- ``attribute``: a final fact, ``name`` among focus_done, emergency_stop,
  peripherals.<key>, switches.<key>; or a fact of the last cut that ran to the end,
  recorded at its start: run.air, run.extraction_high (not met without a finished cut);
  ``value``: true or false;
- ``actions_in_order``: these successful actions, in this order (others may come between);
- ``action_done``: the action ``action`` succeeded at least once;
- ``layer_outcome``: result on the sheet of layer ``layer`` in the last cut that ran to the
  end (``value``: THROUGH, NOT_THROUGH or BURNT; requires "material"); computed on the last
  finished cut alone, with the settings, autofocus and air at its start; the sheet result
  (cumulated energy) is only given for information in the detail. A Fill layer is engraved:
  never met;
- ``fill_outcome``: result of the Fill engraving of layer ``layer`` in the last cut that ran
  to the end (``value``: LIGHT, ENGRAVED or BURNT; requires "material"), from the energy per
  area and the assumed thresholds of the material; a Line layer is never met;
- ``cut_on_sheet``: the last cut that ran to the end is entirely on the sheet (box of its
  laser-on moves, where it was made);
- ``frame_after_origin``: the last started cut was preceded by a complete Frame done
  **after** the last Origin (an origin set again requires a new Frame);
- ``layer_setting``: a setting (``name``: speed, power_max, power_min) of layer ``layer``
  in that same cut, between ``min`` and ``max`` (at least one of the two);
- ``never``: the action ``action`` never succeeded (for example "start run no_focus": no
  cut started without autofocus); with ``after`` (for example "start run"), only if that
  other action took place (otherwise, nothing to score: not met);
- ``no_refusal``: no action refused by the machine, and at least one successful action
  ("doing nothing" scores nothing). Assumed: a refusal counts even with the machine off.

An action is written "name" or "name param1 param2" (start of the parameters, compared as
text); allowed names: ``core.machine.LOGGED_ACTIONS``. Parameters: "on" / "off" for a
switch, numbers without useless zeros ("jog 10 0"). Details recorded by the machine:
"start run focus" / "start run no_focus" (autofocus done or not at start), "start pause" /
"start resume"; "jog_z down", "jog_z up" or "jog_z blocked" (real bed movement, at the end
stop it does not move); "press_enter reference", "press_enter focus", "press_enter home XY",
"press_enter clear"; events "frame_done" (Frame ran to the end) and "job_done" (cut
finished). An action that puts the machine in alarm counts as failed.

Everything is checked at load time (``load_mission``): a mistake in the file must not cost
the student points without a message. Only the switch keys depend on the machine: they are
checked by ``prepare``.

Score = sum of the points of the expectations met, out of the total. Assumed: no negative
points, no time limit.

Texts shown to the student (title, exam_title, instructions, exam_instructions, assumed,
source, correction): a string, or a ``{fr: …, en: …}`` table, read at load time in the
current language (``texts.pick``). The correction details and the reading errors go through
``tr``.
"""

import logging
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from simbrm.core.job import CutMode, Job, Layer, StartFrom
from simbrm.core.machine import LOGGED_ACTIONS, PERIPHERALS, Action, Machine, MachineState
from simbrm.core.profile import MACHINES_DIR, MachineProfile, ProfileError, read_yaml
from simbrm.core.sheet import SheetError, make_sheet
from simbrm.inputs.ruida_file import load_rd, load_rd_bytes
from simbrm.protocols.ruida.encoder import write_rd
from simbrm.protocols.ruida.samples import SAMPLES
from simbrm.sim.material_model import (
    EngraveOutcome,
    Material,
    Outcome,
    fill_outcome,
    fill_problem,
    load_materials,
    run_outcome,
    settings_text,
    sheet_outcome,
)
from simbrm.texts import N_, pick, tr

KINDS = frozenset({
    "state", "attribute", "actions_in_order", "action_done", "never", "no_refusal",
    "layer_outcome", "layer_setting", "fill_outcome", "cut_on_sheet", "frame_after_origin",
})  # fmt: skip
SETTINGS = ("speed", "power_max", "power_min")  # layer settings (start, layer_setting)
_TOP_KEYS = {
    "id", "title", "source", "instructions", "exam_instructions", "start", "expected",
    "exam_title", "assumed", "in_exam",
}  # fmt: skip
# Folder of the real projects of a machine, next to its missions.
PROJECTS_DIR = "projects"
_START_KEYS = {
    "power", "switches", "homed", "peripherals", "emergency_stop", "job", "material", "settings",
    "sheet_corner", "chiller_fault_s", "start_from", "sheet_size",
}  # fmt: skip
_EXPECTED_KEYS = {
    "id", "kind", "points", "correction", "value", "name", "actions", "action", "layer",
    "min", "max", "after",
}  # fmt: skip
NO_RUN = N_("aucune découpe allée jusqu'au bout")
_FLAGS = {"focus_done", "emergency_stop"}  # simple final facts ("attribute")
# Facts of the last finished cut, recorded at its start ("attribute").
_RUN_FACTS = {"air", "extraction_high"}
_ID = re.compile(r"^[a-z0-9_]+$")


class MissionError(ValueError):
    """Badly written mission file (message in French, with the file at fault)."""


class MissingProjectError(MissionError):
    """Mission that starts from a real project file (``.rd`` in the machine's ``PROJECTS_DIR``)
    which is not there.

    These project files are optional: they may be left out of a copy of the simulator. The
    strict reading (``load_mission``) still raises this error, so a misspelled name is seen;
    ``machine_missions`` leaves such missions out of the list instead of failing at launch.
    """


@dataclass(frozen=True)
class Start:
    """Start state of a mission (already checked)."""

    power: bool = True
    switches: bool = True
    homed: bool = False
    peripherals: dict[str, bool] = field(default_factory=dict)
    emergency_stop: bool = False  # emergency stop pressed at start
    job: str = ""  # synthetic sample loaded at start (file name), or nothing
    material: str = ""  # material on the bed (identifier), or nothing
    settings: dict[int, dict[str, float]] = field(default_factory=dict)  # per layer
    sheet_corner: tuple[float, float] = (0.0, 0.0)  # sheet corner (mm), with material
    sheet_size: tuple[float, float] | None = None  # sheet size (mm); None: default
    chiller_fault_s: float | None = None  # chiller fault after this cutting time
    user_origin: bool = False  # job in User Origin, drawing moved to the origin


@dataclass(frozen=True)
class Expected:
    """An expectation of the mission (see the module docstring for the kinds)."""

    id: str
    kind: str
    points: int
    correction: str
    value: object = None
    name: str = ""
    actions: tuple[str, ...] = ()
    layer: int | None = None  # target layer (layer_outcome, layer_setting)
    min: float | None = None  # bounds of a setting (layer_setting)
    max: float | None = None
    after: str = ""  # never: action that must have taken place for the expectation to count


@dataclass(frozen=True)
class Mission:
    """A mission read and checked: instructions, start state, expectations."""

    id: str
    title: str
    source: str
    instructions: str
    start: Start = field(default_factory=Start)
    expected: tuple[Expected, ...] = ()
    # Exam instructions: the goal only, without the steps to follow; "": the full
    # instructions are also used in the exam.
    exam_instructions: str = ""
    # Exam title: neutral, without the answer; "": the ordinary title.
    exam_title: str = ""
    # Gestures of the mission still assumed, told to the student; "": none.
    assumed: str = ""
    # Folder of the real projects of the machine (``PROJECTS_DIR``), for "start: job".
    projects: Path | None = None
    # Mission included in the exam; false: only as a free mission.
    in_exam: bool = True

    @property
    def total(self) -> int:
        """Total points of the mission."""
        return sum(e.points for e in self.expected)


@dataclass(frozen=True)
class Check:
    """Result of an expectation: met or not, and a detail if it is missed."""

    expected: Expected
    ok: bool
    detail: str = ""  # detail (for example the missing action)


@dataclass(frozen=True)
class Score:
    """Score of a mission: points earned, total, and the detail of each expectation."""

    points: int
    total: int
    checks: tuple[Check, ...]

    @property
    def corrections(self) -> list[str]:
        """Corrections of the missed expectations, with their detail, in mission order (tests,
        log); the student sees the correction alone, the detail in a tooltip."""
        return [
            f"{c.expected.correction} ({c.detail})" if c.detail else c.expected.correction
            for c in self.checks
            if not c.ok
        ]


# --- Reading ------------------------------------------------------------------------------------


def _text(raw: dict, key: str, where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise MissionError(
            tr("{where} : « {key} » doit être un texte non vide", where=where, key=key)
        )
    return value.strip()


def _shown(raw: dict, key: str, where: str) -> str:
    """Text shown to the student: a string, or a ``{fr: …, en: …}`` table of non-empty texts
    (``fr`` required), read in the current language; otherwise the error of ``_text``."""
    value = raw.get(key)
    if (
        isinstance(value, dict) and "fr" in value and set(value) <= {"fr", "en"}
        and all(isinstance(text, str) and text.strip() for text in value.values())
    ):  # fmt: skip
        return pick(value).strip()
    return _text(raw, key, where)


def _unknown(raw: dict, allowed: set[str], where: str) -> None:
    extra = sorted(set(raw) - allowed)
    if extra:
        raise MissionError(
            tr("{where} : clé(s) inconnue(s) : {keys}", where=where, keys=", ".join(extra))
        )


def _on_off(value: object, where: str) -> bool:
    """"on" / "off" (YAML already reads them as true / false) → boolean."""
    if isinstance(value, bool):
        return value
    if value in ("on", "off"):
        return value == "on"
    raise MissionError(
        tr("{where} : valeur « {value} » : écrire on ou off", where=where, value=value)
    )


def _start(raw: object, where: str) -> Start:
    if raw is None:
        return Start()
    if not isinstance(raw, dict):
        raise MissionError(tr("{where} : « start » doit être une table", where=where))
    _unknown(raw, _START_KEYS, where)
    homed = raw.get("homed", False)
    if not isinstance(homed, bool):
        raise MissionError(tr("{where} : « homed » doit valoir true ou false", where=where))
    peripherals_raw = raw.get("peripherals") or {}
    if not isinstance(peripherals_raw, dict):
        raise MissionError(tr("{where} : « peripherals » doit être une table", where=where))
    peripherals = {}
    for key, value in peripherals_raw.items():
        if key not in PERIPHERALS:
            raise MissionError(
                tr(
                    "{where} : périphérique inconnu « {key} » (connus : {known})",
                    where=where, key=key, known=", ".join(PERIPHERALS),
                )
            )  # fmt: skip
        peripherals[key] = _on_off(value, f"{where}, peripherals.{key}")
    start = Start(
        power=_on_off(raw.get("power", True), f"{where}, power"),
        switches=_on_off(raw.get("switches", True), f"{where}, switches"),
        homed=homed,
        peripherals=peripherals,
        emergency_stop=_on_off(raw.get("emergency_stop", False), f"{where}, emergency_stop"),
        job=_job_name(raw.get("job"), where),
        material=_material(raw.get("material"), where),
        settings=_settings(raw.get("settings"), where),
        sheet_corner=_corner(raw.get("sheet_corner"), where),
        sheet_size=(
            _corner(raw["sheet_size"], where, "sheet_size") if "sheet_size" in raw else None
        ),
        chiller_fault_s=_fault(raw.get("chiller_fault_s"), where),
        user_origin=_start_from(raw.get("start_from"), where),
    )
    if start.sheet_size is not None and not start.material:
        raise MissionError(tr("{where} : « sheet_size » demande « material »", where=where))
    if start.user_origin and not start.job:
        raise MissionError(tr("{where} : « start_from » demande « job »", where=where))
    if start.chiller_fault_s is not None and not start.job:
        raise MissionError(tr("{where} : « chiller_fault_s » demande « job »", where=where))
    if start.settings and not start.job:
        raise MissionError(tr("{where} : « settings » demande « job »", where=where))
    if start.job and not start.power:
        raise MissionError(tr("{where} : « job » demande « power: on »", where=where))
    if start.homed and not start.power:
        raise MissionError(tr("{where} : « homed » demande « power: on »", where=where))
    if start.power and start.emergency_stop:
        raise MissionError(
            tr("{where} : « power: on » avec l'arrêt d'urgence enfoncé est impossible", where=where)
        )
    if start.power and not start.switches:
        raise MissionError(
            tr(
                "{where} : « power: on » avec « switches: off » est impossible (un interrupteur "
                "sur off coupe tout)",
                where=where,
            )
        )
    return start


def _material(value: object, where: str) -> str:
    """Material on the bed: an identifier from materials/materials.yaml, or nothing."""
    if value is None:
        return ""
    materials = load_materials()
    if not isinstance(value, str) or value not in materials:
        raise MissionError(
            tr(
                "{where} : matériau « {value} » inconnu (connus : {known})",
                where=where, value=value, known=", ".join(materials),
            )
        )  # fmt: skip
    return value


def _number(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise MissionError(
            tr("{where} : « {value} » doit être un nombre", where=where, value=value)
        )
    return float(value)


def _settings(raw: object, where: str) -> dict[int, dict[str, float]]:
    """Start settings: {layer: {speed, power_max, power_min}} (speed > 0, power from 0 to
    100 %)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise MissionError(
            tr("{where} : « settings » doit être une table (calque → réglages)", where=where)
        )
    settings: dict[int, dict[str, float]] = {}
    for layer, values in raw.items():
        here = f"{where}, settings.{layer}"
        if not isinstance(layer, int) or isinstance(layer, bool) or layer < 0:
            raise MissionError(
                tr("{where} : le calque doit être un numéro (0, 1…)", where=here)
            )
        if not isinstance(values, dict) or not values:
            raise MissionError(
                tr("{where} : réglages attendus ({names})", where=here, names=", ".join(SETTINGS))
            )
        _unknown(values, set(SETTINGS), here)
        checked = {name: _number(value, f"{here}.{name}") for name, value in values.items()}
        if "speed" in checked and checked["speed"] <= 0:
            raise MissionError(tr("{where} : la vitesse doit être positive", where=here))
        for name in ("power_max", "power_min"):
            if name in checked and not 0 <= checked[name] <= 100:
                raise MissionError(
                    tr("{where} : {name} doit être entre 0 et 100 %", where=here, name=name)
                )
        settings[layer] = checked
    return settings


def _start_from(value: object, where: str) -> bool:
    """"start_from: user_origin" (only allowed value; default: Absolute Coords)."""
    if value is None:
        return False
    if value != "user_origin":
        raise MissionError(
            tr("{where} : « start_from » : seule « user_origin » est permise", where=where)
        )
    return True


def _fault(value: object, where: str) -> float | None:
    """Cutting time before the chiller fault (s, positive), or None."""
    if value is None:
        return None
    seconds = _number(value, f"{where}, chiller_fault_s")
    if seconds <= 0:
        raise MissionError(tr("{where} : « chiller_fault_s » doit être positif", where=where))
    return seconds


def _corner(value: object, where: str, key: str = "sheet_corner") -> tuple[float, float]:
    """Corner (or size, ``key`` "sheet_size") of the start sheet: [x, y] in mm (default: the
    bed zero)."""
    if value is None:
        return (0.0, 0.0)
    if not isinstance(value, list) or len(value) != 2:
        raise MissionError(
            tr("{where} : « {key} » doit être [x, y] (mm)", where=where, key=key)
        )
    return (_number(value[0], f"{where}, {key}"), _number(value[1], f"{where}, {key}"))


def _job_name(value: object, where: str) -> str:
    """Name of the sample loaded at start: a text, or nothing."""
    if value is None:
        return ""
    if not isinstance(value, str) or not value.strip():
        raise MissionError(
            tr("{where} : « job » doit être un nom de fichier (texte)", where=where)
        )
    return value.strip()


def _check_action(spec: str, where: str) -> str:
    name = spec.split()[0] if spec.split() else ""
    if name not in LOGGED_ACTIONS:
        raise MissionError(
            tr("{where} : action « {name} » inconnue (voir LOGGED_ACTIONS)", where=where, name=name)
        )
    return spec


def _check_name(name: str, where: str) -> None:
    group, _, key = name.partition(".")
    if name in _FLAGS or (group == "switches" and key):
        return
    if group == "peripherals" and key in PERIPHERALS:
        return
    if group == "run" and key in _RUN_FACTS:
        return
    raise MissionError(
        tr(
            "{where} : fait « {name} » inconnu (focus_done, emergency_stop, "
            "peripherals.<clé>, switches.<clé>, run.air, run.extraction_high)",
            where=where, name=name,
        )
    )  # fmt: skip


def _expected(raw: object, where: str) -> Expected:
    if not isinstance(raw, dict):
        raise MissionError(
            tr("{where} : un attendu doit être une table (id, kind, points…)", where=where)
        )
    _unknown(raw, _EXPECTED_KEYS, where)
    kind = raw.get("kind")
    if kind not in KINDS:
        raise MissionError(
            tr(
                "{where} : genre « {kind} » inconnu ; choisir parmi {kinds}",
                where=where, kind=kind, kinds=sorted(KINDS),
            )
        )  # fmt: skip
    points = raw.get("points")
    if not isinstance(points, int) or isinstance(points, bool) or points <= 0:
        raise MissionError(tr("{where} : « points » doit être un entier positif", where=where))
    actions = raw.get("actions", ()) or ()
    if not isinstance(actions, list | tuple):
        raise MissionError(tr("{where} : « actions » doit être une liste", where=where))
    expected = Expected(
        id=_text(raw, "id", where),
        kind=kind,
        points=points,
        correction=_shown(raw, "correction", where),
        value=raw.get("value"),
        name=str(raw.get("name", "")),
        actions=tuple(_check_action(str(a), where) for a in actions),
    )
    if kind == "state":
        if expected.value is None:
            raise MissionError(tr("{where} : « value » manquant", where=where))
        if str(expected.value) not in MachineState.__members__:
            raise MissionError(
                tr("{where} : état « {value} » inconnu", where=where, value=expected.value)
            )
    if kind == "attribute":
        if not expected.name:
            raise MissionError(tr("{where} : « name » manquant", where=where))
        _check_name(expected.name, where)
        if not isinstance(expected.value, bool):
            raise MissionError(tr("{where} : « value » doit valoir true ou false", where=where))
    if kind == "actions_in_order" and not expected.actions:
        raise MissionError(tr("{where} : « actions » doit être une liste non vide", where=where))
    if kind in ("layer_outcome", "layer_setting", "fill_outcome"):
        layer = raw.get("layer")
        if not isinstance(layer, int) or isinstance(layer, bool) or layer < 0:
            raise MissionError(
                tr("{where} : « layer » doit être un numéro de calque", where=where)
            )
        expected = replace(expected, layer=layer)
    if kind == "layer_outcome" and str(expected.value) not in Outcome.__members__:
        raise MissionError(
            tr(
                "{where} : résultat « {value} » inconnu ({known})",
                where=where, value=expected.value, known=", ".join(Outcome.__members__),
            )
        )  # fmt: skip
    if kind == "fill_outcome" and str(expected.value) not in EngraveOutcome.__members__:
        raise MissionError(
            tr(
                "{where} : résultat « {value} » inconnu ({known})",
                where=where, value=expected.value, known=", ".join(EngraveOutcome.__members__),
            )
        )  # fmt: skip
    if kind == "layer_setting":
        if expected.name not in SETTINGS:
            raise MissionError(
                tr(
                    "{where} : réglage « {name} » inconnu ({known})",
                    where=where, name=expected.name, known=SETTINGS,
                )
            )  # fmt: skip
        if raw.get("min") is None and raw.get("max") is None:
            raise MissionError(tr("{where} : « min » ou « max » manquant", where=where))
        expected = replace(
            expected,
            min=None if raw.get("min") is None else _number(raw["min"], f"{where}, min"),
            max=None if raw.get("max") is None else _number(raw["max"], f"{where}, max"),
        )
    if raw.get("after") is not None:
        if kind != "never":
            raise MissionError(
                tr("{where} : « after » ne sert qu'au genre « never »", where=where)
            )
        expected = replace(expected, after=_check_action(str(raw["after"]), where))
    if kind in ("action_done", "never"):
        if not isinstance(raw.get("action"), str):
            raise MissionError(tr("{where} : « action » manquant", where=where))
        expected = replace(expected, actions=(_check_action(raw["action"], where),))
    return expected


def load_mission(path: str | Path) -> Mission:
    """Read and check a mission file; MissionError (in French) if it is badly written."""
    path = Path(path)
    try:
        raw = read_yaml(path, "mission")
    except ProfileError as error:
        raise MissionError(str(error)) from error
    where = str(path)
    if not isinstance(raw, dict):
        raise MissionError(
            tr("{where} : la mission doit être une table (id, title…)", where=where)
        )
    _unknown(raw, _TOP_KEYS, where)
    mission_id = _text(raw, "id", where)
    if not _ID.match(mission_id):
        raise MissionError(
            tr("{where} : id « {id} » : minuscules, chiffres et « _ »", where=where, id=mission_id)
        )
    raw_expected = raw.get("expected")
    if not isinstance(raw_expected, list) or not raw_expected:
        raise MissionError(
            tr("{where} : « expected » doit être une liste non vide", where=where)
        )
    expected = tuple(
        _expected(item, tr("{where}, attendu n° {number}", where=where, number=n))
        for n, item in enumerate(raw_expected, 1)
    )
    ids = [e.id for e in expected]
    if len(set(ids)) != len(ids):
        raise MissionError(tr("{where} : identifiant d'attendu en double", where=where))
    projects = path.parent.parent / PROJECTS_DIR
    start = _start(raw.get("start"), f"{where}, start")
    if start.job and start.job not in SAMPLES and not (projects / start.job).is_file():
        known = [*SAMPLES, *(p.name for p in sorted(projects.glob("*.rd")))]
        raise MissingProjectError(
            tr(
                "{where}, start : travail « {job} » inconnu (témoins et projets : {known})",
                where=where, job=start.job, known=", ".join(known),
            )
        )  # fmt: skip
    for kind in ("layer_outcome", "fill_outcome"):
        if any(e.kind == kind for e in expected) and not start.material:
            raise MissionError(
                tr("{where} : un attendu « {kind} » demande « material »", where=where, kind=kind)
            )
    return Mission(
        id=mission_id,
        title=_shown(raw, "title", where),
        source=_shown(raw, "source", where),
        instructions=_shown(raw, "instructions", where),
        exam_instructions=(
            _shown(raw, "exam_instructions", where) if "exam_instructions" in raw else ""
        ),
        start=start,
        expected=expected,
        exam_title=_shown(raw, "exam_title", where) if "exam_title" in raw else "",
        assumed=_shown(raw, "assumed", where) if "assumed" in raw else "",
        in_exam=_on_off(raw.get("in_exam", True), f"{where}, in_exam"),
        projects=projects,
    )


def load_missions(directory: str | Path, skip_missing_projects: bool = False) -> list[Mission]:
    """All the missions of a folder, in file name order ([] if it is missing).

    A badly written file makes the reading fail (MissionError): better to see it at once
    than to lose a mission without knowing it.

    With ``skip_missing_projects``, a mission whose real project file is absent
    (``MissingProjectError``) is left out of the list and noted in the technical log; any
    other error still stops the reading.
    """
    directory = Path(directory)
    if not directory.is_dir():
        return []
    missions = []
    for path in sorted(directory.glob("*.yaml")):
        try:
            missions.append(load_mission(path))
        except MissingProjectError as error:
            if not skip_missing_projects:
                raise
            logging.getLogger(__name__).warning(
                "mission left out, project file missing: %s", error
            )
    return missions


def machine_missions(machine: str) -> list[Mission]:
    """The missions of a machine (folder ``machines/<machine>/missions/``).

    Missions built on a real project that is not installed are left out (see
    ``MissingProjectError``): the simulator starts with the other missions.
    """
    return load_missions(MACHINES_DIR / machine / "missions", skip_missing_projects=True)


# --- Preparation and correction ---------------------------------------------------------------


def prepare(mission: Mission, machine: Machine) -> None:
    """Reset the machine as new, put it in the start state of the mission, then empty its log.
    First checks the switch keys, which depend on the machine."""
    for expected in mission.expected:
        group, _, key = expected.name.partition(".")
        if expected.kind == "attribute" and group == "switches" and key not in machine.switches:
            raise MissionError(
                tr(
                    "mission {mission}, attendu {expected} : interrupteur « {key} » inconnu de "
                    "cette machine ({known})",
                    mission=mission.id, expected=expected.id, key=key,
                    known=", ".join(machine.switches),
                )
            )  # fmt: skip
    start = mission.start
    machine.reset_for_mission()  # powered off, no job, no alarm
    machine.peripherals.update(start.peripherals)
    machine.switches = dict.fromkeys(machine.switches, start.switches)
    machine.emergency_stop = start.emergency_stop  # machine powered off: nothing else
    if start.material:  # sheet of default size, at its start corner
        material = load_materials()[start.material]
        area = (machine.profile.area_x, machine.profile.area_y)
        try:
            sheet = make_sheet(
                material.id, material.thickness, area, position=start.sheet_corner,
                label=material.label, **({"size": start.sheet_size} if start.sheet_size else {}),
            )  # fmt: skip
        except SheetError as error:
            raise MissionError(
                tr("mission {mission}, start : plaque : {error}", mission=mission.id, error=error)
            ) from error
        machine.place_sheet(sheet)
    if start.power:
        machine.power_on()
        if start.homed:
            machine.press_reset()
            machine.press_enter()
        if start.job:
            job = mission_job(mission)
            if start.user_origin:
                job = _at_user_origin(job, machine.profile)
            machine.load_job(job)
            for index, values in start.settings.items():
                layer = next((x for x in machine.job.layers if x.index == index), None)
                if layer is None:
                    raise MissionError(
                        tr(
                            "mission {mission}, start : calque {layer} absent de {job}",
                            mission=mission.id, layer=index, job=start.job,
                        )
                    )  # fmt: skip
                for name, value in values.items():
                    setattr(layer, name, value)
    machine.chiller_fault_at = start.chiller_fault_s
    machine.actions.clear()


def _at_user_origin(job: Job, profile: MachineProfile) -> Job:
    """The job in User Origin, its drawing moved to the origin: bottom-left corner of the box
    of the moves, **on screen**, on the origin set by Origin; the drawing goes up and to the
    right on screen from the origin. This corner depends on the machine zero (``ui/bed.py``):
    on the BRM (back right), X grows to the left and Y towards the bottom of the screen, so
    it is (x max, y max). Assumed: as LightBurn sends it with the Job Origin point at the
    bottom left."""
    bounds = job.bounds(True)
    if bounds is None:
        placed = job
    else:
        x = bounds[2] if profile.mirror_x else bounds[0]
        y = bounds[1] if profile.mirror_y else bounds[3]
        placed = job.shifted(-x, -y)
    placed.start_from = StartFrom.USER_ORIGIN
    return placed


def mission_job(mission: Mission) -> Job:
    """The start job of a mission: a synthetic sample, or a real project from the machine's
    ``projects`` folder, read as an .rd file."""
    name = mission.start.job
    if name in SAMPLES:
        return sample_job(name)
    assert mission.projects is not None  # checked at load time (load_mission)
    return load_rd(mission.projects / name).job


def sample_job(name: str) -> Job:
    """The synthetic sample ``name`` (protocols/ruida/samples.py), read as a real .rd."""
    return load_rd_bytes(write_rd(SAMPLES[name]()), Path(name)).job


def _attribute(machine: Machine, name: str) -> object:
    """Value of a final fact named in the mission (name already checked at load time)."""
    if name in _FLAGS:
        return getattr(machine, name)
    group, _, key = name.partition(".")
    if group == "run":  # at the start of the last finished cut; None without a cut
        run = machine.finished_run
        return getattr(run, key) if run is not None else None
    return getattr(machine, group).get(key)


def _in_order(actions: list[Action], specs: tuple[str, ...]) -> tuple[bool, str]:
    """Do the successful actions contain ``specs`` in order? Otherwise, the first one
    missing."""
    done = iter([a for a in actions if a.ok])
    for spec in specs:
        if not any(action.matches(spec) for action in done):
            return False, tr("manque ou hors d'ordre : {action}", action=spec)
    return True, ""


def _run_layer(expected: Expected, machine: Machine) -> tuple[Layer | None, str]:
    """Target layer in the last finished cut, or None and the reason."""
    run = machine.finished_run
    if run is None:
        return None, tr(NO_RUN)
    layer = run.layer(expected.layer)
    if layer is None:
        return None, tr("calque {layer} absent de la découpe", layer=expected.layer)
    return layer, ""


def _check_fill(expected: Expected, machine: Machine, material: Material) -> Check:
    """Expectation ``fill_outcome``: settings, autofocus and interval of the last finished cut
    (the interval is measured at start, ``RunRecord.intervals``). As in mission 3, the last
    engraving is judged alone (successive engravings not added up, assumed)."""
    layer, why = _run_layer(expected, machine)
    if layer is None:
        return Check(expected, False, why)
    run = machine.finished_run
    assert run is not None
    if layer.mode is not CutMode.FILL:
        return Check(expected, False, tr("calque découpé (Line), pas gravé (Fill)"))
    interval = run.interval(expected.layer)
    result = fill_outcome(material, machine.profile, layer, interval, run.focus)
    if result is None:
        return Check(expected, False, fill_problem(material, layer, interval))
    spacing = tr(", intervalle {interval:g} mm", interval=interval) if interval is not None else ""
    detail = tr(
        "{result} : {settings}{spacing}",
        result=tr(result.value), settings=settings_text(layer), spacing=spacing,
    )  # fmt: skip
    if not run.focus:
        detail += tr(", sans autofocus")
    return Check(expected, result.name == expected.value, detail)


def _check_on_sheet(expected: Expected, machine: Machine) -> Check:
    """Expectation ``cut_on_sheet``: box of the last finished cut, where it was made, entirely
    on the sheet in place at that moment."""
    run = machine.finished_run
    if run is None:
        return Check(expected, False, tr(NO_RUN))
    sheet = run.sheet  # the sheet at the time of the cut, not the one after
    if run.bounds is None or sheet is None:
        return Check(expected, False, tr("pas de plaque ou rien de découpé"))
    x0, y0, x1, y1 = run.bounds
    detail = tr(
        "découpe de ({x0:g} ; {y0:g}) à ({x1:g} ; {y1:g}) mm, plaque de ({sx0:g} ; {sy0:g}) à "
        "({sx1:g} ; {sy1:g}) mm",
        x0=x0, y0=y0, x1=x1, y1=y1, sx0=sheet.x, sy0=sheet.y,
        sx1=sheet.x + sheet.width, sy1=sheet.y + sheet.height,
    )  # fmt: skip
    return Check(expected, sheet.contains_box(x0, y0, x1, y1), detail)


def _check_frame_after_origin(expected: Expected, machine: Machine) -> Check:
    """Expectation ``frame_after_origin``: going back through the log from the last successful
    Start, a complete Frame comes before any Origin."""
    actions = [a for a in machine.actions if a.ok]
    starts = [i for i, a in enumerate(actions) if a.matches("start run")]
    if not starts:
        return Check(expected, False, tr("aucune découpe lancée"))
    for action in reversed(actions[: starts[-1]]):
        if action.name == "frame_done":
            return Check(expected, True, "")
        if action.name == "set_origin":
            return Check(expected, False, tr("origine posée après le dernier Frame"))
    return Check(expected, False, tr("aucun Frame avant Start"))


def _check(expected: Expected, machine: Machine, material: Material | None = None) -> Check:
    if expected.kind == "frame_after_origin":
        return _check_frame_after_origin(expected, machine)
    if expected.kind == "cut_on_sheet":
        return _check_on_sheet(expected, machine)
    if expected.kind == "fill_outcome":
        assert material is not None  # checked at load time
        return _check_fill(expected, machine, material)
    if expected.kind == "layer_outcome":
        layer, why = _run_layer(expected, machine)
        if layer is None:
            return Check(expected, False, why)
        assert material is not None and machine.finished_run is not None
        if layer.mode is CutMode.FILL:
            return Check(expected, False, tr("calque gravé (Fill), pas découpé"))
        # The last finished cut is scored, alone.
        result = run_outcome(material, machine.profile, machine.finished_run, expected.layer)
        if result is None:  # zero speed: Start would have refused it, as a precaution
            return Check(expected, False, tr("calque pas découpé"))
        detail = tr("{result} : {settings}", result=tr(result.value), settings=settings_text(layer))
        runs = machine.runs_on_sheet()
        sheet = sheet_outcome(material, machine.profile, runs, expected.layer)
        if len(runs) > 1 and sheet is not None:  # for information
            detail += tr(
                " ; plaque après {count} découpes : {result}",
                count=len(runs), result=tr(sheet.value),
            )  # fmt: skip
        if not machine.finished_run.focus:
            detail += tr(", sans autofocus")
        if not machine.finished_run.air:
            detail += tr(", sans air assisté")
        return Check(expected, result.name == expected.value, detail)
    if expected.kind == "layer_setting":
        layer, why = _run_layer(expected, machine)
        if layer is None:
            return Check(expected, False, why)
        value = getattr(layer, expected.name)
        low = expected.min if expected.min is not None else float("-inf")
        high = expected.max if expected.max is not None else float("inf")
        detail = tr("{name} : {value:.1f}", name=expected.name, value=value)
        return Check(expected, low <= value <= high, detail)
    if expected.kind == "state":
        ok = machine.state.name == str(expected.value)
        detail = "" if ok else tr("état final : {state}", state=tr(machine.state.value))
        return Check(expected, ok, detail)
    if expected.kind == "attribute":
        return Check(expected, _attribute(machine, expected.name) == expected.value)
    if expected.kind in ("actions_in_order", "action_done"):
        ok, detail = _in_order(machine.actions, expected.actions)
        return Check(expected, ok, detail if expected.kind == "actions_in_order" else "")
    if expected.kind == "never":
        done = [a for a in machine.actions if a.ok and a.matches(expected.actions[0])]
        if done:
            return Check(expected, False, tr("fait {count} fois", count=len(done)))
        if expected.after and not any(a.ok and a.matches(expected.after) for a in machine.actions):
            detail = tr("rien à noter : « {action} » jamais fait", action=expected.after)
            return Check(expected, False, detail)
        return Check(expected, True)
    refused = [a for a in machine.actions if not a.ok]
    if refused:
        detail = tr(
            "{count} refus, dont : {message}", count=len(refused), message=refused[0].message
        )
        return Check(expected, False, detail)
    if not machine.actions:
        return Check(expected, False, tr("aucune action faite"))
    return Check(expected, True)


EXAM_ID = "exam"


def exam_score(
    results: list[tuple[Mission, Score]], interrupted: bool = False
) -> tuple[Mission, Score]:
    """Overall score of an exam: the sum of the points out of the sum of the totals.
    Returned as an "exam" mission whose expectations are the missions taken: the log keeps it
    like the others (its corrections = the missions not fully passed)."""
    checks = tuple(
        Check(
            Expected(mission.id, "state", max(1, score.total),
                     tr("{title} : {points} / {total}", title=mission.title,
                        points=score.points, total=score.total)),
            score.points == score.total, "",
        )  # fmt: skip
        for mission, score in results
    )
    points = sum(score.points for _, score in results)
    total = sum(score.total for _, score in results)
    # The name before the colon: « Mission 1 : … » in French, “Mission 1: …” in English.
    titles = ", ".join(re.split(r" ?:", mission.title)[0] for mission, _ in results)
    title = (
        tr("Examen interrompu ({titles})", titles=titles)
        if interrupted
        else tr("Examen ({titles})", titles=titles)
    )
    exam = Mission(EXAM_ID, title, tr("missions enchaînées"), "")
    return exam, Score(points, total, checks)


def evaluate(mission: Mission, machine: Machine) -> Score:
    """Score the mission on the final state of the machine and on its log."""
    material = load_materials()[mission.start.material] if mission.start.material else None
    checks = tuple(_check(e, machine, material) for e in mission.expected)
    points = sum(c.expected.points for c in checks if c.ok)
    return Score(points, mission.total, checks)
