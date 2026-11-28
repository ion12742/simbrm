"""Tests for the start origins of a job: Absolute Coords, User Origin, Current Position."""

import pytest

from helpers import BRM, PANEL
from simbrm.checks.rules import run_checks
from simbrm.core.job import Job, Segment, StartFrom, Stroke
from simbrm.core.machine import Machine, MachineState, TransitionError
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida import commands as rd
from simbrm.protocols.ruida.encoder import LayerSpec, build_job


def _commands(ref: rd.Command | None) -> list[rd.Command]:
    """10 mm square with its corner at (0, 0), with the given origin (or none)."""
    square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
    spec = LayerSpec(index=0, speed=50.0, power_min=30.0, power_max=30.0, color=0,
                     paths=[square])  # fmt: skip
    commands = [c for c in build_job([spec]) if not isinstance(c, rd.RefPointMachineZero)]
    return commands if ref is None else [ref, *commands]


def _job(ref: rd.Command | None) -> Job:
    return job_from_ruida(_commands(ref))


def _ready(job: Job) -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(job)
    return machine


def _jog_to(machine: Machine, x: float, y: float) -> None:
    hx, hy = machine.head
    machine.jog(x - hx, y - hy)


def _run(machine: Machine) -> None:
    while machine.state in (MachineState.RUNNING, MachineState.FRAMING):
        machine.tick(0.5)


# --- Reading the file ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        (rd.RefPointMachineZero(), StartFrom.ABSOLUTE),
        (rd.RefPointAnchor(), StartFrom.USER_ORIGIN),
        (rd.RefPointCurrent(), StartFrom.CURRENT_POSITION),
        (None, StartFrom.ABSOLUTE),  # assumed when the file does not say
    ],
)
def test_start_from_read_from_the_file(ref, expected):
    assert _job(ref).start_from is expected


def test_shifted_copy_moves_every_segment_and_keeps_the_original():
    job = _job(rd.RefPointCurrent())
    moved = job.shifted(200.0, 100.0)
    assert moved.bounds() == (200.0, 100.0, 210.0, 110.0)
    assert job.bounds() == (0.0, 0.0, 10.0, 10.0)
    assert moved.layer(0).speed == job.layer(0).speed
    assert moved.layer(0).strokes == [s for s in moved.strokes if s.layer == 0]
    assert moved.start_from is StartFrom.CURRENT_POSITION


# --- Placement by the machine -----------------------------------------------------------------


def test_absolute_coords_job_is_not_moved():
    machine = _ready(_job(rd.RefPointMachineZero()))
    _jog_to(machine, 300.0, 300.0)
    assert machine.job_offset() == (0.0, 0.0)
    assert machine.placed_job("Start") is machine.job


def test_current_position_starts_at_the_head():
    machine = _ready(_job(rd.RefPointCurrent()))
    _jog_to(machine, 200.0, 100.0)
    machine.frame()
    _run(machine)
    assert machine.head == (200.0, 100.0)  # Frame returns to the start
    machine.start()
    machine.tick(0.5)
    assert machine.display_offset() == (200.0, 100.0)  # fixed during the cut
    _run(machine)
    assert machine.state is MachineState.FINISHED
    assert machine.head == pytest.approx((200.0, 100.0))  # the square closes at the corner


def test_current_position_second_start_cuts_elsewhere():
    """Classic trap: in Current Position, each Start begins where the head is."""
    machine = _ready(_job(rd.RefPointCurrent()))
    _jog_to(machine, 200.0, 100.0)
    machine.start()
    _run(machine)
    _jog_to(machine, 400.0, 100.0)
    assert machine.display_offset() == (400.0, 100.0)
    assert machine.placed_job("Start").bounds() == (400.0, 100.0, 410.0, 110.0)


def test_user_origin_needs_the_origin_key():
    machine = _ready(_job(rd.RefPointAnchor()))
    with pytest.raises(TransitionError, match="touche Origin"):
        machine.start()
    with pytest.raises(TransitionError, match="touche Origin"):
        machine.frame()
    assert machine.display_offset() == (0.0, 0.0)
    _jog_to(machine, 300.0, 200.0)
    machine.set_origin()
    _jog_to(machine, 50.0, 50.0)  # the head may move elsewhere: the origin stays
    assert machine.placed_job("Start").bounds() == (300.0, 200.0, 310.0, 210.0)
    machine.start()
    _run(machine)
    assert machine.head == pytest.approx((300.0, 200.0))


def test_origin_key_of_the_panel_sets_the_user_origin():
    from simbrm.core.panel_state import PanelState

    machine = _ready(_job(rd.RefPointAnchor()))
    _jog_to(machine, 120.0, 80.0)
    state = PanelState(PANEL, machine)
    state.call_for(PANEL.key("origin"))()
    assert machine.user_origin == (120.0, 80.0)


def test_out_of_area_follows_the_placement():
    machine = _ready(_job(rd.RefPointCurrent()))
    _jog_to(machine, BRM.area_x - 5.0, 100.0)  # the 10 mm square goes past the right edge
    messages = [f.message for f in run_checks(machine)]
    assert any("hors de la zone de travail" in m for m in messages)
    _jog_to(machine, 100.0, 100.0)
    messages = [f.message for f in run_checks(machine)]
    assert not any("hors de la zone de travail" in m for m in messages)


def test_absolute_job_near_the_edge_is_not_moved_by_the_head():
    job = Job(start_from=StartFrom.ABSOLUTE)
    job.add_segment(0, Segment(100, 100, 110, 100, laser_on=True))
    job.layer(0).speed = 50
    machine = _ready(job)
    _jog_to(machine, BRM.area_x - 1.0, 100.0)
    assert not any("hors de la zone" in f.message for f in run_checks(machine))


# --- Preview on the bed -----------------------------------------------------------------------


def test_bed_preview_follows_the_origin(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL)
    window.show_job(_job(rd.RefPointCurrent()))
    for key in ("reset", "enter"):
        window.panel.press(key)
    _jog_to(window.machine, 250.0, 150.0)
    window.refresh()
    positions = {(item.pos().x(), item.pos().y()) for item in window.bed.job_items}
    assert positions == {(250.0, 150.0)}


# --- Offsets while running, stopping and reloading ---------------------------------------------


def _line_job() -> Job:
    """30 mm line from (0, 0), in Current Position: the head ends 30 mm from the start."""
    job = Job(start_from=StartFrom.CURRENT_POSITION)
    job.add_segment(0, Segment(0, 0, 30, 0, laser_on=True))
    job.layer(0).speed = 50
    return job


def test_frame_keeps_its_offset_while_the_head_moves():
    machine = _ready(_job(rd.RefPointCurrent()))
    _jog_to(machine, BRM.area_x - 20.0, 100.0)  # the square just fits
    machine.frame()
    seen = set()
    while machine.state is MachineState.FRAMING:
        machine.tick(0.05)
        seen.add(machine.display_offset())
        seen.add(machine.placement_offset())
        assert not any("hors de la zone" in f.message for f in run_checks(machine))
    assert seen == {(BRM.area_x - 20.0, 100.0)}


def test_pause_and_resume_keep_the_offset():
    machine = _ready(_line_job())
    _jog_to(machine, 200.0, 100.0)
    machine.start()
    machine.tick(0.2)
    machine.start()  # pause
    assert machine.state is MachineState.PAUSED
    assert machine.placement_offset() == (200.0, 100.0)
    machine.start()  # resume
    _run(machine)
    assert machine.head == pytest.approx((230.0, 100.0))


def test_preview_stays_on_the_cut_after_the_end_until_a_jog():
    machine = _ready(_line_job())
    _jog_to(machine, 200.0, 100.0)
    machine.start()
    _run(machine)
    assert machine.display_offset() == (200.0, 100.0)  # preview on the cut line
    assert machine.placement_offset() == pytest.approx((230.0, 100.0))  # next Start
    machine.jog(10.0, 0.0)
    assert machine.display_offset() == pytest.approx((240.0, 100.0))


def test_stop_and_emergency_stop_keep_the_preview_on_the_cut():
    machine = _ready(_line_job())
    _jog_to(machine, 200.0, 100.0)
    machine.start()
    machine.tick(0.2)
    machine.stop()
    assert machine.display_offset() == (200.0, 100.0)
    restart = machine.head  # Current Position: the new Start begins where the head is
    machine.start()
    machine.tick(0.2)
    machine.press_emergency_stop()
    assert machine.head is None
    assert machine.display_offset() == restart


def test_power_cycle_forgets_the_user_origin():
    machine = _ready(_job(rd.RefPointAnchor()))
    _jog_to(machine, 300.0, 200.0)
    machine.set_origin()
    machine.start()
    _run(machine)
    machine.power_off()
    assert machine.run_offset is None
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    with pytest.raises(TransitionError, match="touche Origin"):
        machine.start()
    assert any("origine non posée" in f.message for f in run_checks(machine))


def test_new_job_or_memory_reload_resets_the_preview_offset():
    first = _job(rd.RefPointCurrent())
    machine = _ready(first)
    _jog_to(machine, 200.0, 100.0)
    machine.start()
    _run(machine)
    machine.load_job(_job(rd.RefPointMachineZero()))
    assert machine.run_offset is None
    assert machine.display_offset() == (0.0, 0.0)
    machine.load_from_memory(1)
    assert machine.job is first
    assert machine.display_offset() == machine.head


def test_layer_settings_changed_before_start_reach_the_placed_copy():
    machine = _ready(_job(rd.RefPointCurrent()))
    _jog_to(machine, 200.0, 100.0)
    machine.job.layer(0).speed = 12.0  # like « Layer set » on the panel
    assert machine.placed_job("Start").layer(0).speed == 12.0


def test_negative_file_coordinates_are_placed_around_the_origin():
    """Job Origin at the bottom-right corner: negative coordinates in the file (assumed)."""
    job = Job(start_from=StartFrom.CURRENT_POSITION)
    job.add_segment(0, Segment(-10, -10, 0, -10, laser_on=True))
    job.add_segment(0, Segment(0, -10, 0, 0, laser_on=True))
    job.layer(0).speed = 50
    machine = _ready(job)
    _jog_to(machine, 200.0, 100.0)
    assert machine.placed_job("Start").bounds() == (190.0, 90.0, 200.0, 100.0)


def test_shifted_keeps_strokes_of_a_layer_missing_from_the_list():
    job = Job()
    job.strokes.append(Stroke(5, True, [Segment(0, 0, 1, 0, True)]))
    assert job.shifted(1.0, 0.0).layer(5).segments() == [Segment(1, 0, 2, 0, True)]


def test_bed_scene_follows_a_placed_job_outside_the_plate(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL)
    window.show_job(_job(rd.RefPointCurrent()))
    for key in ("reset", "enter"):
        window.panel.press(key)
    _jog_to(window.machine, BRM.area_x - 2.0, 100.0)  # the square goes 8 mm past the edge
    window.refresh()
    assert window.bed.scene().sceneRect().right() >= BRM.area_x + 8.0


def test_cut_trace_is_drawn_where_the_job_was_placed(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL)
    window.show_job(_job(rd.RefPointCurrent()))
    for key in ("reset", "enter"):
        window.panel.press(key)
    _jog_to(window.machine, 200.0, 100.0)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    window.refresh()
    (chunk, *_) = window.bed.trace_items[0]
    box = chunk.path().boundingRect()
    assert (box.left(), box.top(), box.right(), box.bottom()) == (200.0, 100.0, 210.0, 110.0)
