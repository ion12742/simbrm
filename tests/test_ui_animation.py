"""Tests of the animation, the Frame and the displayed time, offscreen (conftest.py)."""


import pytest

from helpers import BRM, FIXTURES, S
from simbrm.core.machine import Machine
from simbrm.core.motion import plan_job
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.ui.main_window import MainWindow
from simbrm.ui.simulation import SimulationClock, format_duration, progress_text


def _job(name="square_50mm.rd"):
    data = (FIXTURES / name).read_bytes()
    return job_from_ruida(parse_scrambled(data).commands, name=name)


def _homed_window(job=None):
    window = MainWindow(BRM)
    window.run(window.machine.press_reset)
    window.run(window.machine.press_enter)
    window.show_job(job or _job())
    return window


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(0, "0:00"), (7.4, "0:07"), (59.6, "1:00"), (750, "12:30"), (3723, "1:02:03"), (-3, "0:00")],
)
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text


def test_displayed_time_is_the_time_of_motion_py(app):
    """The displayed total is the one of the core/motion.py plan (approach from (0, 0) included)."""
    window = _homed_window()
    window.run(window.machine.start)
    expected = plan_job(_job(), BRM, start=(0.0, 0.0)).total_time
    assert window.machine.activity.plan.total_time == pytest.approx(expected)
    assert f"/ {format_duration(expected)}" in window.progress_label.text()
    window.clock.advance(3.0)
    text = window.progress_label.text()
    assert text.startswith("Découpe : 0:03 / ")
    assert f"reste {format_duration(expected - 3.0)}" in text


def test_clock_follows_real_time_with_an_injected_clock(app):
    """The timer measures the real elapsed time: 0.5 s measured = 0.5 s simulated at ×1."""
    now = [100.0]
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(_job())
    clock = SimulationClock(machine, clock=lambda: now[0])
    clock.do(machine.start)
    assert clock.running
    now[0] += 0.5
    clock._on_timeout()
    assert machine.activity.elapsed == pytest.approx(0.5)
    machine.set_clock_speed(10)
    now[0] += 0.5
    clock._on_timeout()
    assert machine.activity.elapsed == pytest.approx(5.5)


def test_timer_stops_at_the_end(app):
    window = _homed_window()
    window.run(window.machine.start)
    assert window.clock.running
    window.clock.advance(1000.0)
    assert window.machine.state is S.FINISHED
    assert window.progress_bar.value() == 1000
    assert window.progress_label.text().startswith("Fin : durée ")
    # Timed extraction: the clock still runs, then stops.
    assert window.clock.running and "extraction encore 20 s" in window.progress_label.text()
    window.clock.advance(25.0)
    assert not window.clock.running
    assert "extraction" not in window.progress_label.text()


def test_trace_grows_with_time_and_ends_complete(app):
    """The cut trace grows; at the end it covers the whole square."""
    window = _homed_window()
    window.run(window.machine.start)
    approach = window.machine.activity.plan.motions[0].duration
    window.clock.advance(approach + 1.0)  # 1 s of cutting at 20 mm/s ≈ 20 mm
    partial = window.bed.partial_item
    assert partial.isVisible()
    assert 15 < partial.line().length() < 25
    window.clock.advance(1000.0)
    assert not partial.isVisible()
    rect = window.bed.trace_rect(0)
    assert (rect.left(), rect.top(), rect.right(), rect.bottom()) == (100, 100, 150, 150)


def test_head_is_red_when_cutting(app):
    window = _homed_window()
    window.run(window.machine.start)
    head = window.bed.head_item
    assert head.isVisible()
    approach = window.machine.activity.plan.motions[0].duration
    window.clock.advance(approach / 2)
    off_colour = head.brush().color()
    window.clock.advance(approach / 2 + 0.5)
    assert window.machine.laser_on
    assert head.brush().color() != off_colour
    x, y = window.machine.head
    assert (head.pos().x(), head.pos().y()) == pytest.approx((x, y))


def test_head_hidden_before_homing(app):
    window = MainWindow(BRM)
    assert not window.bed.head_item.isVisible()


def test_frame_moves_the_head_without_trace(app):
    window = _homed_window()
    window.run(window.machine.frame)
    assert window.machine.state is S.FRAMING
    assert window.progress_label.text().startswith("Cadrage : ")
    for _ in range(100):
        window.clock.advance(0.1)
        assert not any(window.bed.trace_items.values())
        assert not window.bed.partial_item.isVisible()
    assert window.machine.state is S.READY


def test_refused_command_is_shown_in_the_status_bar(app):
    window = MainWindow(BRM)
    window.show_job(_job())
    message = window.run(window.machine.start)
    assert "Start" in message
    assert window.statusBar().currentMessage() == message


def test_new_start_clears_the_previous_trace(app):
    window = _homed_window()
    window.run(window.machine.start)
    window.clock.advance(1000.0)
    first = window.bed.trace_items[0][0]
    window.run(window.machine.start)
    window.clock.advance(0.01)
    assert first not in window.bed.trace_items.get(0, [])


def test_fast_clock_toggle(app):
    window = _homed_window()
    window.actions_by_name["fast"].setChecked(True)
    assert window.machine.clock_speed == 10.0
    window.actions_by_name["fast"].setChecked(False)
    assert window.machine.clock_speed == 1.0


def test_progress_text_is_empty_when_idle(app):
    machine = Machine(BRM)
    assert progress_text(machine) == ""


@pytest.mark.parametrize("fraction", [0.0, 0.013, 0.25, 0.5, 0.731, 0.999])
def test_elapsed_plus_remaining_equals_total(app, fraction):
    """The three displayed times agree: elapsed + remaining = total."""
    window = _homed_window(_job("circle_30mm.rd"))
    window.run(window.machine.start)
    total = window.machine.activity.plan.total_time
    window.clock.advance(total * fraction)
    text = window.progress_label.text()
    elapsed, rest = text.split(" : ", 1)[1].split(" — ")[0].split(" / ")
    remaining = text.split("reste ")[1].split(" — ")[0]

    def seconds(value):
        minutes, secs = value.split(":")
        return int(minutes) * 60 + int(secs)

    assert seconds(elapsed) + seconds(remaining) == seconds(rest)
    assert seconds(remaining) > 0


def test_reloaded_job_does_not_bring_back_the_old_trace(app):
    """After the end, loading another job clears the trace; it does not come back later."""
    window = _homed_window()
    window.run(window.machine.start)
    window.clock.advance(1000.0)
    assert window.bed.trace_items
    window.show_job(_job("circle_30mm.rd"))
    window.run(window.machine.stop)  # refused: triggers a refresh
    assert not window.bed.trace_items
    assert not window.bed.partial_item.isVisible()


def test_pause_stops_the_timer_without_a_jump_at_resume(app):
    now = [0.0]
    window = _homed_window()
    window.clock = clock = type(window.clock)(window.machine, window, clock=lambda: now[0])
    clock.do(window.machine.start)
    now[0] += 1.0
    clock._on_timeout()
    clock.do(window.machine.start)  # pause
    assert not clock.running
    now[0] += 30.0  # 30 s of pause
    clock.do(window.machine.start)  # resume
    assert clock.running
    now[0] += 0.02
    clock._on_timeout()
    assert window.machine.activity.elapsed == pytest.approx(1.02)


def test_a_long_freeze_counts_at_most_one_second(app):
    now = [0.0]
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(_job())
    clock = SimulationClock(machine, clock=lambda: now[0])
    clock.do(machine.start)
    now[0] += 60.0  # interface frozen for one minute
    clock._on_timeout()
    assert machine.activity.elapsed == pytest.approx(1.0)


def test_manual_advance_is_not_counted_twice(app):
    now = [0.0]
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(_job())
    clock = SimulationClock(machine, clock=lambda: now[0])
    clock.do(machine.start)
    now[0] += 0.5
    clock.advance(2.0)  # manual call; the 0.5 real seconds already gone no longer count
    now[0] += 0.1
    clock._on_timeout()
    assert machine.activity.elapsed == pytest.approx(2.1)


def test_stop_then_start_and_reset_during_a_cut(app):
    window = _homed_window()
    window.run(window.machine.start)
    window.clock.advance(3.0)
    window.run(window.machine.stop)
    # Cut stopped: the timed extraction still runs, then stops.
    assert window.clock.running and window.machine.extraction_left > 0
    window.clock.advance(25.0)
    assert not window.clock.running
    window.run(window.machine.start)
    assert window.machine.activity.elapsed == 0
    assert not window.bed.partial_item.isVisible()
    window.run(window.machine.press_reset)
    assert not window.clock.running
    assert window.machine.state is S.AWAIT_ENTER


def test_step_by_step_draws_the_trace(app):
    window = _homed_window()
    window.run(window.machine.start)
    window.run(window.machine.start)  # pause
    window.run(window.machine.step)  # end of the approach
    window.run(window.machine.step)  # first side of the square
    rect = window.bed.trace_rect(0)
    assert (rect.left(), rect.top(), rect.right(), rect.bottom()) == (100, 100, 150, 100)


def test_several_layers_each_get_their_color(app):
    from simbrm.protocols.ruida.encoder import write_rd
    from simbrm.protocols.ruida.samples import circle_30mm, square_50mm

    data = write_rd(square_50mm() + circle_30mm())
    job = job_from_ruida(parse_scrambled(data).commands, name="deux")
    window = _homed_window(job)
    window.run(window.machine.start)
    window.clock.advance(1000.0)
    assert set(window.bed.trace_items) == {0, 1}
    blue = window.bed.trace_items[1][0].pen().color()
    assert (blue.red(), blue.green(), blue.blue()) == (0, 0, 255)


def test_trace_is_split_into_chunks(app):
    """A big job: the trace is split into chunks of TRACE_CHUNK segments."""
    from simbrm.core.job import Job, Segment
    from simbrm.ui.bed import TRACE_CHUNK

    job = Job()
    for i in range(TRACE_CHUNK * 2 + 10):
        job.add_segment(0, Segment(i * 0.5, 10, (i + 1) * 0.5, 10, laser_on=True))
    job.layer(0).speed = 100
    window = _homed_window(job)
    window.run(window.machine.start)
    window.clock.advance(1000.0)
    assert len(window.bed.trace_items[0]) == 3
    rect = window.bed.trace_rect(0)
    assert (rect.left(), rect.right()) == (0, pytest.approx((TRACE_CHUNK * 2 + 10) * 0.5))
