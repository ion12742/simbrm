"""Tests of the journal of trials and scores (SQLite)."""

# BRM data licence: the MDF setting 47 mm/s at 90 % used below is the indicative setting of the
# BRM material library for LightBurn (.clb), by BRM, under CC BY-NC 4.0
# (https://creativecommons.org/licenses/by-nc/4.0/); see the head of materials/materials.yaml.

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from helpers import BRM, PANEL
from simbrm.core.job import Layer
from simbrm.core.machine import Machine, MachineState
from simbrm.missions.mission import evaluate, machine_missions, prepare
from simbrm.sim.material_model import Outcome, load_materials
from simbrm.storage.journal import Journal, JournalError, default_path, journal_text

MISSIONS = machine_missions("brm_pro_1300")


def _journal(tmp_path: Path) -> Journal:
    return Journal(tmp_path / "journal" / "journal.sqlite")  # folder created when needed


def test_mission_and_its_actions_are_kept(tmp_path):
    journal = _journal(tmp_path)
    machine = Machine(BRM)
    prepare(MISSIONS[0], machine)
    machine.release_emergency_stop()
    machine.set_switch("key_3", True)  # before key no. 1: a correction
    machine.set_switch("key_1", True)
    score = evaluate(MISSIONS[0], machine)
    started = datetime(2026, 11, 11, 5, 40, 0)
    run_id = journal.record_mission(MISSIONS[0], score, machine.actions, started)
    (row,) = journal.missions()
    assert (row.id, row.mission_id, row.total) == (run_id, "power_on", 15)
    assert row.points == score.points < 15
    assert row.started.startswith("2026-11-11T05:40:00")  # local time and offset
    assert row.corrections == score.corrections
    assert journal.actions(run_id) == machine.actions
    journal.close()


def test_cuts_are_kept_most_recent_first(tmp_path):
    journal = _journal(tmp_path)
    first = Layer(0, speed=60, power_max=85, power_min=60)
    second = Layer(0, speed=40, power_max=95, power_min=60, passes=2)
    journal.record_cut("square_50mm.rd", "plywood_3_5", first, True, Outcome.NOT_THROUGH)
    journal.record_cut("square_50mm.rd", "plywood_3_5", second, False, Outcome.NOT_THROUGH)
    newest, oldest = journal.cuts()
    assert (newest.speed, newest.passes, newest.focus) == (40.0, 2, False)
    assert (oldest.power_max, oldest.outcome) == (85.0, "NOT_THROUGH")
    text = journal_text(journal)
    assert "square_50mm.rd, calque 0, contreplaqué 3,5 mm : 40 mm/s, 95 %, × 2 passages" in text
    assert "sans autofocus → pas traversé" in text
    assert "Missions corrigées :\n  (aucune)" in text
    journal.close()


def test_journal_survives_reopening(tmp_path):
    path = tmp_path / "j.sqlite"
    journal = Journal(path)
    journal.record_cut("x", "mdf_3", Layer(1, speed=47, power_max=90), True, Outcome.THROUGH)
    journal.close()
    reopened = Journal(path)
    assert len(reopened.cuts()) == 1
    reopened.close()


def test_unknown_version_or_unreadable_file_is_refused(tmp_path):
    path = tmp_path / "j.sqlite"
    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(JournalError, match="version 99"):
        Journal(path)
    garbage = tmp_path / "pas_une_base.sqlite"
    garbage.write_bytes(b"ceci n'est pas une base SQLite" * 100)
    with pytest.raises(JournalError, match="illisible"):
        Journal(garbage)


def test_default_path_is_local_and_not_in_the_repository(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert default_path() == tmp_path / "simbrm" / "journal.sqlite"
    monkeypatch.delenv("LOCALAPPDATA")
    assert default_path() == Path.home() / ".local" / "share" / "simbrm" / "journal.sqlite"


# --- In the window ------------------------------------------------------------------------------


def _window(journal: Journal | None, materials=True):
    from simbrm.ui.main_window import MainWindow

    return MainWindow(BRM, PANEL, load_materials() if materials else None, MISSIONS, journal)


def _play_mission_3(window) -> None:
    window.missions.mission_box.setCurrentIndex(2)
    window.missions.start()
    keys = ["enter", "enter", "cl", "d4", "d0", "z_plus", "cl", "d9", "d5", "enter", "esc"]
    for key in keys:
        window.panel.press(key)
    window.machine.jog(120, 120)  # head over the sheet (corner at (90, 90))
    for key in ["z_minus", "focus", "enter", "frame"]:
        window.panel.press(key)
    while window.machine.state is MachineState.FRAMING:
        window.clock.advance(0.5)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    window.refresh()


def test_window_records_the_cut_and_the_mission(app, tmp_path):
    journal = _journal(tmp_path)
    window = _window(journal)
    _play_mission_3(window)
    window.refresh()  # no double entry for the same cut
    (cut,) = journal.cuts()
    assert (cut.job, cut.material, cut.speed, cut.power_max) == (
        "square_50mm.rd", "plywood_3_5", 40.0, 95.0,
    )  # fmt: skip
    assert (cut.focus, cut.outcome) == (True, "THROUGH")
    window.missions.finish()
    (run,) = journal.missions()
    assert (run.mission_id, run.points, run.total) == ("square_cut", 15, 15)
    assert any(a.name == "job_done" for a in journal.actions(run.id))
    from PySide6.QtWidgets import QPlainTextEdit

    dialog = window.show_journal()
    assert "Mission 3" in dialog.findChild(QPlainTextEdit).toPlainText()
    dialog.close()
    window.close()
    journal.close()


def test_cut_without_material_is_not_recorded(app, tmp_path):
    journal = _journal(tmp_path)
    window = _window(journal, materials=False)
    for key in ("reset", "enter"):
        window.panel.press(key)
    from simbrm.missions.mission import sample_job

    window.show_job(sample_job("square_50mm.rd"))
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    window.refresh()
    assert journal.cuts() == []
    window.close()
    journal.close()


def test_window_without_journal_has_its_menu_disabled(app):
    window = _window(None)
    assert not window.actions_by_name["journal"].isEnabled()
    assert window.show_journal() is None


# --- Edge cases ---------------------------------------------------------------------------------


def test_action_arguments_with_spaces_are_read_back_identically(tmp_path):
    from simbrm.core.machine import Action
    from simbrm.missions.mission import Score

    journal = _journal(tmp_path)
    actions = [
        Action("load_job", ("mon carre.rd",), True, "", "READY"),
        Action("load_job", ("",), True, "", "READY"),
        Action("press_reset", (), False, "« Reset » impossible", "OFF"),
    ]
    run_id = journal.record_mission(MISSIONS[0], Score(0, 15, ()), actions, datetime.now())
    assert journal.actions(run_id) == actions
    journal.close()


def test_corrections_are_shown_under_each_mission(tmp_path):
    from simbrm.missions.mission import Score

    journal = _journal(tmp_path)
    machine = Machine(BRM)
    prepare(MISSIONS[0], machine)
    score = evaluate(MISSIONS[0], machine)
    journal.record_mission(MISSIONS[0], score, machine.actions, datetime.now())
    text = journal_text(journal)
    assert f"      • {score.corrections[0]}" in text
    assert isinstance(score, Score)
    journal.close()


def test_write_error_becomes_a_journal_error(tmp_path):
    journal = _journal(tmp_path)
    journal.close()  # closed database: every write fails
    with pytest.raises(JournalError, match="journal non écrit"):
        journal.record_cut("x", "mdf_3", Layer(0, speed=10, power_max=50), True, Outcome.THROUGH)


def test_refused_database_is_closed_and_can_be_deleted(tmp_path):
    path = tmp_path / "j.sqlite"
    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version = 7")
    db.close()
    with pytest.raises(JournalError):
        Journal(path)
    path.unlink()  # on Windows, impossible if the connection had stayed open


def test_folder_that_cannot_be_created_is_a_journal_error(tmp_path):
    blocker = tmp_path / "fichier"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(JournalError, match="dossier impossible à créer"):
        Journal(blocker / "sous-dossier" / "journal.sqlite")


def test_command_line_puts_the_journal_in_local_app_data(app, monkeypatch, tmp_path):
    """Real start: the database is created in %LOCALAPPDATA% (redirected here), then closed."""
    from PySide6.QtWidgets import QApplication

    from simbrm import __main__ as entry
    from simbrm.ui.main_window import MainWindow

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    def fake_exec(self):
        for window in QApplication.topLevelWidgets():
            if isinstance(window, MainWindow):
                window.close()
        return 0

    monkeypatch.setattr(QApplication, "exec", fake_exec)
    assert entry.main([]) == 0
    path = tmp_path / "simbrm" / "journal.sqlite"
    assert path.is_file()
    path.unlink()  # closed: the file is no longer locked


def _wait(window) -> None:
    while window.machine.state in (MachineState.RUNNING, MachineState.FRAMING):
        window.clock.advance(0.5)
    window.refresh()


def test_journal_matches_the_results_panel_and_each_cut_once(app, tmp_path):
    journal = _journal(tmp_path)
    window = _window(journal)
    _play_mission_3(window)
    (cut,) = journal.cuts()
    shown = window.results.results()
    assert {cut.layer: cut.outcome} == {i: o.name for i, o in shown.items()}
    window.show_job(window.machine.job)  # same job loaded again: no new trial
    box = window.results.material_box
    window.missions.finish()  # material unlocked
    box.setCurrentIndex(box.findData("mdf_3"))  # new sheet: no new trial
    window.refresh()
    assert len(journal.cuts()) == 1
    window.panel.press("start_pause")  # second trial
    _wait(window)
    assert len(journal.cuts()) == 2
    window.panel.press("start_pause")
    window.clock.advance(0.5)
    window.panel.press("stop")  # stopped: nothing recorded
    _wait(window)
    assert len(journal.cuts()) == 2
    window.missions.start()  # mission started again: nothing recorded
    window.refresh()
    assert len(journal.cuts()) == 2
    window.close()
    journal.close()


def test_mission_is_recorded_once_even_if_finished_twice(app, tmp_path):
    journal = _journal(tmp_path)
    window = _window(journal)
    window.missions.start()
    window.missions.finish()
    assert window.missions.finish() is None
    assert len(journal.missions()) == 1
    window.close()
    journal.close()


def test_journal_error_in_the_window_is_shown_not_raised(app, tmp_path):
    journal = _journal(tmp_path)
    window = _window(journal)
    journal.close()  # the database becomes unusable
    window.missions.start()
    window.missions.finish()
    assert "journal non écrit" in window.statusBar().currentMessage()
    window.close()


def test_mission_ids_of_an_older_version_are_read_under_their_new_name(tmp_path):
    """Rows written before the mission ids were renamed keep reading as the same missions."""
    journal = _journal(tmp_path)
    with journal._db:
        journal._db.execute(
            "INSERT INTO mission_runs (mission_id, title, started, finished, points, total, "
            "corrections) VALUES ('allumage', 't', 's', 'f', 1, 2, '[]')"
        )
    (row,) = journal.missions()
    assert row.mission_id == "power_on"
    journal.close()
