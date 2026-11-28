"""Tests for the panel dialogs: Axis reset, Check, Speed and powers."""


import pytest

from helpers import BRM, FIXTURES, PANEL, S
from helpers import panel_screen as _screen
from simbrm.core.machine import HOME_CHOICES, Machine, TransitionError
from simbrm.core.panel_state import PanelState
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.ui.main_window import MainWindow


def _ready_machine():
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    return machine


def _window():
    window = MainWindow(BRM, PANEL)
    job = job_from_ruida(parse_scrambled((FIXTURES / "square_50mm.rd").read_bytes()).commands)
    window.show_job(job)
    window.panel.press("reset")
    window.panel.press("enter")
    return window


def _type(window, text):
    keys = {".": "dot", **{str(n): f"d{n}" for n in range(10)}}
    for char in text:
        window.panel.press(keys[char])


# --- Axis reset (machine) ---------------------------------------------------------------------


def test_axis_reset_choices_in_the_manual_order():
    assert HOME_CHOICES == ("X", "Y", "Z", "XY")


def test_cursor_starts_on_xy_and_stops_at_the_ends():
    """Assumed: starts on XY; the cursor stops at the end of the list (« 4x Y-key », p.43)."""
    machine = _ready_machine()
    machine.press_home()
    assert machine.home_axes == "XY"
    machine.select_home_axes(1)
    assert machine.home_axes == "XY"  # already at the end of the list
    machine.select_home_axes(-1)
    assert machine.home_axes == "Z"
    for _ in range(5):
        machine.select_home_axes(-1)
    assert machine.home_axes == "X"
    for _ in range(4):
        machine.select_home_axes(1)
    assert machine.home_axes == "XY"


def test_x_axis_reset_keeps_y():
    machine = _ready_machine()
    machine.jog(30, 40)
    machine.press_home()
    machine.select_home_axes(-3)  # X
    machine.press_enter()
    assert machine.head == (0.0, 40)


def test_y_axis_reset_keeps_x():
    machine = _ready_machine()
    machine.jog(30, 40)
    machine.press_home()
    machine.select_home_axes(-2)  # Y
    machine.press_enter()
    assert machine.head == (30, 0.0)


def test_z_axis_reset_raises_the_bed_and_loses_focus():
    machine = _ready_machine()
    machine.jog_z(-20)
    machine.press_focus()
    machine.press_enter()
    machine.press_home()
    machine.select_home_axes(-1)  # Z
    machine.press_enter()
    assert machine.bed_z == BRM.area_z
    assert machine.focus_done is False


def test_x_only_refused_when_head_unknown():
    machine = Machine(BRM)
    machine.power_on()
    machine.press_home()
    machine.select_home_axes(-3)  # X
    with pytest.raises(TransitionError, match="XY Axis Reset"):
        machine.press_enter()
    assert machine.menu == "home"  # nothing changed


def test_select_without_menu_is_refused():
    with pytest.raises(TransitionError):
        _ready_machine().select_home_axes(1)


# --- Entry dialogs (logic) -------------------------------------------------------------------


def test_speed_entry_cl_digits_enter():
    state = PanelState(PANEL, _ready_machine())
    state.open_entry("speed")
    assert state.entry.text == f"{PANEL.manual_speed:g}"
    state.clear()
    for char in "123":
        state.type_char(char)
    assert state.lines()[0] == "Speed: 123_ mm/s"
    state.validate()
    assert state.manual_speed == 123
    assert not state.is_open


def test_power_entry_with_decimal_and_one_dot_only():
    state = PanelState(PANEL, _ready_machine())
    state.open_entry("max_power")
    state.clear()
    for char in "12.3.4":
        state.type_char(char)
    assert state.entry.text == "12.34"
    state.validate()
    assert state.manual_power_max == pytest.approx(12.34)


@pytest.mark.parametrize(
    ("kind", "text"), [("max_power", "150"), ("speed", "0"), ("min_power", "")]
)
def test_invalid_values_are_refused_and_the_dialog_stays(kind, text):
    state = PanelState(PANEL, _ready_machine())
    state.open_entry(kind)
    state.clear()
    for char in text:
        state.type_char(char)
    with pytest.raises(TransitionError):
        state.validate()
    assert state.is_open


def test_esc_cancels_without_change():
    state = PanelState(PANEL, _ready_machine())
    state.open_entry("min_power")
    state.clear()
    state.type_char("5")
    state.cancel()
    assert state.manual_power_min == PANEL.manual_power_min
    assert not state.is_open


def test_entry_refused_while_cutting():
    machine = _ready_machine()
    job = job_from_ruida(parse_scrambled((FIXTURES / "square_50mm.rd").read_bytes()).commands)
    machine.load_job(job)
    machine.start()
    with pytest.raises(TransitionError, match="seulement au repos"):
        PanelState(PANEL, machine).open_entry("speed")


# --- « Check » screen ------------------------------------------------------------------------


def test_check_screen_after_homing():
    """After homing, the head is at (0, 0) and the bed at the top: LmtX-, LmtY-, LmtZ+."""
    state = PanelState(PANEL, _ready_machine())
    state.open_diagnose()
    active = {name for name, on in state.check_inputs() if on}
    assert active == {"LmtX-", "LmtY-", "LmtZ+"}
    assert state.lines()[0] == "Check"


def test_check_shows_water_protection_and_lid():
    machine = _ready_machine()
    machine.set_peripheral("chiller", False)
    machine.set_peripheral("lid_closed", False)
    machine.jog(10, 10)
    state = PanelState(PANEL, machine)
    active = {name for name, on in state.check_inputs() if on}
    assert {"WP1", "Switch"} <= active
    assert "WP2" not in active


# --- On-screen panel -------------------------------------------------------------------------


def test_speed_key_on_the_panel(app):
    window = _window()
    window.panel.press("speed")
    assert "Speed:" in _screen(window)
    window.panel.press("cl")
    _type(window, "45")
    window.panel.press("enter")
    assert "Spd: 45 mm/s" in _screen(window)


def test_max_and_min_power_keys_on_the_panel(app):
    window = _window()
    window.panel.press("max_power")
    window.panel.press("cl")
    _type(window, "22.3")
    window.panel.press("enter")
    window.panel.press("min_power")
    window.panel.press("cl")
    _type(window, "12.3")
    window.panel.press("enter")
    assert "Pow: 22.3%/12.3%" in _screen(window)


def test_other_keys_are_refused_while_a_dialog_is_open(app):
    window = _window()
    window.panel.press("speed")
    message = window.panel.press("x_plus")
    assert "dialogue ouvert" in message
    assert window.machine.head == (0.0, 0.0)
    window.panel.press("esc")
    window.panel.press("x_plus")
    window.clock.advance(1.0)  # move at the Speed key speed
    assert window.machine.head == pytest.approx((PANEL.jog_step, 0.0))


def test_digits_without_dialog_are_refused(app):
    window = _window()
    assert "aucun champ" in window.panel.press("d5")


def test_diagnose_key_shows_check_and_esc_closes(app):
    window = _window()
    window.panel.press("diagnose")
    assert "LmtX-: ON" in _screen(window)
    window.panel.press("esc")
    assert "Check" not in _screen(window)


def test_home_menu_cursor_with_arrows_on_the_panel(app):
    window = _window()
    window.machine.jog(30, 40)
    window.panel.press("home")
    assert "> XY Axis Reset" in _screen(window)
    for key in ("x_minus", "y_minus", "x_minus"):  # X± and Y± move the cursor
        window.panel.press(key)
    assert "> X Axis Reset" in _screen(window)
    window.panel.press("enter")
    assert window.machine.head == (0.0, 40)


# --- Priorities and closing of dialogs --------------------------------------------------------


def test_stop_passes_and_closes_a_dialog_during_a_cut(app):
    """Stop must always go through, even with a dialog open."""
    window = _window()
    window.panel.press("start_pause")
    window.panel.press("diagnose")
    assert "Check" in _screen(window)
    assert window.panel.press("stop") == ""
    assert window.machine.state is S.READY
    assert "Check" not in _screen(window)


def test_start_from_the_toolbar_closes_the_entry_dialog(app):
    window = _window()
    window.panel.press("speed")
    window.run(window.machine.start)
    window.panel.refresh()
    assert "Speed:" not in _screen(window)
    assert window.panel.press("stop") == ""


def test_emergency_stop_closes_the_dialog_and_reset_enter_still_work(app):
    window = _window()
    window.panel.press("speed")
    window.machine.press_emergency_stop()
    window.machine.release_emergency_stop()
    window.machine.press_power_button()  # reset button no. 2 of the side panel
    window.panel.press("enter")
    assert window.machine.state is S.NOT_HOMED  # Enter cleared the message ([M p.35-43])
    assert window.panel.state.manual_speed == PANEL.manual_speed


def test_power_cut_closes_check(app):
    window = _window()
    window.panel.press("diagnose")
    window.machine.power_off()
    window.machine.power_on()
    window.panel.press("reset")
    assert window.machine.state is S.AWAIT_ENTER


def test_new_job_closes_the_entry_dialog(app):
    window = _window()
    window.panel.press("speed")
    job = job_from_ruida(parse_scrambled((FIXTURES / "text_brm.rd").read_bytes()).commands)
    window.show_job(job)
    assert not window.panel.state.is_open


def test_no_dialog_while_a_machine_menu_waits(app):
    window = _window()
    window.panel.press("home")
    assert "menu ouvert" in window.panel.press("speed")
    assert "menu ouvert" in window.panel.press("diagnose")


def test_min_power_above_max_power_is_refused():
    state = PanelState(PANEL, _ready_machine())
    state.open_entry("min_power")
    state.clear()
    for char in "80":
        state.type_char(char)
    with pytest.raises(TransitionError, match="Max Power"):
        state.validate()


def test_tiny_speed_is_refused_and_numbers_are_never_scientific():
    state = PanelState(PANEL, _ready_machine())
    state.open_entry("speed")
    state.clear()
    for char in "0.00001":
        state.type_char(char)
    with pytest.raises(TransitionError, match="refusé"):
        state.validate()
    state.manual_speed = 0.5
    state.cancel()
    state.open_entry("speed")
    assert state.entry.text == "0.5"


def test_dialog_titles_come_from_the_panel_file():
    assert PANEL.texts["speed"] == "Speed"
    assert list(PANEL.check_labels.values())[:2] == ["LmtX+", "LmtX-"]
