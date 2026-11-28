"""Tests of the trapezoidal motion, checked against hand calculations."""

from math import sqrt

import pytest

from helpers import BRM, FIXTURES
from simbrm.core.job import Job, Segment
from simbrm.core.motion import (
    MotionError,
    MotionPlan,
    axis_limited_speed,
    plan_job,
    plan_segment,
    plan_travel,
)
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled


def _line(length, laser_on=True):
    return Segment(0.0, 0.0, length, 0.0, laser_on)


# --- One segment ----------------------------------------------------------------------------


def test_long_segment_reaches_cruise_speed():
    """100 mm at 20 mm/s, start speed 15 mm/s, a = 2000 mm/s².

    Acceleration: (20 − 15) / 2000 = 0.0025 s over (20² − 15²) / 4000 = 0.04375 mm.
    Cruise: (100 − 2 × 0.04375) / 20 = 4.995625 s. Total: 0.005 + 4.995625 = 5.000625 s.
    """
    motion = plan_segment(_line(100), 20, 15, 2000)
    assert motion.peak_speed == 20
    assert motion.accel_time == pytest.approx(0.0025)
    assert motion.cruise_time == pytest.approx(4.995625)
    assert motion.duration == pytest.approx(5.000625)


def test_values_at_the_junctions():
    """At the junctions between phases: expected distance and speed, with no jump."""
    motion = plan_segment(_line(100), 20, 15, 2000)
    ta, tc = motion.accel_time, motion.cruise_time
    assert motion.distance_at(ta) == pytest.approx(0.04375)
    assert motion.speed_at(ta) == pytest.approx(20)
    assert motion.distance_at(ta + tc) == pytest.approx(100 - 0.04375)
    assert motion.speed_at(ta + tc) == pytest.approx(20)
    assert motion.speed_at(ta + tc + ta) == pytest.approx(15)


def test_short_segment_is_triangular():
    """0.01 mm at 200 mm/s: the peak is √(15² + 2000 × 0.01) = √245 ≈ 15.65 mm/s."""
    motion = plan_segment(_line(0.01), 200, 15, 2000)
    peak = sqrt(15**2 + 2000 * 0.01)
    assert motion.peak_speed == pytest.approx(peak)
    assert motion.cruise_time == 0
    assert motion.duration == pytest.approx(2 * (peak - 15) / 2000)
    assert motion.peak_speed < 200


def test_speed_below_start_speed_is_constant():
    motion = plan_segment(_line(10), 5, 15, 2000)
    assert motion.duration == pytest.approx(2.0)
    assert motion.speed_at(1.0) == 5


def test_zero_length_segment_takes_no_time():
    motion = plan_segment(_line(0), 20, 15, 2000)
    assert motion.duration == 0
    assert motion.distance_at(1) == 0


@pytest.mark.parametrize("length", [0.001, 0.05, 1, 100, 1300])
def test_distance_at_end_equals_length(length):
    motion = plan_segment(_line(length), 300, 15, 2000)
    assert motion.distance_at(motion.duration) == pytest.approx(length)
    assert motion.distance_at(0) == 0
    assert motion.speed_at(motion.duration) == pytest.approx(motion.start_speed)


@pytest.mark.parametrize(("cruise", "start", "accel"), [(0, 15, 2000), (20, 15, 0), (20, -1, 2000)])
def test_invalid_parameters_are_refused(cruise, start, accel):
    with pytest.raises(MotionError):
        plan_segment(_line(10), cruise, start, accel)


def test_axis_limits():
    """X alone: 1500 mm/s; Y alone: 800; at 45°, Y limits: 800 / cos 45° ≈ 1131 mm/s."""
    assert axis_limited_speed(Segment(0, 0, 10, 0, False), 2000, 1500, 800) == 1500
    assert axis_limited_speed(Segment(0, 0, 0, 10, False), 2000, 1500, 800) == 800
    diag = axis_limited_speed(Segment(0, 0, 10, 10, False), 2000, 1500, 800)
    assert diag == pytest.approx(800 * sqrt(2))
    assert axis_limited_speed(Segment(0, 0, 10, 10, False), 20, 1500, 800) == 20


# --- One job ----------------------------------------------------------------------------------


def test_square_total_time():
    """50 mm square at 20 mm/s: 4 sides of 0.005 + (50 − 0.0875) / 20 s each."""
    job = job_from_ruida(parse_scrambled((FIXTURES / "square_50mm.rd").read_bytes()).commands)
    plan = plan_job(job, BRM)
    side = 0.005 + (50 - 0.0875) / 20
    assert plan.total_time == pytest.approx(4 * side)
    assert all(m.layer == 0 for m in plan.motions)


def test_travel_move_uses_idle_speed_and_travel_acceleration():
    """600 mm travel move: 300 mm/s, a = 2000 mm/s², start speed 15 mm/s."""
    job = Job()
    job.add_segment(0, Segment(0, 0, 600, 0, laser_on=False))
    motion = plan_job(job, BRM).motions[0]
    accel_distance = (300**2 - 15**2) / (2 * 2000)
    expected = 2 * (300 - 15) / 2000 + (600 - 2 * accel_distance) / 300
    assert motion.peak_speed == 300
    assert motion.duration == pytest.approx(expected)


def test_cut_is_limited_by_the_y_axis():
    """A Y cut asked at 2000 mm/s drops to 800 mm/s (limit of the Y axis)."""
    job = Job()
    job.add_segment(0, Segment(0, 0, 0, 500, laser_on=True))
    job.layer(0).speed = 2000
    assert plan_job(job, BRM).motions[0].peak_speed == 800


def test_start_position_adds_an_approach_move():
    job = Job()
    job.add_segment(0, Segment(100, 100, 150, 100, laser_on=True))
    job.layer(0).speed = 20
    plan = plan_job(job, BRM, start=(0.0, 0.0))
    assert len(plan.motions) == 2
    assert plan.motions[0].segment.laser_on is False
    assert (plan.motions[0].segment.x1, plan.motions[0].segment.y1) == (100, 100)


def test_state_at_follows_the_path():
    job = Job()
    job.add_segment(0, Segment(0, 0, 100, 0, laser_on=True))
    job.add_segment(0, Segment(100, 0, 100, 50, laser_on=False))
    job.layer(0).speed = 20
    plan = plan_job(job, BRM)
    state = plan.state_at(0)
    assert (state.x, state.y, state.laser_on, state.index, state.layer) == (0, 0, True, 0, 0)
    middle = plan.state_at(plan.starts[1] + plan.motions[1].duration / 2)
    assert middle.x == pytest.approx(100)
    assert 0 < middle.y < 50
    assert (middle.laser_on, middle.index) == (False, 1)
    assert middle.speed > 0


def test_laser_is_off_before_and_after():
    job = Job()
    job.add_segment(0, Segment(0, 0, 10, 0, laser_on=True))
    job.add_segment(0, Segment(10, 0, 10, 0, laser_on=True))  # zero-length cut at the end
    job.layer(0).speed = 20
    plan = plan_job(job, BRM)
    assert plan.state_at(-1).laser_on is False
    after = plan.state_at(plan.total_time + 5)
    assert after.laser_on is False
    assert (after.x, after.y) == (10, 0)


def test_consecutive_zero_duration_segments():
    """Several zero-duration segments: state_at picks the real segment that follows."""
    job = Job()
    job.add_segment(0, Segment(0, 0, 0, 0, laser_on=True))
    job.add_segment(0, Segment(5, 5, 5, 5, laser_on=True))
    job.add_segment(0, Segment(5, 5, 15, 5, laser_on=True))
    job.layer(0).speed = 20
    plan = plan_job(job, BRM)
    state = plan.state_at(0.1)
    assert state.index == 2
    assert 5 < state.x < 15


def test_progress_and_remaining():
    job = Job()
    job.add_segment(0, Segment(0, 0, 100, 0, laser_on=True))
    job.layer(0).speed = 20
    plan = plan_job(job, BRM)
    total = plan.total_time
    assert plan.progress(total / 2) == pytest.approx(0.5)
    assert plan.remaining(total / 2) == pytest.approx(total / 2)
    assert plan.progress(total * 2) == 1.0
    assert plan.remaining(total * 2) == 0


def test_plan_travel_for_a_frame():
    """50 × 50 mm frame with the laser off, back to the start."""
    corners = [(0, 0), (50, 0), (50, 50), (0, 50), (0, 0)]
    plan = plan_travel(corners, BRM)
    assert len(plan.motions) == 4
    assert not any(m.segment.laser_on for m in plan.motions)


def test_zero_speed_layer_is_refused():
    job = Job()
    job.add_segment(0, _line(10))
    with pytest.raises(MotionError, match="vitesse 0"):
        plan_job(job, BRM)


def test_empty_plan():
    plan = plan_job(Job(), BRM)
    assert plan.total_time == 0
    assert isinstance(plan, MotionPlan)
    with pytest.raises(MotionError):
        plan.state_at(0)
