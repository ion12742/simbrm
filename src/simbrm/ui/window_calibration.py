"""The "Calibration" menu of the window: test grid, kerf comb and caliper, focus ramp and
magnifier; refusal of a measurement on a sheet that has already been cut.

Methods of ``MainWindow`` (ui/main_window.py), moved as they are into a mixin: they use
the attributes of the window (``self``)."""


from PySide6.QtWidgets import (
    QDialog,
)

from simbrm.calibration.focus_ramp import RampError, RampSpec, build_ramp_job, read_ramp
from simbrm.calibration.kerf import KerfError, KerfSpec, build_kerf_job, measure
from simbrm.calibration.material_grid import GridError, GridSpec, build_grid_job, grid_labels
from simbrm.core.job import Job
from simbrm.sim.material_model import Outcome, run_outcome
from simbrm.storage.journal import JournalError
from simbrm.texts import N_, tr
from simbrm.ui.calibration import (
    CaliperDialog,
    GridDialog,
    KerfDialog,
    LoupeDialog,
    RampDialog,
)

# Why the calibration piece cannot be read, per piece (cut comb, engraved ramp): whole
# sentences, for the translation.
_PROBLEMS = {
    "comb": (
        N_("Charger d'abord le peigne (Calibration > Peigne de kerf…), puis lancer la découpe."),
        N_("Découper d'abord le peigne jusqu'au bout (Start)."),
        N_(
            "Choisir le matériau (« Contrôle et matériau ») AVANT de découper, puis "
            "redécouper le peigne."
        ),
        N_("La plaque a changé depuis la découpe : redécouper le peigne."),
        N_(
            "Une seule découpe par plaque : poser une plaque neuve (autre matériau, ou "
            "plaque déplacée), puis redécouper le peigne."
        ),
    ),
    "ramp": (
        N_("Charger d'abord la rampe (Calibration > Rampe de focale…), puis lancer la gravure."),
        N_("Graver d'abord la rampe jusqu'au bout (Start)."),
        N_(
            "Choisir le matériau (« Contrôle et matériau ») AVANT de graver, puis "
            "regraver la rampe."
        ),
        N_("La plaque a changé depuis la gravure : regraver la rampe."),
        N_(
            "Une seule gravure par plaque : poser une plaque neuve (autre matériau, ou "
            "plaque déplacée), puis regraver la rampe."
        ),
    ),
}


class CalibrationMixin:
    """Methods of the main window (see the module text)."""

    def choose_material_grid(self) -> str:
        """Opens the test grid settings, then loads the grid if confirmed."""
        dialog = GridDialog(
            (self.profile.area_x, self.profile.area_y), self, self.profile.recommended_cut_speed
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return ""
        return self.make_material_grid(dialog.spec())

    def make_material_grid(self, spec: GridSpec) -> str:
        """Builds the test grid and loads it as a job; returns the refusal (impossible
        settings, busy machine) or ""."""
        try:
            job = build_grid_job(spec, (self.profile.area_x, self.profile.area_y))
        except GridError as error:
            self._show_message(tr("grille impossible : {error}", error=error))
            return str(error)
        refusal = self.show_job(job)
        if not refusal:
            self.bed.show_labels(grid_labels(spec))  # speeds and powers, readable
            if self.results is not None:
                self.results.grid = (spec, job)  # coloured table of the results
                self.results.refresh()
        return refusal

    def choose_kerf_comb(self) -> str:
        """Opens the kerf comb settings, then loads the comb if confirmed."""
        dialog = KerfDialog((self.profile.area_x, self.profile.area_y), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return ""
        return self.make_kerf_comb(dialog.spec())

    def make_kerf_comb(self, spec: KerfSpec) -> str:
        """Builds the kerf comb and loads it; returns the refusal or ""."""
        try:
            job = build_kerf_job(spec, (self.profile.area_x, self.profile.area_y))
        except KerfError as error:
            self._show_message(tr("peigne impossible : {error}", error=error))
            return str(error)
        refusal = self.show_job(job)
        if not refusal:
            self._kerf = (job, spec)
        return refusal

    def measure_kerf_comb(self) -> str:
        """Virtual caliper: the comb must be loaded, cut to the end with this job, on a
        material chosen before the cut and still on the bed (a material or a setting changed
        afterwards puts a new sheet). Returns the displayed reading; the student then
        computes the kerf and checks it in the same window."""
        job, spec = self._kerf if self._kerf is not None else (None, None)
        text = self._calibration_problem(job, "comb")
        run, material = self.machine.finished_run, self._run_material[1]
        measurement = None
        if not text:
            try:
                measurement = measure(
                    spec, material, self.profile, run.layer(0), run.focus, run.air
                )
                text = measurement.reading(spec)
            except KerfError as error:
                text = tr("Mesure impossible : {error}", error=error)
            if measurement is not None and run is not self._kerf_recorded_run:
                self._kerf_recorded_run = run
                self._record_kerf(job, spec, material.id, run, measurement)
        if self._caliper is None:
            self._caliper = CaliperDialog(self)
        self._caliper.show_reading(text, spec, measurement)
        self._caliper.show()
        self._show_message(text)
        return text

    def _calibration_problem(self, job: Job | None, piece: str) -> str:
        """Why the calibration piece ``job`` (``piece``: "comb" or "ramp") cannot be read
        ("" if it can): it must be loaded, cut to the end with this job, on a material
        chosen before the cut and still on the bed (a change afterwards puts a new
        sheet)."""
        problems = _PROBLEMS[piece]
        m = self.machine
        run = m.finished_run
        cut_material = self._run_material[1] if self._run_material[0] is run else None
        material = self.results.material if self.results is not None else None
        if job is None or m.job is not job:
            return tr(problems[0])
        if m.current_run is None or run is not m.current_run:
            return tr(problems[1])
        if cut_material is None:
            return tr(problems[2])
        if material is not cut_material or self._old_sheet is m.last_activity:
            return tr(problems[3])
        if len(m.runs_on_sheet()) > 1:  # cumulated energy: the reading would be wrong
            return tr(problems[4])
        return ""

    def choose_focus_ramp(self) -> str:
        """Opens the focus ramp settings, then loads the ramp if confirmed."""
        dialog = RampDialog((self.profile.area_x, self.profile.area_y), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return ""
        return self.make_focus_ramp(dialog.spec())

    def make_focus_ramp(self, spec: RampSpec) -> str:
        """Builds the focus ramp and loads it; returns the refusal or ""."""
        try:
            job = build_ramp_job(spec, (self.profile.area_x, self.profile.area_y))
        except RampError as error:
            self._show_message(tr("rampe impossible : {error}", error=error))
            return str(error)
        refusal = self.show_job(job)
        if not refusal:
            self._ramp = (job, spec)
        return refusal

    def read_focus_ramp(self) -> str:
        """Virtual magnifier on the engraved ramp: table of widths; the student gives the
        focus offset and checks it in the same window. Returns the displayed text."""
        job, spec = self._ramp if self._ramp is not None else (None, None)
        text = self._calibration_problem(job, "ramp")
        reading = None
        if not text:
            run = self.machine.finished_run
            material = self._run_material[1]
            through = run_outcome(material, self.profile, run, 0)
            warning = (
                tr(
                    "Attention : la ligne a traversé ({outcome}) ; une rampe se grave "
                    "légèrement (moins de puissance ou plus de vitesse).",
                    outcome=tr(through.value),
                )
                if through is not Outcome.NOT_THROUGH
                else ""
            )
            reading = read_ramp(spec, material, run.focus, warning, run.defocus)
            text = reading.table()
            if run is not self._ramp_recorded_run:
                self._ramp_recorded_run = run
                self._record_ramp(job, spec, material.id, run, reading)
        if self._loupe is None:
            self._loupe = LoupeDialog(self)
        self._loupe.show_reading(text, reading)
        self._loupe.show()
        self._show_message(tr("Loupe : trouvez le trait le plus fin.") if reading else text)
        return text

    def _record_ramp(self, job, spec, material_id, run, reading) -> None:
        """Writes the ramp reading to the log (once per engraving)."""
        if self.journal is None:
            return
        try:
            self.journal.record_ramp(
                job.name, material_id, spec.length_mm, spec.rise_mm, run.layer(0), run.focus,
                reading.focus_offset_mm,
            )  # fmt: skip
        except JournalError as error:
            self._show_message(str(error))

    def _record_kerf(self, job, spec, material_id, run, measurement) -> None:
        """Writes the comb measurement to the log (once per cut)."""
        if self.journal is None:
            return
        try:
            self.journal.record_kerf(
                job.name, material_id, spec.pieces, spec.piece_mm, run.layer(0), run.focus,
                measurement.outcome, measurement.measured_mm, measurement.kerf_mm,
            )  # fmt: skip
        except JournalError as error:
            self._show_message(str(error))
