"""Tests of the simplified G-code reader."""

import math

import pytest

from helpers import BRM
from simbrm.core.motion import plan_job
from simbrm.inputs.gcode import job_from_gcode, load_gcode

SQUARE = """
; carré de 50 mm à 1200 mm/min (20 mm/s), S600 = 60 %
G21 G90
G0 X100 Y100
M3 S600 F1200
G1 X150
G1 Y150
G1 X100
G1 Y100
M5
"""


def test_square():
    job = job_from_gcode(SQUARE, "carre.gcode")
    assert job.name == "carre.gcode"
    (layer,) = job.layers
    assert layer.speed == pytest.approx(20)
    assert layer.power_max == pytest.approx(60)
    assert job.bounds() == (100, 100, 150, 150)
    assert job.cut_length == pytest.approx(200)
    assert job.travel_length == pytest.approx(math.hypot(100, 100))
    assert job.warnings == [POWER_MIN_NOTE]


def test_square_runs_in_the_motion_planner():
    plan = plan_job(job_from_gcode(SQUARE), BRM)
    assert plan.total_time > 200 / 20  # at least 10 s of cutting at 20 mm/s


def test_one_layer_per_speed_and_power():
    text = "M3\nG1 F600 S1000 X10\nG1 X20\nG1 F1200 X30\nG1 S500 X40\n"
    job = job_from_gcode(text)
    settings = [(layer.speed, layer.power_max) for layer in job.layers]
    assert settings == [(10, 100), (20, 100), (20, 50)]


def test_laser_off_or_zero_power_is_travel():
    text = "G1 F600 S1000 X10\nM3\nG1 S0 X20\nG1 S1000 X30\nM5\nG1 X40\n"
    job = job_from_gcode(text)
    cuts = job.segments(laser_on=True)
    assert [(s.x0, s.x1) for s in cuts] == [(20, 30)]


def test_relative_and_inches():
    text = "G20 G91\nG0 X1 Y1\nG0 X1\n"
    job = job_from_gcode(text)
    last = job.segments(laser_on=False)[-1]
    assert (last.x1, last.y1) == pytest.approx((50.8, 25.4))


@pytest.mark.parametrize(("code", "mid_y"), [("G2", 10.0), ("G3", -10.0)])
def test_half_circle_arcs(code, mid_y):
    """Half circle of radius 10 from (0,0) to (20,0), centre (10,0).

    G-code orientation (Y up): G2, clockwise, goes over the top (y = +10).
    """
    job = job_from_gcode(f"M3 S1000 F600\n{code} X20 Y0 I10 J0\n")
    points = [(s.x1, s.y1) for s in job.segments(laser_on=True)]
    assert points[-1] == pytest.approx((20, 0))
    assert len(points) == 36  # 180° in steps of 5°
    for x, y in points:
        assert math.hypot(x - 10, y) == pytest.approx(10)
    assert min(points, key=lambda p: abs(p[0] - 10))[1] == pytest.approx(mid_y, abs=0.5)


def test_full_circle_when_start_equals_end():
    job = job_from_gcode("G0 X10\nM3 S1000 F600\nG2 X10 Y0 I-10 J0\n")
    assert job.cut_length == pytest.approx(2 * math.pi * 10, rel=1e-2)


def test_comments_line_numbers_and_unknown_words():
    text = "N10 G0 X5 (aller) ; commentaire\n%\nG28\nM7\nT1\n"
    job = job_from_gcode(text)
    assert job.warnings == [
        "ligne 3 : G28 ignoré",
        "ligne 4 : M7 ignoré",
        "ligne 5 : mot T1 ignoré",
    ]
    assert job.segments()[0].x1 == 5


def test_arc_with_r_is_drawn_straight_with_a_warning():
    job = job_from_gcode("M3 S1000 F600\nG2 X20 Y0 R10\n")
    assert "R non géré" in job.warnings[0]
    assert len(job.segments(laser_on=True)) == 1


def test_s_max_can_be_changed():
    job = job_from_gcode("M3 S255 F600\nG1 X10\n", s_max=255)
    assert job.layers[0].power_max == pytest.approx(100)
    with pytest.raises(ValueError):
        job_from_gcode("", s_max=0)


def test_cut_without_feed_is_reported():
    job = job_from_gcode("M3 S1000\nG1 X10\n")
    assert "sans vitesse F" in job.warnings[0]


def test_load_gcode_file(tmp_path):
    path = tmp_path / "carré.nc"
    path.write_text(SQUARE, encoding="utf-8")
    job = load_gcode(path)
    assert job.name == "carré.nc"
    assert job.cut_length == pytest.approx(200)
    latin = tmp_path / "latin.nc"
    latin.write_bytes("; carré\nG0 X1\n".encode("latin-1"))
    assert load_gcode(latin).segments()[0].x1 == 1


# --- Edge cases ---------------------------------------------------------------------------------

POWER_MIN_NOTE = "G-code : pas de Power Min dans le fichier, prise égale à la puissance S"


def test_cut_without_feed_is_refused_by_the_planner():
    from simbrm.core.motion import MotionError

    job = job_from_gcode("M3 S1000\nG1 X10\n")
    assert "refusera Start" in job.warnings[0]
    with pytest.raises(MotionError, match="vitesse 0"):
        plan_job(job, BRM)


def test_inconsistent_arc_radius_is_reported():
    job = job_from_gcode("M3 S1000 F600\nG2 X20 Y0 I5 J0\n")
    assert any("arc incohérent" in w for w in job.warnings)


def test_arc_without_x_or_y_is_reported():
    job = job_from_gcode("M3 S1000 F600\nG2 I-10\n")
    assert any("arc sans X ni Y" in w for w in job.warnings)
    assert job.segments() == []


def test_feed_unit_does_not_depend_on_word_order():
    a = job_from_gcode("M3 S1000\nF10 G20 G1 X1\n")
    b = job_from_gcode("M3 S1000\nG20 F10 G1 X1\n")
    assert a.layers[0].speed == pytest.approx(b.layers[0].speed) == pytest.approx(254 / 60)


def test_unclosed_comment_hides_the_rest_of_the_line():
    job = job_from_gcode("G0 X5 (non fermé X99\n")
    assert job.segments()[0].x1 == 5


def test_line_numbers_ignore_other_line_breaks():
    job = job_from_gcode("G0 X1\n; a\x85b\nG28\n")
    assert job.warnings == ["ligne 3 : G28 ignoré"]


def test_s_out_of_range_is_reported_and_bounded():
    job = job_from_gcode("M3 S5000 F600\nG1 X10\n")
    assert "hors de 0-1000" in job.warnings[0]
    assert job.layers[0].power_max == 100


def test_warning_cap_says_how_many_were_dropped():
    from simbrm.inputs.gcode import MAX_WARNINGS

    job = job_from_gcode("G28\n" * (MAX_WARNINGS + 5))
    assert len(job.warnings) == MAX_WARNINGS + 1
    assert job.warnings[-1] == "… et 5 autre(s) avertissement(s)"


def test_grey_levels_are_grouped_by_whole_percent():
    lines = ["M3 F6000 G91"] + [f"G1 X0.1 S{100 + i}" for i in range(100)]
    job = job_from_gcode("\n".join(lines))
    assert len(job.layers) <= 11  # S100 to S199 = 10 % to 19.9 %, rounded to the percent


def test_power_min_note_for_gcode_cuts_only():
    assert job_from_gcode(SQUARE).warnings == [POWER_MIN_NOTE]
    assert POWER_MIN_NOTE not in job_from_gcode("G0 X10\n").warnings


def test_lightburn_style_file():
    """Header and fill written like LightBurn (LightBurn forum, not a real file)."""
    text = "\n".join([
        "; LightBurn",
        "G00 G17 G40 G21 G54",
        "G90",
        "M4",
        "M8",
        "G0 X120.488Y175.279",
        "G1 X121.314Y175.034S350F1800",
        "G91",
        "G0 X0.084",
        "G1 X2.368F200S1000",
        "G1 X1S0",
        "M9",
        "G1 S0",
        "M5",
        "M2",
    ])  # fmt: skip
    job = job_from_gcode(text)
    assert [w for w in job.warnings if "ignoré" in w] == []
    cuts = job.segments(laser_on=True)
    assert len(cuts) == 2
    assert cuts[1].x1 == pytest.approx(121.314 + 0.084 + 2.368)
    settings = {(round(layer.speed, 3), layer.power_max) for layer in job.layers}
    assert settings == {(30, 35), (round(200 / 60, 3), 100)}


def test_g0_with_laser_on_is_travel_and_m4_cuts():
    job = job_from_gcode("M4 S1000 F600\nG0 X10\nG1 X20\n")
    assert [s.laser_on for s in job.segments()] == [False, True]


def test_lowercase_and_short_numbers():
    job = job_from_gcode("m3 s1000 f600\ng1 x.5 y-0\n")
    (cut,) = job.segments(laser_on=True)
    assert (cut.x1, cut.y1) == (0.5, 0)
