"""Machine power-up and emergency stop: power on (direct, or with the side panel button
following the Fab Lab procedure), power off, switches, emergency stop.

Methods of ``Machine`` (core/machine.py), moved unchanged into a
mixin: they use the machine attributes (``self``)."""

from simbrm.core.machine_types import (
    ALARM_EMERGENCY_STOP,
    MachineState,
    TransitionError,
    _logged,
)
from simbrm.texts import N_, tr


class PowerMixin:
    """Methods of the virtual machine (see the module docstring)."""

    @_logged
    def power_on(self) -> None:
        """Direct power-up (without the Fab Lab steps): homing still has to be done.

        The switches are set to "on" (provisional). Refused if the emergency stop is
        pressed.
        """
        self._require(N_("allumer"), MachineState.OFF)
        if self.emergency_stop:
            raise TransitionError(
                tr(
                    "allumage impossible : arrêt d'urgence enclenché (le déverrouiller d'un "
                    "quart de tour)"
                )
            )
        self.switches = dict.fromkeys(self.switches, True)
        self.power_cycles += 1
        self.state = MachineState.NOT_HOMED
        self.head = None
        self.bed_z = None
        self.user_origin = None
        self.focus_done = False
        self.menu = ""
        self.alarm_code = ""
        self.alarm_message = ""
        self.count = 0
        self.alert = ""
        self._clear_only = False

    @_logged
    def power_off(self) -> None:
        """Cut everything, from any state; the head position is lost."""
        self.state = MachineState.OFF
        self.activity = None
        self.laser_on = False
        self.head = None
        self.run_offset = None
        self.bed_z = None
        self.menu = ""
        self.alert = ""
        self._clear_only = False
        self.extraction_left = 0.0  # no more power: the extractor stops too

    # --- Fab Lab power-up and emergency stop ----------------------------------------------

    @_logged
    def set_switch(self, key: str, on: bool) -> None:
        """Set a power switch to "on" or "off" ("off" cuts everything, assumed)."""
        if key not in self.switches:
            raise ValueError(f"interrupteur inconnu : {key}")
        self.switches[key] = on
        if not on and self.state is not MachineState.OFF:
            self.power_off()

    @_logged
    def press_power_button(self) -> None:
        """Reset button no. 2 on the side panel: powers on if everything is ready [FL] §4;
        after a released emergency stop, powers up again and waits for Enter (clears the
        message, p.43)."""
        after_emergency = (
            self.state is MachineState.ALARM and self.alarm_code == ALARM_EMERGENCY_STOP
        )
        if not after_emergency:
            self._require(self.profile.power_button_name, MachineState.OFF)
        if self.emergency_stop:
            raise TransitionError(
                tr(
                    "{button} sans effet : arrêt d'urgence enclenché (le déverrouiller d'un "
                    "quart de tour)",
                    button=tr(self.profile.power_button_name),
                )
            )
        if after_emergency:
            # Laser power and motors back on; the message stays on screen until Enter
            # (p.43: "The defect message … can be removed by pressing the Enter key").
            self._clear_only = True
            self.state = MachineState.AWAIT_ENTER
            return
        labels = dict(self.profile.power_switches)
        missing = [labels[key] for key, on in self.switches.items() if not on]
        if missing:
            raise TransitionError(
                tr(
                    "allumage impossible : mettre sur « on » : {missing}",
                    missing=", ".join(missing),
                )
            )
        self.power_on()

    @_logged
    def press_emergency_stop(self) -> None:
        """Emergency stop: everything stops, alarm; the head position is lost."""
        self.emergency_stop = True
        if self.state is MachineState.OFF:
            return
        self.raise_alarm(ALARM_EMERGENCY_STOP, tr("arrêt d'urgence enclenché"))
        # Assumed: positions lost, homing must be done again ([M p.35-43]: "redo ... with HOME").
        self.head = None
        self.bed_z = None
        self.focus_done = False

    @_logged
    def release_emergency_stop(self) -> None:
        """Release the emergency stop (quarter turn); then Reset, then Enter are needed."""
        self.emergency_stop = False
