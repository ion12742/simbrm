"""Tests of the missions with the real BRM projects, of the neutral exam titles, and of
mission 5 marked with its assumed steps."""

import pytest

from helpers import BRM, BRM_PROJECT_FILES, needs_brm_projects
from simbrm.core.machine import Machine, MachineState
from simbrm.core.profile import MACHINES_DIR, read_yaml
from simbrm.missions.mission import (
    MissingProjectError,
    MissionError,
    evaluate,
    load_mission,
    load_missions,
    machine_missions,
    prepare,
)
from simbrm.protocols.ruida.samples import SAMPLES

MISSIONS = {m.id: m for m in machine_missions("brm_pro_1300")}
# Missions 07 and 08 exist only when the optional BRM project files are installed.
TOWER, BRM15 = MISSIONS.get("tower_bridge"), MISSIONS.get("brm_15_years")


def _prepared(mission) -> Machine:
    machine = Machine(BRM)
    prepare(mission, machine)
    return machine


def _wait(machine: Machine) -> None:
    while machine.state in (MachineState.RUNNING, MachineState.FRAMING):
        machine.tick(5.0)


def _play(machine: Machine, over: tuple[float, float]) -> Machine:
    """Autofocus with the head over the sheet, Frame, Start, through to the end."""
    x, y = machine.head
    machine.jog(over[0] - x, over[1] - y)
    machine.jog_z(-2.0)
    machine.press_focus()
    machine.press_enter()
    machine.frame()
    _wait(machine)
    machine.start()
    _wait(machine)
    return machine


def _missed(mission, machine) -> list[str]:
    return [c.expected.id for c in evaluate(mission, machine).checks if not c.ok]


@needs_brm_projects
def test_real_projects_are_loaded_from_the_machine_folder():
    tower = _prepared(TOWER)
    layer = tower.job.layer(0)
    assert (len(tower.job.layers), layer.speed, round(layer.power_max)) == (1, 20, 60)
    assert (tower.sheet.x, tower.sheet.y, tower.sheet.width, tower.sheet.height) == (
        420, 10, 880, 620
    )
    assert tower.peripherals["extraction_high"]  # starting mistake to correct
    brm15 = _prepared(BRM15)
    assert [round(layer.speed) for layer in brm15.job.layers] == [600, 600, 600, 40]


@needs_brm_projects
def test_tower_bridge_done_right_gets_every_point():
    machine = _prepared(TOWER)
    machine.set_peripheral("extraction_high", False)
    score = evaluate(TOWER, _play(machine, (850, 300)))
    assert (score.points, score.total) == (11, 11), score.corrections


@needs_brm_projects
def test_tower_bridge_with_the_high_outlet_loses_its_points():
    assert _missed(TOWER, _play(_prepared(TOWER), (850, 300))) == ["extraction_low"]


@needs_brm_projects
def test_brm_15_years_with_the_sheet_setting_gets_every_point():
    machine = _prepared(BRM15)
    machine.job.layer(3).speed = 20  # setting from the BRM sheet ("Layer set" on the panel)
    score = evaluate(BRM15, _play(machine, (650, 450)))
    assert (score.points, score.total) == (11, 11), score.corrections


@needs_brm_projects
def test_brm_15_years_left_at_40_mm_s_does_not_cut_through():
    assert _missed(BRM15, _play(_prepared(BRM15), (650, 450))) == ["contour"]


def test_every_mission_has_a_neutral_exam_title():
    for mission in MISSIONS.values():
        assert mission.exam_title.startswith(mission.title.split(" :")[0]), mission.id
    # Titles that gave away the steps to follow no longer do.
    assert "Frame" not in MISSIONS["focus_frame"].exam_title
    assert "Water Error" not in MISSIONS["alarms"].exam_title
    assert "User Origin" not in MISSIONS["user_origin"].exam_title


def test_mission_5_is_marked_with_its_assumed_steps():
    alarms = MISSIONS["alarms"]
    assert "Water Error" in alarms.assumed
    assert "décision provisoire" not in alarms.source  # reset confirmed (p.43 and p.15)
    assert [m.id for m in MISSIONS.values() if m.assumed] == ["alarms"]


def test_unknown_job_lists_samples_and_projects(tmp_path):
    folder = tmp_path / "machine" / "missions"
    folder.mkdir(parents=True)
    (tmp_path / "machine" / "projects").mkdir()
    (tmp_path / "machine" / "projects" / "vrai.rd").write_bytes(b"")
    path = folder / "m.yaml"
    path.write_text(
        "id: m\ntitle: t\nsource: s\ninstructions: i\nstart: {job: absent.rd}\n"
        "expected:\n  - {id: a, kind: no_refusal, points: 1, correction: c}\n",
        encoding="utf-8",
    )
    with pytest.raises(MissionError, match="absent.rd.*square_50mm.rd.*vrai.rd"):
        load_mission(path)
    path.write_text(path.read_text(encoding="utf-8").replace("absent.rd", "vrai.rd"),
                    encoding="utf-8")  # fmt: skip
    assert load_mission(path).start.job == "vrai.rd"


def test_sheet_size_must_be_two_numbers(tmp_path):
    path = tmp_path / "m.yaml"
    path.write_text(
        "id: m\ntitle: t\nsource: s\ninstructions: i\n"
        "start: {material: mdf_3, sheet_size: [100]}\n"
        "expected:\n  - {id: a, kind: no_refusal, points: 1, correction: c}\n",
        encoding="utf-8",
    )
    with pytest.raises(MissionError, match="« sheet_size » doit être"):
        load_mission(path)


def test_exam_shows_neutral_titles_then_gives_them_back(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    panel = window.missions
    panel.start_exam()
    first = panel.missions[0]
    assert first.exam_title in panel.instructions.text()
    assert first.title not in panel.instructions.text()
    assert panel.mission_box.itemText(1) == panel.missions[1].exam_title
    assert first.exam_title in window.windowTitle()
    while panel.exam is not None:  # finish everything without doing anything
        panel.finish_button.click()
        if panel.exam is not None:
            panel.start_button.click()
    assert panel.mission_box.itemText(1) == panel.missions[1].title
    window.close()


def test_assumed_steps_are_shown_with_the_instructions(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    box = window.missions.mission_box
    box.setCurrentIndex(box.findData("alarms"))
    window.missions.start_button.click()
    assert "Gestes supposés (à confirmer sur la BRM)" in window.missions.instructions.text()
    window.close()


# --- Further cases ------------------------------------------------------------------------------


def test_exam_does_not_tell_the_assumed_steps(app):
    """In the exam, mission 5 only says that it has assumed steps, not which ones."""
    from simbrm.__main__ import build_window

    window = build_window(None)
    panel = window.missions
    panel.start_exam()
    while panel.current is None or panel.current.id != "alarms":
        panel.finish_button.click()
        panel.start_button.click()
    text = panel.instructions.text()
    assert "gestes supposés, pas encore confirmés" in text and "Water Error" not in text
    panel.finish_button.click()
    assert "Water Error" not in window.statusBar().currentMessage()  # neutral title
    window.close()


def test_bad_sheet_size_is_a_mission_error(tmp_path):
    from simbrm.missions.mission import load_mission

    path = tmp_path / "m.yaml"
    text = ("id: m\ntitle: t\nsource: s\ninstructions: i\n"
            "start: {material: mdf_3, sheet_size: [5000, 100]}\n"
            "expected:\n  - {id: a, kind: no_refusal, points: 1, correction: c}\n")  # fmt: skip
    path.write_text(text, encoding="utf-8")
    with pytest.raises(MissionError, match="plaque"):
        prepare(load_mission(path), Machine(BRM))
    path.write_text(text.replace("material: mdf_3, ", ""), encoding="utf-8")
    with pytest.raises(MissionError, match="« sheet_size » demande « material »"):
        load_mission(path)


# --- Optional BRM project files -----------------------------------------------------------------

_MISSION = (
    "id: {id}\ntitle: t\nsource: s\ninstructions: i\nstart: {{job: {job}}}\n"
    "expected:\n  - {{id: a, kind: no_refusal, points: 1, correction: c}}\n"
)


def _machine_folder(tmp_path):
    """A machine folder with one mission on a sample and one on a missing real project."""
    folder = tmp_path / "machine" / "missions"
    folder.mkdir(parents=True)
    (tmp_path / "machine" / "projects").mkdir()
    (folder / "01_sample.yaml").write_text(
        _MISSION.format(id="sample", job="square_50mm.rd"), encoding="utf-8"
    )
    (folder / "02_project.yaml").write_text(
        _MISSION.format(id="project", job="absent.rd"), encoding="utf-8"
    )
    return folder


def test_missing_project_is_left_out_of_the_machine_list(tmp_path, caplog):
    """Without its project file, a mission is left out (and logged) instead of failing."""
    folder = _machine_folder(tmp_path)
    with caplog.at_level("WARNING", logger="simbrm"):
        missions = load_missions(folder, skip_missing_projects=True)
    assert [m.id for m in missions] == ["sample"]
    assert "absent.rd" in caplog.text


def test_missing_project_still_fails_the_strict_reading(tmp_path):
    """The strict reading (default) still reports the missing file, so a typo is seen."""
    folder = _machine_folder(tmp_path)
    with pytest.raises(MissingProjectError, match="absent.rd"):
        load_missions(folder)
    assert issubclass(MissingProjectError, MissionError)


def test_other_mission_errors_are_never_skipped(tmp_path):
    """Only a missing project file is skipped; a badly written mission still stops."""
    folder = _machine_folder(tmp_path)
    (folder / "03_bad.yaml").write_text("id: bad\n", encoding="utf-8")
    with pytest.raises(MissionError):
        load_missions(folder, skip_missing_projects=True)


@needs_brm_projects
def test_with_the_project_files_every_mission_is_loaded():
    """Project files present: nothing is left out, missions 07 and 08 are there (strict)."""
    strict = load_missions(MACHINES_DIR / "brm_pro_1300" / "missions")  # raises if one is missing
    ids = [m.id for m in machine_missions("brm_pro_1300")]
    assert "tower_bridge" in ids and "brm_15_years" in ids
    assert [m.id for m in strict] == ids


def test_only_the_two_brm_project_missions_can_be_left_out():
    """Every mission starts from nothing, a sample, or one of the two known BRM projects:
    without the project files, no other mission can disappear silently (a typo is seen)."""
    missions = MACHINES_DIR / "brm_pro_1300" / "missions"
    jobs = {path.name: (read_yaml(path).get("start") or {}).get("job") for path in
            sorted(missions.glob("*.yaml"))}  # fmt: skip
    optional = {name: job for name, job in jobs.items() if job and job not in SAMPLES}
    assert sorted(optional.values()) == sorted(BRM_PROJECT_FILES), optional


def test_exam_is_missions_1_to_6_with_or_without_the_projects():
    """The exam is the same with or without the optional projects: missions 1 to 6."""
    exam = [m.id for m in machine_missions("brm_pro_1300") if m.in_exam]
    assert exam == [
        "power_on", "focus_frame", "square_cut", "square_engraving", "alarms", "user_origin"
    ]
