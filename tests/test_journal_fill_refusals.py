"""Tests of Fill engravings and refusals outside missions in the journal and the report."""

from datetime import datetime, timedelta

from simbrm.core.job import Layer
from simbrm.core.machine import MachineState
from simbrm.sim.material_model import EngraveOutcome, Outcome
from simbrm.storage.journal import Journal, journal_text
from simbrm.storage.report import session_report


def test_engraving_and_cut_with_the_same_outcome_name_read_differently(tmp_path):
    journal = Journal(tmp_path / "j.sqlite")
    layer = Layer(0, speed=100, power_max=60)
    journal.record_cuts("a.rd", "plywood_3_5", [layer, layer], True,
                        [Outcome.BURNT, EngraveOutcome.BURNT], intervals=[None, 0.1])  # fmt: skip
    engraving, cut = journal.cuts()[:2]  # most recent first
    assert (cut.interval, cut.outcome_text) == (None, Outcome.BURNT.value)
    assert (engraving.interval, engraving.outcome_text) == (0.1, EngraveOutcome.BURNT.value)
    journal.close()


def _window(tmp_path):
    from simbrm.__main__ import build_window

    journal = Journal(tmp_path / "j.sqlite")
    return build_window(journal), journal


def test_mission_4_engraving_is_in_the_journal_and_the_report(app, tmp_path):
    start = datetime.now() - timedelta(seconds=1)
    window, journal = _window(tmp_path)
    box = window.missions.mission_box
    box.setCurrentIndex(box.findData("square_engraving"))
    window.missions.start_button.click()
    layer = window.machine.job.layer(3)
    layer.speed, layer.power_max = 300, 20
    window.machine.jog(110, 30)
    for key in ("focus", "enter", "start_pause"):
        window.panel.press(key)
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(1.0)
    window.refresh()
    cut = journal.cuts()[0]
    assert (cut.layer, cut.interval, cut.outcome) == (3, 0.1, "ENGRAVED")
    assert "intervalle 0.1 mm → gravé" in journal_text(journal)
    window.missions.finish_button.click()
    assert journal.cuts()[0].run_id == journal.missions()[0].id
    page = session_report(journal, start)
    assert "0.1 mm" in page and ">gravé<" in page
    window.clock.advance(window.machine.extraction_left + 1)
    window.close()
    journal.close()


def test_refusals_outside_missions_are_kept_once(app, tmp_path):
    start = datetime.now() - timedelta(seconds=1)
    window, journal = _window(tmp_path)
    window.panel.press("start_pause")  # no job loaded: refused
    window.refresh()
    window.refresh()  # not recorded twice
    refusals = journal.refusals()
    assert len(refusals) == 1 and refusals[0][1].name == "start"
    assert "impossible" in refusals[0][1].message
    page = session_report(journal, start)
    assert "hors mission" in page and refusals[0][1].message.split(" : ")[0] in page
    window.close()
    journal.close()


def test_refusals_during_a_mission_stay_with_the_mission(app, tmp_path):
    window, journal = _window(tmp_path)
    window.missions.start_button.click()  # mission 1: machine off
    window.panel.press("frame")  # refused (machine off)
    window.refresh()
    assert journal.refusals() == []
    window.missions.finish_button.click()
    run = journal.missions()[0]
    assert any(not a.ok for a in journal.actions(run.id))
    window.panel.press("frame")  # after the mission: outside missions
    window.refresh()
    assert len(journal.refusals()) == 1
    window.close()
    journal.close()


def test_old_journal_gets_the_interval_and_refusals(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE cuts (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, job TEXT "
        "NOT NULL, material TEXT NOT NULL, layer INTEGER NOT NULL, speed REAL NOT NULL, "
        "power_max REAL NOT NULL, power_min REAL NOT NULL, passes INTEGER NOT NULL, focus "
        "INTEGER NOT NULL, outcome TEXT NOT NULL, air INTEGER NOT NULL DEFAULT 1, run_id "
        "INTEGER)"
    )
    db.commit()
    db.close()
    journal = Journal(path)
    journal.record_cuts("x", "mdf_3", [Layer(0, speed=10, power_max=50)], True,
                        [EngraveOutcome.ENGRAVED], intervals=[0.2])  # fmt: skip
    assert journal.cuts()[0].interval == 0.2 and journal.refusals() == []
    journal.close()


# --- Edge cases -------------------------------------------------------------------------------


def test_grouped_summary_counts_engravings_apart(tmp_path):
    journal = Journal(tmp_path / "j.sqlite")
    line, fill = Layer(0, speed=40, power_max=95), Layer(1, speed=100, power_max=60)
    fill2, line2 = Layer(2, speed=300, power_max=20), Layer(3, speed=40, power_max=95)
    journal.record_cuts(
        "mixte.rd", "plywood_3_5", [line, line2, fill, fill2], True,
        [Outcome.THROUGH, Outcome.THROUGH, EngraveOutcome.BURNT, EngraveOutcome.ENGRAVED],
        intervals=[None, None, 0.1, 0.1],
    )  # fmt: skip
    text = journal_text(journal)
    assert "2 traversé, 1 gravé, brûlé, 1 gravé" in text
    assert "bords brûlés" not in text
    journal.close()


def test_report_marks_engravings_and_escapes_refusals(tmp_path):
    from simbrm.core.machine import Action

    start = datetime.now() - timedelta(seconds=1)
    journal = Journal(tmp_path / "j.sqlite")
    layer = Layer(0, speed=100, power_max=60)
    journal.record_cuts("a.rd", "plywood_3_5", [layer, layer, layer], True,
                        [Outcome.THROUGH, EngraveOutcome.LIGHT, EngraveOutcome.ENGRAVED],
                        intervals=[None, 0.1, 0.1])  # fmt: skip
    journal.record_refusal(Action("load_job", ("<x>",), False, "<i>motif</i>", "READY"))
    page = session_report(journal, start)
    assert "<td>—</td>" in page  # cut: no interval
    assert "<span class='ko'>à peine marqué</span>" in page
    assert "<span class='ok'>gravé</span>" in page
    assert "<x>" not in page and "&lt;i&gt;motif&lt;/i&gt;" in page
    assert "load_job" not in session_report(journal, datetime.now() + timedelta(minutes=1))
    journal.close()


def test_refusals_during_the_guide_and_without_journal(app, tmp_path):
    from simbrm.__main__ import build_window

    window, journal = _window(tmp_path)
    window.guide.start_button.click()  # training: machine powered off
    window.panel.press("frame")  # refused
    window.refresh()
    assert len(journal.refusals()) == 1
    window.close()
    journal.close()
    alone = build_window(None)  # without journal: nothing crashes
    alone.panel.press("start_pause")
    alone.refresh()
    alone.close()
