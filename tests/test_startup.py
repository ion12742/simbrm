"""Tests of the Fab Lab start-up, the emergency stop and the peripherals."""


import pytest

from helpers import BRM, S
from helpers import machine_in as _machine_in
from helpers import square_job as _square_job
from simbrm.core.machine import WATER_ERROR, Machine, TransitionError


def _running():
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(_square_job())
    machine.start()
    machine.tick(machine.activity.plan.motions[0].duration + 0.5)  # cutting
    return machine


# --- Fab Lab start-up [FL] §4 ---------------------------------------------------------------


def test_brm_profile_lists_the_fab_lab_switches_in_order():
    keys = [key for key, _ in BRM.power_switches]
    assert keys == ["key_1", "key_3", "switch_4"]
    assert dict(BRM.power_switches)["switch_4"] == "interrupteur n° 4"


def test_fab_lab_start_up_sequence():
    """Emergency stop released, key 1, key 3, switch 4, reset button no. 2,
    then Reset and Enter for homing."""
    machine = Machine(BRM)
    for key in ("key_1", "key_3", "switch_4"):
        machine.set_switch(key, True)
    machine.press_power_button()
    assert machine.state is S.NOT_HOMED
    machine.press_reset()
    machine.press_enter()
    assert machine.state is S.READY


def test_power_button_names_the_missing_switches():
    machine = Machine(BRM)
    machine.set_switch("key_1", True)
    with pytest.raises(TransitionError, match="clé n° 3, interrupteur n° 4"):
        machine.press_power_button()
    assert machine.state is S.OFF


def test_power_button_refused_while_emergency_stop_is_pressed():
    machine = Machine(BRM)
    for key in ("key_1", "key_3", "switch_4"):
        machine.set_switch(key, True)
    machine.press_emergency_stop()
    with pytest.raises(TransitionError, match="arrêt d'urgence enclenché"):
        machine.press_power_button()
    machine.release_emergency_stop()
    machine.press_power_button()
    assert machine.state is S.NOT_HOMED


def test_switch_off_cuts_the_power():
    machine = _running()
    machine.set_switch("key_1", False)
    assert machine.state is S.OFF
    assert machine.laser_on is False


def test_unknown_switch_or_peripheral():
    machine = Machine(BRM)
    with pytest.raises(ValueError, match="interrupteur inconnu"):
        machine.set_switch("key_9", True)
    with pytest.raises(ValueError, match="périphérique inconnu"):
        machine.set_peripheral("laser_pointer", True)


# --- Emergency stop ([M p.35-43]) ----------------------------------------------------------------


def test_emergency_stop_sequence_of_the_manual():
    """Everything stops; release; Reset; Enter clears the message; HOME homes the machine
    again."""
    machine = _running()
    machine.press_emergency_stop()
    assert machine.state is S.ALARM
    assert machine.laser_on is False
    assert machine.activity is None
    assert machine.head is None
    with pytest.raises(TransitionError, match="déverrouiller"):
        machine.press_power_button()
    machine.release_emergency_stop()
    with pytest.raises(TransitionError, match="bouton reset n° 2"):
        machine.press_reset()  # the Ruida Reset key is not used here (assumed)
    machine.press_power_button()  # reset button no. 2 of the side panel (p.43)
    assert machine.state is S.AWAIT_ENTER
    machine.press_enter()
    assert machine.state is S.NOT_HOMED  # message cleared, not homed again yet
    assert machine.alarm_message == ""
    with pytest.raises(TransitionError, match="Reset puis Enter"):
        machine.jog(10, 0)
    machine.press_home()
    machine.press_enter()
    assert machine.state is S.READY
    assert machine.head == (0.0, 0.0)


def test_normal_alarm_still_homes_with_reset_then_enter():
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.jog(-5, 0)  # out of the work area: ordinary alarm
    machine.press_reset()
    machine.press_enter()
    assert machine.state is S.READY


def test_emergency_stop_when_off_only_latches():
    machine = Machine(BRM)
    machine.press_emergency_stop()
    assert machine.state is S.OFF
    assert machine.emergency_stop is True


# --- Chiller: "Water Error / Work Paused" ([M p.43]) -------------------------------------------


def test_chiller_off_during_a_cut_pauses_with_water_error():
    machine = _running()
    machine.set_peripheral("chiller", False)
    assert machine.state is S.PAUSED
    assert machine.laser_on is False
    assert machine.alert == WATER_ERROR  # code; screen text in the profile
    assert machine.profile.alert_text(WATER_ERROR) == "Water Error / Work Paused"
    elapsed = machine.activity.elapsed
    machine.tick(5.0)
    assert machine.activity.elapsed == elapsed  # nothing moves
    with pytest.raises(TransitionError, match="Water Error"):
        machine.start()
    machine.set_peripheral("chiller", True)
    machine.start()
    assert machine.state is S.RUNNING
    assert machine.alert == ""


def test_start_refused_with_chiller_off():
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(_square_job())
    machine.set_peripheral("chiller", False)
    with pytest.raises(TransitionError, match="refroidisseur éteint"):
        machine.start()
    assert machine.state is S.READY
    assert machine.alert == ""


def test_stop_clears_the_water_error():
    machine = _running()
    machine.set_peripheral("chiller", False)
    machine.stop()
    assert machine.state is S.READY
    assert machine.alert == ""


@pytest.mark.parametrize("key", ["extractor", "air"])
def test_other_peripherals_do_not_stop_the_cut(key):
    """Assumed: the extractor and the air block nothing. An open lid, however, pauses the
    cut (test_mission_alarms)."""
    machine = _running()
    machine.set_peripheral(key, False)
    assert machine.state is S.RUNNING
    assert machine.peripherals[key] is False


def test_peripherals_start_on_provisionally():
    machine = Machine(BRM)
    # All on, except the high extraction outlet: the low one (cutting) is open.
    assert [k for k, on in machine.peripherals.items() if not on] == ["extraction_high"]
    assert set(machine.peripherals) == {
        "chiller", "extractor", "air", "lid_closed", "extraction_high"
    }


# --- Emergency stop and chiller, edge cases ----------------------------------------------------


@pytest.mark.parametrize("state", list(S), ids=lambda s: s.name)
def test_emergency_stop_in_every_state(state):
    """Emergency stop in every state; release, reset no. 2, Enter, HOME, Enter."""
    machine = _machine_in(state)
    machine.press_emergency_stop()
    machine.release_emergency_stop()
    if state is S.OFF:
        # When off, the machine was not in alarm: power on, then normal homing.
        machine.power_on()
        machine.press_reset()
        machine.press_enter()
    else:
        machine.press_power_button()
        machine.press_enter()
        assert machine.state is S.NOT_HOMED
        machine.press_home()
        machine.press_enter()
    assert machine.state is S.READY
    assert machine.alarm_message == ""


def test_power_on_refused_while_emergency_stop_is_pressed():
    machine = Machine(BRM)
    machine.press_emergency_stop()
    with pytest.raises(TransitionError, match="arrêt d'urgence"):
        machine.power_on()
    assert machine.state is S.OFF


def test_power_on_turns_the_switches_on():
    machine = Machine(BRM)
    machine.power_on()
    assert all(machine.switches.values())


def test_water_error_is_cleared_when_the_job_ends_step_by_step():
    machine = _running()
    machine.set_peripheral("chiller", False)
    while machine.state is S.PAUSED:
        machine.step()
    assert machine.state is S.FINISHED
    assert machine.alert == ""


def test_emergency_stop_loses_bed_and_focus():
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.jog_z(-10)
    machine.press_focus()
    machine.press_enter()
    machine.press_emergency_stop()
    assert machine.bed_z is None
    assert machine.focus_done is False


def test_reset_key_after_emergency_then_button_still_only_clears():
    """Reset key refused after an emergency stop; button no. 2, then Enter, clears it."""
    machine = _running()
    machine.press_emergency_stop()
    machine.release_emergency_stop()
    with pytest.raises(TransitionError):
        machine.press_reset()
    machine.press_power_button()
    with pytest.raises(TransitionError):
        machine.press_reset()  # the message is not cleared yet: Enter first (p.43)
    machine.press_enter()
    assert machine.state is S.NOT_HOMED


def test_switch_off_while_emergency_stop_is_pressed():
    machine = _running()
    machine.press_emergency_stop()
    machine.set_switch("key_3", False)
    assert machine.state is S.OFF
    with pytest.raises(TransitionError, match="arrêt d'urgence"):
        machine.press_power_button()


@pytest.mark.parametrize("state", [S.FRAMING, S.PAUSED, S.READY], ids=lambda s: s.name)
def test_chiller_off_outside_a_cut_shows_nothing(state):
    """Assumed: only a running job pauses with "Water Error"."""
    machine = _machine_in(state)
    machine.set_peripheral("chiller", False)
    assert machine.state is state
    assert machine.alert == ""


def test_screen_shows_the_water_error():
    from simbrm.core.panel import load_panel
    from simbrm.ui.panel import screen_lines

    machine = _running()
    machine.set_peripheral("chiller", False)
    lines = screen_lines(load_panel("brm_pro_1300"), machine)
    assert "Water Error" in lines and "Work Paused" in lines  # two lines (p.43)
