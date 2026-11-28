"""Types and constants of the virtual machine (moved out of core/machine.py unchanged):
states, errors, alarm and alert codes, peripherals, launched cut (``RunRecord``), action log
(``Action``, ``_logged`` decorator).

``core/machine.py`` re-exports them all: ``from simbrm.core.machine import …`` works as
before."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from functools import wraps
from typing import TYPE_CHECKING

from simbrm.core.job import Job, Layer
from simbrm.core.motion import MotionPlan
from simbrm.core.sheet import Sheet
from simbrm.texts import N_

if TYPE_CHECKING:  # annotation only: no circular import
    from simbrm.core.machine import Machine


class MachineState(Enum):
    """Machine state; the value is the French label.

    The English screen titles (Idle, Run, Pause, Finish…) are in the panel
    (``state_labels`` in panel.yaml).
    """

    OFF = N_("hors tension")
    NOT_HOMED = N_("référence non faite")
    AWAIT_ENTER = N_("attente Enter")
    READY = N_("prête")
    FRAMING = N_("cadrage")
    JOGGING = N_("déplacement manuel")  # arrows at the speed of the Speed key
    RUNNING = N_("découpe")
    PAUSED = N_("pause")
    FINISHED = N_("fin")
    ALARM = N_("alarme")


class TransitionError(RuntimeError):
    """Action refused in the current state."""


# Clock speeds offered.
CLOCK_SPEEDS = (1.0, 10.0)

# Alarm codes; the displayed text comes from the panel (panel.yaml, alarm_texts).
ALARM_OUT_OF_AREA = "out_of_area"
ALARM_EMERGENCY_STOP = "emergency_stop"

# Pause alerts, by code (``ALERT_CODES``); their screen text is in the profile
# (``alerts``: the core does not know the BRM texts).
WATER_ERROR = "water"  # chiller stopped during a cut ([M p.43])
# Lid opened during a movement: immediate stop (lid with a magnetic contact, BRM manual
# p.14); firing and cutting with the lid open are refused (assumed).
LID_OPEN = "lid"
ALERT_CODES = frozenset({WATER_ERROR, LID_OPEN})

# Peripherals: identifier → label. "lid_closed" is true when the lid is closed.
PERIPHERALS = {
    "chiller": N_("refroidisseur"),
    "extractor": N_("extracteur"),
    "air": N_("air"),
    "lid_closed": N_("capot fermé"),
    # Upper extraction outlet open (otherwise the lower one): BRM Pro 1300 installation
    # manual (BRM_InstallatieHandleiding_Pro_1300.pdf): lower outlet for cutting, upper
    # outlet for engraving.
    "extraction_high": N_("aspiration haute (gravure)"),
}
# Peripherals off at start (the others are on, provisional): the lower extraction outlet,
# the one for cutting, is open (assumed).
PERIPHERALS_OFF_AT_START = frozenset({"extraction_high"})

# Choices of the "Axis reset" menu, in the order of the manual ([M p.35-43]).
HOME_CHOICES = ("X", "Y", "Z", "XY")

_POWERED = tuple(s for s in MachineState if s is not MachineState.OFF)
# State groups shared with the panel, the window and the link (each module used to have its
# own copy, sometimes under the same name with a different content).
IDLE_STATES = (MachineState.READY, MachineState.FINISHED)  # stopped, homing done
# Stopped as far as the panel is concerned: like ``IDLE_STATES``, and also before homing.
AT_REST_STATES = (*IDLE_STATES, MachineState.NOT_HOMED)
CUTTING_STATES = (MachineState.RUNNING, MachineState.PAUSED)  # a cut is in progress
# The head moves with time (the clock must run): cut, Frame, arrows.
ADVANCING_STATES = (MachineState.RUNNING, MachineState.FRAMING, MachineState.JOGGING)
_IDLE = IDLE_STATES
_MOVING = (*CUTTING_STATES, MachineState.FRAMING)
_STOPPABLE = (*_MOVING, MachineState.JOGGING)  # Stop and Esc stop these movements


@dataclass
class Activity:
    """Movement in progress (framing, cut or arrows): its plan and the elapsed time."""

    plan: MotionPlan
    is_job: bool  # true for a cut, false for a framing or an arrow movement
    elapsed: float = 0.0
    # Framing requested by LightBurn: not logged as "frame_done", which counts the Frame
    # done on the panel, as the Fab Lab procedure requires.
    remote: bool = False

    @property
    def remaining(self) -> float:
        """Remaining time (s)."""
        return self.plan.remaining(self.elapsed)

    @property
    def progress(self) -> float:
        """Progress from 0 to 1."""
        return self.plan.progress(self.elapsed)



# Laser key: duration of a shot. Assumed: one short pulse per press (the manual only says
# "shooting with the laser" [M p.32-33]). To be confirmed: firing as long as the key is held,
# or a duration set in the RDC parameters?
LASER_PULSE_S = 0.1


@dataclass(frozen=True)
class Mark:
    """Mark left on the sheet by a shot of the Laser key."""

    x: float
    y: float
    power: float  # % (power of the Laser key, set by Max Power)
    focus: bool  # autofocus done at the time of the shot (marks do not count in the energy)


@dataclass(frozen=True)
class RunRecord:
    """Settings of a cut at its launch (used by the missions): autofocus, air, layer
    settings (without their paths), overlapping paths, position and sheet. Used for the cut
    in progress (``current_run``) as well as for the last one that ran to the end
    (``finished_run``)."""

    focus: bool
    layers: tuple[Layer, ...]
    # Focus offset at launch (mm, + = surface too high), or None if it is not known
    # (no sheet); the material result stays binary (autofocus or not).
    defocus: float | None = None
    air: bool = True  # air assist on at launch
    # Overlapping paths per layer: a segment cut n times in this job.
    repeats: tuple[tuple[int, tuple[int, int]], ...] = ()
    # Job offset at this launch (origin): two cuts only add up if their paths are at the
    # same place.
    offset: tuple[float, float] | None = None
    # Interval of the Fill layers engraved at this launch (mm), measured on their lines
    # before they are removed: the correction does not re-read the job loaded afterwards.
    intervals: tuple[tuple[int, float | None], ...] = ()
    # Bounding box of the lit paths, placed (mm, x0, y0, x1, y1), at this launch: where the
    # cut really happened on the bed.
    bounds: tuple[float, float, float, float] | None = None
    sheet: Sheet | None = None  # sheet in place at this launch
    # Upper extraction outlet open at launch: the missions record the outlet of the cut
    # that was done, not the one chosen afterwards.
    extraction_high: bool = False

    def interval(self, index: int) -> float | None:
        """Scan interval of a Fill layer of this cut, or None."""
        return dict(self.intervals).get(index)

    def repeat(self, index: int) -> tuple[int, int]:
        """Passes of a layer due to overlapping paths: (least, most repeated)."""
        return dict(self.repeats).get(index, (1, 1))

    def layer(self, index: int) -> Layer | None:
        return next((layer for layer in self.layers if layer.index == index), None)


@dataclass(frozen=True)
class Action:
    """An action on the machine, kept in the log (used by the missions).

    ``name`` is the method name ("press_reset", "set_switch"…), ``args`` its parameters as
    short text (a job is recorded by its name). ``ok`` is false if the action was refused;
    ``message`` then says why. ``state``: machine state afterwards.
    """

    name: str
    args: tuple[str, ...]
    ok: bool
    message: str
    state: str

    def matches(self, spec: str) -> bool:
        """True if the action matches "name" or "name param1 param2…" (start of the
        parameters)."""
        name, *args = spec.split()
        return self.name == name and list(self.args[: len(args)]) == args


def _brief(value: object) -> str:
    """Action parameter as short text: the name of a job, "on" / "off" for a boolean, a
    number without useless zeros (10.0 → "10"), a list by its length (the LightBurn
    "Frame" moves), otherwise its value."""
    if isinstance(value, Job):
        return value.name or "travail"
    if isinstance(value, list):
        return f"{len(value)} élément(s)"
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, int | float):
        return f"{value:g}"
    return str(value)


# Names of the actions recorded in the log (filled by ``_logged``), plus the two end-of-movement
# events recorded by the machine itself (see ``LOGGED_ACTIONS`` after the class).
_LOGGED: set[str] = set()
FRAME_DONE = "frame_done"  # framing (Frame) run to the end
JOB_DONE = "job_done"  # cut run to the end
CHILLER_FAULT = "chiller_fault"  # scheduled chiller failure (mission 5)


def _logged(method: Callable) -> Callable:
    """Record each call of the action in the ``Machine.actions`` log, refusals included.

    - An action called by another one (for example ``power_on`` by reset button no. 2)
      is not recorded a second time: the log keeps what the student did.
    - Refusal (``TransitionError``): recorded, with its reason. An action that puts the
      machine in alarm (Frame or Start out of area…) is recorded as failed, with the alarm
      message; except the emergency stop, whose purpose that is.
    - The other errors (``ValueError`` of an unknown key…) are program errors, not student
      errors: they are not recorded.
    - An action may state what it did (``self._log_note``): Start records "run", "pause"
      or "resume"; Enter records what it confirmed.
    """
    _LOGGED.add(method.__name__)

    @wraps(method)
    def wrapper(self: "Machine", *args: object, **kwargs: object) -> object:
        if self._in_action:
            return method(self, *args, **kwargs)
        texts = tuple(_brief(a) for a in (*args, *kwargs.values()))
        before = self.state
        self._in_action = True
        self._log_note = None
        try:
            result = method(self, *args, **kwargs)
        except TransitionError as error:
            self.actions.append(Action(method.__name__, texts, False, str(error), self.state.name))
            raise
        finally:
            self._in_action = False
        if self._log_note is not None:
            texts = self._log_note
        alarm = (
            self.state is MachineState.ALARM
            and before is not MachineState.ALARM
            and method.__name__ != "press_emergency_stop"
        )
        message = self.alarm_message if alarm else ""
        self.actions.append(Action(method.__name__, texts, not alarm, message, self.state.name))
        return result

    return wrapper
