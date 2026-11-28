"""Checklist "before sending": the five points of the Fab Lab guide, checked on the
received job and on the machine.

Points ([FL] fab lab training guide §4): Start From = Absolute Coords; do not change Power
Min; Output off for a color that must not be cut; Frame before cutting; autofocus
required.

Each point has a status:

- ``OK``: checked on the job or the machine;
- ``TODO``: to do (Frame, autofocus) or to fix in LightBurn (Start From…);
- ``CHECK``: to be checked by the student; the simulator cannot know it. A layer with
  "Output off" is not sent: it does not appear in the received job. So the received layers
  are shown, to compare with LightBurn. Same for Power Min while the Fab Lab value is
  unknown (to be confirmed), or for a G-code job (no Power Min).

Each point links to its card (``cards.yaml``).
"""

from dataclasses import dataclass
from enum import Enum

from simbrm.checks.rules import power_min_problems
from simbrm.core.job import StartFrom
from simbrm.core.machine import FRAME_DONE, Machine, MachineState
from simbrm.texts import N_, color_text, tr


class Status(Enum):
    """Status of a checklist point, with its mark."""

    OK = "✓"
    TODO = "✗"
    CHECK = "?"


@dataclass(frozen=True)
class Item:
    """A checklist point: label, status, detail (in the current language), card to read."""

    label: str
    status: Status
    detail: str
    card: str

    def text(self) -> str:
        return tr(
            "{mark} {label} : {detail}", mark=self.status.value, label=self.label,
            detail=self.detail,
        )  # fmt: skip


NO_JOB = N_("aucun travail reçu")
_LOADS = ("load_job", "load_from_memory")  # actions that load a job


_START_FROM_NAMES = {
    StartFrom.ABSOLUTE: "Absolute Coords",
    StartFrom.CURRENT_POSITION: "Current Position",
    StartFrom.USER_ORIGIN: "User Origin",
}


def _start_from(machine: Machine) -> Item:
    label, card = "Start From = Absolute Coords", "start_from"
    job = machine.job
    if job is None:
        return Item(label, Status.TODO, tr(NO_JOB), card)
    if job.source != "ruida":
        detail = tr("travail en G-code : Start From à vérifier dans LightBurn")
        return Item(label, Status.CHECK, detail, card)
    if job.start_from is StartFrom.ABSOLUTE:
        return Item(label, Status.OK, tr("travail reçu en Absolute Coords"), card)
    name = _START_FROM_NAMES.get(job.start_from, str(job.start_from))
    detail = tr("travail reçu en {name} : choisir Absolute Coords", name=name)
    return Item(label, Status.TODO, detail, card)


def _power_min_item(machine: Machine) -> Item:
    label, card = tr("Power Min non changée"), "power_min"
    job = machine.job
    if job is None:
        return Item(label, Status.TODO, tr(NO_JOB), card)
    if job.source != "ruida":
        detail = tr("travail en G-code : Power Min à vérifier dans LightBurn")
        return Item(label, Status.CHECK, detail, card)
    expected = machine.profile.fab_lab_power_min
    if expected is None:
        values = ", ".join(
            tr("calque {index} : {power:g} %", index=x.index, power=x.power_min)
            for x in job.layers
        )
        return Item(
            label, Status.CHECK,
            tr("reçu {values} ; valeur du Fab Lab à confirmer : ne pas la changer", values=values),
            card,
        )  # fmt: skip
    problems = power_min_problems(job, expected)
    if problems:
        return Item(label, Status.TODO, " ; ".join(problems), card)
    return Item(label, Status.OK, tr("valeur du Fab Lab sur chaque calque"), card)


def _output(machine: Machine) -> Item:
    label, card = tr("Output : seules les couleurs à découper"), "output"
    job = machine.job
    if job is None:
        return Item(label, Status.TODO, tr(NO_JOB), card)
    if job.source != "ruida":
        detail = tr("travail en G-code : pas de couleurs ; Output à vérifier")
        return Item(label, Status.CHECK, detail, card)
    cut = {stroke.layer for stroke in job.strokes if stroke.laser_on}
    received = ", ".join(
        tr("calque {index} ({color})", index=x.index, color=color_text(x.color))
        if x.index in cut
        else tr("calque {index} ({color}, vide)", index=x.index, color=color_text(x.color))
        for x in job.layers
    )
    return Item(
        label, Status.CHECK,
        tr(
            "reçus : {received} ; une couleur absente est sur Output off",
            received=received or tr("aucun calque"),
        ),
        card,
    )  # fmt: skip


def _framed(machine: Machine) -> bool:
    """Frame run to the end since the last loading of the job (file, link or panel memory);
    the action log is read backwards, down to the loading."""
    user_origin = machine.job is not None and machine.job.start_from is StartFrom.USER_ORIGIN
    for action in reversed(machine.actions):
        if action.name == FRAME_DONE:
            return True
        if action.ok and action.name in _LOADS:
            return False
        if user_origin and action.ok and action.name == "set_origin":
            return False  # origin set again: the frame has moved
    return False


def _frame(machine: Machine) -> Item:
    label, card = tr("Frame avant de découper"), "frame"
    if machine.job is None:
        return Item(label, Status.TODO, tr(NO_JOB), card)
    if _framed(machine):
        return Item(label, Status.OK, tr("cadre parcouru jusqu'au bout"), card)
    return Item(label, Status.TODO, tr("touche Frame, et la laisser aller au bout"), card)


def _autofocus(machine: Machine) -> Item:
    label, card = "Autofocus", "autofocus"
    if machine.state is MachineState.OFF:
        detail = tr("machine éteinte : à refaire après l'allumage")
        return Item(label, Status.TODO, detail, card)
    if machine.head is not None and machine.bed_z is None:  # like the "autofocus" rule
        detail = tr("position du lit inconnue : faire Reset puis Enter")
        return Item(label, Status.TODO, detail, card)
    if machine.focus_done:
        return Item(label, Status.OK, tr("fait"), card)
    return Item(label, Status.TODO, tr("Z−, tête sur la plaque, Focus puis Enter"), card)


def before_sending(machine: Machine) -> list[Item]:
    """The five points, in the order of the Fab Lab guide."""
    return [
        _start_from(machine),
        _power_min_item(machine),
        _output(machine),
        _frame(machine),
        _autofocus(machine),
    ]
