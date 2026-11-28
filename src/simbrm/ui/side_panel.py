"""Power-on panel, right-hand side of the machine ([FL] fab lab training guide §4, [M p.43]).

- **Emergency stop**: big red button. One click presses it (everything stops, alarm on the
  screen); another click releases it "with a quarter turn" (p.43).
- **Reset button no. 2**: switches the machine on (Fab Lab procedure); after a released
  emergency stop, it restores power and motors (p.43, assumed); Enter on the panel then
  clears the message, and HOME homes the machine again.
- **Key no. 1, key no. 3, switch no. 4**: to be set to "on" before reset button no. 2.
- **Ammeters 1 and 2**: tube current; the needle of no. 1 rises when the laser fires
  (assumed: a single simulated tube, no. 2 stays at rest; no value in mA, no source).
- Panel tooltip: the other elements of the real side panel, not simulated (a tooltip rather
  than text: the window keeps its height, the panel screen stays whole).

Real side panel, BRM manual p.15: main switch, ammeters 1 and 2, Laser Power 1 and 2
switches, Axis U / Axis Y, Auxiliary ON/OFF, Auto/Manual with current buttons, Reset button,
Internet, Udisk, Mouse, PC sockets. Mapping to the Fab Lab numbers, provisional and to be
confirmed (assumed): key no. 1 = main switch, key no. 3 = Laser Power, switch no. 4 =
Auxiliary ON, button no. 2 = Reset. The Reset button of p.15 is the one that restores power
after an emergency stop (p.43 and p.15): here reset button no. 2.

Assumed: simplified layout and look.
All actions go through the window (``run``), which shows the refusals.
"""

from collections.abc import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from simbrm.core.machine import Machine
from simbrm.texts import N_, tr

# Red of the emergency stop button: dark enough for its white text (5.6 to 1; the former red
# #e53935 only gave 4.2). Pressed: a darker red.
ESTOP_FILL, ESTOP_PRESSED_FILL = "#c62828", "#8e0000"
ESTOP_TEXT = "#ffffff"
ESTOP_STYLE = (
    "QPushButton {{ background: {fill}; color: {text}; font-weight: bold; border-radius: 34px;"
    " border: 4px solid #fdd835; min-width: 68px; min-height: 68px; font-size: 8pt; }}"
)


# Elements of the real side panel (BRM manual p.15) that the simulator does not reproduce.
OTHER_ELEMENTS = N_(
    "Panneau latéral (manuel BRM p.15). Correspondance provisoire, à confirmer : clé n° 1 = "
    "interrupteur général, clé n° 3 = Laser Power, interrupteur n° 4 = Auxiliary ON, "
    "bouton n° 2 = Reset (Laser Power 1 ou 2 : à confirmer). Non simulés : l'autre Laser "
    "Power, Axis U / Axis Y, Auto/Manual "
    "(boutons de courant), prises Internet, Udisk, Mouse, PC."
)


class SidePanel(QGroupBox):
    """Emergency stop, keys and reset button no. 2 of the power-on panel."""

    def __init__(
        self,
        machine: Machine,
        run: Callable[[Callable[[], None]], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(tr("Panneau latéral (côté droit, manuel BRM p.15)"), parent)
        self.machine = machine
        self._run = run
        column = QVBoxLayout(self)
        row = QHBoxLayout()
        column.addLayout(row)
        # Keys and reset in a column right of the emergency stop (narrower).
        layout = QVBoxLayout()
        self.estop = QPushButton(tr("ARRÊT\nD'URGENCE"))
        self.estop.setToolTip(
            tr(
                "Clic : enfoncer l'arrêt d'urgence ; clic à nouveau : le déverrouiller d'un "
                "quart de tour (p.43)"
            )
        )
        self.estop.clicked.connect(self.toggle_emergency_stop)
        row.addWidget(self.estop)
        row.addLayout(layout, 1)
        self.switches: dict[str, QCheckBox] = {}
        for key, label in machine.profile.power_switches:
            box = QCheckBox(label)
            box.setToolTip(tr("Procédure d'allumage du Fab Lab (guide du Fab Lab, §4)"))
            box.toggled.connect(lambda on, k=key: self._run(lambda: machine.set_switch(k, on)))
            layout.addWidget(box)
            self.switches[key] = box
        self.reset2 = QPushButton(machine.profile.power_button or "Reset")
        self.reset2.setToolTip(
            tr(
                "Bouton reset n° 2 : allume la machine ; après un arrêt d'urgence déverrouillé, "
                "réalimente (p.43)"
            )
        )
        self.reset2.clicked.connect(lambda: self._run(machine.press_power_button))
        layout.addWidget(self.reset2)
        self.ammeters = QLabel()
        self.ammeters.setWordWrap(True)  # no fixed width
        self.ammeters.setToolTip(
            tr(
                "Ampèremètres du panneau latéral (p.15) : courant du tube laser. Supposé : un "
                "seul tube simulé ; pas de valeur en mA (aucune source)."
            )
        )
        column.addWidget(self.ammeters)
        self.setToolTip(tr(OTHER_ELEMENTS))
        self.refresh()

    def toggle_emergency_stop(self) -> str:
        """Presses the emergency stop, or releases it if it is already pressed."""
        m = self.machine
        action = m.release_emergency_stop if m.emergency_stop else m.press_emergency_stop
        return self._run(action)

    def refresh(self) -> None:
        """Look of the controls from the machine (pressed button, switches)."""
        pressed = self.machine.emergency_stop
        if pressed != getattr(self, "_estop_shown", None):  # nothing to redo otherwise (50/s)
            self._estop_shown = pressed
            self.estop.setStyleSheet(
                ESTOP_STYLE.format(
                    text=ESTOP_TEXT, fill=ESTOP_PRESSED_FILL if pressed else ESTOP_FILL
                )
            )
            self.estop.setText(
                tr("ENFONCÉ\n(déverrouiller)") if pressed else tr("ARRÊT\nD'URGENCE")
            )
        needle = (
            tr("aiguille levée (le laser tire)") if self.machine.laser_on else tr("au repos")
        )
        self.ammeters.setText(
            tr("Ampèremètre 1 : {needle} — ampèremètre 2 : au repos", needle=needle)
        )
        for key, box in self.switches.items():
            box.blockSignals(True)
            box.setChecked(self.machine.switches.get(key, False))
            box.blockSignals(False)
