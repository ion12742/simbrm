"""Tests of the air assist and of the timed extraction."""

import pytest

from helpers import BRM, PLYWOOD
from simbrm.checks.rules import run_checks
from simbrm.core.job import Job, Layer, Segment
from simbrm.core.machine import Machine, MachineState
from simbrm.sim.material_model import AIR_OFF_BURN_FACTOR, Outcome, cut_outcome, load_materials

EXTRACTION_DELAY_S = BRM.extraction_delay  # 20 s, assumed (profile)


def test_without_air_the_edges_burn_earlier():
    layer = Layer(0, speed=20, power_max=60)  # 150 × 0.6 / 20 = 4.5 J/mm
    assert cut_outcome(PLYWOOD, BRM, layer, True, air=True) is Outcome.THROUGH
    assert cut_outcome(PLYWOOD, BRM, layer, True, air=False) is Outcome.BURNT
    gentle = Layer(0, speed=40, power_max=95)  # 3.56 J/mm < 7 × 0.6
    assert cut_outcome(PLYWOOD, BRM, gentle, True, air=False) is Outcome.THROUGH
    assert PLYWOOD.burn_energy * AIR_OFF_BURN_FACTOR > PLYWOOD.through_energy


def test_without_autofocus_nothing_goes_through_even_with_air():
    layer = Layer(0, speed=20, power_max=60)
    assert cut_outcome(PLYWOOD, BRM, layer, False, air=True) is Outcome.NOT_THROUGH


def _ready_with_job() -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    job = Job()
    job.add_segment(0, Segment(10, 10, 40, 10, laser_on=True))
    job.layer(0).speed = 20
    job.layer(0).power_max = 60
    machine.load_job(job)
    return machine


def _cut(machine: Machine) -> None:
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(0.5)


def test_air_at_launch_is_kept_with_the_cut():
    machine = _ready_with_job()
    machine.set_peripheral("air", False)
    _cut(machine)
    machine.set_peripheral("air", True)  # turned on again afterwards: does not change the cut
    assert machine.finished_run.air is False


def _messages(machine: Machine) -> list[str]:
    return [f.message for f in run_checks(machine)]


def test_air_off_is_reported_when_a_job_is_loaded():
    machine = _ready_with_job()
    assert not any("air assisté" in m for m in _messages(machine))
    machine.set_peripheral("air", False)
    assert "air assisté coupé : les bords risquent de brûler" in _messages(machine)


def test_extraction_runs_after_the_cut_and_counts_down():
    machine = _ready_with_job()
    _cut(machine)
    assert machine.extraction_left == pytest.approx(EXTRACTION_DELAY_S)
    machine.tick(5.0)
    assert machine.extraction_left == pytest.approx(EXTRACTION_DELAY_S - 5)
    machine.tick(100.0)
    assert machine.extraction_left == 0


def test_opening_the_lid_or_stopping_the_extractor_too_early_is_reported():
    machine = _ready_with_job()
    _cut(machine)
    machine.set_peripheral("lid_closed", False)
    machine.set_peripheral("extractor", False)
    messages = _messages(machine)
    assert "capot ouvert pendant l'extraction : attendre encore 20 s" in messages
    # Job loaded: the extractor off is reported only once, by the extractor rule.
    assert not any(m.startswith("extracteur coupé pendant") for m in messages)
    assert "l'extracteur est éteint" in " ".join(messages)
    machine.tick(30.0)
    assert not any("pendant l'extraction" in m for m in _messages(machine))


def test_power_off_stops_the_extraction():
    machine = _ready_with_job()
    _cut(machine)
    machine.power_off()
    assert machine.extraction_left == 0


def test_mission_result_uses_the_air_at_launch():
    from simbrm.missions.mission import evaluate, machine_missions, prepare

    mission = machine_missions("brm_pro_1300")[2]  # mission 3: plywood
    machine = Machine(BRM)
    prepare(mission, machine)
    layer = machine.job.layer(0)
    layer.speed, layer.power_max = 20.0, 60.0  # cuts through with air, burns without
    machine.jog(120, 120)
    machine.jog_z(-2)
    machine.press_focus()
    machine.press_enter()
    machine.set_peripheral("air", False)
    machine.frame()
    while machine.state is MachineState.FRAMING:
        machine.tick(0.5)
    _cut(machine)
    check = evaluate(mission, machine).checks[0]
    assert not check.ok and check.detail.startswith("traversé, bords brûlés")


def test_window_clock_runs_during_the_extraction_and_results_use_the_air(app):
    from simbrm.core.panel import load_panel
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, load_panel("brm_pro_1300"), load_materials())
    for key in ("reset", "enter"):
        window.panel.press(key)
    machine = window.machine
    job = Job(name="trait")
    job.add_segment(0, Segment(10, 10, 40, 10, laser_on=True))
    job.layer(0).speed, job.layer(0).power_max = 20, 60
    window.show_job(job)
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    for key in ("z_minus", "focus", "enter"):
        window.panel.press(key)
    machine.set_peripheral("air", False)
    window.panel.press("start_pause")
    window.clock.advance(100.0)
    assert machine.state is MachineState.FINISHED
    assert window.clock.running  # extraction running
    assert window.results.results() == {0: Outcome.BURNT}


# --- Extraction delay, moves during the extraction, journal --------------------------------


def test_extraction_delay_comes_from_the_profile():
    assert BRM.extraction_delay == 20.0  # assumed (profile.yaml)
    from simbrm.core.profile import MACHINES_DIR, profile_from_dict, read_yaml

    data = read_yaml(MACHINES_DIR / "brm_pro_1300" / "profile.yaml")
    del data["extraction_delay_s"]
    assert profile_from_dict(data).extraction_delay == 0.0


@pytest.mark.parametrize("move", ["frame", "jog"])
def test_extraction_counts_down_during_a_frame_or_arrows(move):
    machine = _ready_with_job()
    _cut(machine)
    if move == "frame":
        machine.frame()
    else:
        machine.jog(50, 0, speed=20)
    machine.tick(1.0)
    assert machine.extraction_left == pytest.approx(EXTRACTION_DELAY_S - 1)


@pytest.mark.parametrize("how", ["stop", "alarm", "emergency"])
def test_cut_stopped_early_also_starts_the_extraction(how):
    machine = _ready_with_job()
    machine.start()
    machine.tick(0.3)
    if how == "stop":
        machine.stop()
    elif how == "alarm":
        machine.raise_alarm("out_of_area", "test")
    else:
        machine.press_emergency_stop()
    assert machine.extraction_left == pytest.approx(EXTRACTION_DELAY_S)


def test_frame_alone_does_not_start_the_extraction():
    machine = _ready_with_job()
    machine.frame()
    machine.tick(0.3)
    machine.stop()
    assert machine.extraction_left == 0


def test_fast_clock_counts_ten_times_faster():
    machine = _ready_with_job()
    _cut(machine)
    machine.set_clock_speed(10.0)
    machine.tick(1.0)
    assert machine.extraction_left == pytest.approx(EXTRACTION_DELAY_S - 10)


def test_kerf_without_air_has_burnt_edges():
    from simbrm.calibration.kerf import BURNT_KERF_FACTOR, KerfSpec, measure

    layer = Layer(0, speed=20, power_max=60)
    with_air = measure(KerfSpec(), PLYWOOD, BRM, layer, True, air=True)
    without = measure(KerfSpec(), PLYWOOD, BRM, layer, True, air=False)
    assert with_air.outcome is Outcome.THROUGH and without.outcome is Outcome.BURNT
    assert without.kerf_mm == pytest.approx(PLYWOOD.kerf * BURNT_KERF_FACTOR)


def test_journal_keeps_the_air_and_upgrades_an_old_journal(tmp_path):
    import sqlite3

    from simbrm.storage.journal import Journal, journal_text

    path = tmp_path / "ancien.sqlite"
    db = sqlite3.connect(path)  # older journal: cuts table without an « air » column
    db.execute(
        "CREATE TABLE cuts (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, job TEXT "
        "NOT NULL, material TEXT NOT NULL, layer INTEGER NOT NULL, speed REAL NOT NULL, "
        "power_max REAL NOT NULL, power_min REAL NOT NULL, passes INTEGER NOT NULL, "
        "focus INTEGER NOT NULL, outcome TEXT NOT NULL)"
    )
    db.execute("PRAGMA user_version = 1")
    db.commit()
    db.close()
    journal = Journal(path)
    layer = Layer(0, speed=20, power_max=60)
    journal.record_cuts("t", "plywood_3_5", [layer], True, [Outcome.BURNT], air=False)
    (row,) = journal.cuts()
    assert row.air is False
    assert "sans air assisté → traversé, bords brûlés" in journal_text(journal)
    journal.close()


def test_mission_detail_says_the_air_was_off():
    from simbrm.missions.mission import evaluate, machine_missions, prepare

    mission = machine_missions("brm_pro_1300")[2]
    machine = Machine(BRM)
    prepare(mission, machine)
    machine.job.layer(0).speed, machine.job.layer(0).power_max = 20.0, 60.0
    machine.jog(120, 120)
    machine.press_focus()
    machine.press_enter()
    machine.set_peripheral("air", False)
    _cut(machine)
    detail = evaluate(mission, machine).checks[0].detail
    assert detail.endswith(", sans air assisté")


def test_lid_alert_disappears_in_the_window_at_the_end_of_the_extraction(app):
    from simbrm.core.panel import load_panel
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, load_panel("brm_pro_1300"), load_materials())
    for key in ("reset", "enter"):
        window.panel.press(key)
    job = Job(name="trait")
    job.add_segment(0, Segment(10, 10, 40, 10, laser_on=True))
    job.layer(0).speed = 20
    window.show_job(job)
    window.panel.press("start_pause")
    window.clock.advance(100.0)
    window.machine.set_peripheral("lid_closed", False)
    window.clock.advance(1.0)

    def alerts():
        box = window.results.alert_list
        return [box.item(i).text() for i in range(box.count())]

    assert any("capot ouvert pendant l'extraction" in a for a in alerts())
    window.clock.advance(19.5)
    assert window.machine.extraction_left == 0
    assert not any("pendant l'extraction" in a for a in alerts())
    assert not window.clock.running
