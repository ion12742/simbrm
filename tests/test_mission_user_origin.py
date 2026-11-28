"""Tests of mission 6: User Origin."""

import pytest

from helpers import BRM
from simbrm.core.job import StartFrom
from simbrm.core.machine import Machine, MachineState
from simbrm.missions.mission import MissionError, evaluate, load_mission, machine_missions, prepare

ORIGIN = next(m for m in machine_missions("brm_pro_1300") if m.id == "user_origin")


def _play(origin: tuple[float, float], frame: bool = True) -> Machine:
    machine = Machine(BRM)
    prepare(ORIGIN, machine)
    x, y = machine.head
    machine.jog(origin[0] - x, origin[1] - y)
    machine.set_origin()
    machine.press_focus()
    machine.press_enter()
    if frame:
        machine.frame()
        while machine.state is MachineState.FRAMING:
            machine.tick(0.5)
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(0.5)
    return machine


def test_job_starts_in_user_origin_with_its_corner_on_the_origin():
    machine = Machine(BRM)
    prepare(ORIGIN, machine)
    assert machine.job.start_from is StartFrom.USER_ORIGIN
    bounds = machine.job.bounds(True)
    # Bottom-left corner on screen: X grows to the left (machine zero at the back right)
    # and Y grows downwards, hence (x max, y max).
    assert (bounds[2], bounds[3]) == (0, 0)


def test_origin_on_the_sheet_gets_every_point():
    machine = _play((500, 400))
    score = evaluate(ORIGIN, machine)
    assert (score.points, score.total) == (13, 13), score.corrections
    # Goes up and to the right on screen from the origin: x and y decrease.
    assert machine.finished_run.bounds == (450, 350, 500, 400)


def test_origin_near_the_edge_cuts_off_the_sheet():
    """Origin set on the sheet but too close to the edge: the square goes over. Assumed: the
    machine does not refuse it (the error checker reports it)."""
    score = evaluate(ORIGIN, _play((420, 400)))  # goes over on the right on screen (x < 400)
    assert not score.checks[0].ok and "plaque de (400 ; 300)" in score.checks[0].detail


def test_cut_place_is_kept_even_if_the_origin_moves_afterwards():
    machine = _play((500, 400))
    machine.jog(-400, -350)
    machine.set_origin()  # new origin, off the sheet, after the cut
    assert evaluate(ORIGIN, machine).checks[0].ok


def test_without_frame_the_order_is_missed():
    score = evaluate(ORIGIN, _play((500, 400), frame=False))
    assert score.checks[0].ok and not score.checks[1].ok


def test_start_from_must_be_user_origin_with_a_job(tmp_path):
    for start, message in (("{start_from: absolute}", "user_origin"),
                           ("{start_from: user_origin}", "demande « job »")):  # fmt: skip
        path = tmp_path / "m.yaml"
        path.write_text(
            f"id: m\ntitle: t\nsource: s\ninstructions: i\nstart: {start}\n"
            "expected:\n  - {id: a, kind: no_refusal, points: 1, correction: c}\n",
            encoding="utf-8",
        )
        with pytest.raises(MissionError, match=message):
            load_mission(path)


def test_mission_6_played_in_the_window(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    box = window.missions.mission_box
    box.setCurrentIndex(box.findData("user_origin"))
    window.missions.start_button.click()
    for _ in range(50):  # arrows: 10 mm per press (assumed)
        for key, axis, target in (("x_plus", 0, 500), ("y_plus", 1, 400)):
            if window.machine.head[axis] < target:
                window.panel.press(key)
                while window.machine.state is MachineState.JOGGING:
                    window.clock.advance(0.5)
    assert window.machine.head == (500, 400)
    for key in ("origin", "z_minus", "focus", "enter", "frame"):
        assert window.panel.press(key) == "", key
    while window.machine.state is MachineState.FRAMING:
        window.clock.advance(0.5)
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    window.missions.finish_button.click()
    assert window.missions.score.points == 13, window.missions.score.corrections
    window.clock.advance(window.machine.extraction_left + 1)
    window.close()


# --- Further cases ------------------------------------------------------------------------------


def test_bottom_left_corner_of_the_sheet_works_as_the_instructions_say():
    """The instructions: origin near the bottom-left corner of the sheet (on screen), the
    square goes up."""
    sheet = Machine(BRM)
    prepare(ORIGIN, sheet)
    # Bottom left on screen: x max (X to the left), y max.
    corner = (sheet.sheet.x + sheet.sheet.width - 20, sheet.sheet.y + sheet.sheet.height - 20)
    assert evaluate(ORIGIN, _play(corner)).checks[0].ok


def test_grade_uses_the_sheet_of_the_cut_not_the_one_moved_afterwards():
    from simbrm.core.sheet import Sheet

    good = _play((500, 400))
    good.place_sheet(Sheet("plywood_3_5", 3.5, x=0, y=0, width=100, height=100))
    assert evaluate(ORIGIN, good).checks[0].ok  # sheet moved afterwards: nothing changes
    bad = _play((420, 400))  # the square goes over the sheet (400 to 1000 mm): x from 370 to 420
    bad.place_sheet(Sheet("plywood_3_5", 3.5, x=100, y=100, width=500, height=400))
    assert not evaluate(ORIGIN, bad).checks[0].ok  # sheet slid underneath afterwards


def test_new_origin_after_the_frame_needs_a_new_frame():
    from simbrm.checks.before_sending import Status, before_sending

    machine = Machine(BRM)
    prepare(ORIGIN, machine)
    machine.jog(500, 400)
    machine.set_origin()
    machine.press_focus()
    machine.press_enter()
    machine.frame()
    while machine.state is MachineState.FRAMING:
        machine.tick(0.5)
    machine.jog(20, 0)
    machine.set_origin()  # origin set again, without a new Frame
    frame = next(i for i in before_sending(machine) if i.card == "frame")
    assert frame.status is Status.TODO
    machine.start()
    while machine.state is MachineState.RUNNING:
        machine.tick(0.5)
    score = evaluate(ORIGIN, machine)
    assert not next(c for c in score.checks if c.expected.id == "frame_after_origin").ok
