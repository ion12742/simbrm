"""« Contrôle et matériau » panel: alerts of the error checker and result on the sheet.

- **Material**: chosen in the list of ``materials/materials.yaml``, before cutting: the list
  is locked during a cut; changing it after a cut puts a fresh sheet (the cut line is
  cleared). The result of a layer (not through, through, through with burnt edges) is
  computed by ``sim/material_model.py`` (``sheet_outcome`` on the sheet, ``cut_outcome``
  before any cut) and shown by a colour, the same as the cut line.
- **Result on the sheet**: provisional: the result of a layer only appears once this layer
  is cut (the answer is not read before trying, which matters for the missions). Assumed:
  without autofocus, nothing goes through (blurred beam).
- **Alerts**: the findings of ``checks/rules.py``, the most serious first, with "why" and
  "how to fix" in the tooltip.

**Fill** layer: it is an engraving; it is shown with its interval and its result (assumed
thresholds): barely marked, engraved, or engraved and burnt. Without engraving thresholds for
the material: « gravé (profondeur non simulée) ».

Assumed (v0): the result is the same along a whole layer (layer speed and Power Max, passes
added up, no acceleration; see sim/material_model.py).
"""

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from simbrm.calibration.material_grid import GridSpec, spread
from simbrm.checks.rules import Finding, Severity, run_checks
from simbrm.core.fill import scan_interval
from simbrm.core.job import CutMode, Job, Layer
from simbrm.core.machine import CUTTING_STATES, Machine
from simbrm.core.profile import MachineProfile
from simbrm.sim.material_model import (
    Material,
    Outcome,
    cut_outcome,
    fill_outcome,
    settings_text,
    sheet_outcome,
)
from simbrm.texts import N_, tr
from simbrm.ui.theme import WARNING_TEXT, readable_text

# Colours of the result on the sheet (display choice).
# Short texts of the grid table cells.
SHORT_OUTCOMES = {Outcome.THROUGH: N_("traversé"), Outcome.NOT_THROUGH: N_("pas"),
                  Outcome.BURNT: N_("brûlé")}  # fmt: skip
OUTCOME_COLORS = {
    Outcome.THROUGH: QColor("#2a7230"),  # green: successful cut (dark enough)
    # Dark orange: readable as text on a white or light grey background.
    Outcome.NOT_THROUGH: QColor(WARNING_TEXT),  # orange: to be done again
    Outcome.BURNT: QColor("#6b2f0f"),  # brown: through, burnt edges
}
SEVERITY_COLORS = {
    Severity.BLOCKING: QColor("#c62828"),
    Severity.WARNING: QColor(WARNING_TEXT),
    Severity.INFO: QColor("#1f5f99"),
}
NO_MATERIAL = N_("(aucun matériau)")


def layer_results(machine: Machine, material: Material | None) -> dict[int, Outcome]:
    """Result of each Line layer that has paths with the laser on and a speed, for this
    material.

    Fill layers (engraving) have no through / not through result: see ``fill_text``.
    Assumed: without autofocus, the beam is blurred and nothing goes through
    (``cut_outcome``); the autofocus that counts is the one at the start of the cut
    (``cut_focus``).
    """
    job = machine.job
    if job is None or material is None:
        return {}
    cut_layers = {stroke.layer for stroke in job.strokes if stroke.laser_on}
    runs = panel_runs(machine)
    results = {}
    for layer in job.layers:
        if layer.index not in cut_layers or layer.speed <= 0 or layer.mode is CutMode.FILL:
            continue
        outcome = sheet_outcome(material, machine.profile, runs, layer.index) if runs else None
        if outcome is None:
            outcome = cut_outcome(
                material, machine.profile, layer, cut_focus(machine), cut_air(machine)
            )
        results[layer.index] = outcome
    return results


def panel_runs(machine: Machine) -> list:
    """Cuts on the sheet: those finished with this job at the same place, plus the current
    one only while it is cutting (a stopped cut does not count)."""
    runs = machine.runs_on_sheet()
    running = machine.current_run
    cutting = machine.state in CUTTING_STATES
    if running is not None and cutting and all(run is not running for run in runs):
        runs.append(running)
    return runs


def cut_air(machine: Machine) -> bool:
    """Air assist of the cut: the one at its start if there was one with this job, otherwise
    the current state."""
    run = machine.current_run
    return run.air if run is not None else machine.peripherals["air"]


def cut_focus(machine: Machine) -> bool:
    """Autofocus of the cut: the one at its start if there was one with this job, otherwise
    the current state (a bed moved afterwards does not change what is cut)."""
    run = machine.current_run
    return run.focus if run is not None else machine.focus_done


def fill_text(
    layer: Layer, focus_done: bool = True, material: Material | None = None,
    profile: MachineProfile | None = None,
) -> str:
    """Line for an engraved Fill layer: settings, interval measured on its lines, result
    (barely marked, engraved or burnt, from the assumed thresholds of the material).

    Assumed: without autofocus, the engraving is blurred (like a cut that does not go
    through).
    """
    interval = scan_interval(layer.segments(laser_on=True))
    spacing = (
        tr("intervalle {interval:g} mm", interval=interval)
        if interval is not None
        else tr("intervalle inconnu")
    )
    outcome = None
    if material is not None and profile is not None:
        outcome = fill_outcome(material, profile, layer, interval, focus_done)
    if outcome is not None:
        result = tr(outcome.value) + ("" if focus_done else tr(" (flou, supposé)"))
    else:
        result = (
            tr("gravé (profondeur non simulée)") if focus_done else tr("gravé, flou (supposé)")
        )
    return tr(
        "calque {index} : Fill, {spacing}, {speed:g} mm/s, {power:.0f} % → {result}",
        index=layer.index, spacing=spacing, speed=layer.speed, power=layer.power_max,
        result=result,
    )  # fmt: skip


def learner_source(source: str) -> str:
    """The source of a rule as the student reads it: the parts that quote the manual or the
    Fab Lab guide, without file path or internal reference.
    Otherwise: « règle du simulateur (supposé) »."""
    kept = []
    for part in source.split(";"):
        part = re.sub(r"\s*docs/\S+", "", part).strip()
        if part.startswith(("[M", "[FL")) or "manuel" in part.lower() or "manual" in part.lower():
            kept.append(part)
    return " ; ".join(kept) or tr("règle du simulateur (supposé)")


def finding_text(finding: Finding) -> str:
    """Line of the alert list: "[bloquante] message"."""
    return f"[{tr(finding.severity.value)}] {finding.message}"


def _legend() -> str:
    """Colour legend, taken from OUTCOME_COLORS (a single source)."""
    return " &nbsp; ".join(
        f"<span style='color:{color.name()}'>■ {tr(outcome.value)}</span>"
        for outcome, color in OUTCOME_COLORS.items()
    )


# Mark of the list lines that give the result of a layer (grid note).
LAYER_ROLE = Qt.ItemDataRole.UserRole + 1


def _layer_item(text: str) -> QListWidgetItem:
    """A result line of a layer, marked as such."""
    item = QListWidgetItem(text)
    item.setData(LAYER_ROLE, True)
    return item


class ResultsPanel(QWidget):
    """Material choice, result per cut layer, alerts of the error checker."""

    def __init__(self, machine: Machine, materials: dict[str, Material], parent=None) -> None:
        super().__init__(parent)
        self.machine = machine
        self.materials = materials
        self.cut_layers: set[int] = set()  # layers already cut (given by the window)
        # Material set by a mission in progress: the list is locked.
        self.material_locked = False
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel(tr("Matériau sur le plateau :")))
        self.material_box = QComboBox()
        # Width independent of the longest title (otherwise the column widens).
        self.material_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.material_box.setMinimumContentsLength(12)
        self.material_box.setMinimumWidth(120)  # fixed minimum width, not the text width
        self.material_box.addItem(tr(NO_MATERIAL), None)
        for material in materials.values():
            self.material_box.addItem(material.label, material.id)
        layout.addWidget(self.material_box)

        layout.addWidget(QLabel(tr("Résultat sur la plaque (calques coupés) :")))
        self.result_list = QListWidget()
        self.result_list.setMaximumHeight(110)
        layout.addWidget(self.result_list)
        # Test grid: a coloured table instead of the list.
        self.grid: tuple[GridSpec, Job] | None = None  # grid and its job, or nothing
        self.grid_table = QTableWidget()
        self.grid_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.grid_table.setMaximumHeight(220)
        # No selection: the colour of the clicked cell would hide the result colour.
        self.grid_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.grid_table.hide()
        layout.addWidget(self.grid_table)
        # Under the table: what the list said in addition (autofocus, cumulated cuts).
        self.grid_note = QLabel()
        self.grid_note.setWordWrap(True)
        self.grid_note.hide()
        layout.addWidget(self.grid_note)
        legend = QLabel(_legend())
        legend.setWordWrap(True)  # no fixed width that pushes the areas
        layout.addWidget(legend)

        self.alerts_title = QLabel(tr("Contrôleur d'erreurs :"))  # hidden during an exam
        layout.addWidget(self.alerts_title)
        self.alert_list = QListWidget()
        self.alert_list.setWordWrap(True)
        layout.addWidget(self.alert_list)
        self.refresh()

    @property
    def material(self) -> Material | None:
        material_id = self.material_box.currentData()
        return self.materials.get(material_id) if material_id else None

    def results(self) -> dict[int, Outcome]:
        """Results of the layers already cut only."""
        all_results = layer_results(self.machine, self.material)
        return {i: o for i, o in all_results.items() if i in self.cut_layers}

    def _grid_mode(self) -> bool:
        """Table rather than list: the test grid is the loaded job, a material is chosen, and
        each square still has the settings of its cell (a setting changed on the panel would
        make the headers lie: the list comes back)."""
        if self.grid is None or self.grid[1] is not self.machine.job or self.material is None:
            return False
        spec, job = self.grid
        speeds = spread(spec.speed_min, spec.speed_max, spec.speed_count)
        powers = spread(spec.power_min, spec.power_max, spec.power_count)
        for row, power in enumerate(powers):
            for col, speed in enumerate(speeds):
                layer = job.layer(row * len(speeds) + col)
                if (layer.speed, layer.power_max) != (speed, power):
                    return False
        return True

    def fill_grid_table(self, results: dict[int, Outcome]) -> None:
        """Grid table: speeds in columns, powers in rows, as on the sheet; each cut square
        coloured by its result, the others empty."""
        assert self.grid is not None
        spec = self.grid[0]
        speeds = spread(spec.speed_min, spec.speed_max, spec.speed_count)
        powers = spread(spec.power_min, spec.power_max, spec.power_count)
        table = self.grid_table
        table.clear()
        table.setColumnCount(len(speeds))
        table.setRowCount(len(powers))
        table.setHorizontalHeaderLabels([f"{s:g} mm/s" for s in speeds])
        table.setVerticalHeaderLabels([f"{p:g} %" for p in powers])
        for row in range(len(powers)):
            for col in range(len(speeds)):
                index = row * len(speeds) + col
                outcome = results.get(index)
                item = QTableWidgetItem(tr(SHORT_OUTCOMES[outcome]) if outcome else "")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if outcome is not None:
                    color = OUTCOME_COLORS[outcome]
                    item.setBackground(color)
                    # Readable text: black or white, whichever has the most contrast.
                    item.setForeground(readable_text(color))
                    layer = self.grid[1].layer(index)
                    item.setToolTip(f"{settings_text(layer)} → {tr(outcome.value)}")
                table.setItem(row, col, item)
        table.resizeColumnsToContents()

    def _show_grid(self) -> None:
        """Test grid: the table instead of the list, and below it the list lines that are not
        layers (autofocus…), plus the cumulated total."""
        grid = self._grid_mode()
        self.grid_table.setVisible(grid)
        self.result_list.setVisible(not grid)
        self.grid_note.setVisible(grid)
        if not grid:
            return
        self.fill_grid_table(self.results())
        # The layer lines are marked (``_layer_item``): the grid already shows them; the rest
        # (autofocus…) becomes the note. Nothing depends on the language of the text.
        items = [self.result_list.item(i) for i in range(self.result_list.count())]
        notes = [item.text() for item in items if item.data(LAYER_ROLE) is None]
        count = len(panel_runs(self.machine))
        if count > 1:
            notes.append(
                tr("Après {count} découpes sur la plaque (énergie cumulée).", count=count)
            )
        self.grid_note.setText("\n".join(notes))

    def refresh(self) -> None:
        """Computes the results and the alerts again (the window calls it when something that
        matters has changed)."""
        self.material_box.setEnabled(
            self.machine.state not in CUTTING_STATES and not self.material_locked
        )
        self.result_list.clear()
        material, job = self.material, self.machine.job
        if material is None:
            self.result_list.addItem(tr("Choisir un matériau avant de couper."))
        elif job is None:
            self.result_list.addItem(tr("Aucun travail chargé."))
        else:
            results = self.results()
            count = len(panel_runs(self.machine))  # cuts on the sheet
            fills = {
                layer.index: layer for layer in job.layers
                if layer.index in self.cut_layers and layer.mode is CutMode.FILL
                and layer.speed > 0
            }  # fmt: skip
            if not results and not fills:
                self.result_list.addItem(tr("Le résultat apparaît quand un calque est coupé."))
            for index in sorted(results.keys() | fills.keys()):  # by layer number
                if index in fills:
                    self.result_list.addItem(_layer_item(fill_text(
                        fills[index], cut_focus(self.machine), material, self.machine.profile
                    )))  # fmt: skip
                    continue
                layer, outcome = job.layer(index), results[index]
                text = tr(
                    "calque {index} : {settings} → {outcome}",
                    index=index, settings=settings_text(layer), outcome=tr(outcome.value),
                )
                if count > 1:
                    text += tr(", après {count} découpes sur la plaque", count=count)
                item = _layer_item(text)
                item.setForeground(OUTCOME_COLORS[outcome])
                self.result_list.addItem(item)
            no_speed = [
                layer.index for layer in job.layers
                if layer.index in self.cut_layers and layer.speed <= 0
            ]  # fmt: skip
            for index in no_speed:
                self.result_list.addItem(
                    _layer_item(tr("calque {index} : vitesse inconnue (F absent)", index=index))
                )
            if (results or fills) and not cut_focus(self.machine):
                self.result_list.addItem(
                    tr("Autofocus non fait : le faisceau est flou (supposé).")
                )
        self._show_grid()
        self.alert_list.clear()
        findings = run_checks(self.machine)
        if not findings:
            self.alert_list.addItem(tr("Aucune alerte."))
        for finding in findings:
            item = QListWidgetItem(finding_text(finding))
            item.setForeground(SEVERITY_COLORS[finding.severity])
            item.setToolTip(
                tr(
                    "Pourquoi : {why}\nComment corriger : {fix}\nSource : {source}",
                    why=finding.why, fix=finding.fix, source=learner_source(finding.source),
                )
            )
            self.alert_list.addItem(item)
