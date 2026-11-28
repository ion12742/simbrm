"""Tests of the on-screen control panel: one wired key = one test."""


import pytest

from helpers import BRM, FIXTURES, PANEL, S
from helpers import panel_screen as _screen
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.ui.main_window import MainWindow
from simbrm.ui.panel import screen_lines

STEP = PANEL.jog_step


def _job(name="square_50mm.rd"):
    data = (FIXTURES / name).read_bytes()
    return job_from_ruida(parse_scrambled(data).commands, name=name)


def _window():
    window = MainWindow(BRM, PANEL)
    window.show_job(_job())
    return window


def _homed():
    """Window whose machine was homed through the panel: Reset then Enter."""
    window = _window()
    window.panel.press("reset")
    window.panel.press("enter")
    return window


def test_reset_then_enter_homes_the_machine(app):
    window = _window()
    assert window.machine.state is S.NOT_HOMED
    window.panel.press("reset")
    assert window.machine.state is S.AWAIT_ENTER
    window.panel.press("enter")
    assert window.machine.state is S.READY
    assert "Idle  Count:0" in _screen(window)


@pytest.mark.parametrize(
    ("key", "dx", "dy"),
    [("x_plus", STEP, 0), ("x_minus", -STEP, 0), ("y_plus", 0, STEP), ("y_minus", 0, -STEP)],
)
def test_arrows_move_the_head(app, key, dx, dy):
    window = _homed()
    window.machine.jog(100, 100)  # far from the edges
    window.panel.press(key)
    window.clock.advance(1.0)  # the head moves at the speed of the Speed key
    window.panel.refresh()
    assert window.machine.head == pytest.approx((100 + dx, 100 + dy))
    x, y = window.machine.head
    assert f"X: {x:.1f}" in _screen(window)
    assert f"Y: {y:.1f}" in _screen(window)


def test_arrows_are_refused_before_homing(app):
    window = _window()
    message = window.panel.press("x_plus")
    assert "Reset puis Enter" in message
    assert window.statusBar().currentMessage() == message


@pytest.mark.parametrize(("key", "dz"), [("z_plus", PANEL.z_step), ("z_minus", -PANEL.z_step)])
def test_z_keys_move_the_bed(app, key, dz):
    window = _homed()
    window.machine.jog_z(-10)  # bed lowered a little, far from the end stops
    start = window.machine.bed_z
    window.panel.press(key)
    assert window.machine.bed_z == pytest.approx(start + dz)
    assert f"Z: {start + dz:.1f}" in _screen(window)


def test_home_then_enter(app):
    window = _homed()
    window.machine.jog(50, 50)
    window.panel.press("home")
    assert "Axis reset" in _screen(window)
    window.panel.press("enter")
    assert window.machine.head == (0.0, 0.0)
    assert window.machine.state is S.READY
    assert "Axis reset" not in _screen(window)


def test_origin_records_the_head(app):
    window = _homed()
    window.machine.jog(30, 20)
    window.panel.press("origin")
    assert window.machine.user_origin == (30, 20)


def test_focus_then_enter(app):
    window = _homed()
    window.panel.press("focus")
    assert "Focus" in _screen(window)
    window.panel.press("enter")
    assert window.machine.focus_done is True


def test_frame_key(app):
    window = _homed()
    window.panel.press("frame")
    assert window.machine.state is S.FRAMING
    assert "Frame  Count:0" in _screen(window)


def test_start_pause_key_and_run_screen(app):
    """In Run, Spd and Pow are those of the current layer [M p.34]."""
    window = _homed()
    window.panel.press("start_pause")
    assert window.machine.state is S.RUNNING
    window.clock.advance(window.machine.activity.plan.motions[0].duration + 0.5)
    layer = window.machine.job.layer(0)
    text = _screen(window)
    assert "Run  Count:0" in text
    assert f"Spd: {layer.speed:g} mm/s" in text
    assert f"Pow: {layer.power_max:.1f}%/{layer.power_min:.1f}%" in text
    window.panel.press("start_pause")
    assert window.machine.state is S.PAUSED
    assert "Pause  Count:0" in _screen(window)


def test_stop_key(app):
    window = _homed()
    window.panel.press("start_pause")
    window.panel.press("stop")
    assert window.machine.state is S.READY


def test_esc_key_stops_and_closes_menus(app):
    window = _homed()
    window.panel.press("start_pause")
    window.panel.press("esc")
    assert window.machine.state is S.READY
    window.panel.press("focus")
    window.panel.press("esc")
    assert window.machine.menu == ""


def test_count_goes_up_after_finish(app):
    window = _homed()
    window.panel.press("start_pause")
    window.clock.advance(1000.0)
    assert "Finish  Count:1" in _screen(window)


def test_laser_key_fires_and_leaves_a_mark(app):
    """No key is "not simulated" any more: the Laser key fires."""
    window = _homed()
    assert window.panel.press("laser") == ""
    assert len(window.machine.marks) == 1
    window.refresh()
    assert len(window.bed.mark_items) == 1


def test_idle_screen_shows_manual_settings(app):
    window = _homed()
    lines = screen_lines(PANEL, window.machine)
    assert lines[0] == "File: 001 square_50mm.rd"  # three digits, as on p.34
    assert f"Spd: {PANEL.manual_speed:g} mm/s" in lines
    assert "Layers: 1 (n° 0)" in lines


def test_screen_is_empty_when_off(app):
    window = _window()
    window.machine.power_off()
    assert screen_lines(PANEL, window.machine) == []


def test_alarm_is_shown(app):
    window = _homed()
    window.panel.press("x_minus")  # from (0, 0): out of the work area
    assert window.machine.state is S.ALARM
    assert "Alarm" in _screen(window)


def test_toolbar_no_longer_has_reset_and_enter(app):
    window = _window()
    assert "reset" not in window.actions_by_name
    assert "enter" not in window.actions_by_name


def test_run_screen_shows_the_job_settings_during_the_approach(app):
    """Before the first path, Spd and Pow are already those of the job (assumed)."""
    window = _homed()
    window.panel.press("start_pause")
    window.clock.advance(0.01)  # approach move
    assert window.machine.current_layer is None
    assert f"Spd: {window.machine.job.layer(0).speed:g} mm/s" in _screen(window)


def test_enter_with_nothing_to_validate_is_refused(app):
    """Without a loaded job, Enter has nothing to confirm; with a job, it selects the first
    layer."""
    window = MainWindow(BRM, PANEL)
    window.panel.press("reset")
    window.panel.press("enter")
    message = window.panel.press("enter")
    assert "rien à valider" in message
    window = _homed()
    assert window.panel.press("enter") == ""
    assert window.panel.state.selected_layer == 0


def test_open_menu_blocks_the_arrows_until_esc(app):
    window = _homed()
    window.panel.press("home")
    message = window.panel.press("z_minus")  # X± and Y± move the menu cursor
    assert "menu ouvert" in message
    assert window.machine.bed_z == BRM.area_z
    window.panel.press("esc")
    window.panel.press("y_plus")
    window.clock.advance(1.0)  # move at the speed of the Speed key
    assert window.machine.head == pytest.approx((0.0, STEP))


def test_fab_lab_focus_procedure_on_the_panel(app):
    """[FL]: Z− (lower the bed a little), Focus then Enter."""
    window = _homed()
    window.panel.press("z_minus")
    window.panel.press("focus")
    window.panel.press("enter")
    assert window.machine.focus_done is True
    assert window.machine.state is S.READY
