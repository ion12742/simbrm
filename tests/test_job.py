"""Tests of the job model and of the Ruida → Job conversion."""


import pytest

from helpers import FIXTURES
from simbrm.core.job import CutMode, Job, Segment
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida import commands as rd
from simbrm.protocols.ruida.parser import parse_scrambled


def _job(name):
    return job_from_ruida(parse_scrambled((FIXTURES / name).read_bytes()).commands, name)


# --- Reference samples -----------------------------------------------------------------------


def test_square_gives_four_lit_segments_200mm():
    """50 mm square → 4 lit segments, 200 mm; correct bounds."""
    job = _job("square_50mm.rd")
    lit = job.segments(laser_on=True)
    assert len(lit) == 4
    assert all(s.length == pytest.approx(50.0) for s in lit)
    assert job.cut_length == pytest.approx(200.0)
    assert job.bounds() == (100.0, 100.0, 150.0, 150.0)
    assert job.warnings == []


def test_square_layer_settings():
    layer = _job("square_50mm.rd").layers[0]
    assert layer.index == 0
    assert layer.mode is CutMode.LINE
    assert layer.speed == 20.0
    assert layer.power_max == pytest.approx(60.0, abs=0.01)
    assert layer.passes == 1


def test_circle_layer_and_bounds():
    job = _job("circle_30mm.rd")
    assert [layer.index for layer in job.layers] == [1]
    assert len(job.segments(laser_on=True)) == 72
    assert job.bounds() == (185.0, 110.0, 215.0, 140.0)
    assert job.layers[0].color == 0xFF << 16


def test_text_has_travel_moves_between_strokes():
    """The "BRM" text: 6 lit strokes separated by 5 moves with the laser off."""
    job = _job("text_brm.rd")
    assert [s.laser_on for s in job.strokes].count(True) == 6
    assert len(job.segments(laser_on=False)) == 5
    assert job.bounds() == (100.0, 200.0, 138.0, 220.0)


# --- Execution order and stroke continuity ----------------------------------------------------


def _interleaved():
    """Layer 0, then layer 1, then layer 0 again, with jumps between the blocks."""
    return [
        rd.SelectLayer(0), rd.Speed(10_000),
        rd.MoveAbs(0, 0), rd.CutAbs(10_000, 0),
        rd.SelectLayer(1), rd.Speed(20_000),
        rd.MoveAbs(30_000, 0), rd.CutAbs(40_000, 0),
        rd.SelectLayer(0),
        rd.MoveAbs(60_000, 0), rd.CutAbs(70_000, 0),
    ]  # fmt: skip


def test_execution_order_is_kept_across_layers():
    """Segments keep the file order, including the moves between layers."""
    job = job_from_ruida(_interleaved())
    path = [(s.x0, s.x1, s.laser_on) for s in job.segments()]
    assert path == [
        (0.0, 10.0, True),
        (10.0, 30.0, False),
        (30.0, 40.0, True),
        (40.0, 60.0, False),
        (60.0, 70.0, True),
    ]
    # Each segment belongs to the layer that is active when it is executed.
    assert [s.layer for s in job.strokes] == [0, 1, 1, 0, 0]


def test_strokes_are_continuous():
    """A stroke never contains a jump: layer 0 has two separate lit strokes."""
    job = job_from_ruida(_interleaved())
    for stroke in job.strokes:
        for a, b in zip(stroke.segments, stroke.segments[1:], strict=False):
            assert (a.x1, a.y1) == (b.x0, b.y0)
    lit_strokes_layer0 = [s for s in job.layer(0).strokes if s.laser_on]
    assert len(lit_strokes_layer0) == 2


def test_continuous_cuts_share_one_stroke():
    job = Job()
    job.add_segment(0, Segment(0, 0, 1, 0, laser_on=True))
    job.add_segment(0, Segment(1, 0, 2, 0, laser_on=True))
    job.add_segment(0, Segment(5, 0, 6, 0, laser_on=True))  # jump: new stroke
    assert [len(s.segments) for s in job.strokes] == [2, 1]


# --- Positions ----------------------------------------------------------------------------------


def test_relative_moves_and_cuts():
    """Relative moves and cuts (89, 8A, 8B, A9, AA, AB), in µm → mm."""
    cmds = [
        rd.SelectLayer(0),
        rd.MoveAbs(10_000, 10_000),
        rd.MoveRel(1000, 0),
        rd.MoveRelX(1000),
        rd.MoveRelY(1000),
        rd.CutRel(1000, 1000),
        rd.CutRelX(-2000),
        rd.CutRelY(-1000),
    ]
    job = job_from_ruida(cmds)
    assert [(s.x1, s.y1) for s in job.segments(laser_on=False)] == [
        (11.0, 10.0), (12.0, 10.0), (12.0, 11.0),
    ]  # fmt: skip
    assert [(s.x1, s.y1) for s in job.segments(laser_on=True)] == [
        (13.0, 12.0), (11.0, 12.0), (11.0, 11.0),
    ]  # fmt: skip


def test_negative_coordinates():
    job = job_from_ruida([rd.SelectLayer(0), rd.MoveAbs(-5000, -5000), rd.CutAbs(-1000, -5000)])
    assert job.bounds() == (-5.0, -5.0, -1.0, -5.0)


def test_cut_from_unknown_position_is_reported():
    job = job_from_ruida([rd.SelectLayer(0), rd.CutAbs(1000, 0), rd.CutAbs(2000, 0)])
    assert len(job.segments()) == 1
    assert "position inconnue" in job.warnings[0]


def test_relative_without_position_is_reported():
    job = job_from_ruida([rd.SelectLayer(0), rd.CutRelX(500)])
    assert job.segments() == []
    assert "sans position connue" in job.warnings[0]


# --- End of file, settings, doubtful cases ------------------------------------------------


def test_commands_after_end_of_file_are_ignored():
    cmds = [
        rd.SelectLayer(0), rd.Speed(10_000), rd.MoveAbs(0, 0), rd.CutAbs(1000, 0),
        rd.EndOfFile(), rd.CutAbs(2000, 0),
    ]  # fmt: skip
    job = job_from_ruida(cmds)
    assert len(job.segments()) == 1
    assert "après la fin de fichier" in job.warnings[0]


def test_current_layer_setting_replaces_table_value_with_warning():
    cmds = [rd.LayerSpeed(0, 10_000), rd.SelectLayer(0), rd.Speed(50_000)]
    job = job_from_ruida(cmds)
    assert job.layers[0].speed == 50.0
    assert "remplacé" in job.warnings[0]


def test_same_value_twice_gives_no_warning():
    job = job_from_ruida([rd.LayerSpeed(0, 10_000), rd.SelectLayer(0), rd.Speed(10_000)])
    assert job.warnings == []


@pytest.mark.parametrize("speed", [0, -5000])
def test_cutting_layer_with_invalid_speed_is_reported(speed):
    cmds = [rd.LayerSpeed(0, speed), rd.SelectLayer(0), rd.MoveAbs(0, 0), rd.CutAbs(1000, 0)]
    job = job_from_ruida(cmds)
    assert any("invalide pour une coupe" in w for w in job.warnings)


def test_unknown_command_is_a_warning():
    job = job_from_ruida([rd.Unknown(b"\xf1\x7f\x00")])
    assert "f1 7f 00" in job.warnings[0]


def test_unknown_layer_mode_is_line_with_warning():
    job = job_from_ruida([rd.LayerMode(0, 5)])
    assert job.layers[0].mode is CutMode.LINE
    assert "mode de calque 5 inconnu" in job.warnings[0]


def test_drawing_outside_any_layer_goes_to_layer_0():
    job = job_from_ruida([rd.MoveAbs(0, 0), rd.CutAbs(1000, 0)])
    assert job.layers[0].index == 0
    assert "hors calque" in job.warnings[0]


def test_layers_are_sorted_by_index():
    job = job_from_ruida([rd.SelectLayer(2), rd.SelectLayer(0), rd.SelectLayer(1)])
    assert [layer.index for layer in job.layers] == [0, 1, 2]


def test_empty_job_has_no_bounds():
    assert Job().bounds() is None
    assert job_from_ruida([]).layers == []
