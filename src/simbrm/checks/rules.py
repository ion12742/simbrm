"""Error checker: the rules that spot oversights and dangerous settings.

Each rule has an identifier, a severity, a "why" and a "how to fix", with its source. It
looks at the machine state and the loaded job, and returns zero, one or several findings
(``Finding``). The checker prevents nothing: it explains. It is the machine
(core/machine.py) that refuses what it cannot do.

Severities:

- ``INFO``: good to know, nothing serious;
- ``WARNING`` ("attention"): the result may be bad;
- ``BLOCKING`` ("bloquante"): do not start the cut until it is fixed.

Sources: [FL] fab lab training guide, [FL+] fab lab advanced guide, [M p.N] BRM manual
(page N), [SIM] choice of the simulator. The severity of each rule is a teaching choice: unless
a source is given, it is **assumed** (the ``source`` field says so).
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from math import ceil

from simbrm.core.job import CutMode, Job, StartFrom
from simbrm.core.machine import ALARM_EMERGENCY_STOP, Machine, MachineState
from simbrm.texts import N_, tr


class Severity(Enum):
    """Severity of a finding; the value is the French label (translated at display)."""

    INFO = N_("info")
    WARNING = N_("attention")
    BLOCKING = N_("bloquante")


@dataclass(frozen=True)
class Finding:
    """A finding: which rule, what exactly, why, how to fix (texts in the current
    language)."""

    rule_id: str
    severity: Severity
    message: str
    why: str
    fix: str
    source: str


@dataclass(frozen=True)
class Rule:
    """A checker rule. ``detect`` returns the messages of the findings (empty = nothing),
    already translated; ``why``, ``fix`` and ``source`` are marked ``N_``, translated by
    ``run``."""

    id: str
    severity: Severity
    why: str
    fix: str
    source: str
    detect: Callable[[Machine], list[str]]

    def run(self, machine: Machine) -> list[Finding]:
        return [
            Finding(
                self.id, self.severity, message, tr(self.why), tr(self.fix), tr(self.source)
            )
            for message in self.detect(machine)
        ]


# --- Detectors ----------------------------------------------------------------------------------

_NOT_HOMED = (MachineState.NOT_HOMED, MachineState.AWAIT_ENTER)


def _homing(machine: Machine) -> list[str]:
    """Homing to do: before the first one, in alarm, after an emergency stop."""
    if machine.state is MachineState.OFF:
        return []
    if machine.alarm_code == ALARM_EMERGENCY_STOP and machine.state is MachineState.AWAIT_ENTER:
        # Released and powered again by reset button no. 2: the message remains to be cleared.
        return [
            tr(
                "après l'arrêt d'urgence : Enter efface le message, puis HOME et Enter (prise "
                "de référence)"
            )
        ]
    if machine.emergency_stop or machine.alarm_code == ALARM_EMERGENCY_STOP:
        # Pressed, or released but not yet powered again: the whole procedure ([M p.43]).
        return [
            tr(
                "arrêt d'urgence enfoncé : le déverrouiller d'un quart de tour, puis le bouton "
                "reset n° 2 du panneau latéral, Enter (efface le message), HOME et Enter "
                "(prise de référence)"
            )
        ]
    if machine.state in _NOT_HOMED or machine.state is MachineState.ALARM or machine.head is None:
        return [tr("la prise de référence n'est pas faite")]
    return []


def _powered_with_job(machine: Machine) -> Job | None:
    """The loaded job, if the machine is powered (otherwise nothing to check)."""
    if machine.state is MachineState.OFF:
        return None
    return machine.job


def _autofocus(machine: Machine) -> list[str]:
    if _powered_with_job(machine) is None or machine.focus_done:
        return []
    if machine.head is not None and machine.bed_z is None:
        # Homing done by HOME (X and Y) only: the bed cannot move yet.
        return [
            tr("l'autofocus n'est pas fait (position du lit inconnue : faire Reset puis Enter)")
        ]
    return [tr("l'autofocus n'est pas fait")]


def _extractor(machine: Machine) -> list[str]:
    if _powered_with_job(machine) is not None and not machine.peripherals["extractor"]:
        return [tr("l'extracteur est éteint")]
    return []


def _out_of_area(machine: Machine) -> list[str]:
    job = _powered_with_job(machine)
    if job is None:
        return []
    area = machine.profile
    offset = machine.placement_offset()  # job placed according to its origin
    if offset is None:
        return []  # unknown origin: see the "user_origin" rule
    dx, dy = offset
    boxes = [
        (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
        for b in (job.bounds(True), job.bounds(False))
        if b is not None
    ]
    if not boxes:
        return []
    # A single finding, over all the paths and moves.
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    if area.contains(x0, y0) and area.contains(x1, y1):
        return []
    return [
        tr(
            "travail hors de la zone de travail : ({x0:g} ; {y0:g}) – ({x1:g} ; {y1:g}) mm, "
            "zone 0 – {area_x:g} × {area_y:g} mm",
            x0=x0, y0=y0, x1=x1, y1=y1, area_x=area.area_x, area_y=area.area_y,
        )
    ]  # fmt: skip


def _user_origin(machine: Machine) -> list[str]:
    job = _powered_with_job(machine)
    if job is None or job.start_from is not StartFrom.USER_ORIGIN or machine.user_origin:
        return []
    return [tr("travail en « User Origin » : origine non posée (touche Origin)")]


def _off_sheet(machine: Machine) -> list[str]:
    job = _powered_with_job(machine)
    sheet = machine.sheet
    offset = machine.placement_offset()
    if job is None or sheet is None or offset is None:
        return []
    bounds = job.bounds(True)  # laser-on paths only: moves may go outside
    if bounds is None:
        return []
    dx, dy = offset
    x0, y0, x1, y1 = bounds[0] + dx, bounds[1] + dy, bounds[2] + dx, bounds[3] + dy
    if sheet.contains_box(x0, y0, x1, y1):
        return []
    return [
        tr(
            "travail hors de la plaque : ({x0:g} ; {y0:g}) – ({x1:g} ; {y1:g}) mm, plaque "
            "({sx0:g} ; {sy0:g}) – ({sx1:g} ; {sy1:g}) mm",
            x0=x0, y0=y0, x1=x1, y1=y1, sx0=sheet.x, sy0=sheet.y,
            sx1=sheet.x + sheet.width, sy1=sheet.y + sheet.height,
        )
    ]  # fmt: skip


def _air_assist(machine: Machine) -> list[str]:
    # Assumed: also reported for an engraving (Fill, ramp), where air matters less.
    if _powered_with_job(machine) is None or machine.peripherals["air"]:
        return []
    return [tr("air assisté coupé : les bords risquent de brûler")]


def _extraction_outlet(machine: Machine) -> list[str]:
    """Extraction outlet according to the job: low for a cut, high for an engraving. Mixed
    job (engraving and cut): nothing (assumed)."""
    job = _powered_with_job(machine)
    if job is None:
        return []
    used = {layer.mode for layer in job.layers if layer.segments(laser_on=True)}
    high = machine.peripherals["extraction_high"]
    if used == {CutMode.FILL} and not high:
        return [tr("gravure avec la sortie basse de l'aspiration : ouvrir la sortie haute")]
    if used == {CutMode.LINE} and high:
        return [
            tr(
                "découpe avec la sortie haute de l'aspiration : ouvrir la sortie basse "
                "(calques Line pris pour une découpe, supposé)"
            )
        ]
    return []


def _fumes(machine: Machine) -> list[str]:
    left = ceil(machine.extraction_left)  # like the progress line
    if left <= 0:
        return []
    messages = []
    if not machine.peripherals["lid_closed"]:
        messages.append(
            tr("capot ouvert pendant l'extraction : attendre encore {left} s", left=left)
        )
    # Extractor off: already reported (blocking) by the "extractor" rule if a job is
    # loaded; here only without a job.
    if not machine.peripherals["extractor"] and _powered_with_job(machine) is None:
        messages.append(
            tr("extracteur coupé pendant l'extraction ({left} s restantes)", left=left)
        )
    return messages


def _cut_speed(machine: Machine) -> list[str]:
    job = _powered_with_job(machine)
    if job is None:
        return []
    limit = machine.profile.recommended_cut_speed
    cut_layers = {stroke.layer for stroke in job.strokes if stroke.laser_on}
    # Only Line layers: a Fill engraving normally goes much faster.
    fast = [
        layer for layer in job.layers
        if layer.index in cut_layers and layer.mode is CutMode.LINE and layer.speed > limit
    ]  # fmt: skip
    if len(fast) > 3:  # a test grid: a single line, so as not to drown the others
        numbers = ", ".join(str(layer.index) for layer in fast)
        return [
            tr(
                "calques {numbers} : vitesse > {limit:g} mm/s conseillés "
                "(si ce sont des découpes)",
                numbers=numbers, limit=limit,
            )
        ]  # fmt: skip
    return [
        tr(
            "calque {index} : vitesse {speed:g} mm/s > {limit:g} mm/s conseillés "
            "(si ce calque est une découpe)",
            index=layer.index, speed=layer.speed, limit=limit,
        )
        for layer in fast
    ]  # fmt: skip


def power_min_problems(job: Job, expected: float) -> list[str]:
    """Cut layers whose Power Min is not the Fab Lab value (``power_min`` rule and "before
    sending" checklist)."""
    cut_layers = {stroke.layer for stroke in job.strokes if stroke.laser_on}
    return [
        tr(
            "calque {index} : Power Min {value:.1f} % au lieu de {expected:.1f} %",
            index=layer.index, value=layer.power_min, expected=expected,
        )
        for layer in job.layers
        if layer.index in cut_layers and abs(layer.power_min - expected) > 0.05
    ]


def _power_min(machine: Machine) -> list[str]:
    job = _powered_with_job(machine)
    expected = machine.profile.fab_lab_power_min
    if job is None or expected is None:
        return []  # Fab Lab value unknown: rule inactive (provisional)
    if job.source != "ruida":
        # Only jobs coming from the Ruida protocol: G-code has no Power Min (assumed).
        return []
    return power_min_problems(job, expected)


def _layer_without_cut(machine: Machine) -> list[str]:
    job = _powered_with_job(machine)
    if job is None:
        return []
    return [
        tr("calque {index} : aucun tracé à couper", index=layer.index)
        for layer in job.layers
        if not any(stroke.laser_on for stroke in layer.strokes)
    ]


# --- The v1 rules -------------------------------------------------------------------------------

RULES: tuple[Rule, ...] = (
    Rule(
        "homing",
        Severity.BLOCKING,
        N_("Sans prise de référence, la machine ne sait pas où est la tête : elle refuse de "
           "bouger."),
        N_("Appuyer sur Reset, puis sur Enter (procédure du Fab Lab)."),
        N_("[FL] guide de formation du fab lab §4 ; arrêt d'urgence : [M p.35-43]"),
        _homing,
    ),
    Rule(
        "autofocus",
        Severity.BLOCKING,
        N_("Sans autofocus, le faisceau n'est pas net sur le matériau : la découpe ne traverse pas "
           "ou brûle les bords."),
        N_("Descendre un peu le lit (Z−), placer la tête au-dessus du matériau, puis Focus et "
           "Enter."),
        N_("[FL] guide de formation du fab lab §4 (« obligatoire avant la découpe »)"),
        _autofocus,
    ),
    Rule(
        "extractor",
        Severity.BLOCKING,  # assumed: severity chosen for safety (fumes)
        N_("Sans extracteur, les fumées de découpe restent dans la machine et dans la salle."),
        N_("Allumer l'extracteur avant de lancer la découpe."),
        N_("[SIM] gravité supposée (sécurité : fumées)"),
        _extractor,
    ),
    Rule(
        "air_assist",
        Severity.WARNING,  # assumed
        N_("L'air assisté chasse les flammes et les fumées du trait : sans lui, les bords brûlent "
           "plus tôt et la lentille se salit."),
        N_("Allumer l'air assisté avant de lancer la découpe."),
        N_("[SIM] air assisté ; effet et gravité supposés"),
        _air_assist,
    ),
    Rule(
        "extraction_outlet",
        Severity.WARNING,  # assumed
        N_("L'aspiration a deux sorties : la basse aspire sous la plaque pendant la découpe, la "
           "haute aspire au-dessus pendant la gravure."),
        N_("Choisir la sortie de l'aspiration selon le travail (case « aspiration haute »)."),
        N_("Manuel d'installation BRM Pro 1300 ; rôle des sorties résumé et gravité supposés"),
        _extraction_outlet,
    ),
    Rule(
        "fumes",
        Severity.WARNING,  # assumed
        N_("Après une découpe, l'extracteur aspire encore les fumées un moment (extraction "
           "temporisée) : ouvrir le capot trop tôt, ou couper l'extracteur, les laisse sortir."),
        N_("Attendre la fin de l'extraction, capot fermé et extracteur allumé."),
        N_("[SIM] extraction temporisée ; durée de 20 s et gravité supposées"),
        _fumes,
    ),
    Rule(
        "out_of_area",
        Severity.BLOCKING,
        N_("La tête ne peut pas sortir de la zone de travail ; dans le simulateur, la machine se "
           "met en alarme (supposé pour la vraie BRM)."),
        N_("Déplacer le dessin dans LightBurn pour qu'il tienne dans le plateau (Start From = "
           "Absolute Coords)."),
        N_("[FL] guide de formation du fab lab §4 (130 × 90 cm, Absolute Coords) ; "
           "gravité supposée"),
        _out_of_area,
    ),
    Rule(
        "off_sheet",
        Severity.WARNING,  # assumed: the machine cuts anyway, into empty space or the bed
        N_("Une partie du travail tombe à côté de la plaque : le laser coupe dans le vide, sur le "
           "plateau ou sur la grille ; la pièce sera incomplète."),
        N_("Déplacer la plaque (glisser sur le plateau, menu Plaque) ou le dessin dans LightBurn ; "
           "en User Origin, reposer l'origine (flèches, Origin)."),
        N_("[SIM] plaques virtuelles ; gravité supposée"),
        _off_sheet,
    ),
    Rule(
        "user_origin",
        Severity.BLOCKING,
        N_("Un travail en « User Origin » part du point posé avec la touche Origin ; sans ce "
           "point, la machine ne sait pas où le placer (Start et Frame sont refusés, supposé)."),
        N_("Amener la tête au coin voulu de la plaque, puis appuyer sur Origin."),
        N_("[M p.32-33] touche Origin ; [FL+] guide avancé du fab lab (origines) ; "
           "refus supposé"),
        _user_origin,
    ),
    Rule(
        "cut_speed",
        Severity.WARNING,
        N_("Au-delà de la vitesse conseillée, la découpe risque de ne pas traverser."),
        N_("Baisser la vitesse du calque dans LightBurn, sous la vitesse conseillée de la "
           "machine."),
        N_("[SIM] vitesse max conseillée BRM ; gravité supposée"),
        _cut_speed,
    ),
    Rule(
        "power_min",
        Severity.WARNING,
        N_("Le Fab Lab demande de ne pas changer Power Min."),
        N_("Remettre Power Min à la valeur du Fab Lab dans LightBurn."),
        N_("[FL] guide de formation du fab lab §4 (« ne pas changer Power Min ») ; "
           "gravité supposée"),
        _power_min,
    ),
    Rule(
        # Assumed: a layer with "Output off" is not sent by LightBurn (to be confirmed on a
        # real capture); the rule only sees a declared layer without a cut path.
        # The "Output off" oversight is in the "before sending" checklist
        # (checks/before_sending.py).
        "layer_without_cut",
        Severity.INFO,
        N_("Ce calque est déclaré dans le fichier mais ne contient aucun tracé à couper : il ne "
           "sera pas découpé."),
        N_("Vérifier dans LightBurn le contenu du calque et sa sortie (Output sur on) si on veut "
           "le découper."),
        N_("[FL] guide de formation du fab lab §4 (« Output sur off = couleur non découpée ») ; "
           "règle et gravité supposées"),
        _layer_without_cut,
    ),
)


def checks_signature(machine: Machine) -> tuple:
    """Everything the rules read, in one tuple: if nothing changed, neither did the findings.

    To keep up to date with the rules (the interface uses it so as not to recompute
    everything at each animation frame).
    """
    m = machine
    return (
        m.state, id(m.job), m.focus_done, m.head is None, m.bed_z is None,
        m.placement_offset(), m.user_origin is None,
        tuple(m.peripherals.values()), m.emergency_stop, m.alarm_code,
        m.profile.fab_lab_power_min, m.sheet, ceil(m.extraction_left),
        # Settings read by _cut_speed and _power_min.
        tuple((ly.index, ly.speed, ly.power_min, ly.power_max, ly.mode) for ly in m.job.layers)
        if m.job is not None else (),
    )  # fmt: skip


def run_checks(machine: Machine, rules: tuple[Rule, ...] = RULES) -> list[Finding]:
    """All findings, the most serious first (in rule order for equal severity)."""
    order = {Severity.BLOCKING: 0, Severity.WARNING: 1, Severity.INFO: 2}
    findings = [finding for rule in rules for finding in rule.run(machine)]
    return sorted(findings, key=lambda f: order[f.severity])
