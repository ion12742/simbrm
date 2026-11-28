"""Tests of the « avant d'envoyer » (before sending) list."""

from dataclasses import replace

from helpers import BRM
from simbrm.checks.before_sending import NO_JOB, Status, before_sending
from simbrm.core.job import StartFrom
from simbrm.core.machine import Machine, MachineState
from simbrm.core.sheet import Sheet
from simbrm.missions.mission import sample_job


def _ready(job=None, profile=BRM) -> Machine:
    machine = Machine(profile)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    if job is not None:
        machine.load_job(job)
    return machine


def _status(machine: Machine) -> dict[str, Status]:
    return {item.card: item.status for item in before_sending(machine)}


def test_without_job_everything_is_to_do():
    items = before_sending(_ready())
    assert [i.card for i in items] == ["start_from", "power_min", "output", "frame", "autofocus"]
    assert all(i.status is Status.TODO for i in items)
    assert items[0].detail == NO_JOB


def test_received_job_is_checked():
    job = sample_job("square_50mm.rd")
    status = _status(_ready(job))
    assert status["start_from"] is Status.OK  # the sample is in Absolute Coords
    assert status["power_min"] is Status.CHECK  # Fab Lab value unknown (to be confirmed)
    assert status["output"] is Status.CHECK  # to compare with LightBurn
    assert status["frame"] is Status.TODO and status["autofocus"] is Status.TODO
    output = next(i for i in before_sending(_ready(job)) if i.card == "output")
    assert "calque 0 (#000000)" in output.detail


def test_start_from_other_than_absolute_is_to_correct():
    job = sample_job("square_50mm.rd")
    job.start_from = StartFrom.CURRENT_POSITION
    item = before_sending(_ready(job))[0]
    assert item.status is Status.TODO and "Current Position" in item.detail


def test_power_min_against_the_fab_lab_value():
    job = sample_job("square_50mm.rd")
    value = job.layer(0).power_min
    assert _status(_ready(job, replace(BRM, fab_lab_power_min=value)))["power_min"] is Status.OK
    other = _ready(job, replace(BRM, fab_lab_power_min=value + 5))
    assert _status(other)["power_min"] is Status.TODO


def test_frame_counts_only_after_the_last_load_and_to_the_end():
    job = sample_job("square_50mm.rd")
    machine = _ready(job)
    machine.place_sheet(Sheet("plywood_3_5", 3.5))
    machine.frame()
    machine.tick(0.2)
    machine.stop()
    assert _status(machine)["frame"] is Status.TODO  # Frame stopped
    machine.frame()
    while machine.state is MachineState.FRAMING:
        machine.tick(0.5)
    assert _status(machine)["frame"] is Status.OK
    machine.load_job(sample_job("square_50mm.rd"))  # new job received: to frame again
    assert _status(machine)["frame"] is Status.TODO


def test_window_shows_the_list_and_opens_the_card(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    panel = window.checklist
    assert all(line.startswith("✗") for line in panel.lines())
    window.show_job(sample_job("square_50mm.rd"))
    assert panel.lines()[0].startswith("✓ Start From = Absolute Coords")
    panel.item_list.itemDoubleClicked.emit(panel.item_list.item(4))
    assert window._cards_dialog.current_text().startswith("Focus")
    window.close()


# --- Colours, machine off, autofocus lost, reloads ----------------------------------------


def test_color_is_written_red_green_blue():
    from simbrm.checks.before_sending import color_text

    assert color_text(0x0000FF) == "#FF0000"  # red: least significant byte (ui/bed.py)
    job = sample_job("square_50mm.rd")
    job.layer(0).color = 0x0000FF
    output = next(i for i in before_sending(_ready(job)) if i.card == "output")
    assert "calque 0 (#FF0000)" in output.detail


def test_machine_off_is_never_ok():
    job = sample_job("square_50mm.rd")
    value = job.layer(0).power_min
    machine = _ready(job, replace(BRM, fab_lab_power_min=value + 5))
    machine.place_sheet(Sheet("plywood_3_5", 3.5))
    machine.jog(150, 150)
    machine.press_focus()
    machine.press_enter()
    assert _status(machine)["autofocus"] is Status.OK
    machine.power_off()
    status = _status(machine)
    assert status["autofocus"] is Status.TODO
    assert status["power_min"] is Status.TODO  # wrong value, even with the machine off


def test_autofocus_lost_when_the_bed_moves():
    machine = _ready(sample_job("square_50mm.rd"))
    machine.place_sheet(Sheet("plywood_3_5", 3.5))
    machine.jog(150, 150)
    machine.press_focus()
    machine.press_enter()
    assert _status(machine)["autofocus"] is Status.OK
    machine.jog_z(-5)
    assert _status(machine)["autofocus"] is Status.TODO


def test_frame_of_another_job_does_not_count_after_a_reload_from_memory():
    machine = _ready(sample_job("square_50mm.rd"))
    machine.load_job(sample_job("circle_30mm.rd"))
    machine.frame()
    while machine.state is MachineState.FRAMING:
        machine.tick(0.5)
    assert _status(machine)["frame"] is Status.OK
    machine.load_from_memory(1)  # the square, reloaded from memory
    assert _status(machine)["frame"] is Status.TODO


def test_gcode_job_is_to_check_in_lightburn():
    job = sample_job("square_50mm.rd")
    job.source = "gcode"
    status = _status(_ready(job))
    assert status["start_from"] is Status.CHECK
    assert status["power_min"] is Status.CHECK
    assert status["output"] is Status.CHECK


def test_no_student_text_has_an_internal_reference():
    """The texts shown to the student contain no internal reference."""
    import re

    internal = re.compile(r"\bpart(ie)? \d+\.\d+")
    machine = _ready(sample_job("square_50mm.rd"))
    assert not any(internal.search(i.detail) for i in before_sending(machine))


def test_guide_tab_stays_visible_at_start(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.show()
    app.processEvents()
    tabs = window.left_tabs  # left tabs (instead of docks)
    names = [tabs.tabText(i) for i in range(tabs.count())]
    assert names == ["Missions", "Formation", "Avant envoi"]  # short titles
    assert tabs.tabText(tabs.currentIndex()) == "Formation"
    window.close()
