"""Tests of Fill engraving: scanning, file reading, time, display."""


import pytest

from helpers import BRM, FIXTURES
from simbrm.core.fill import scan_interval, scan_lines
from simbrm.core.job import CutMode, Job, Segment
from simbrm.core.machine import Machine
from simbrm.core.motion import plan_job
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida import commands as rd
from simbrm.protocols.ruida.encoder import LayerSpec, build_job
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.protocols.ruida.samples import fill_square_20mm, square_50mm

SQUARE = [(0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0), (0.0, 0.0)]


def _fill_job() -> Job:
    data = (FIXTURES / "fill_square_20mm.rd").read_bytes()
    return job_from_ruida(parse_scrambled(data).commands)


# --- Scanning an outline ------------------------------------------------------------------------


def test_square_is_swept_every_interval():
    lines = scan_lines([SQUARE], 0.1)
    assert len(lines) == 200
    assert lines[0] == [(0.0, 0.05), (20.0, 0.05)]  # half interval at the bottom
    assert lines[-1][0][1] == pytest.approx(19.95)
    gaps = {round(b[0][1] - a[0][1], 6) for a, b in zip(lines, lines[1:], strict=False)}
    assert gaps == {0.1}
    assert all(abs(line[1][0] - line[0][0]) == 20.0 for line in lines)


def test_lines_go_back_and_forth():
    lines = scan_lines([SQUARE], 5.0)
    assert [line[0][0] for line in lines] == [0.0, 20.0, 0.0, 20.0]
    assert [line[1][0] for line in lines] == [20.0, 0.0, 20.0, 0.0]


def test_inner_outline_is_a_hole():
    hole = [(5.0, 5.0), (15.0, 5.0), (15.0, 15.0), (5.0, 15.0), (5.0, 5.0)]
    lines = scan_lines([SQUARE, hole], 5.0)
    # y = 2.5 and 17.5: one whole line; y = 7.5 and 12.5: two pieces around the hole
    assert len(lines) == 6
    assert lines[1] == [(20.0, 7.5), (15.0, 7.5)]  # way back: from right to left
    assert lines[2] == [(5.0, 7.5), (0.0, 7.5)]


def test_triangle_lines_get_shorter():
    triangle = [(0.0, 0.0), (10.0, 0.0), (5.0, 10.0), (0.0, 0.0)]
    lengths = [abs(b[0] - a[0]) for a, b in scan_lines([triangle], 1.0)]
    assert lengths == sorted(lengths, reverse=True)
    assert lengths[0] == pytest.approx(9.5)


def test_open_outline_or_bad_interval_refused():
    with pytest.raises(ValueError, match="fermé"):
        scan_lines([[(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)]], 0.1)
    with pytest.raises(ValueError, match="positif"):
        scan_lines([SQUARE], 0.0)


# --- Reading a .rd file -------------------------------------------------------------------------


def test_fill_sample_layer_is_fill_with_its_interval():
    job = _fill_job()
    assert job.warnings == []  # "Work Mode 1" is known
    layer = job.layer(3)
    assert layer.mode is CutMode.FILL
    assert scan_interval(layer.segments(laser_on=True)) == 0.1
    assert len(layer.segments(laser_on=True)) == 200


def test_work_mode_applies_to_the_next_layer_only():
    fill = fill_square_20mm()[0]
    cut = square_50mm()[0]
    commands = build_job([fill, cut])
    assert sum(isinstance(c, rd.WorkMode1) for c in commands) == 1
    job = job_from_ruida(commands)
    assert job.layer(3).mode is CutMode.FILL
    assert job.layer(0).mode is CutMode.LINE


def test_work_mode_3_also_marks_a_fill():
    spec = LayerSpec(index=0, speed=100.0, power_min=10.0, power_max=10.0, color=0,
                     paths=[[(0.0, 0.0), (10.0, 0.0)], [(10.0, 1.0), (0.0, 1.0)]])  # fmt: skip
    commands = build_job([spec])
    select = next(i for i, c in enumerate(commands) if isinstance(c, rd.SelectLayer))
    commands.insert(select, rd.WorkMode3())
    assert job_from_ruida(commands).layer(0).mode is CutMode.FILL


def test_interval_unknown_without_two_horizontal_lines():
    assert scan_interval([Segment(0, 0, 10, 0, True)]) is None
    assert scan_interval([Segment(0, 0, 10, 0, False), Segment(10, 1, 0, 1, False)]) is None


# --- Time -------------------------------------------------------------------------------------


def test_fill_time_counts_every_line_and_turn():
    job = _fill_job()
    total = plan_job(job, BRM).total_time
    cut_only = job.cut_length / job.layer(3).speed  # 4000 mm at 300 mm/s, without acceleration
    assert job.cut_length == pytest.approx(4000.0)
    assert total > cut_only  # accelerations and 199 moves from one line to the next
    assert total == pytest.approx(38.2, rel=0.05)  # current value: a drift will show


# --- Display ------------------------------------------------------------------------------------


def test_results_panel_shows_the_fill_as_engraved(app):
    from simbrm.sim.material_model import load_materials
    from simbrm.ui.results import ResultsPanel, layer_results

    machine = Machine(BRM)
    machine.power_on()
    machine.load_job(_fill_job())
    materials = load_materials()
    panel = ResultsPanel(machine, materials)
    panel.material_box.setCurrentIndex(1)
    panel.cut_layers = {3}
    panel.refresh()
    lines = [panel.result_list.item(i).text() for i in range(panel.result_list.count())]
    assert lines == [
        "calque 3 : Fill, intervalle 0.1 mm, 300 mm/s, 20 % → à peine marqué (flou, supposé)",
        "Autofocus non fait : le faisceau est flou (supposé).",
    ]
    machine.focus_done = True
    panel.refresh()
    assert panel.result_list.item(0).text() == (
        "calque 3 : Fill, intervalle 0.1 mm, 300 mm/s, 20 % → gravé"  # 1 J/mm²
    )
    assert panel.result_list.count() == 1
    assert layer_results(machine, panel.material) == {}  # no "traversé" (cut through) for a Fill


def test_bed_draws_every_scan_line(app):
    """A single path for the Fill layer: its 200 lines, in their place on the bed."""
    from PySide6.QtCore import Qt

    from simbrm.ui.bed import BedView

    view = BedView(BRM)
    view.show_job(_fill_job())
    (solid,) = [i for i in view.job_items if i.pen().style() == Qt.PenStyle.SolidLine]
    assert solid.path().elementCount() == 400  # one start and one end per line
    box = solid.path().boundingRect()
    assert (box.left(), box.right()) == (100.0, 120.0)
    assert box.top() == pytest.approx(20.05) and box.bottom() == pytest.approx(39.95)


# --- Edge cases ---------------------------------------------------------------------------------


def test_interval_not_a_whole_number_of_micrometres():
    """0.127 mm (200 DPI): the lines are on the µm grid, the returned interval stays 0.127."""
    job = job_from_ruida(build_job(fill_square_20mm(0.127)))
    assert scan_interval(job.layer(3).segments(laser_on=True)) == 0.127
    job = job_from_ruida(build_job(fill_square_20mm(0.0847)))
    assert scan_interval(job.layer(3).segments(laser_on=True)) == 0.0847


def test_vertical_sweep_is_measured_too():
    lines = [Segment(0, 0, 0, 10, True), Segment(1, 10, 1, 0, True), Segment(2, 0, 2, 10, True)]
    assert scan_interval(lines) == 1.0


def test_layer_mode_0_after_select_keeps_the_fill():
    commands = build_job(fill_square_20mm())
    select = next(i for i, c in enumerate(commands) if isinstance(c, rd.SelectLayer))
    commands.insert(select + 1, rd.LayerMode(3, 0))
    assert job_from_ruida(commands).layer(3).mode is CutMode.FILL


def test_work_mode_without_layer_choice_is_reported():
    commands = build_job(square_50mm())
    end = next(i for i, c in enumerate(commands) if isinstance(c, rd.LayerEnd))
    commands.insert(end, rd.WorkMode1())
    job = job_from_ruida(commands)
    assert job.layer(0).mode is CutMode.LINE
    assert any("sans choix de calque" in w for w in job.warnings)
    commands = build_job(square_50mm())
    commands.insert(len(commands) - 1, rd.WorkMode1())  # just before the end of file
    assert any("en fin de fichier" in w for w in job_from_ruida(commands).warnings)


def test_line_then_fill_order():
    job = job_from_ruida(build_job(square_50mm() + fill_square_20mm()))
    assert job.layer(0).mode is CutMode.LINE
    assert job.layer(3).mode is CutMode.FILL


def test_three_point_outline_has_its_own_message():
    with pytest.raises(ValueError, match="3 sommets"):
        scan_lines([[(0.0, 0.0), (10.0, 0.0), (0.0, 0.0)]], 0.1)


def test_work_mode_bytes_round_trip():
    from simbrm.protocols.ruida.encoder import encode_command
    from simbrm.protocols.ruida.parser import parse_plain

    for command, raw in ((rd.WorkMode1(), b"\xca\x01\x01"), (rd.WorkMode3(), b"\xca\x01\x03")):
        assert encode_command(command) == raw
        assert parse_plain(raw).commands == [command]


def test_inspect_report_says_fill():
    from simbrm.inputs.rd_inspect import report
    from simbrm.inputs.ruida_file import load_rd

    assert "Calque 3 (Fill, couleur" in report(load_rd(FIXTURES / "fill_square_20mm.rd"))
