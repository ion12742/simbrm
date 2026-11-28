"""Tests of the magnetic lid (BRM manual p.14) and the side panel (p.15)."""

from helpers import BRM
from simbrm.core.machine import LID_OPEN, Machine, MachineState


def _ready() -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    while machine.state is not MachineState.READY:
        machine.tick(0.5)
    return machine


def test_opening_the_lid_stops_a_frame_and_the_arrows():
    machine = _ready()
    machine.jog(300, 0, 50)  # move with the arrows, at 50 mm/s
    assert machine.state is MachineState.JOGGING
    machine.set_peripheral("lid_closed", False)
    assert machine.state is MachineState.READY and machine.alert == LID_OPEN
    machine.set_peripheral("lid_closed", True)
    machine.frame_from_lightburn([(100.0, 100.0, 100.0), (200.0, 100.0, 100.0)])
    machine.tick(0.2)
    machine.set_peripheral("lid_closed", False)
    assert machine.state is MachineState.READY and machine.activity is None


def test_a_paused_cut_stays_paused_when_the_lid_opens():
    """The pause is kept with the lid open; Start/Pause resumes once the lid is closed
    (provisional, assumed)."""
    from simbrm.core.machine import StartFrom
    from simbrm.inputs.ruida_file import load_rd

    machine = _ready()
    job = load_rd("tests/fixtures/synthetic/square_50mm.rd").job
    job.start_from = StartFrom.ABSOLUTE
    machine.load_job(job)
    machine.press_focus()
    machine.press_enter()
    machine.start()
    machine.tick(0.5)
    machine.start()  # pause
    machine.set_peripheral("lid_closed", False)
    assert machine.state is MachineState.PAUSED and machine.alert != LID_OPEN
    import pytest

    from simbrm.core.machine import TransitionError

    with pytest.raises(TransitionError, match="capot"):
        machine.start()  # resume refused with the lid open
    machine.set_peripheral("lid_closed", True)
    machine.start()
    assert machine.state is MachineState.RUNNING


def test_side_panel_shows_the_real_elements_and_the_ammeter(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    side = window.panel.side
    assert "p.15" in side.title()
    texts = side.toolTip()
    for element in ("clé n° 1 = interrupteur général", "clé n° 3 = Laser Power",
                    "interrupteur n° 4 = Auxiliary ON", "Axis U / Axis Y", "Auto/Manual",
                    "Udisk", "à confirmer"):  # fmt: skip
        assert element in texts
    assert "Ampèremètre 1 : au repos" in side.ammeters.text()
    window.machine.laser_on = True
    side.refresh()
    assert "aiguille levée" in side.ammeters.text()
    window.close()


# --- Lid alert, extraction and key colours ----------------------------------------------------


def _cutting_window():
    from simbrm.__main__ import build_window
    from simbrm.inputs.ruida_file import load_rd

    window = build_window(None)
    for key in ("reset", "enter"):
        window.panel.press(key)
    while window.machine.state is not MachineState.READY:
        window.clock.advance(0.5)
    window.load(load_rd("tests/fixtures/synthetic/square_50mm.rd").job, "carré")
    for key in ("focus", "enter", "start_pause"):
        assert window.panel.press(key) == "", key
    window.clock.advance(0.5)
    return window


def test_lid_alert_does_not_survive_the_next_start(app):
    """Lid opened (hard stop), closed again, Start: no more "Lid Open" window, and Esc
    stops the cut instead of closing a stale window."""
    window = _cutting_window()
    machine = window.machine
    machine.set_peripheral("lid_closed", False)
    assert window.panel.state.alarm_window()  # "Lid Open" shown
    machine.set_peripheral("lid_closed", True)
    assert window.panel.press("start_pause") == ""
    assert machine.state is MachineState.RUNNING and machine.alert == ""
    assert window.panel.state.alarm_window() == []
    window.panel.press("esc")
    assert machine.state is MachineState.READY
    window.clock.advance(machine.extraction_left + 1)
    window.close()


def test_lid_stop_starts_the_extraction_and_the_checker_says_so(app):
    from simbrm.checks.rules import run_checks

    window = _cutting_window()
    machine = window.machine
    machine.set_peripheral("lid_closed", False)
    assert machine.extraction_left > 0
    messages = [f.message for f in run_checks(machine)]
    assert any("capot ouvert" in m for m in messages), messages
    window.clock.advance(machine.extraction_left + 1)
    window.close()


def test_guide_highlight_stands_out_on_every_key_colour():
    """The guide highlight stands out from every key colour."""
    from PySide6.QtGui import QColor

    from simbrm.core.panel import load_panel
    from simbrm.ui.guide import HIGHLIGHT_COLOR
    from simbrm.ui.keys import DEFAULT_FILL

    for key in load_panel("brm_pro_1300").keys:
        fill = QColor(key.fill) if key.fill else DEFAULT_FILL
        distance = sum(
            (a - b) ** 2
            for a, b in zip(HIGHLIGHT_COLOR.getRgb()[:3], fill.getRgb()[:3], strict=True)
        ) ** 0.5
        assert distance > 150, (key.id, fill.name())


def test_disabled_key_text_follows_its_lightened_fill():
    from simbrm.core.panel import load_panel
    from simbrm.ui.keys import key_text_color
    from simbrm.ui.theme import contrast_ratio

    for key in load_panel("brm_pro_1300").keys:
        from PySide6.QtGui import QColor

        fill = QColor(key.fill).lighter(115)
        assert contrast_ratio(key_text_color(fill), fill) >= 3.0, key.id  # disabled
