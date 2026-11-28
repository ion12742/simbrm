"""A 20,000-segment file opens and is cut without the cost of a clock step growing as the
job progresses.

Durations depend on the PC: the tests mainly check what does not vary (number of segments
read per step, file key, exact counters); the only time bound is wide (10 times the
measurement made on 11/11/2026: about 3.5 ms per step).
"""

import importlib.util
from pathlib import Path

import pytest

from helpers import BRM
from simbrm.core.job import Job, Segment
from simbrm.core.machine import Machine, MachineState
from simbrm.protocols.ruida.encoder import write_rd
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.protocols.ruida.scramble import DEFAULT_MAGIC, NO_SCRAMBLE

ROOT = Path(__file__).resolve().parents[1]


def _tool():
    spec = importlib.util.spec_from_file_location(
        "measure_performance", ROOT / "tools" / "measure_performance.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dense_file_is_read_with_the_usual_key():
    """With 20,000 small moves, byte 0 no longer dominates: the histogram guesses a wrong
    key; the usual key 0x88 is then tried and kept."""
    result = parse_scrambled(write_rd([_tool().dense_layer()]))
    assert result.magic == DEFAULT_MAGIC
    assert result.unknown_count == 0
    assert result.warnings[0] == "clé devinée (clé connue, l'histogramme se trompait) : 0x88"


@pytest.mark.parametrize("key", [NO_SCRAMBLE, 0x11, 0x38])
def test_dense_file_with_another_known_key_is_read(key):
    result = parse_scrambled(write_rd([_tool().dense_layer(2000)], key))
    assert (result.magic, result.unknown_count) == (key, 0)


class _CountedList(list):
    """List that counts the items read (iteration or index access)."""

    reads = 0

    def __iter__(self):
        for item in super().__iter__():
            _CountedList.reads += 1
            yield item

    def __getitem__(self, index):
        _CountedList.reads += 1
        return super().__getitem__(index)


def test_clock_step_only_reads_the_motions_it_crosses():
    """Cost of a step: the motions crossed, not the whole plan from the start (the old loop
    re-read about 2000 motions here at each step)."""
    job = Job()
    for i in range(2000):
        job.add_segment(0, Segment(10 + i % 100, 10 + i // 100, 11 + i % 100, 10 + i // 100, True))
    job.layer(0).speed, job.layer(0).power_max = 20, 50
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(job)
    machine.start()
    plan = machine.activity.plan
    machine.tick(0.9 * plan.total_time)  # far into the plan
    plan.motions = _CountedList(plan.motions)
    plan.starts = _CountedList(plan.starts)
    _CountedList.reads = 0
    machine.tick(0.02)
    assert machine.state is MachineState.RUNNING
    assert _CountedList.reads <= 40  # binary search (a dozen) + a few motions


def test_motion_counters_stay_exact():
    """The "Sys info" counters (distances, laser time) stay exact, step by step."""
    job = Job()
    job.add_segment(0, Segment(10, 10, 60, 10, True))
    job.add_segment(0, Segment(60, 10, 60, 40, False))
    job.add_segment(0, Segment(60, 40, 10, 40, True))
    job.layer(0).speed, job.layer(0).power_max = 20, 50
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(job)
    x0, y0 = machine.distance_x, machine.distance_y
    machine.start()
    plan = machine.activity.plan
    while machine.state is MachineState.RUNNING:
        machine.tick(0.013)
    covered_x = sum(abs(m.segment.x1 - m.segment.x0) for m in plan.motions)
    covered_y = sum(abs(m.segment.y1 - m.segment.y0) for m in plan.motions)
    lit = sum(m.duration for m in plan.motions if m.segment.laser_on)
    assert machine.distance_x - x0 == pytest.approx(covered_x)
    assert machine.distance_y - y0 == pytest.approx(covered_y)
    assert machine.laser_time == pytest.approx(lit)


def test_dense_file_is_cut_fluidly(app, tmp_path):
    """5000 segments to keep the suite fast; the 20,000 are measured with the tool."""
    results = _tool().measure(tmp_path, segments=5000)
    assert results["cut finished"] == 1.0
    assert results["mean step (ms)"] < 35  # wide: the measurement of 11/11 gives about 3.5 ms
