"""Tests of the energy accumulated on the same sheet."""

from helpers import BRM, PANEL, PLYWOOD
from simbrm.core.job import Job, Layer, Segment, StartFrom
from simbrm.core.machine import Machine, MachineState, RunRecord
from simbrm.core.sheet import Sheet
from simbrm.sim.material_model import Outcome, load_materials, sheet_outcome

FAILED_LAYER = Layer(0, speed=60, power_max=85)  # 2.125 J/mm: does not cut through alone


def _run(layer: Layer = FAILED_LAYER, focus=True, air=True, repeats=(1, 1)) -> RunRecord:
    return RunRecord(focus, (layer,), None, air, ((layer.index, repeats),), (0.0, 0.0))


# --- Overlapping strokes --------------------------------------------------------------------------


def test_repeated_segments_give_the_fewest_and_most_repeats():
    job = Job()
    job.add_segment(0, Segment(0, 0, 10, 0, True))
    job.add_segment(0, Segment(10, 0, 0, 0, True))  # the same stroke, the other way
    job.add_segment(0, Segment(0, 0, 0, 10, True))  # another stroke, only once
    assert job.layer(0).repeats() == (1, 2)
    assert Layer(0).repeats() == (1, 1)


def test_partial_overlaps_are_not_recognised():
    """Known limit (assumed): two halves of a stroke do not count as one pass."""
    job = Job()
    job.add_segment(0, Segment(0, 0, 10, 0, True))
    job.add_segment(0, Segment(0, 0, 5, 0, True))
    job.add_segment(0, Segment(5, 0, 10, 0, True))
    assert job.layer(0).repeats() == (1, 1)


def test_cut_through_needs_every_stroke_and_burn_takes_the_most_repeated():
    doubled = _run(Layer(0, speed=40, power_max=95), repeats=(1, 2))  # 3.56 and 7.1 J/mm
    assert sheet_outcome(PLYWOOD, BRM, [doubled], 0) is Outcome.BURNT
    half = _run(repeats=(1, 2))  # 2.125 and 4.25 J/mm: one stroke does not cut through
    assert sheet_outcome(PLYWOOD, BRM, [half], 0) is Outcome.NOT_THROUGH
    whole = _run(repeats=(2, 2))
    assert sheet_outcome(PLYWOOD, BRM, [whole], 0) is Outcome.THROUGH


def test_passes_times_repeats():
    layer = Layer(0, speed=60, power_max=85, passes=2)
    assert sheet_outcome(PLYWOOD, BRM, [_run(layer, repeats=(2, 2))], 0) is Outcome.BURNT  # 8.5


# --- Sum ------------------------------------------------------------------------------------------


def test_two_cuts_on_the_same_sheet_add_up():
    assert sheet_outcome(PLYWOOD, BRM, [_run()], 0) is Outcome.NOT_THROUGH
    assert sheet_outcome(PLYWOOD, BRM, [_run(), _run()], 0) is Outcome.THROUGH  # 4.25 J/mm


def test_blurred_or_too_weak_cuts_add_nothing_and_do_not_lower_the_threshold():
    blurred = _run(focus=False, air=False)
    weak = _run(Layer(0, speed=1, power_max=10))  # below the minimum power (15 %)
    assert sheet_outcome(PLYWOOD, BRM, [_run(), blurred, weak], 0) is Outcome.NOT_THROUGH
    good = Layer(0, speed=40, power_max=95)  # 3.56 J/mm
    light = Layer(0, speed=150, power_max=100)  # 1.0 J/mm; total 4.56
    assert sheet_outcome(PLYWOOD, BRM, [_run(good), _run(light), blurred], 0) is Outcome.THROUGH


def test_one_counted_cut_without_air_lowers_the_burn_threshold():
    good = Layer(0, speed=40, power_max=95)
    light = Layer(0, speed=150, power_max=100)
    assert sheet_outcome(PLYWOOD, BRM, [_run(good), _run(light)], 0) is Outcome.THROUGH
    assert sheet_outcome(PLYWOOD, BRM, [_run(good), _run(light, air=False)], 0) is Outcome.BURNT


def test_layer_never_cut_gives_none():
    assert sheet_outcome(PLYWOOD, BRM, [_run()], 3) is None


# --- Machine ----------------------------------------------------------------------------------


def _ready(job: Job) -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(job)
    machine.press_focus()
    machine.press_enter()
    return machine


def _job(name="trait", start_from=StartFrom.ABSOLUTE) -> Job:
    job = Job(name=name, start_from=start_from)
    job.add_segment(0, Segment(10, 10, 40, 10, laser_on=True))
    job.layer(0).speed, job.layer(0).power_max = 60, 85
    return job


def _cut(machine: Machine) -> None:
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(0.5)


def test_machine_keeps_the_cuts_of_the_same_job_on_the_sheet():
    job = _job()
    machine = _ready(job)
    _cut(machine)
    _cut(machine)
    assert len(machine.runs_on_sheet()) == 2
    machine.load_job(_job("autre"))
    assert machine.runs_on_sheet() == []
    _cut(machine)
    assert len(machine.runs_on_sheet()) == 1


def test_cuts_placed_elsewhere_do_not_add_up():
    """Current Position: the head stayed at the end of the first stroke; the second is elsewhere."""
    machine = _ready(_job(start_from=StartFrom.CURRENT_POSITION))
    machine.jog(100, 100)
    _cut(machine)
    _cut(machine)
    assert len(machine.runs_on_sheet()) == 1


def test_reloading_a_job_after_moving_the_sheet_starts_again():
    a, b = _job("A"), _job("B")
    machine = _ready(a)
    machine.place_sheet(Sheet("plywood_3_5", 3.5))
    _cut(machine)
    machine.load_job(b)
    machine.place_sheet(Sheet("plywood_3_5", 3.5, x=50))  # sheet moved
    machine.load_job(a)
    assert machine.runs_on_sheet() == []


def test_stopped_cut_is_not_added():
    machine = _ready(_job())
    machine.start()
    machine.tick(0.1)
    machine.stop()
    assert machine.runs_on_sheet() == []


# --- Panel, log, mission, calibration ----------------------------------------------------------


def _window(journal=None):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials(), None, journal)
    for key in ("reset", "enter"):
        window.panel.press(key)
    return window


def _start_cut(window, material="plywood_3_5"):
    box = window.results.material_box
    box.setCurrentIndex(box.findData(material))
    for key in ("focus", "enter"):
        window.panel.press(key)


def _items(window) -> list[str]:
    box = window.results.result_list
    return [box.item(i).text() for i in range(box.count())]


def test_results_panel_shows_the_sheet_after_two_cuts(app, tmp_path):
    from simbrm.storage.journal import Journal

    journal = Journal(tmp_path / "j.sqlite")
    window = _window(journal)
    window.show_job(_job())
    _start_cut(window)
    for _ in range(2):
        window.panel.press("start_pause")
        window.clock.advance(100.0)
    assert window.results.results() == {0: Outcome.THROUGH}
    assert _items(window)[0].endswith("→ traversé, après 2 découpes sur la plaque")
    # The log records each cut alone (the panel shows the sheet).
    assert [c.outcome for c in journal.cuts()] == ["NOT_THROUGH", "NOT_THROUGH"]
    window.close()
    journal.close()


def test_stopped_or_identical_running_cut_in_the_panel(app):
    from simbrm.ui.results import layer_results

    window = _window()
    window.show_job(_job())
    _start_cut(window)
    window.panel.press("start_pause")
    window.clock.advance(100.0)
    window.panel.press("start_pause")  # second identical cut, running
    window.clock.advance(0.2)
    material = window.results.material
    assert layer_results(window.machine, material) == {0: Outcome.THROUGH}  # running: counted
    window.panel.press("stop")
    window.refresh()
    assert layer_results(window.machine, material) == {0: Outcome.NOT_THROUGH}  # stopped


def test_mission_3_two_failed_cuts_do_not_pass():
    """The last finished cut is graded alone; the sheet is given for information."""
    from simbrm.missions.mission import evaluate, machine_missions, prepare

    mission = machine_missions("brm_pro_1300")[2]
    machine = Machine(BRM)
    prepare(mission, machine)
    machine.jog(120, 120)
    machine.press_focus()
    machine.press_enter()
    _cut(machine)
    _cut(machine)
    check = evaluate(mission, machine).checks[0]
    assert not check.ok
    assert check.detail.endswith("plaque après 2 découpes : traversé")


def test_calibration_piece_is_refused_after_several_cuts_on_the_sheet(app):
    from simbrm.calibration.kerf import KerfSpec

    window = _window()
    window.make_kerf_comb(KerfSpec())
    _start_cut(window)
    for _ in range(2):
        window.panel.press("start_pause")
        window.clock.advance(100.0)
    assert window.measure_kerf_comb().startswith("Une seule découpe par plaque")
