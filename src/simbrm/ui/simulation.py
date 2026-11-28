"""Link between the simulated machine and the interface: the clock that moves time forward.

A Qt timer calls ``Machine.tick`` about 50 times per second with the real elapsed time
(measured, not assumed); the machine multiplies that time by its clock speed (×1 or ×10).
After each step, the ``changed`` signal tells the window it must redraw.

The displayed time comes only from ``core/motion.py`` (the plan of the current motion):
the interface computes no duration itself.

Every machine command goes through ``SimulationClock.do`` (the window calls it for the
toolbar and the panel); ``sync()`` brings the timer back in line with the machine state if
a command came from elsewhere.

One timer step counts at most ``MAX_TICK_S`` real seconds: after the PC went to sleep or a
window blocked the interface, the machine does not jump straight to the end.
"""

import time
from collections.abc import Callable
from math import ceil

from PySide6.QtCore import QObject, QTimer, Signal

from simbrm.core.machine import ADVANCING_STATES, Activity, Machine, MachineState, TransitionError
from simbrm.texts import tr

# Timer interval (ms): 20 ms, that is 50 frames per second at most.
TICK_INTERVAL_MS = 20
MAX_TICK_S = 1.0



def format_duration(seconds: float) -> str:
    """Readable duration, rounded to the nearest second (0.5 rounds up).

    Examples: "0:07", "12:30", "1:02:03".
    """
    total = max(0, int(seconds + 0.5))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def progress_text(machine: Machine) -> str:
    """Progress line: elapsed / total time, remaining, percentage (or empty if nothing)."""
    activity: Activity | None = machine.activity
    if activity is None:
        last = machine.last_activity
        text = ""
        if machine.state is MachineState.FINISHED and last is not None:
            text = tr(
                "Fin : durée {duration}", duration=format_duration(ceil(last.plan.total_time))
            )
        if machine.extraction_left > 0:
            extraction = tr(
                "extraction encore {seconds} s", seconds=ceil(machine.extraction_left)
            )
            text = f"{text} — {extraction}" if text else extraction.capitalize()
        return text
    if activity.is_job:
        label = tr("Découpe")
    elif machine.state is MachineState.JOGGING:
        label = tr("Déplacement")
    else:
        label = tr("Cadrage")
    if machine.state is MachineState.PAUSED:
        label += tr(" (pause)")
    # In whole seconds, consistent with each other: elapsed + remaining = total. The
    # remaining time is rounded up, so it never shows 0:00 while the machine is working.
    total = ceil(activity.plan.total_time)
    remaining = min(ceil(activity.remaining), total)
    elapsed = total - remaining
    return tr(
        "{label} : {elapsed} / {total} — reste {remaining} — {percent:.0f} %",
        label=label, elapsed=format_duration(elapsed), total=format_duration(total),
        remaining=format_duration(remaining), percent=activity.progress * 100,
    )  # fmt: skip


class SimulationClock(QObject):
    """Moves the machine forward at the pace of real time, as long as it moves."""

    changed = Signal()

    def __init__(
        self,
        machine: Machine,
        parent: QObject | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(parent)
        self.machine = machine
        self._clock = clock
        self._last = clock()
        self._extraction_shown = 0  # extraction second shown
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_INTERVAL_MS)
        self._timer.timeout.connect(self._on_timeout)

    @property
    def running(self) -> bool:
        """True if the timer is running."""
        return self._timer.isActive()

    def _on_timeout(self) -> None:
        now = self._clock()
        dt, self._last = now - self._last, now
        self._step(min(MAX_TICK_S, max(0.0, dt)))

    def advance(self, dt: float) -> None:
        """Moves forward by hand by ``dt`` real seconds (tests, captures, step by step).

        The real time spent during this call will not be counted again by the timer.
        """
        self._step(dt)
        self._last = self._clock()

    def _step(self, dt: float) -> None:
        """Moves forward by ``dt`` real seconds, notifies the interface, stops the timer at
        the end.

        When only the extraction runs (nothing moves), the interface is notified once per
        second of the countdown, not 50 times per second."""
        moving = self.machine.state in ADVANCING_STATES
        self.machine.tick(dt)
        shown = ceil(self.machine.extraction_left)
        if moving or self.machine.state in ADVANCING_STATES or shown != self._extraction_shown:
            self._extraction_shown = shown
            self.changed.emit()
        self.sync()

    def sync(self) -> None:
        """The timer runs if and only if the machine moves, or if the timed extraction after
        a cut is not finished."""
        if self.machine.state in ADVANCING_STATES or self.machine.extraction_left > 0:
            if not self._timer.isActive():
                self._last = self._clock()
                self._timer.start()
        else:
            self._timer.stop()

    def do(self, action: Callable[[], None]) -> str:
        """Runs a machine action; returns the refusal message, or "" if it is allowed."""
        try:
            action()
        except TransitionError as error:
            return str(error)
        finally:
            self.changed.emit()
            self.sync()
        return ""
