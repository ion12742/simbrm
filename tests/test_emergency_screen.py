"""Tests of the emergency stop and of the alarms on the screen, according to p.43."""


from helpers import BRM, FIXTURES, PANEL
from helpers import panel_screen as _screen
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.ui.main_window import MainWindow


def _window():
    window = MainWindow(BRM, PANEL)
    job = job_from_ruida(parse_scrambled((FIXTURES / "square_50mm.rd").read_bytes()).commands)
    window.show_job(job)
    for key in ("reset", "enter"):
        window.panel.press(key)
    return window


def test_emergency_stop_procedure_of_page_43(app):
    """Press, unlock, reset button no. 2, Enter clears the message, HOME, Enter."""
    window = _window()
    window.panel.press("start_pause")
    side = window.panel.side
    side.estop.click()  # pressed
    assert window.machine.state.name == "ALARM"
    assert "RDLaser" in _screen(window) and "Emergency stop" in _screen(window)
    assert "ENFONCÉ" in side.estop.text()
    side.reset2.click()  # refused while the button is pressed
    assert window.machine.state.name == "ALARM"
    side.estop.click()  # unlocked by a quarter turn
    assert window.machine.emergency_stop is False
    side.reset2.click()  # powers again; the message stays
    assert window.machine.state.name == "AWAIT_ENTER"
    assert "Emergency stop" in _screen(window)
    window.panel.press("enter")  # clears the message
    assert "Emergency stop" not in _screen(window)
    assert window.machine.state.name == "NOT_HOMED"
    window.panel.press("home")
    window.panel.press("enter")
    assert window.machine.state.name == "READY"
    assert window.machine.head == (0.0, 0.0)


def test_water_error_window_ok_and_resume(app):
    window = _window()
    window.panel.press("start_pause")
    window.clock.advance(1.0)
    window.machine.set_peripheral("chiller", False)
    window.panel.refresh()
    assert "RDLaser" in _screen(window)
    assert "Water Error\nWork Paused" in _screen(window)  # two lines (p.43)
    window.panel.press("enter")  # Ok: the window closes, the pause stays
    assert "RDLaser" not in _screen(window)
    assert window.machine.state.name == "PAUSED"
    window.machine.set_peripheral("chiller", True)
    window.panel.press("start_pause")
    assert window.machine.state.name == "RUNNING"


def test_switches_on_the_side_panel(app):
    """Key no. 1, key no. 3, switch no. 4 and reset button no. 2: Fab Lab power-on."""
    window = MainWindow(BRM, PANEL)
    window.machine.power_off()
    side = window.panel.side
    for box in side.switches.values():
        box.setChecked(False)
    side.reset2.click()
    assert window.machine.state.name == "OFF"  # switches on « off »: refused
    assert "mettre sur « on »" in window.statusBar().currentMessage()
    for box in side.switches.values():
        box.setChecked(True)
    side.reset2.click()
    assert window.machine.state.name == "NOT_HOMED"
    labels = [box.text() for box in side.switches.values()]
    assert labels == ["clé n° 1", "clé n° 3", "interrupteur n° 4"]


def test_out_of_area_alarm_in_english(app):
    window = _window()
    window.panel.press("x_minus")  # from (0, 0): out of area
    assert "Out of work area" in _screen(window)
    assert "déplacement hors" not in _screen(window)  # no French on the screen any more


def test_second_water_error_opens_the_window_again(app):
    """Ok, resume, new cut-off: the window comes back."""
    window = _window()
    window.panel.press("start_pause")
    window.clock.advance(1.0)
    window.machine.set_peripheral("chiller", False)
    window.panel.press("enter")  # Ok
    window.machine.set_peripheral("chiller", True)
    window.panel.press("start_pause")
    assert window.machine.state.name == "RUNNING"
    window.machine.set_peripheral("chiller", False)
    window.panel.refresh()
    assert "Water Error" in _screen(window)


def test_exit_closes_the_water_error_window(app):
    window = _window()
    window.panel.press("start_pause")
    window.clock.advance(1.0)
    window.machine.set_peripheral("chiller", False)
    window.panel.press("esc")  # Exit
    assert "RDLaser" not in _screen(window)
    assert window.machine.state.name == "PAUSED"


def test_esc_clears_the_emergency_message_like_enter(app):
    """Assumed: Exit (Esc) does the same as Ok on the emergency stop window."""
    window = _window()
    side = window.panel.side
    side.estop.click()
    side.estop.click()
    side.reset2.click()
    assert "Ok (Enter)" in _screen(window)
    window.panel.press("esc")
    assert window.machine.state.name == "NOT_HOMED"
    assert "Emergency stop" not in _screen(window)


def test_checker_after_reset_2_says_enter_then_home(app):
    from simbrm.checks.rules import run_checks

    window = _window()
    side = window.panel.side
    side.estop.click()
    side.estop.click()
    side.reset2.click()
    texts = " ".join(f.message for f in run_checks(window.machine))
    assert "Enter efface le message, puis HOME" in texts
    assert "déverrouiller" not in texts


def test_emergency_stop_with_the_machine_off_shows_nothing(app):
    window = MainWindow(BRM, PANEL)
    window.machine.power_off()
    window.panel.side.estop.click()
    window.panel.refresh()
    assert "RDLaser" not in _screen(window)


def test_side_panel_labels_come_from_the_profile(app):
    window = MainWindow(BRM, PANEL)
    assert window.panel.side.reset2.text() == BRM.power_button == "Reset n° 2"
    assert not window.panel.side.isHidden()
