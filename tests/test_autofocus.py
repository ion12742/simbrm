"""Tests of the simulated autofocus: sheet height, focal point, void."""

import pytest

from helpers import BRM, PANEL
from simbrm.core.machine import Machine, TransitionError
from simbrm.core.profile import MACHINES_DIR, profile_from_dict, read_yaml
from simbrm.core.sheet import Sheet
from simbrm.sim.material_model import load_materials


def _ready(sheet: Sheet | None) -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.sheet = sheet
    return machine


def _autofocus(machine: Machine) -> None:
    machine.press_focus()
    machine.press_enter()


def test_profile_gives_the_optics_and_they_are_optional():
    assert (BRM.lens_focal, BRM.focal_plane) == (50.8, 195.0)
    data = read_yaml(MACHINES_DIR / "brm_pro_1300" / "profile.yaml")
    del data["focus"]
    profile = profile_from_dict(data)
    assert (profile.lens_focal, profile.focal_plane) == (None, None)


def test_autofocus_brings_the_sheet_surface_to_the_focal_plane():
    machine = _ready(Sheet("plywood_3_5", 3.5))
    machine.jog_z(-20)
    _autofocus(machine)
    assert machine.focus_done
    assert machine.bed_z == pytest.approx(195 - 3.5)
    assert machine.defocus() == pytest.approx(0.0)


def test_thicker_sheet_puts_the_bed_lower():
    thin, thick = _ready(Sheet("a", 3.0)), _ready(Sheet("b", 10.0))
    _autofocus(thin)
    _autofocus(thick)
    assert thick.bed_z == thin.bed_z - 7


def test_head_over_the_void_refuses_the_autofocus_and_keeps_the_menu():
    machine = _ready(Sheet("plywood_3_5", 3.5, x=100, y=100, width=200, height=200))
    machine.press_focus()
    with pytest.raises(TransitionError, match="au-dessus de la plaque"):
        machine.press_enter()  # head at zero, sheet further away: void
    assert not machine.focus_done
    assert machine.menu == "focus"
    machine.press_esc()
    machine.jog(150, 150)  # head over the sheet
    _autofocus(machine)
    assert machine.focus_done


def test_without_a_sheet_the_bed_does_not_move():
    machine = _ready(None)
    before = machine.bed_z
    _autofocus(machine)
    assert machine.focus_done and machine.bed_z == before
    assert machine.defocus() is None


def test_moving_the_bed_after_the_autofocus_gives_a_defocus_and_loses_it():
    machine = _ready(Sheet("plywood_3_5", 3.5))
    _autofocus(machine)
    machine.jog_z(+2)
    assert not machine.focus_done
    assert machine.defocus() == pytest.approx(2.0)


def test_mission_2_puts_the_plywood_under_the_head():
    from simbrm.missions.mission import evaluate, machine_missions, prepare

    mission = machine_missions("brm_pro_1300")[1]
    machine = Machine(BRM)
    prepare(mission, machine)
    assert machine.sheet is not None and machine.sheet.material_id == "plywood_3_5"
    machine.jog(700, 500)  # over the void
    machine.jog_z(-2)
    machine.press_focus()
    with pytest.raises(TransitionError):
        machine.press_enter()
    check = next(c for c in evaluate(mission, machine).checks if c.expected.id == "no_refusal")
    assert not check.ok


def test_window_shows_the_void_refusal(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials())
    for key in ("reset", "enter"):
        window.panel.press(key)
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    window.set_sheet_geometry(300, 300, 200, 200)
    window.panel.press("focus")
    message = window.panel.press("enter")
    assert "au-dessus de la plaque" in message
    assert window.statusBar().currentMessage() == message


# --- Sheet changes, bed travel, defocus ------------------------------------------------------


def test_new_thickness_or_removed_sheet_cancels_the_autofocus_but_a_move_keeps_it():
    from dataclasses import replace

    machine = _ready(Sheet("plywood_3_5", 3.5))
    _autofocus(machine)
    machine.place_sheet(replace(machine.sheet, x=50))  # moved: same height
    assert machine.focus_done
    machine.place_sheet(Sheet("mdf_3", 3.0))  # other thickness
    assert not machine.focus_done
    _autofocus(machine)
    machine.place_sheet(None)  # no sheet any more
    assert not machine.focus_done


def test_first_sheet_placed_keeps_the_autofocus():
    machine = _ready(None)
    _autofocus(machine)
    machine.place_sheet(Sheet("plywood_3_5", 3.5))
    assert machine.focus_done


def test_sheet_too_thick_for_the_bed_travel_is_refused():
    machine = _ready(Sheet("bloc", 300.0))
    machine.press_focus()
    with pytest.raises(TransitionError, match="trop épaisse"):
        machine.press_enter()


def test_profile_focal_plane_must_be_within_the_bed_travel():
    from simbrm.core.profile import ProfileError

    data = read_yaml(MACHINES_DIR / "brm_pro_1300" / "profile.yaml")
    data["focus"]["focal_plane_mm"] = 250
    with pytest.raises(ProfileError, match="au-dessus de la course"):
        profile_from_dict(data)
    del data["focus"]["focal_plane_mm"]
    with pytest.raises(ProfileError):
        profile_from_dict(data)


def test_mission_2_head_over_the_void_until_moved_onto_the_sheet():
    from simbrm.missions.mission import machine_missions, prepare

    machine = Machine(BRM)
    prepare(machine_missions("brm_pro_1300")[1], machine)
    assert (machine.sheet.x, machine.sheet.y) == (90, 90)
    machine.press_focus()
    with pytest.raises(TransitionError, match="vide"):
        machine.press_enter()  # head at zero after homing
    machine.press_esc()
    machine.jog(120, 120)
    _autofocus(machine)
    assert machine.focus_done


def test_mission_sheet_is_placed_even_with_the_machine_off(tmp_path):
    from simbrm.missions.mission import load_mission, prepare

    path = tmp_path / "m.yaml"
    path.write_text(
        "id: t\ntitle: t\nsource: s\ninstructions: i\n"
        "start: {power: off, switches: off, material: mdf_3}\n"
        "expected:\n  - {id: a, kind: no_refusal, points: 1, correction: c}\n",
        encoding="utf-8",
    )
    machine = Machine(BRM)
    prepare(load_mission(path), machine)
    assert machine.sheet is not None and machine.sheet.material_id == "mdf_3"


def test_bed_at_the_bottom_then_autofocus():
    machine = _ready(Sheet("plywood_3_5", 3.5))
    machine.jog_z(-500)
    assert machine.bed_z == 0
    _autofocus(machine)
    assert machine.bed_z == pytest.approx(191.5)


def test_defocus_at_launch_is_kept_with_the_cut():
    from simbrm.core.job import Job, Segment

    machine = _ready(Sheet("plywood_3_5", 3.5))
    job = Job()
    job.add_segment(0, Segment(10, 10, 30, 10, laser_on=True))
    job.layer(0).speed = 50
    machine.load_job(job)
    machine.start()  # without autofocus: bed at the top
    assert machine.current_run.defocus == pytest.approx(200 + 3.5 - 195)


def test_unknown_bed_height_after_home_xy():
    machine = _ready(Sheet("plywood_3_5", 3.5))
    machine.press_emergency_stop()
    machine.release_emergency_stop()
    machine.press_power_button()
    machine.press_enter()  # clears the message
    machine.press_home()
    machine.select_home_axes(0)
    machine.press_enter()  # HOME « XY »: the bed is not homed
    assert machine.bed_z is None  # bed position unknown…
    _autofocus(machine)  # … the autofocus sets it, sheet laid down (assumed)
    assert machine.bed_z == pytest.approx(191.5)


def test_panel_shows_the_bed_height_after_the_autofocus(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL, load_materials())
    for key in ("reset", "enter"):
        window.panel.press(key)
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    for key in ("z_minus", "focus", "enter"):
        window.panel.press(key)
    assert "Z: 191.5" in window.panel.screen.text()
