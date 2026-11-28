"""Help (sheets, right click) and log of the window: session report, "Journal" (log)
window, finished cuts recorded.

Methods of ``MainWindow`` (ui/main_window.py), moved as they are into a mixin: they use
the attributes of the window (``self``)."""

import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from simbrm.core.job import CutMode
from simbrm.core.machine import RunRecord
from simbrm.help.cards import card_for_key
from simbrm.sim.material_model import Material, fill_outcome, run_outcome
from simbrm.storage.journal import JournalError, journal_text
from simbrm.storage.report import session_report
from simbrm.texts import tr
from simbrm.ui.cards import CardsDialog


class JournalMixin:
    """Methods of the main window (see the module text)."""

    def help_for(self, target: str, label: str = "") -> str:
        """Context help: opens the sheet of the key or field ``target``; returns the sheet
        id, or "" if there is none (message in the status bar, with ``label``: what the
        student pointed at)."""
        card = card_for_key(self.cards, target) if target else None
        if card is None:
            shown = label or target
            self._show_message(
                tr("Pas de fiche pour « {shown} » (menu Aide › Fiches).", shown=shown)
            )
            return ""
        self.show_cards(card.id)
        return card.id

    def show_cards(self, card_id: str = "") -> CardsDialog | None:
        """The "Fiches des paramètres" (parameter sheets) window, opened on ``card_id`` if
        it is given."""
        if not self.cards or self.exam_active:
            return None
        if self._cards_dialog is None:  # a single window, reused (context help)
            self._cards_dialog = CardsDialog(self.cards, self)
        dialog = self._cards_dialog
        if card_id:
            dialog.select(card_id)
        dialog.show()
        dialog.raise_()
        return dialog

    def choose_session_report(self) -> str:
        """« Rapport de séance » (session report) menu: chooses where to save the page, then
        writes it."""
        default = self._last_dir / f"seance_{self._session_start:%Y-%m-%d_%Hh%M}.html"
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Rapport de séance"), str(default), tr("Page HTML (*.html)")
        )
        return self.save_session_report(path) if path else ""

    def save_session_report(self, path: str | Path) -> str:
        """Writes the session report (since the window was opened); returns the message
        shown in the status bar."""
        if self.journal is None:
            return ""
        path = Path(path)
        try:
            path.write_text(session_report(self.journal, self._session_start), encoding="utf-8")
        except OSError as error:
            message = tr("Rapport non écrit : {error}", error=error.strerror or error)
        except sqlite3.Error as error:  # unreadable log (locked, damaged…)
            message = tr("Rapport non écrit : journal illisible ({error})", error=error)
        else:
            message = tr("Rapport de séance écrit : {path}", path=path)
        self._show_message(message)
        return message

    def show_journal(self) -> QDialog | None:
        """The "Journal" (log) window: latest graded missions and latest trials."""
        if self.journal is None:
            return None
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)  # destroyed when closed
        dialog.setWindowTitle(tr("Journal des essais et des scores"))
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit(journal_text(self.journal))
        text.setReadOnly(True)
        layout.addWidget(text)
        close = QPushButton(tr("Fermer"))
        close.clicked.connect(dialog.close)
        layout.addWidget(close)
        dialog.resize(760, 420)
        dialog.show()
        return dialog

    def _note_finished_run(self) -> None:
        """A new cut that went to the end: keeps the material in place at that moment
        (calibration caliper and magnifier), then writes the cut to the log.
        Only once per cut (not at every frame)."""
        run = self.machine.finished_run
        if run is None or run is self._noted_run:
            return
        self._noted_run = run
        material = self.results.material if self.results is not None else None
        self._run_material = (run, material)
        self._journal_cut(run, material)

    def _note_refusals(self) -> None:
        """Refused actions outside a mission: written to the log once each. Those of a
        mission are kept with the mission (``mission_actions``)."""
        actions = self.machine.actions
        if len(actions) < self._actions_seen:  # action list emptied (mission started…)
            self._actions_seen = 0
        new = actions[self._actions_seen:]
        self._actions_seen = len(actions)
        in_mission = self.missions is not None and self.missions.current is not None
        if self.journal is None or in_mission:
            return
        try:
            for action in new:
                if not action.ok:
                    self.journal.record_refusal(action)
        except JournalError as error:
            self._show_message(str(error))

    def _journal_cut(self, run: RunRecord, material: Material | None) -> None:
        """Writes to the log a cut that went to the end, one line per cut layer: the same
        layers as « Contrôle et matériau » (Line layers with laser-on strokes and a speed; a
        material must be chosen), with the result of this cut alone (the panel shows the
        sheet, with cumulated energy). A log error is shown in the status bar."""
        job = self.machine.job
        if self.journal is None or material is None or job is None:
            return
        if self._ramp is not None and job is self._ramp[0]:
            return  # the ramp is an engraving: recorded when it is read (record_ramp)
        cut = {stroke.layer for stroke in job.strokes if stroke.laser_on}
        layers = [
            layer for layer in run.layers
            if layer.index in cut and layer.mode is not CutMode.FILL and layer.speed > 0
        ]  # fmt: skip
        # Result of this cut alone (overlapping strokes included); the panel shows the
        # sheet (cumulated energy).
        outcomes = [run_outcome(material, self.profile, run, x.index) for x in layers]
        intervals: list[float | None] = [None] * len(layers)
        # Fill engravings: their engraving result and their interval.
        for layer in run.layers:
            if layer.index not in cut or layer.mode is not CutMode.FILL or layer.speed <= 0:
                continue
            interval = run.interval(layer.index)
            engraved = fill_outcome(material, self.profile, layer, interval, run.focus)
            if engraved is not None:
                layers.append(layer)
                outcomes.append(engraved)
                intervals.append(interval)
        if not layers:
            return
        try:
            ids = self.journal.record_cuts(
                job.name, material.id, layers, run.focus, outcomes, air=run.air,
                intervals=intervals,
            )  # fmt: skip
            if self.missions is not None and self.missions.current is not None:
                self._mission_cuts += ids  # attached to the mission when it is graded
        except JournalError as error:
            self._show_message(str(error))
