"""Sheet placed on the bed: material → sheet, move, size, fresh sheet after a cut.

Methods of ``MainWindow`` (ui/main_window.py), moved as they are into a mixin: they use
the attributes of the window (``self``)."""


from PySide6.QtWidgets import (
    QDialog,
)

from simbrm.core.machine import CUTTING_STATES, MachineState
from simbrm.core.sheet import DEFAULT_SIZE as DEFAULT_SHEET_SIZE
from simbrm.core.sheet import SheetError, make_sheet
from simbrm.texts import tr
from simbrm.ui.calibration import (
    SheetDialog,
)


class SheetMixin:
    """Methods of the main window (see the module text)."""

    def _material_to_sheet(self, *_args) -> None:
        """Material chosen = sheet placed (its size and place kept); "no material" = no
        sheet any more."""
        material = self.results.material if self.results is not None else None
        old = self.machine.sheet
        if material is None:
            self.machine.place_sheet(None)
        else:
            area = (self.profile.area_x, self.profile.area_y)
            size = (old.width, old.height) if old else DEFAULT_SHEET_SIZE
            where = (old.x, old.y) if old else (0.0, 0.0)
            self.machine.place_sheet(
                make_sheet(material.id, material.thickness, area, size, where, material.label)
            )
        self.bed.show_sheet(self.machine.sheet)
        self._refresh_results()
        if self.guide is not None:
            self.guide.refresh()  # "material chosen": a training step

    def _cutting(self) -> bool:
        return self.machine.state in CUTTING_STATES

    def _sheet_changed(self, before) -> None:
        """The sheet has moved or changed size: after a cut (or laser shots), it is a new
        sheet (assumed); the cut line and the marks disappear."""
        if self.machine.sheet != before and (
            self.machine.last_activity is not None or self.machine.marks
        ):
            self._new_sheet(new_material=True)
        self.bed.show_sheet(self.machine.sheet)
        self._refresh_results()

    def move_sheet(self, x: float, y: float) -> str:
        """Sheet dragged on the bed (Ctrl + drag): new corner, brought back inside the bed;
        refused during a cut. Assumed: in a mission, the sheet moves freely (placing the
        sheet is one of the actions to learn)."""
        sheet = self.machine.sheet
        if sheet is None:
            return ""
        if self._cutting():
            self.bed.show_sheet(sheet)  # put back in its place
            message = tr("Plaque : pas de déplacement pendant une découpe.")
            self._show_message(message)
            return message
        self.machine.place_sheet(sheet.placed(x, y, (self.profile.area_x, self.profile.area_y)))
        self._sheet_changed(sheet)
        return ""

    def set_sheet_geometry(self, x: float, y: float, width: float, height: float) -> str:
        """Size and corner of the sheet (Sheet menu); returns the refusal or ""."""
        sheet = self.machine.sheet
        if sheet is None:
            message = tr("Choisir d'abord le matériau (« Contrôle et matériau »).")
            self._show_message(message)
            return message
        if self._cutting():
            message = tr("Plaque : pas de changement pendant une découpe.")
            self._show_message(message)
            return message
        try:
            self.machine.place_sheet(make_sheet(
                sheet.material_id, sheet.thickness, (self.profile.area_x, self.profile.area_y),
                (width, height), (x, y), sheet.label,
            ))  # fmt: skip
        except SheetError as error:
            self._show_message(tr("plaque impossible : {error}", error=error))
            return str(error)
        placed = self.machine.sheet
        if (placed.x, placed.y) != (x, y):
            self._show_message(
                tr("Plaque : coin ramené à ({x:g} ; {y:g}) mm", x=placed.x, y=placed.y)
            )
        self._sheet_changed(sheet)
        return ""

    def choose_sheet(self) -> str:
        """Opens the sheet window, then applies the values if confirmed."""
        if self.machine.sheet is None:
            return self.set_sheet_geometry(0, 0, *DEFAULT_SHEET_SIZE)
        dialog = SheetDialog(self.machine.sheet, (self.profile.area_x, self.profile.area_y), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return ""
        return self.set_sheet_geometry(*dialog.values())

    def fresh_sheet(self, ask: bool = True) -> str:
        """« Plaque › Nouvelle plaque » (sheet › new sheet) menu: same material, same size and
        same place, but a fresh sheet: cut line, Laser key marks, results and cumulated
        energy cleared. Refused during a cut. Returns the refusal or the displayed message;
        "" if the user gives up."""
        if self.machine.sheet is None:
            message = tr("Choisir d'abord le matériau (« Contrôle et matériau »).")
            self._show_message(message)
            return message
        if self._cutting() or self.machine.state is MachineState.FRAMING:
            message = tr("Plaque : pas de nouvelle plaque pendant une découpe ou un cadrage.")
            self._show_message(message)
            return message
        if ask and not self.confirm(tr("Poser une plaque neuve (le trait coupé sera effacé) ?")):
            return ""
        self._new_sheet(new_material=True)
        self.bed.show_sheet(self.machine.sheet)
        self._refresh_results()
        message = tr("Plaque neuve : {label}.", label=self.machine.sheet.label)
        self._show_message(message)
        return message

    def _new_sheet(self, new_material: bool = False) -> None:
        """New sheet: the line of the last cut disappears and does not come back. The Laser
        key marks disappear only with another material: a changed layer setting (Max Power
        also sets the Laser key) keeps them (assumed)."""
        self._old_sheet = self.machine.last_activity
        self.bed.clear_trace()
        self.machine.clear_sheet_runs()  # cumulated energy: fresh sheet
        if new_material:
            self.machine.clear_marks()
