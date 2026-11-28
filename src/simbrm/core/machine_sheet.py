"""Placed sheet and the cuts accumulated on it; focus offset of the sheet.

Methods of ``Machine`` (core/machine.py), moved unchanged into a
mixin: they use the machine attributes (``self``)."""

from simbrm.core.machine_types import (
    RunRecord,
)
from simbrm.core.sheet import Sheet


class SheetMixin:
    """Methods of the virtual machine (see the module docstring)."""

    def _add_sheet_run(self, run: RunRecord | None) -> None:
        """Add a finished cut to those of the sheet. Assumed: only cuts of the same job placed
        at the same spot add up (otherwise the lines do not overlap: start again from zero);
        a job sent again by LightBurn is another job; a stopped cut (Stop, alarm) adds
        nothing."""
        if run is None:
            return
        last = self.sheet_runs[-1] if self.sheet_runs else None
        if self._sheet_job is not self.job or (last is not None and last.offset != run.offset):
            self.sheet_runs = []
            self._sheet_job = self.job
        self.sheet_runs.append(run)

    def runs_on_sheet(self) -> list[RunRecord]:
        """Finished cuts on the sheet with the loaded job (empty for another job)."""
        return list(self.sheet_runs) if self._sheet_job is self.job else []

    def clear_sheet_runs(self) -> None:
        """New sheet: nothing has been cut on it yet."""
        self.sheet_runs = []
        self._sheet_job = None

    def place_sheet(self, sheet: "Sheet | None") -> None:
        """Place (or remove) the sheet. Sheet removed or of another thickness: autofocus must
        be done again; a plain X/Y move keeps it (the height does not change), and so does the
        first sheet placed (assumed)."""
        old = self.sheet
        if old is not None and (sheet is None or sheet.thickness != old.thickness):
            self.focus_done = False
        if sheet != old:
            self.clear_sheet_runs()  # another sheet, or sheet moved: nothing cut on it
        self.sheet = sheet

    def defocus(self) -> float | None:
        """Offset (mm) between the sheet surface and the focal point (+ = surface too high),
        or None if it is unknown (no sheet, optics or bed)."""
        if self.sheet is None or self.profile.focal_plane is None or self.bed_z is None:
            return None
        return self.bed_z + self.sheet.thickness - self.profile.focal_plane
