"""Missions, exam and guided training in English: {fr, en} texts of the BRM YAML files read
in the current language, grading details and exam score through ``tr`` (catalogue
``locale/en.yaml``). conftest switches back to French after each test."""

from pathlib import Path

import pytest
import yaml

from simbrm.core.machine import Machine
from simbrm.core.profile import MACHINES_DIR, load_machine
from simbrm.missions.guide import machine_guide
from simbrm.missions.mission import (
    MissionError,
    Score,
    evaluate,
    exam_score,
    load_mission,
    machine_missions,
    prepare,
)
from simbrm.texts import set_language

BRM_DIR = MACHINES_DIR / "brm_pro_1300"
YAML_FILES = [*sorted((BRM_DIR / "missions").glob("*.yaml")), BRM_DIR / "guide.yaml"]
# Fields shown to the learner: all in {fr, en} in the BRM files (the source of a mission is
# not shown: it stays a plain string).
SHOWN = {"title", "exam_title", "instructions", "exam_instructions", "assumed", "correction"}


def test_missions_in_english():
    set_language("en")
    missions = machine_missions("brm_pro_1300")
    first, fifth = missions[0], missions[4]
    assert first.title == "Mission 1: switch on the machine and do the homing"
    assert first.exam_title == "Mission 1: start up the machine"
    assert first.instructions.startswith("The machine is off, the emergency stop is pressed")
    assert first.instructions.endswith("Finally, click “Finish and grade”.")
    assert first.exam_instructions == "Switch on the machine as at the Fab Lab, then do the homing."
    assert first.expected[0].correction.startswith("Release the emergency stop first")
    assert fifth.assumed.startswith("the restart after a Water Error")
    assert first.expected[0].actions == ("release_emergency_stop", "set_switch key_1 on",
                                         "press_power_button")  # fmt: skip


def test_missions_stay_french_by_default():
    first = machine_missions("brm_pro_1300")[0]
    assert first.title == "Mission 1 : allumer la machine et faire la prise de référence"
    assert first.instructions.startswith("La machine est éteinte, l'arrêt d'urgence est enfoncé")


def test_guide_in_english():
    set_language("en")
    guide = machine_guide("brm_pro_1300")
    assert guide is not None
    assert guide.title == "Guided training: from power-on to cutting"
    assert guide.source == "[FL] §4; [M p.32-34]"
    key = next(step for step in guide.steps if step.id == "key_1")
    assert key.text == "Turn key switch no. 1 (side panel, right side)."
    assert key.source == "[FL] §4, step 3"
    assert key.fact == "switch key_1"


def test_every_translated_field_has_both_languages():
    """Every {fr, en} table of the 9 files has its two non-empty texts; every shown text
    (titles, instructions, corrections, steps) is translated."""
    tables = 0

    def walk(node, key=""):
        nonlocal tables
        if isinstance(node, dict) and "fr" in node:
            assert set(node) == {"fr", "en"}, node
            assert all(isinstance(t, str) and t.strip() for t in node.values()), node
            tables += 1
            return
        if key in SHOWN or (key == "text" and isinstance(node, str)):
            pytest.fail(f"texte montré sans anglais : {key} = {node!r}")
        if isinstance(node, dict):
            for name, value in node.items():
                walk(value, name)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for path in YAML_FILES:
        walk(yaml.safe_load(path.read_text(encoding="utf-8")))
    assert tables >= 102  # at least the fields translated so far


def test_plain_text_still_accepted_and_bad_table_refused(tmp_path: Path):
    body = (
        "id: essai\nsource: x\ninstructions: Faire.\n"
        "expected:\n  - {id: a, kind: no_refusal, points: 1, correction: Corriger.}\n"
    )
    plain = tmp_path / "plain.yaml"
    plain.write_text("title: Essai\n" + body, encoding="utf-8")
    set_language("en")
    assert load_mission(plain).title == "Essai"  # plain string: the same in both languages
    bad = tmp_path / "bad.yaml"
    bad.write_text("title: {fr: Essai, de: Versuch}\n" + body, encoding="utf-8")
    set_language("fr")
    with pytest.raises(MissionError, match="« title » doit être un texte non vide"):
        load_mission(bad)


def test_check_details_and_exam_in_english():
    """Requires the translation of the mission.py texts in locale/en.yaml."""
    set_language("en")
    missions = machine_missions("brm_pro_1300")
    machine = Machine(load_machine("brm_pro_1300"))
    prepare(missions[0], machine)
    score = evaluate(missions[0], machine)
    assert score.checks[-1].detail == "no action done"
    exam, total = exam_score([(missions[0], Score(4, 15, ())), (missions[1], Score(15, 15, ()))])
    assert exam.title == "Exam (Mission 1, Mission 2)"
    assert total.corrections == [f"{missions[0].title}: 4 / 15"]
