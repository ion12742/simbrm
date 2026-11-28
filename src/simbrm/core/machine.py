"""Virtual machine: states, transitions and simulation clock.

States (``MachineState``) and allowed transitions:

    off ──power on──▶ not homed ──Reset──▶ await Enter ──Enter──▶ ready
    ready ──Frame──▶ framing ──(end of frame)──▶ ready
    ready or finished ──arrow──▶ manual move ──(arrival)──▶ the previous state
    ready ──Start──▶ cutting ⇄ pause (Start/Pause) ; cutting ──(end)──▶ finished
    cutting, pause, framing, moving ──Stop──▶ ready ; "finished" behaves like "ready"
    any powered state ──problem──▶ alarm ──Reset──▶ await Enter
    emergency stop ──▶ alarm ──unlock, reset button no. 2──▶ await Enter ──Enter──▶
        not homed ──HOME, Enter──▶ ready

Rule taken from the Fab Lab procedure ([FL] fab lab training guide §4): no movement before
homing, which is done by **Reset then Enter**.

Assumed (base version, to be confirmed on the BRM):

- the split "Reset prepares, Enter does the homing" is a reading of the Fab Lab procedure;
  the manual [M p.32-33] rather says that Reset starts the homing. Homing is instantaneous and
  puts the head at machine zero (0, 0);
- leaving an alarm: Reset then Enter homes again. After an emergency stop, the manual [M p.35-43]
  describes Reset, then Enter which clears the message, then HOME for the homing;
- after Finished or Stop, the head stays where it is (the Ruida may have a setting to return to
  the origin at the end of a job, to be confirmed in the user parameters).

An action forbidden in the current state raises ``TransitionError`` with a message in French,
without changing anything. Leaving the work area puts the machine in **alarm**.

Panel keys modelled [M p.32-33], [FL]:

- Reset then Enter homes the three axes (assumed: X, Y and the Z bed);
- HOME opens the "Axis reset" menu [M p.35]: X Axis Reset, Y Axis Reset, Z Axis
  Reset, XY Axis Reset; X± (p.35) or Y± (p.43: "4x Y-key") moves the cursor
  (``select_home_axes``), Enter runs the choice. Assumed: the cursor starts on "XY" (p.43
  suggests it starts elsewhere: to be confirmed) and stops at the end of the list; X or Y
  alone needs a known head position; Z puts the bed back at the top. HOME also works when
  homing is not done (that is how it is redone after an emergency stop,
  [M p.35-43]);
- while a menu (HOME, Focus) is open, moves, Frame, Start and Origin are refused: Enter or
  Esc first (assumed); a movement, an alarm or a new job closes the menu;
- Focus then Enter runs the autofocus [FL]. With a sheet in place and the optics of the
  profile, the bed goes up or down so that the sheet surface (bed + thickness) is at the
  focal point; if the head is not above the sheet (empty space), the autofocus is refused
  (assumed: the probe touches nothing). With no sheet in place, the bed does not move (as
  before; if its position is unknown, it stays unknown). Assumed: instantaneous; no
  head–sheet collision simulated (lowering the bed first is only asked by the Fab Lab
  procedure); a sheet too thick for the bed travel is refused; "autofocus done" is lost as
  soon as the bed moves or the sheet thickness changes;
- Origin records the head position as the user origin [M p.32-33]; it is used by jobs in
  "User Origin";
- placing a job according to its origin ([FL] fab lab training guide §4): Absolute Coords = as
  is; User Origin = moved to the origin set by Origin (Start and Frame refused until it is
  set, assumed); Current Position = moved to the head, at the time of Start or Frame. The
  Start or Frame offset is kept (``run_offset``): during the movement it is used for
  everything; afterwards, the preview stays on the cut line until the head is moved by hand,
  homing is redone, the origin is set again, another job is loaded or the machine is switched
  off (assumed);
- Esc stops the current movement, or closes the open menu;
- Z+ and Z− raise and lower the bed [FL]. ``bed_z`` = bed height above the bottom of its
  travel. Assumed: after homing the bed is at the top (``area_z``), so that the Fab Lab
  procedure "lower the bed a little (Z−)" works; at the end of its travel, the bed stops
  against the end stop, without alarm;
- panel arrows: the head moves at the speed of the Speed key [M p.32-33]; a direct call of
  ``jog`` without a speed (tests, other code) stays instantaneous.

Power-on, emergency stop and peripherals:

- Fab Lab power-on ([FL] fab lab training guide §4): emergency stop not engaged, then the
  profile switches (BRM: key no. 1, key no. 3, switch no. 4) set to "on", then reset button
  no. 2 (``press_power_button``). The "scan the box" step (Fab Lab access) is not simulated.
  ``power_on()`` stays the direct power-on, without these steps;
- emergency stop ([M p.43]): everything stops, alarm; it must be unlocked by a quarter
  turn, then **reset button no. 2 on the side panel** must be pressed ("reset button on the
  right side", p.43: it restores power and the motors), then Enter **only clears the
  message**: homing must be redone with HOME. Provisional, to be confirmed on the BRM; the
  Ruida Reset key is then refused with a message. Assumed: the head and bed positions are
  lost, the autofocus must be redone. While the emergency stop is pressed, nothing powers on;
- peripherals: chiller, extractor, air, lid. Chiller switched off during a cut → pause with
  the message "Water Error / Work Paused" ([M p.35-43]); the cut resumes with Start once the chiller
  is on again. Assumed: Start is refused while the chiller is off; switching the chiller off
  while framing, paused or at rest shows no message; lid open: Start (and resuming) and the
  Laser key are refused (assumed); the extractor and the air block nothing (the error checker
  reports the extractor off, the air off and the lid open during extraction). Assumed: the
  air is taken at the start of a cut (without air, the edges burn earlier); after a cut that
  is finished, stopped (Stop) or in alarm, the extractor keeps running for
  ``profile.extraction_delay`` seconds, during any movement (Frame, arrows, new cut); a power
  cut stops it; a shot of the Laser key does not start extraction and ignores the air.
  The "RDLaser" window (Ok, Exit) is shown on the panel.
  Provisional, to be confirmed: when the machine is created, the peripherals are on and the
  lid is closed; ``power_on()`` also sets the switches to "on".

Laser key ([M p.32-33]): one shot at the power set by Max Power, under the head. Assumed: one
pulse of ``LASER_PULSE_S`` per press (the RDC may fire as long as the key is held, or for an
adjustable time: to be confirmed in the controller parameters); refused before homing, with a
menu open, chiller off, lid open (like Start: training choice, assumed, to be confirmed on the
BRM). Each shot leaves a mark on the sheet (``marks``) and counts in the laser time; the clock
does not advance. Marks stay after a power-off or another job; a new sheet (other material)
or a mission clears them (``clear_marks``).

Counters and memory ("Sys info" screen and File key, [M p.35-43]):

- ``laser_time``, ``work_time`` (s), ``distance_x``, ``distance_y`` (mm) and ``total_runs``
  (finished jobs) accumulate since the machine was created (assumed: the real machine keeps
  them for its whole life). They are integrated exactly over the plan segments covered during
  each clock step (whatever its length: ×10, step by step). Moves for homing and for the jog
  to the reference are not counted (the head jumps there at once); the jog counts its
  distance;
- ``count`` ("Count" on the screen, [M p.34]): runs of the loaded job; reset to zero at
  power-on and when another job is loaded (assumed);
- ``memory``: the loaded jobs, numbered from 1 in order of arrival; a job with the same name
  replaces the old one in its place (assumed: every job loaded or received is kept in the
  machine memory, without limit); ``load_from_memory(n)`` reloads the n-th one, ``store``
  stores without loading (copy from the USB stick).

Clock: ``tick(dt)`` advances simulated time by ``dt × speed`` (×1 or ×10); ``step()``
advances to the end of the current segment (step by step).

Split: types and constants are in ``machine_types.py`` (re-exported here); power-on and the
emergency stop in ``machine_power.py``, the peripherals in ``machine_peripherals.py``, the
sheet in ``machine_sheet.py``: mixins that ``Machine`` inherits from, methods moved as they
were.
"""

from bisect import bisect_right
from dataclasses import replace
from math import isfinite

from simbrm.core.fill import scan_interval
from simbrm.core.job import CutMode, Job, StartFrom
from simbrm.core.machine_peripherals import PeripheralsMixin
from simbrm.core.machine_power import PowerMixin
from simbrm.core.machine_sheet import SheetMixin
from simbrm.core.machine_types import (
    _IDLE as _IDLE,
)
from simbrm.core.machine_types import (
    _LOGGED as _LOGGED,
)
from simbrm.core.machine_types import (
    _MOVING as _MOVING,
)
from simbrm.core.machine_types import (
    _POWERED as _POWERED,
)
from simbrm.core.machine_types import (
    _STOPPABLE as _STOPPABLE,
)

# Re-exported from machine_types.py: "from simbrm.core.machine import …"
# works as before.
from simbrm.core.machine_types import (
    ADVANCING_STATES as ADVANCING_STATES,
)
from simbrm.core.machine_types import (
    ALARM_EMERGENCY_STOP as ALARM_EMERGENCY_STOP,
)
from simbrm.core.machine_types import (
    ALARM_OUT_OF_AREA as ALARM_OUT_OF_AREA,
)
from simbrm.core.machine_types import (
    ALERT_CODES as ALERT_CODES,
)
from simbrm.core.machine_types import (
    AT_REST_STATES as AT_REST_STATES,
)
from simbrm.core.machine_types import (
    CHILLER_FAULT as CHILLER_FAULT,
)
from simbrm.core.machine_types import (
    CLOCK_SPEEDS as CLOCK_SPEEDS,
)
from simbrm.core.machine_types import (
    CUTTING_STATES as CUTTING_STATES,
)
from simbrm.core.machine_types import (
    FRAME_DONE as FRAME_DONE,
)
from simbrm.core.machine_types import (
    HOME_CHOICES as HOME_CHOICES,
)
from simbrm.core.machine_types import (
    IDLE_STATES as IDLE_STATES,
)
from simbrm.core.machine_types import (
    JOB_DONE as JOB_DONE,
)
from simbrm.core.machine_types import (
    LASER_PULSE_S as LASER_PULSE_S,
)
from simbrm.core.machine_types import (
    LID_OPEN as LID_OPEN,
)
from simbrm.core.machine_types import (
    PERIPHERALS as PERIPHERALS,
)
from simbrm.core.machine_types import (
    PERIPHERALS_OFF_AT_START as PERIPHERALS_OFF_AT_START,
)
from simbrm.core.machine_types import (
    WATER_ERROR as WATER_ERROR,
)
from simbrm.core.machine_types import (
    Action as Action,
)
from simbrm.core.machine_types import (
    Activity as Activity,
)
from simbrm.core.machine_types import (
    MachineState as MachineState,
)
from simbrm.core.machine_types import (
    Mark as Mark,
)
from simbrm.core.machine_types import (
    RunRecord as RunRecord,
)
from simbrm.core.machine_types import (
    TransitionError as TransitionError,
)
from simbrm.core.machine_types import (
    _brief as _brief,
)
from simbrm.core.machine_types import (
    _logged as _logged,
)
from simbrm.core.motion import MotionError, MotionPlan, plan_job, plan_travel
from simbrm.core.profile import MachineProfile
from simbrm.core.sheet import Sheet
from simbrm.texts import N_, tr

# States in which a job can be loaded or cleared (the same as for load_job).
CLEARABLE_STATES = (MachineState.NOT_HOMED, MachineState.AWAIT_ENTER, *_IDLE)


class Machine(PowerMixin, PeripheralsMixin, SheetMixin):
    """A simulated laser machine, described by its profile (no specific machine here)."""

    def __init__(self, profile: MachineProfile) -> None:
        # Action log (missions); filled by the ``_logged`` decorator.
        self.actions: list[Action] = []
        self._in_action = False
        self._log_note: tuple[str, ...] | None = None  # detail of the current action
        # Settings and autofocus of the last cut started (``current_run``, for the results
        # panel), then of the last one that went to the end (``finished_run``, for the
        # missions): a setting or the bed changed afterwards do not change what was cut.
        self.current_run: RunRecord | None = None
        self.marks: list[Mark] = []  # shots of the Laser key on the sheet
        self.sheet: Sheet | None = None  # sheet placed on the bed
        self.extraction_left = 0.0  # s of extraction still to come after a cut
        # Cuts finished on the placed sheet, with this job, at the same place (assumed):
        # their energy adds up. Reset by a new sheet, another job, another placement,
        # a mission.
        self.sheet_runs: list[RunRecord] = []
        self._sheet_job: Job | None = None
        self.marks_version = 0  # changes at each clearing (the display starts from zero)
        self.finished_run: RunRecord | None = None
        self.profile = profile
        self.state = MachineState.OFF
        # Head position (mm); unknown until homing is done.
        self.head: tuple[float, float] | None = None
        self.laser_on = False
        self.current_layer: int | None = None
        self.job: Job | None = None
        self.activity: Activity | None = None
        # Last movement, kept after it ends (final progress and trace for the display).
        self.last_activity: Activity | None = None
        self.clock_speed = 1.0
        self.alarm_code = ""
        self.alarm_message = ""
        # Jobs finished since power-on ("Count" on the screen, [M p.34]).
        self.count = 0
        self.bed_z: float | None = None  # bed height (mm), unknown before homing
        self.user_origin: tuple[float, float] | None = None  # set by the Origin key
        # Offset of the last Start or Frame; None = preview at the current origin.
        self.run_offset: tuple[float, float] | None = None
        self._jog_target: tuple[float, float] | None = None  # target of the arrows
        self._jog_return_state = MachineState.READY  # state before the move
        self.focus_done = False  # autofocus done since power-on
        self.menu = ""  # open menu waiting for Enter: "home", "focus" or nothing
        self.home_axes = "XY"  # cursor choice in the "Axis reset" menu
        self.power_cycles = 0  # number of power-ons (a screen open before a power cut closes)
        # Emergency stop pressed?, power-on switches, peripherals.
        self.emergency_stop = False
        self.switches = {key: False for key, _ in profile.power_switches}
        self.peripherals = {  # provisional: everything on, except the high extraction
            key: key not in PERIPHERALS_OFF_AT_START for key in PERIPHERALS
        }
        self.alert = ""  # code of the pause alert (WATER_ERROR…), or ""
        self.alert_count = 0  # number of alerts raised (each new one has its window)
        # Scheduled chiller failure (mission 5): cutting time (s) at which the chiller
        # stops, or None.
        self.chiller_fault_at: float | None = None
        self._clear_only = False  # after an emergency stop, Enter only clears
        # "Sys info" counters and file memory.
        self.laser_time = 0.0  # s
        self.work_time = 0.0  # s, time spent cutting (framing not counted)
        self.distance_x = 0.0  # mm travelled in X
        self.distance_y = 0.0  # mm travelled in Y
        self.memory: list[Job] = []
        self.total_runs = 0  # jobs finished since creation (Sys info)

    # --- Internal tools ------------------------------------------------------------------------

    def _require(self, action: str, *allowed: MachineState) -> None:
        """Refuse the action if the current state is not allowed."""
        if self.state not in allowed:
            raise TransitionError(
                tr(
                    "« {action} » impossible : machine {state}",
                    action=tr(action), state=tr(self.state.value),
                )
            )  # fmt: skip

    def raise_alarm(self, code: str, message: str) -> None:
        """Put the machine in alarm: everything stops, laser off (way out: Reset then Enter)."""
        self._require(N_("alarme"), *_POWERED)
        self._extraction_after_stop()
        self.state = MachineState.ALARM
        self.alarm_code = code
        self.alarm_message = message
        self.activity = None
        self.laser_on = False
        self.menu = ""
        self.alert = ""

    def _require_no_menu(self, action: str) -> None:
        """Refuse the action while a menu is waiting for Enter or Esc."""
        if self.menu:
            raise TransitionError(
                tr("« {action} » impossible : menu ouvert, faites Enter ou Esc", action=tr(action))
            )

    def _plan_is_outside(self, plan: MotionPlan) -> bool:
        """True if a point of the plan leaves the work area."""
        for motion in plan.motions:
            s = motion.segment
            if not (self.profile.contains(s.x0, s.y0) and self.profile.contains(s.x1, s.y1)):
                return True
        return False

    def _begin(self, plan: MotionPlan, is_job: bool) -> None:
        """Start a movement, or raise the alarm if it would leave the work area."""
        if self._plan_is_outside(plan):
            self.raise_alarm(ALARM_OUT_OF_AREA, tr("travail hors de la zone de travail"))
            return
        self.menu = ""
        # New movement (Start, Frame, arrows, LightBurn frame): an alert still displayed
        # (lid open, hard stop) is cleared, as Stop does.
        self.alert = ""
        self.activity = Activity(plan, is_job)
        self.last_activity = self.activity
        self.current_layer = None
        self.state = MachineState.RUNNING if is_job else MachineState.FRAMING
        self._jog_target = None

    # --- Reset and homing ----------------------------------------------------------------------

    def reset_for_mission(self) -> None:
        """Make the machine as new for a mission: off, no job, nothing in memory, no alarm,
        empty log. Kept: the lifetime counters of the machine ("Sys info": times, distances,
        jobs, power-ons), the alert number (the panel uses it to reopen the "Water Error"
        window) and the clock speed chosen in the window (×1, ×10)."""
        kept = (
            self.laser_time, self.work_time, self.distance_x, self.distance_y,
            self.total_runs, self.power_cycles, self.alert_count, self.clock_speed,
        )  # fmt: skip
        version = self.marks_version + 1  # marks cleared: the display starts from zero
        self.__init__(self.profile)
        self.marks_version = version
        (
            self.laser_time, self.work_time, self.distance_x, self.distance_y,
            self.total_runs, self.power_cycles, self.alert_count, self.clock_speed,
        ) = kept  # fmt: skip

    @_logged
    def press_reset(self) -> None:
        """Reset key: stop everything and prepare homing (to be confirmed with Enter).

        After an emergency stop, reset button no. 2 on the side panel is used instead
        (provisional): the Reset key is refused.
        """
        self._require("Reset", *_POWERED)
        if self.alarm_code == ALARM_EMERGENCY_STOP:
            raise TransitionError(
                tr(
                    "après un arrêt d'urgence : le déverrouiller, puis le {button} du panneau "
                    "latéral, puis Enter (provisoire, à confirmer)",
                    button=tr(self.profile.power_button_name),
                )
            )
        self._clear_only = self._clear_only and self.state is MachineState.AWAIT_ENTER
        self.alert = ""
        self.activity = None
        self.laser_on = False
        self.alarm_code = ""
        self.alarm_message = ""
        self.menu = ""
        self.state = MachineState.AWAIT_ENTER

    def _home(self, with_z: bool) -> None:
        """Homing: the head goes to machine zero; the bed to the top if ``with_z``."""
        self.head = (0.0, 0.0)
        self.run_offset = None
        if with_z:
            self.bed_z = self.profile.area_z  # assumed: bed at the top after homing
            self.focus_done = False
        self.state = MachineState.READY

    @_logged
    def press_enter(self) -> None:
        """Enter: confirm homing after Reset, or the open menu (HOME, Focus)."""
        if self.state is MachineState.AWAIT_ENTER and self._clear_only:
            self._clear_only = False
            self.alarm_code = ""
            self.alarm_message = ""
            self.state = MachineState.NOT_HOMED  # message cleared; homing with HOME
            self._log_note = ("clear",)
            return
        if self.state is MachineState.AWAIT_ENTER:
            self._home(with_z=True)
            self._log_note = ("reference",)
            return
        if self.menu == "home" and self.state in (MachineState.NOT_HOMED, *_IDLE):
            self._axis_reset(self.home_axes)
            self.menu = ""
            self._log_note = ("home", self.home_axes)
            return
        if self.menu == "focus" and self.state in _IDLE:
            self._autofocus()
            self.menu = ""
            self.focus_done = True
            self._log_note = ("focus",)
            return
        raise TransitionError(
            tr(
                "« Enter » impossible : rien à valider (machine {state})",
                state=tr(self.state.value),
            )
        )

    @_logged
    def press_home(self) -> None:
        """HOME: open the homing menu ("Axis reset"); Enter runs it."""
        self._settle_jog()  # arrow move still under way: stopped first
        self._require("HOME", MachineState.NOT_HOMED, *_IDLE)
        self.menu = "home"
        self.home_axes = "XY"

    @_logged
    def select_home_axes(self, step: int) -> None:
        """X± in the "Axis reset" menu: cursor to the next (+1) or previous (−1) choice."""
        if self.menu != "home":
            raise TransitionError(tr("aucun menu « Axis reset » ouvert"))
        index = HOME_CHOICES.index(self.home_axes) + step
        self.home_axes = HOME_CHOICES[min(len(HOME_CHOICES) - 1, max(0, index))]

    def _axis_reset(self, axes: str) -> None:
        """Homing of the chosen axes (X, Y, Z or XY)."""
        if axes == "Z":
            self.bed_z = self.profile.area_z  # assumed: bed at the top after its homing
            self.focus_done = False
            return
        if axes == "XY":
            self._home(with_z=False)  # the bed does not move
            return
        if self.head is None:
            raise TransitionError(
                tr(
                    "« {axes} Axis Reset » impossible : position de la tête inconnue, "
                    "choisir « XY Axis Reset »",
                    axes=axes,
                )
            )
        x, y = self.head
        self.head = (0.0, y) if axes == "X" else (x, 0.0)
        self.run_offset = None

    def _autofocus(self) -> None:
        """Autofocus on the sheet under the head; refused if the head is above empty space.
        With no sheet in place or no optics in the profile: nothing moves."""
        sheet, plane = self.sheet, self.profile.focal_plane
        if sheet is None or plane is None:
            return
        assert self.head is not None
        x, y = self.head
        if not sheet.contains_box(x, y, x, y):
            raise TransitionError(
                tr(
                    "autofocus impossible : la tête n'est pas au-dessus de la plaque (vide) ; "
                    "placer la tête sur le matériau"
                )
            )
        bed = plane - sheet.thickness
        if not 0.0 <= bed <= self.profile.area_z:
            raise TransitionError(
                tr(
                    "autofocus impossible : plaque de {thickness:g} mm trop épaisse pour la "
                    "course du lit",
                    thickness=sheet.thickness,
                )
            )
        self.bed_z = bed

    @_logged
    def press_focus(self) -> None:
        """Focus: prepare the autofocus; Enter runs it. Forbidden before homing."""
        self._settle_jog()  # arrow move still under way: stopped first
        if self.state in (MachineState.NOT_HOMED, MachineState.AWAIT_ENTER):
            raise TransitionError(tr("autofocus impossible : faites d'abord Reset puis Enter"))
        self._require("Focus", *_IDLE)
        self.menu = "focus"

    @_logged
    def press_esc(self) -> None:
        """Esc: stop the current movement, or close the open menu."""
        if self.state in _STOPPABLE:
            self.stop()
            return
        if self.menu and self.state is not MachineState.OFF:
            self.menu = ""
            return
        raise TransitionError(
            tr(
                "« Esc » : rien à arrêter ni à fermer (machine {state})",
                state=tr(self.state.value),
            )
        )

    @_logged
    def set_origin(self) -> None:
        """Origin: the current head position becomes the user origin."""
        self._settle_jog()  # arrow move still under way: stopped first
        self._require("Origin", *_IDLE)
        self._require_no_menu("Origin")
        self.user_origin = self.head
        self.run_offset = None

    # --- Job -----------------------------------------------------------------------------------

    @_logged
    def load_job(self, job: Job) -> None:
        """Load a job (without starting it)."""
        self._settle_jog()  # arrow move still under way: stopped first
        self._require(
            N_("charger un travail"),
            MachineState.NOT_HOMED, MachineState.AWAIT_ENTER, *_IDLE,
        )  # fmt: skip
        if job is not self.job:
            self.count = 0  # "Count": runs of the loaded job (assumed)
        self.job = job
        self.run_offset = None
        self.current_run = None  # nothing has been cut with this job yet
        self.store(job)
        self.menu = ""
        self.last_activity = None  # the last movement was about the old job
        if self.state is MachineState.FINISHED:
            self.state = MachineState.READY

    def store(self, job: Job) -> None:
        """Store a job in memory; a job with the same name replaces the old one (assumed)."""
        for index, stored in enumerate(self.memory):
            if stored is job:
                return
            if job.name and stored.name == job.name:
                self.memory[index] = job
                return
        self.memory.append(job)

    @_logged
    def load_from_memory(self, number: int) -> None:
        """Reload job no. ``number`` from memory (numbers start at 1)."""
        if not 1 <= number <= len(self.memory):
            raise TransitionError(tr("fichier n° {number} absent de la mémoire", number=number))
        self.load_job(self.memory[number - 1])

    def memory_number(self) -> int | None:
        """Memory number of the loaded job ("File:" on the screen), or None."""
        for number, stored in enumerate(self.memory, start=1):
            if stored is self.job:
                return number
        return None

    @_logged
    def jog(self, dx: float, dy: float, speed: float | None = None) -> None:
        """Manual move (arrows). Forbidden before homing.

        With ``speed`` (the speed of the Speed key, panel, [M p.32-33]), the head moves there
        with the accelerations of the profile ("manual move" state). Assumed: key held down
        (repeated presses), the target stays at most two steps ahead of the head, inside the
        work area (no alarm for an extended target); a new press at rest that would leave the
        area raises the alarm, like a direct call; Stop or Esc stops the move; on arrival, the
        machine returns to the previous state ("ready" or "finished": the result of the last
        cut stays displayed). Without ``speed`` (direct call), the move is instantaneous (it
        first stops a move under way).
        """
        if self.state in (MachineState.NOT_HOMED, MachineState.AWAIT_ENTER):
            raise TransitionError(tr("déplacement impossible : faites d'abord Reset puis Enter"))
        self._require(N_("déplacer la tête"), *_IDLE, MachineState.JOGGING)
        self._require_no_menu(N_("déplacer la tête"))
        if speed is not None and speed <= 0:
            raise TransitionError(
                tr("déplacement impossible : vitesse {speed:g} mm/s", speed=speed)
            )
        assert self.head is not None
        extending = speed is not None and self.state is MachineState.JOGGING
        if not extending:
            self._settle_jog()  # direct call during a move: stop first
        if extending:
            # Target extended by one step, but never more than two steps ahead of the head:
            # two quick presses make two steps, a key held down does not let the target run.
            tx, ty = self._jog_target
            hx, hy = self.head

            def ahead(target: float, head: float, step: float) -> float:
                if step > 0:
                    return max(target, min(target + step, head + 2 * step))
                if step < 0:
                    return min(target, max(target + step, head + 2 * step))
                return target

            x, y = self._clamp(ahead(tx, hx, dx), ahead(ty, hy, dy))
            if (x, y) == (tx, ty):
                return  # already one step ahead (or at the edge): nothing to replan
        else:
            x, y = self.head[0] + dx, self.head[1] + dy
            if not self.profile.contains(x, y):
                self.raise_alarm(ALARM_OUT_OF_AREA, tr("déplacement hors de la zone de travail"))
                return
        self.run_offset = None  # head moved by hand: the preview follows the current origin
        if speed is None:
            self.distance_x += abs(dx)
            self.distance_y += abs(dy)
            self.head = (x, y)
            return
        return_to = self._jog_return_state if extending else self.state
        previous = self.last_activity
        plan = plan_travel([self.head, (x, y)], self.profile, speed=speed)
        self._begin(plan, is_job=False)
        if self.state is MachineState.ALARM:
            return
        self.last_activity = previous  # the end of the last cut stays displayed
        self.state = MachineState.JOGGING
        self._jog_target = (x, y)
        self._jog_return_state = return_to

    def _clamp(self, x: float, y: float) -> tuple[float, float]:
        """Point brought back inside the work area (extended target of an arrow, assumed)."""
        p = self.profile
        return min(max(x, 0.0), p.area_x), min(max(y, 0.0), p.area_y)

    def _settle_jog(self) -> None:
        """Stop an arrow move under way (the head stays where it is), so that another action
        can be done at once."""
        if self.state is MachineState.JOGGING:
            self.activity = None
            self.state = self._jog_return_state
            self._jog_target = None

    @_logged
    def clear_job(self) -> None:
        """Clear the job from the bed: no job loaded any more. The machine stays on, homing is
        kept, and so is the memory (File › Delete for that). Same states as for loading a job
        (an arrow move under way is stopped first); not during a movement, an alarm or a menu.
        Assumed: the cuts already made on the sheet stay counted (the sheet is cut);
        « Nouvelle plaque » clears them."""
        self._settle_jog()
        self._require(N_("Effacer le travail"), *CLEARABLE_STATES)
        self._require_no_menu(N_("Effacer le travail"))
        self.job = None
        self.count = 0  # "Count": no job loaded any more
        self.run_offset = None
        self.current_run = None
        self.last_activity = None  # the line of the old job is no longer drawn
        if self.state is MachineState.FINISHED:
            self.state = MachineState.READY

    @_logged
    def delete_from_memory(self, number: int) -> None:
        """The "Delete" of the File window (manual [M p.41]): remove file no. ``number`` from
        memory. Refused if this file is running (cutting, pause or framing). Assumed: the
        loaded job stays displayed if it is not running; it simply has no file number any
        more."""
        if not 1 <= number <= len(self.memory):
            raise TransitionError(tr("fichier n° {number} absent de la mémoire", number=number))
        job = self.memory[number - 1]
        if job is self.job and self.state in (*CUTTING_STATES, MachineState.FRAMING):
            raise TransitionError(
                tr("« Delete » impossible : le fichier n° {number} est en cours d'exécution",
                   number=number)
            )  # fmt: skip
        del self.memory[number - 1]

    def clear_marks(self) -> None:
        """New sheet: the marks of the Laser key disappear."""
        self.marks.clear()
        self.marks_version += 1

    @_logged
    def fire_laser(self, power: float) -> None:
        """Laser key: one shot at ``power`` % (the power set by Max Power, [M p.32-33]),
        lasting ``LASER_PULSE_S``; it leaves a mark on the sheet, under the head.

        Assumed: refused before homing, with a menu open, chiller off, lid open, or power
        outside 0 to 100 %.
        """
        self._settle_jog()
        if self.state in (MachineState.NOT_HOMED, MachineState.AWAIT_ENTER):
            raise TransitionError(tr("« Laser » impossible : faites d'abord Reset puis Enter"))
        self._require("Laser", *_IDLE)
        self._require_no_menu("Laser")
        if not self.peripherals["chiller"]:
            raise TransitionError(tr("« Laser » impossible : refroidisseur éteint (supposé)"))
        self._require_lid("Laser")
        if not 0 < power <= 100:
            raise TransitionError(tr("« Laser » impossible : puissance {power:g} %", power=power))
        assert self.head is not None
        self.marks.append(Mark(*self.head, power, self.focus_done))
        self.laser_time += LASER_PULSE_S

    @_logged
    def jog_z(self, dz: float) -> None:
        """Z+ / Z−: raise or lower the bed by ``dz`` mm, stopping at the end stop (assumed).

        Forbidden before homing. The autofocus must be redone (assumed).
        """
        self._settle_jog()  # arrow move still under way: stopped first
        if self.state in (MachineState.NOT_HOMED, MachineState.AWAIT_ENTER):
            raise TransitionError(tr("déplacement impossible : faites d'abord Reset puis Enter"))
        self._require(N_("déplacer le lit"), *_IDLE)
        self._require_no_menu(N_("déplacer le lit"))
        if self.bed_z is None:  # homing done by HOME (X and Y) only
            raise TransitionError(
                tr("position du lit inconnue : faites Reset puis Enter, ou HOME, Z Axis Reset")
            )
        z = min(self.profile.area_z, max(0.0, self.bed_z + dz))
        # In the log, the real movement: the bed at its end stop does not move (missions).
        moved = "down" if z < self.bed_z else "up" if z > self.bed_z else "blocked"
        self._log_note = (moved, f"{dz:g}")
        if z != self.bed_z:
            self.bed_z = z
            self.focus_done = False

    def job_offset(self) -> tuple[float, float] | None:
        """Offset (mm) of the loaded job according to its origin, or None if it is missing.

        Absolute Coords → (0, 0); User Origin → the origin set by Origin (None if it is not
        set); Current Position → the head (None before homing).
        """
        if self.job is None:
            return None
        if self.job.start_from is StartFrom.USER_ORIGIN:
            return self.user_origin
        if self.job.start_from is StartFrom.CURRENT_POSITION:
            return self.head
        return (0.0, 0.0)

    def placement_offset(self) -> tuple[float, float] | None:
        """Offset that matters for the checks: the one of the current movement (Start,
        Frame), otherwise the one the next Start would take; None if it is missing."""
        if self.run_offset is not None and self.state in _MOVING:
            return self.run_offset
        return self.job_offset()

    def display_offset(self) -> tuple[float, float]:
        """Offset at which to show the job: the one of the last Start or Frame while it is
        kept (preview on the cut line), otherwise the current one; (0, 0) if it is unknown."""
        if self.run_offset is not None:
            return self.run_offset
        return self.job_offset() or (0.0, 0.0)

    def _offset_for(self, action: str) -> tuple[float, float]:
        """Job offset for Start or Frame; refused (message depending on the origin) if it is
        missing."""
        assert self.job is not None
        offset = self.job_offset()
        if offset is not None:
            return offset
        if self.job.start_from is StartFrom.USER_ORIGIN:
            raise TransitionError(
                tr(
                    "« {action} » impossible : travail en « User Origin » ; poser d'abord "
                    "l'origine avec la touche Origin",
                    action=tr(action),
                )
            )
        raise TransitionError(
            tr(
                "« {action} » impossible : travail en « Current Position » et position de la "
                "tête inconnue ; faire d'abord la prise de référence",
                action=tr(action),
            )
        )

    def placed_job(self, action: str) -> Job:
        """The loaded job, placed according to its origin; refused if the origin is missing."""
        return self._shifted(self._offset_for(action))

    def _shifted(self, offset: tuple[float, float]) -> Job:
        """The loaded job, shifted by ``offset`` (the same object without an offset)."""
        assert self.job is not None
        return self.job if offset == (0.0, 0.0) else self.job.shifted(*offset)

    @_logged
    def frame(self) -> None:
        """Frame: the head runs along the frame of the job, laser off, then comes back.

        Assumed: the frame is the rectangle of the lit paths, run from the corner
        (min x, min y), and the head then returns to its starting position.
        """
        self._settle_jog()  # arrow move still under way: stopped first
        self._require("Frame", *_IDLE)
        self._require_no_menu("Frame")
        if self.job is None:
            raise TransitionError(tr("« Frame » impossible : aucun travail chargé"))
        dx, dy = self._offset_for("Frame")
        bounds = self.job.bounds()  # shifted below: no copy of the job
        if bounds is None:
            raise TransitionError(tr("« Frame » impossible : aucun tracé à cadrer"))
        assert self.head is not None
        x0, y0, x1, y1 = bounds[0] + dx, bounds[1] + dy, bounds[2] + dx, bounds[3] + dy
        path = [self.head, (x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0), self.head]
        plan = plan_travel(path, self.profile)
        self.run_offset = (dx, dy)  # frozen while framing (the head moves)
        self._begin(plan, is_job=False)

    @_logged
    def frame_from_lightburn(self, moves: list[tuple[float, float, float | None]]) -> None:
        """LightBurn "Frame": the head follows the received moves, laser off.

        ``moves``: (x, y, speed) in mm and mm/s; speed None: travel speed of the profile.
        Read from the real capture of 11/11/2026 (tests/fixtures/real): LightBurn reads the
        head position, sets the power to 0 and sends absolute moves "D9 10": to the first
        corner (speed 0), around the drawing at 100 mm/s, then back to the starting position
        (speed 0). Assumed: speed 0 = travel speed.
        Assumed, like the panel Frame: refused before homing (the head is unknown), during a
        movement or a menu; outside the area: alarm.
        """
        self._settle_jog()  # arrow move still under way: stopped first
        self._require(N_("Cadrer (LightBurn)"), *_IDLE)
        self._require_no_menu(N_("Cadrer (LightBurn)"))
        self._log_note = (f"{len(moves)} déplacement(s)",)
        if not moves:
            return
        assert self.head is not None
        plan, here = None, self.head
        for x, y, speed in moves:
            wanted = speed if speed is not None and speed > 0 else None
            plan = plan_travel([here, (x, y)], self.profile, plan, speed=wanted)
            here = (x, y)
        assert plan is not None
        # Offset frozen during the movement, as for the panel Frame (the head moves).
        self.run_offset = self.job_offset() if self.job is not None else None
        self._begin(plan, is_job=False)
        if self.activity is not None:
            self.activity.remote = True

    @_logged
    def start_from_lightburn(self) -> None:
        """LightBurn "Start": like the Start key, with the same checks, but logged
        separately: the missions count the panel Start."""
        self.start()

    @_logged
    def pause_from_lightburn(self) -> None:
        """LightBurn "Pause" (``D8 02``): pauses the cut, like Start/Pause; refused if
        nothing is running. Logged separately."""
        self._require(N_("Suspendre (LightBurn)"), MachineState.RUNNING)
        self.start()

    @_logged
    def resume_from_lightburn(self) -> None:
        """LightBurn resume (``D8 03``): resumes a paused cut, with the same checks as
        Start/Pause (chiller, lid)."""
        self._require(N_("Reprendre (LightBurn)"), MachineState.PAUSED)
        self.start()

    @_logged
    def stop_from_lightburn(self) -> None:
        """LightBurn "Stop" (``D8 01``): like Stop, the head stays in place (assumed;
        MeerK40t sends the head back to zero, emulator.py:365-372)."""
        self._require(N_("Arrêter (LightBurn)"), *_STOPPABLE)
        self.stop()

    @_logged
    def start(self) -> None:
        """Start/Pause: start the job, pause it, or resume it.

        In the log: "start run focus" or "start run no_focus" (autofocus done or not at the
        start), "start pause" or "start resume".
        """
        if self.state is MachineState.RUNNING:
            self.state = MachineState.PAUSED
            self.laser_on = False
            self._log_note = ("pause",)
            return
        if self.state is MachineState.PAUSED:
            self._log_note = ("resume",)
            self._require_cut_safety()
            self.alert = ""
            self.state = MachineState.RUNNING
            assert self.activity is not None
            self._advance_to(self.activity.elapsed)  # the laser comes back on if it was cutting
            return
        self._settle_jog()  # arrow move still under way: stopped first
        self._require("Start", *_IDLE)
        self._require_no_menu("Start")
        self._require_cut_safety()
        if self.job is None:
            raise TransitionError(tr("« Start » impossible : aucun travail chargé"))
        if not self.job.strokes:
            raise TransitionError(tr("« Start » impossible : le travail ne contient aucun tracé"))
        offset = self._offset_for("Start")
        placed = self._shifted(offset)
        try:
            plan = plan_job(placed, self.profile, start=self.head)
        except MotionError as error:
            raise TransitionError(tr("« Start » impossible : {error}", error=error)) from error
        self.run_offset = offset
        self._log_note = ("run", "focus" if self.focus_done else "no_focus")
        self.current_run = RunRecord(
            self.focus_done,
            tuple(replace(layer, strokes=[]) for layer in placed.layers),
            self.defocus(),
            self.peripherals["air"],
            tuple((layer.index, layer.repeats()) for layer in placed.layers),
            offset,
            tuple(
                (layer.index, scan_interval(layer.segments(laser_on=True)))
                for layer in placed.layers if layer.mode is CutMode.FILL
            ),
            placed.bounds(True),
            self.sheet,
            extraction_high=self.peripherals["extraction_high"],
        )  # fmt: skip
        self._begin(plan, is_job=True)

    @_logged
    def stop(self) -> None:
        """Stop (or Esc): stop framing, cutting or the arrow move; the head stays where it
        is."""
        self._require("Stop", *_STOPPABLE)
        self._jog_target = None
        self.alert = ""
        self._extraction_after_stop()
        self.activity = None
        self.laser_on = False
        self.state = MachineState.READY

    # --- Clock ---------------------------------------------------------------------------------

    def set_clock_speed(self, speed: float) -> None:
        """Speed of the simulated clock: ×1 (real time) or ×10."""
        if speed not in CLOCK_SPEEDS:
            raise ValueError(f"vitesse d'horloge {speed:g} : choisir parmi {CLOCK_SPEEDS}")
        self.clock_speed = speed

    def _advance_to(self, elapsed: float) -> None:
        """Put the head at instant ``elapsed`` of the current movement; finish it if needed."""
        assert self.activity is not None
        activity = self.activity
        before = activity.elapsed
        activity.elapsed = min(elapsed, activity.plan.total_time)
        if activity.is_job:
            self.work_time += activity.elapsed - before
        self._count_motion(activity, before, activity.elapsed)
        if activity.plan.motions:
            state = activity.plan.state_at(activity.elapsed)
            self.head = (state.x, state.y)
            self.laser_on = state.laser_on and self.state is MachineState.RUNNING
            if state.layer >= 0:
                self.current_layer = state.layer
        if activity.remaining == 0:
            self.laser_on = False
            self.alert = ""
            framing = self.state is MachineState.FRAMING
            if activity.is_job:
                self.state = MachineState.FINISHED
                self.count += 1
                self.total_runs += 1
                self.finished_run = self.current_run
                self._add_sheet_run(self.current_run)
                self._start_extraction()  # the extractor keeps running
            elif self.state is MachineState.JOGGING:
                self.state = self._jog_return_state  # arrows: back to the previous state
                self._jog_target = None
            else:
                self.state = MachineState.READY
            self.activity = None
            # End of movement written to the log (missions): an interrupted Frame or cut
            # (Stop, Esc, alarm) does not appear there; neither does an arrow move (it is
            # not a Frame).
            if activity.is_job or (framing and not activity.remote):
                event = JOB_DONE if activity.is_job else FRAME_DONE
                self.actions.append(Action(event, (), True, "", self.state.name))

    def _count_motion(self, activity: Activity, t0: float, t1: float) -> None:
        """Exact "Sys info" counters between instants t0 and t1 of the movement: distance
        covered on each segment (split into X and Y), laser-on time.

        Performance: only the segments between t0 and t1 are visited, found by binary search
        (like ``MotionPlan.state_at``), and not the whole plan from the start at each clock
        step (a cost that grew with progress)."""
        plan = activity.plan
        index = max(0, bisect_right(plan.starts, t0) - 1)
        while index < len(plan.motions) and plan.starts[index] < t1:
            start, motion = plan.starts[index], plan.motions[index]
            index += 1
            end = start + motion.duration
            if end <= t0 or motion.duration == 0:
                continue
            a, b = max(t0, start) - start, min(t1, end) - start
            seg = motion.segment
            if seg.length > 0:
                covered = motion.distance_at(b) - motion.distance_at(a)
                self.distance_x += covered * abs(seg.x1 - seg.x0) / seg.length
                self.distance_y += covered * abs(seg.y1 - seg.y0) / seg.length
            if seg.laser_on and activity.is_job:
                self.laser_time += b - a

    def tick(self, dt: float) -> None:
        """Advance real time by ``dt`` seconds (× the clock speed)."""
        if not isfinite(dt) or dt < 0:
            raise ValueError(f"durée {dt} : il faut un nombre fini, positif ou nul")
        if self.extraction_left > 0:  # extraction goes on during any movement
            self.extraction_left = max(0.0, self.extraction_left - dt * self.clock_speed)
        if self.state in ADVANCING_STATES and self.activity:
            target = self.activity.elapsed + dt * self.clock_speed
            if self._fault_before(target):  # never skipped, even at ×10
                self._advance_to(self.chiller_fault_at)
                self._chiller_fault()
            else:
                self._advance_to(target)

    def step(self) -> None:
        """Step by step: advance to the end of the current segment (even when paused)."""
        self._require(
            N_("pas à pas"), MachineState.RUNNING, MachineState.FRAMING, MachineState.PAUSED
        )
        assert self.activity is not None
        plan = self.activity.plan
        for start, motion in zip(plan.starts, plan.motions, strict=True):
            end = start + motion.duration
            if end > self.activity.elapsed + 1e-12:
                if self._fault_before(end):  # the scheduled failure falls in this segment
                    self._advance_to(max(self.chiller_fault_at, self.activity.elapsed))
                    self._chiller_fault()
                    return
                self._advance_to(end)
                return
        self._advance_to(plan.total_time)


# Every action a log can contain (check of the mission files).
LOGGED_ACTIONS = frozenset(_LOGGED | {FRAME_DONE, JOB_DONE, CHILLER_FAULT})
