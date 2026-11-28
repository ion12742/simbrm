"""Machine peripherals: chiller, extractor, air assist, lid.

One checkbox per peripheral (``core.machine.PERIPHERALS``), checked = on (lid: closed).
Assumed: simplified layout; on the BRM, these are separate devices (chiller, extractor) and
machine controls. Switching off the chiller during a cut pauses the machine with
"Water Error" ([M p.43]); opening the lid stops it at once (lid with a magnetic contact,
BRM manual p.14). All actions go through the window (``run``), which shows the refusals.
"""

from collections.abc import Callable

from PySide6.QtWidgets import QCheckBox, QGridLayout, QGroupBox, QWidget

from simbrm.core.machine import PERIPHERALS, Machine
from simbrm.texts import N_, tr

LABELS = {"air": N_("air assisté")}  # the others: the name from PERIPHERALS
# Tooltips; BRM Pro 1300 installation manual: 135 W air pump; extraction of 550 m³ per hour
# at 15 mbar ("550 m3 bij 15 mbar": per hour assumed), low outlet for cutting, high outlet
# for engraving.
TOOLTIPS = {
    "air": N_("Coché : allumé. Pompe à air de 135 W (manuel d'installation BRM)."),
    "extraction_high": N_(
        "Coché : sortie haute de l'aspiration ouverte (gravure) ; décoché : sortie basse "
        "(découpe). Manuel d'installation BRM : aspiration de 550 m³ (par heure, supposé) à "
        "15 mbar."
    ),
}


class PeripheralsPanel(QGroupBox):
    """Peripheral checkboxes, kept up to date with the machine."""

    def __init__(
        self,
        machine: Machine,
        run: Callable[[Callable[[], None]], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(tr("Périphériques"), parent)
        self.machine = machine
        layout = QGridLayout(self)  # two columns: the window does not grow taller
        self.boxes: dict[str, QCheckBox] = {}
        for number, (key, name) in enumerate(PERIPHERALS.items()):
            box = QCheckBox(tr(LABELS.get(key, name)))
            box.setToolTip(tr(TOOLTIPS.get(key, N_("Coché : allumé (capot : fermé)"))))
            box.toggled.connect(lambda on, k=key: run(lambda: machine.set_peripheral(k, on)))
            layout.addWidget(box, number // 2, number % 2)
            self.boxes[key] = box
        self.refresh()

    def refresh(self) -> None:
        """Checkboxes from the machine (a scheduled fault turns the chiller off, for example)."""
        for key, box in self.boxes.items():
            box.blockSignals(True)
            box.setChecked(bool(self.machine.peripherals.get(key)))
            box.blockSignals(False)
