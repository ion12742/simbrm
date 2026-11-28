"""Tests of the exam mode."""

from simbrm.core.machine import MachineState
from simbrm.missions.mission import EXAM_ID, Score, exam_score, machine_missions
from simbrm.storage.journal import Journal, journal_text

# Exam missions only (in_exam: missions 7 and 8 are not in the exam).
MISSIONS = [m for m in machine_missions("brm_pro_1300") if m.in_exam]


def test_exam_score_adds_up_the_missions():
    first, second = MISSIONS[0], MISSIONS[1]
    exam, score = exam_score([(first, Score(15, 15, ())), (second, Score(4, 10, ()))])
    assert exam.id == EXAM_ID and (score.points, score.total) == (19, 25)
    assert score.corrections == [f"{second.title} : 4 / 10"]  # only the failed mission
    assert exam_score([], interrupted=True)[0].title.startswith("Examen interrompu")


def _window(tmp_path):
    from simbrm.__main__ import build_window

    journal = Journal(tmp_path / "j.sqlite")
    return build_window(journal), journal


def _finish_all(window) -> None:
    """Grades each mission without doing anything, going through « Mission suivante »."""
    panel = window.missions
    for number in range(len(MISSIONS)):
        panel.finish_button.click()
        if number < len(MISSIONS) - 1:
            assert panel.start_button.text() == "Mission suivante"
            panel.start_button.click()


def test_exam_removes_the_help_and_gives_it_back(app, tmp_path):
    window, journal = _window(tmp_path)
    window.show()
    window.guide.start_button.click()
    assert window.guide.active
    window.show_cards("speed")  # cards open before the exam
    window.missions.exam_button.click()
    assert window.exam_active and not window.guide.active
    assert not window.guide.start_button.isEnabled() and not window.guide.step_list.isVisible()
    assert not window.actions_by_name["cards"].isEnabled()
    assert not window._cards_dialog.isVisible() and window.show_cards() is None
    assert not window.actions_by_name["journal"].isEnabled()
    assert window.panel.help is None
    assert not window.results.alert_list.isVisible()
    assert not window.results.alerts_title.isVisible()
    assert not window.checklist.isVisible()
    assert not window.left_tabs.isTabVisible(window._checklist_tab)
    assert window.missions.instructions.text().startswith(f"Examen, mission 1 / {len(MISSIONS)}")
    _finish_all(window)
    assert not window.exam_active
    assert window.guide.start_button.isEnabled() and window.guide.step_list.isVisible()
    assert window.panel.help is not None and window.actions_by_name["journal"].isEnabled()
    # Checklist given back: no longer hidden, its tab is back (tabs on the left).
    assert window.results.alert_list.isVisible() and not window.checklist.isHidden()
    assert window.left_tabs.isTabVisible(window._checklist_tab)
    lines = [window.missions.result_list.item(i).text()
             for i in range(window.missions.result_list.count())]  # fmt: skip
    total = sum(m.total for m in MISSIONS)
    assert lines[0].startswith("Examen : ") and lines[0].endswith(f" / {total}")
    assert len(lines) == 1 + len(MISSIONS)
    runs = journal.missions(limit=50)
    assert runs[0].mission_id == EXAM_ID and len(runs) == 1 + len(MISSIONS)
    assert journal.actions(runs[0].id) == []  # the overall score has no actions
    assert runs[0].started <= runs[-1].started  # start of the exam, before mission 1
    assert "Examen (" in journal_text(journal)
    window.close()
    journal.close()


def test_scores_are_hidden_until_the_end_and_nothing_chains_alone(app, tmp_path):
    """A second click on « Terminer et corriger » (double click) does not grade the next one."""
    window, journal = _window(tmp_path)
    panel = window.missions
    panel.exam_button.click()
    panel.finish_button.click()
    panel.finish_button.click()  # second click of the double click: no effect
    assert len(panel.exam_results) == 1 and panel.current is None
    lines = [panel.result_list.item(i).text() for i in range(panel.result_list.count())]
    assert lines == ["Mission corrigée (score à la fin de l'examen)."]
    panel.start_button.click()
    assert panel.current.id == MISSIONS[1].id
    window.close()
    journal.close()


def test_exam_first_mission_can_be_passed(app, tmp_path):
    """Mission 1 passed during the exam: its points count in the overall score."""
    window, journal = _window(tmp_path)
    window.missions.exam_button.click()
    side = window.panel.side
    side.estop.click()
    for switch in ("key_1", "key_3", "switch_4"):
        side.switches[switch].setChecked(True)
    side.reset2.click()
    for key in ("reset", "enter"):
        window.panel.press(key)
    assert window.machine.state is MachineState.READY
    _finish_all(window)
    assert window.missions.exam_results[0][1].points == MISSIONS[0].total
    window.close()
    journal.close()


def test_mission_that_cannot_start_counts_zero_and_the_exam_goes_on(app, tmp_path, monkeypatch):
    from simbrm.missions import mission as module
    from simbrm.ui import missions as ui

    window, journal = _window(tmp_path)
    real = module.prepare

    def failing(mission, machine):
        if mission.id == MISSIONS[1].id:
            raise module.MissionError("essai")
        real(mission, machine)

    monkeypatch.setattr(ui, "prepare", failing)
    panel = window.missions
    panel.exam_button.click()
    panel.finish_button.click()
    panel.start_button.click()  # mission 2 impossible: counted 0, mission 3 starts
    assert panel.current.id == MISSIONS[2].id
    assert panel.exam_results[1] == (MISSIONS[1], Score(0, MISSIONS[1].total, ()))
    window.close()
    journal.close()


def test_closing_during_the_exam_records_it_as_interrupted(app, tmp_path):
    window, journal = _window(tmp_path)
    window.missions.exam_button.click()
    window.missions.finish_button.click()
    window.close()
    runs = journal.missions(limit=50)
    assert runs[0].title.startswith("Examen interrompu")
    assert runs[0].total == sum(m.total for m in MISSIONS)
    journal.close()


def test_no_exam_over_a_mission_in_progress(app, tmp_path):
    window, journal = _window(tmp_path)
    window.missions.start_button.click()
    assert not window.missions.exam_button.isEnabled()
    window.missions.finish_button.click()
    assert window.missions.exam_button.isEnabled()
    window.close()
    journal.close()


# --- Short instructions -----------------------------------------------------------------------


def test_every_mission_has_a_short_exam_goal():
    for mission in MISSIONS:
        goal = mission.exam_instructions
        assert goal and len(goal) < len(mission.instructions), mission.id
        assert "1." not in goal  # the goal, not the procedure


def test_exam_shows_the_goal_not_the_steps(app, tmp_path):
    window, journal = _window(tmp_path)
    window.missions.exam_button.click()
    text = window.missions.instructions.text()
    assert MISSIONS[0].exam_instructions in text
    assert "déverrouiller l'arrêt d'urgence" not in text  # step of the full instructions
    window.missions.finish_button.click()
    window.missions.start_button.click()
    assert MISSIONS[1].exam_instructions in window.missions.instructions.text()
    window.close()
    journal.close()


def test_no_mission_shows_its_steps_in_the_exam_even_when_relaunched(app, tmp_path):
    window, journal = _window(tmp_path)
    for _ in range(2):  # exam, then exam started again
        window.missions.exam_button.click()
        for number, mission in enumerate(MISSIONS):
            text = window.missions.instructions.text()
            assert mission.exam_instructions in text and mission.instructions not in text
            window.missions.finish_button.click()
            if number < len(MISSIONS) - 1:
                window.missions.start_button.click()
    window.close()
    journal.close()


def test_empty_exam_goal_is_refused_and_a_missing_one_falls_back(tmp_path):
    import pytest

    from simbrm.missions.mission import MissionError, load_mission

    base = (
        "id: m\ntitle: t\nsource: s\ninstructions: i\n{extra}start: {{}}\n"
        "expected:\n  - {{id: a, kind: no_refusal, points: 1, correction: c}}\n"
    )
    path = tmp_path / "m.yaml"
    path.write_text(base.format(extra="exam_instructions: ''\n"), encoding="utf-8")
    with pytest.raises(MissionError, match="exam_instructions"):
        load_mission(path)
    path.write_text(base.format(extra=""), encoding="utf-8")
    assert load_mission(path).exam_instructions == ""


def test_normal_mission_keeps_the_full_instructions(app, tmp_path):
    window, journal = _window(tmp_path)
    window.missions.start_button.click()
    assert MISSIONS[0].instructions in window.missions.instructions.text()
    window.close()
    journal.close()
