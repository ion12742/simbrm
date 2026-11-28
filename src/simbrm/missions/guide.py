"""Guided training: the Fab Lab procedure step by step, next to the panel.

A training is a YAML file stored with its machine (``machines/<machine>/guide.yaml``):

    title: "Guided training"
    source: "[FL] fab lab training guide §4"
    start: {power: off, switches: off, emergency_stop: on}   # like a mission (mission.py)
    steps:
      - id: key_1
        text: "Turn key no. 1."                 # what the student reads
        source: "[FL] §4, step 3"               # where the gesture comes from
        target: [key_1]                         # highlighted controls (see below)
        done: {fact: switch key_1}              # when the step is done

``done`` contains one of the two:

- ``action``: an action that succeeded **since the step became the current step**, written
  as in the missions ("press_enter reference", "jog_z down", "frame_done"…); a gesture done
  too early does not count: the procedure is learnt in order;
- ``fact``: a fact about the machine, true at this moment: ``emergency_stop_released``,
  ``switch <key>``, ``powered``, ``job_loaded``, ``sheet_placed``.

``target`` names what the window highlights: a panel key (its identifier in ``panel.yaml``),
``estop``, a key switch, ``power_button`` (reset button no. 2) or ``material`` (list of
materials). Empty: nothing to highlight (a menu, for example).

The steps are done in order; a step once done stays done (``GuideProgress``). Assumed: no
score and no log, this is practice; the missions are for self-assessment.

Texts shown to the student (title, source, text and source of the steps): a string, or a
``{fr: …, en: …}`` table, read at load time in the current language (``texts.pick``).
"""

from dataclasses import dataclass, field
from pathlib import Path

from simbrm.core.machine import Machine, MachineState
from simbrm.core.profile import MACHINES_DIR, ProfileError, read_yaml
from simbrm.missions.mission import (
    Mission,
    MissionError,
    Start,
    _check_action,
    _shown,
    _start,
    _text,
    _unknown,
)
from simbrm.texts import tr

FACTS = ("emergency_stop_released", "switch", "powered", "job_loaded", "sheet_placed")
_TOP_KEYS = {"title", "source", "start", "steps"}
_STEP_KEYS = {"id", "text", "source", "target", "done"}


@dataclass(frozen=True)
class Step:
    """A step of the training (already checked)."""

    id: str
    text: str
    source: str
    targets: tuple[str, ...] = ()
    action: str = ""  # action expected since the start of the step, or nothing
    fact: str = ""  # expected fact ("switch key_1"…), or nothing


@dataclass(frozen=True)
class Guide:
    """A guided training: start and steps."""

    title: str
    source: str
    start: Start = field(default_factory=Start)
    steps: tuple[Step, ...] = ()

    def as_mission(self) -> Mission:
        """The training seen as a mission with no expectations: used to prepare the machine
        (``mission.prepare``) and to notify the window, as at the start of a mission."""
        instructions = "\n".join(f"{n}. {s.text}" for n, s in enumerate(self.steps, 1))
        return Mission("training", self.title, self.source, instructions, self.start)


def _step(raw: object, where: str) -> Step:
    if not isinstance(raw, dict):
        raise MissionError(
            tr("{where} : une étape doit être une table (id, text, done…)", where=where)
        )
    _unknown(raw, _STEP_KEYS, where)
    targets = raw.get("target", []) or []
    if not isinstance(targets, list) or not all(isinstance(t, str) for t in targets):
        raise MissionError(tr("{where} : « target » doit être une liste de noms", where=where))
    done = raw.get("done")
    if not isinstance(done, dict) or len(done) != 1 or not {"action", "fact"} & set(done):
        raise MissionError(
            tr("{where} : « done » doit contenir « action » ou « fact »", where=where)
        )
    action = fact = ""
    if "action" in done:
        action = _check_action(str(done["action"]), f"{where}, done")
    else:
        fact = str(done["fact"])
        name = fact.split()[0] if fact.split() else ""
        if name not in FACTS or (name == "switch") != (len(fact.split()) == 2):
            raise MissionError(
                tr(
                    "{where} : fait « {fact} » inconnu ; choisir parmi {facts}",
                    where=where, fact=fact, facts=FACTS,
                )
            )  # fmt: skip
    return Step(
        id=_text(raw, "id", where),
        text=_shown(raw, "text", where),
        source=_shown(raw, "source", where),
        targets=tuple(targets),
        action=action,
        fact=fact,
    )


def load_guide(path: str | Path) -> Guide:
    """Read and check a training file; MissionError (in French) if it is badly written."""
    path = Path(path)
    try:
        raw = read_yaml(path, "formation")
    except ProfileError as error:
        raise MissionError(str(error)) from error
    where = str(path)
    if not isinstance(raw, dict):
        raise MissionError(
            tr("{where} : la formation doit être une table (title, steps…)", where=where)
        )
    _unknown(raw, _TOP_KEYS, where)
    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise MissionError(tr("{where} : « steps » doit être une liste non vide", where=where))
    steps = tuple(
        _step(item, tr("{where}, étape n° {number}", where=where, number=n))
        for n, item in enumerate(raw_steps, 1)
    )
    ids = [s.id for s in steps]
    if len(set(ids)) != len(ids):
        raise MissionError(tr("{where} : identifiant d'étape en double", where=where))
    return Guide(
        title=_shown(raw, "title", where),
        source=_shown(raw, "source", where),
        start=_start(raw.get("start"), f"{where}, start"),
        steps=steps,
    )


def machine_guide(machine: str) -> Guide | None:
    """The training of a machine (``machines/<machine>/guide.yaml``), or None."""
    path = MACHINES_DIR / machine / "guide.yaml"
    return load_guide(path) if path.is_file() else None


def _fact(machine: Machine, fact: str) -> bool:
    name, _, key = fact.partition(" ")
    if name == "emergency_stop_released":
        return not machine.emergency_stop
    if name == "switch":
        return bool(machine.switches.get(key))
    if name == "powered":
        return machine.state is not MachineState.OFF
    if name == "job_loaded":
        return machine.job is not None
    return machine.sheet is not None  # sheet_placed


class GuideProgress:
    """Student progress: steps done, in order, and current step."""

    def __init__(self, guide: Guide, machine: Machine) -> None:
        self.guide = guide
        self.machine = machine
        self.done = 0  # number of steps done
        self._since = 0  # index in the action log at the start of the current step

    def restart(self) -> None:
        """Start again from the beginning (after ``prepare``, which empties the action log)."""
        self.done = 0
        self._since = len(self.machine.actions)

    @property
    def current(self) -> Step | None:
        """The step to do, or None when everything is done."""
        steps = self.guide.steps
        return steps[self.done] if self.done < len(steps) else None

    def _done_at(self, step: Step) -> int | None:
        """Index in the log where the step is done (the next step counts the actions after it),
        or None. A true fact counts from now on."""
        actions = self.machine.actions
        if step.fact:
            return len(actions) if _fact(self.machine, step.fact) else None
        for index in range(self._since, len(actions)):
            if actions[index].ok and actions[index].matches(step.action):
                return index + 1
        return None

    def update(self) -> bool:
        """Advance by as many done steps as possible; true if something changed."""
        before = self.done
        while (step := self.current) is not None and (at := self._done_at(step)) is not None:
            self.done += 1
            self._since = at
        return self.done != before
