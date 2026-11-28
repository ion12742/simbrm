"""Machine peripherals: chiller, timed extractor, air, lid; pause alert (chiller stopped)
and hard stop when the lid opens (BRM manual p.14); fault scheduled by a mission.

Methods of ``Machine`` (core/machine.py), moved unchanged into a
mixin: they use the machine attributes (``self``)."""

from simbrm.core.machine_types import (
    CHILLER_FAULT,
    LID_OPEN,
    WATER_ERROR,
    Action,
    MachineState,
    TransitionError,
    _logged,
)
from simbrm.texts import tr


class PeripheralsMixin:
    """Methods of the virtual machine (see the module docstring)."""

    def _start_extraction(self) -> None:
        """Timed extraction: the extractor keeps removing the fumes."""
        self.extraction_left = self.profile.extraction_delay

    def _extraction_after_stop(self) -> None:
        """Cut stopped while running (Stop, alarm, emergency stop): it made fumes, so the
        timed extraction starts too (assumed)."""
        if self.activity is not None and self.activity.is_job and self.activity.elapsed > 0:
            self._start_extraction()

    @_logged
    def set_peripheral(self, key: str, on: bool) -> None:
        """Switch a peripheral on or off (for the lid: true = closed).

        Chiller off during a cut: "Water Error / Work Paused" pause ([M p.35-43]).
        """
        if key not in self.peripherals:
            raise ValueError(f"périphérique inconnu : {key}")
        self.peripherals[key] = on
        if key == "chiller" and not on:
            self._pause_alert(WATER_ERROR)
        if key == "lid_closed" and not on:
            self._stop_on_open_lid()

    def _stop_on_open_lid(self) -> None:
        """Lid with a magnetic contact: the machine stops at once when it opens (BRM manual
        p.14; replaces the pause assumed earlier).

        Cut, framing or arrow-key move: stopped as by Stop (laser off, head where it is, job
        to start again), and the "lid open" alert is shown.
        A cut already paused stays paused, resumed by Start/Pause once the lid is closed
        (assumed); on-screen text of the alert (profile) not recorded. The stop starts the
        timed extraction: the error checker then reports the lid open during extraction."""
        if self.state not in (MachineState.RUNNING, MachineState.FRAMING, MachineState.JOGGING):
            return
        self._jog_target = None
        self._extraction_after_stop()
        self.activity = None
        self.laser_on = False
        self.state = MachineState.READY
        self.alert = LID_OPEN
        self.alert_count += 1

    def _pause_alert(self, alert: str, paused_too: bool = False) -> None:
        """A running (or paused) cut stops with an alert: "Water Error / Work Paused"
        ([M p.43]) when the chiller stops (the lid, for its part, stops at once:
        ``_stop_on_open_lid``). Resume: Start/Pause, once the cause is fixed. Assumed: a cut
        already paused shows nothing, except for the scheduled fault (``paused_too``)."""
        if self.state is MachineState.RUNNING or (
            paused_too and self.state is MachineState.PAUSED
        ):
            self.state = MachineState.PAUSED
            self.laser_on = False
            self.alert = alert
            self.alert_count += 1

    def _require_cut_safety(self) -> None:
        """Start or resume: chiller on (Water Error, [M p.43]) and lid closed."""
        if not self.peripherals["chiller"]:
            raise TransitionError(
                tr(
                    "« Start » impossible : {alert} (refroidisseur éteint)",
                    alert=self.profile.alert_text(WATER_ERROR),
                )
            )
        self._require_lid("Start")

    def _require_lid(self, action: str) -> None:
        """Lid open: firing and cutting refused (training choice; assumed, to be confirmed
        on the BRM)."""
        if not self.peripherals["lid_closed"]:
            raise TransitionError(
                tr(
                    "« {action} » impossible : capot ouvert ; le fermer avant de tirer ou de "
                    "découper (sécurité)",
                    action=tr(action),
                )
            )

    def _fault_before(self, target: float) -> bool:
        """Does a scheduled fault happen before time ``target`` of the cut?"""
        at, activity = self.chiller_fault_at, self.activity
        return (
            at is not None and activity is not None and activity.is_job
            and self.state in (MachineState.RUNNING, MachineState.PAUSED) and target >= at
        )  # fmt: skip

    def _chiller_fault(self) -> None:
        """Chiller fault scheduled by a mission: only once, logged as a machine event (not an
        action of the student)."""
        if self.state is not MachineState.RUNNING and self.state is not MachineState.PAUSED:
            return  # cut finished at this very moment: nothing left to interrupt
        self.chiller_fault_at = None
        self.peripherals["chiller"] = False
        self._pause_alert(WATER_ERROR, paused_too=True)
        self.actions.append(Action(CHILLER_FAULT, (), True, "", self.state.name))
