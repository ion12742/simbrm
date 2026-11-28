"""Tests of the HTML session report and of the cut → mission link."""

import sqlite3
from datetime import datetime, timedelta

from simbrm.core.job import Layer
from simbrm.core.machine import Action, MachineState
from simbrm.missions.mission import Score, machine_missions, sample_job
from simbrm.sim.material_model import Outcome
from simbrm.storage.journal import Journal
from simbrm.storage.report import session_report

MISSIONS = machine_missions("brm_pro_1300")


def _journal(tmp_path) -> Journal:
    return Journal(tmp_path / "j.sqlite")


def test_report_shows_missions_errors_cuts_and_settings(tmp_path):
    start = datetime.now() - timedelta(minutes=1)
    journal = _journal(tmp_path)
    refused = Action("press_reset", (), False, "« Reset » impossible : machine hors tension", "OFF")
    ids = journal.record_cuts("<carré>.rd", "plywood_3_5", [Layer(0, speed=40, power_max=95)],
                              True, [Outcome.THROUGH], air=False)  # fmt: skip
    journal.record_mission(MISSIONS[2], Score(9, 15, ()), [refused], start, cut_ids=ids)
    page = session_report(journal, start)
    assert page.startswith("<!DOCTYPE html>") and "<meta charset='utf-8'>" in page
    assert "Mission 3" in page and "9 / 15" in page
    assert "« Reset » impossible : machine hors tension" in page  # errors
    assert "&lt;carré&gt;.rd" in page and "<carré>" not in page  # escaped text
    assert "40 mm/s" in page and "95 %" in page and "traversé" in page
    assert "contreplaqué 3,5 mm" in page  # readable material name
    journal.close()


def test_report_keeps_only_this_session(tmp_path):
    journal = _journal(tmp_path)
    journal.record_cuts("ancien.rd", "plywood_3_5", [Layer(0, speed=40, power_max=95)],
                        True, [Outcome.THROUGH])  # fmt: skip
    page = session_report(journal, datetime.now() + timedelta(minutes=1))
    assert "ancien.rd" not in page and page.count("(aucun)") >= 3
    journal.close()


def test_old_journal_gets_the_run_id_column(tmp_path):
    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE cuts (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, job TEXT "
        "NOT NULL, material TEXT NOT NULL, layer INTEGER NOT NULL, speed REAL NOT NULL, "
        "power_max REAL NOT NULL, power_min REAL NOT NULL, passes INTEGER NOT NULL, focus "
        "INTEGER NOT NULL, outcome TEXT NOT NULL)"
    )
    db.commit()
    db.close()
    journal = Journal(path)
    journal.record_cut("x", "mdf_3", Layer(0, speed=10, power_max=50), True, Outcome.THROUGH)
    assert journal.cuts()[0].run_id is None
    journal.close()


def test_cuts_of_a_mission_are_linked_to_it_and_free_cuts_are_not(app, tmp_path):
    from simbrm.__main__ import build_window

    journal = _journal(tmp_path)
    window = build_window(journal)
    panel = window.missions
    box = panel.mission_box
    box.setCurrentIndex(box.findData("square_cut"))
    panel.start_button.click()
    window.machine.jog(120, 120)
    for key in ("focus", "enter", "start_pause"):
        window.panel.press(key)
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    window.refresh()
    panel.finish_button.click()
    run_id = journal.missions()[0].id
    assert [c.run_id for c in journal.cuts()] == [run_id]
    report = tmp_path / "seance.html"
    assert window.save_session_report(report).startswith("Rapport de séance écrit")
    page = report.read_text(encoding="utf-8")
    assert "Mission 3 : découper un carré" in page and "60 mm/s" in page
    assert window.save_session_report(tmp_path).startswith("Rapport non écrit")  # a folder
    window.clock.advance(window.machine.extraction_left + 1)
    window.close()
    journal.close()


# --- Escaping, joint writing, free and exam cuts ----------------------------------------------


def test_every_journal_text_is_escaped(tmp_path):
    from simbrm.missions.mission import Mission

    start = datetime.now() - timedelta(minutes=1)
    journal = _journal(tmp_path)
    mission = Mission("m", "<b>titre</b>", "s", "i")
    refused = Action("load_job", ("<x>",), False, "<i>motif</i>", "READY")
    journal.record_mission(mission, Score(0, 1, ()), [refused], start)
    page = session_report(journal, start)
    for raw in ("<b>", "<x>", "<i>"):
        assert raw not in page
    assert "&lt;b&gt;titre&lt;/b&gt;" in page and "&lt;i&gt;motif&lt;/i&gt;" in page
    journal.close()


def test_mission_and_its_cuts_are_written_together(tmp_path):
    journal = _journal(tmp_path)
    ids = journal.record_cuts("c.rd", "plywood_3_5", [Layer(0, speed=40, power_max=95)], True,
                              [Outcome.THROUGH])  # fmt: skip
    run = journal.record_mission(MISSIONS[2], Score(1, 15, ()), [], datetime.now(), ids)
    assert journal.cuts()[0].run_id == run
    journal.close()


def _play_mission_3(window) -> None:
    window.machine.jog(120, 120)
    for key in ("focus", "enter", "start_pause"):
        window.panel.press(key)
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    window.refresh()


def test_free_cuts_and_exam_cuts(app, tmp_path):
    """Free cut before a mission: no mission; cut during mission 3 of an exam: linked to the
    mission 3 row, not to the "exam" row; report disabled during the exam (it would show
    the scores)."""
    from simbrm.__main__ import build_window

    journal = _journal(tmp_path)
    window = build_window(journal)
    window.show_job(sample_job("square_50mm.rd"))
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    for key in ("reset", "enter"):
        window.panel.press(key)
    _play_mission_3(window)  # free cut
    assert journal.cuts()[0].run_id is None
    panel = window.missions
    panel.exam_button.click()
    assert not window.actions_by_name["session_report"].isEnabled()
    for number in range(len(MISSIONS)):
        if panel.current.id == "square_cut":
            _play_mission_3(window)
        panel.finish_button.click()
        if number < len(MISSIONS) - 1:
            panel.start_button.click()
    assert window.actions_by_name["session_report"].isEnabled()
    runs = {r.mission_id: r.id for r in journal.missions(limit=50)}
    cut = journal.cuts()[0]
    assert cut.run_id == runs["square_cut"] and cut.run_id != runs["exam"]
    window.clock.advance(window.machine.extraction_left + 1)
    window.close()
    journal.close()
