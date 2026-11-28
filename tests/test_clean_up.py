"""Tests of cleaning up: clearing the job from the bed and starting again from a fresh
sheet, both from the panel and from the software.
"""

from pathlib import Path

import pytest

from helpers import BRM
from simbrm.core.machine import Machine, MachineState, TransitionError
from simbrm.inputs.ruida_file import load_rd

SAMPLES = Path(__file__).parent / "fixtures" / "synthetic"


def _square():
    return load_rd(SAMPLES / "square_50mm.rd").job


def _window(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.confirm = lambda question: True  # no modal window when headless
    window.resize(1536, 912)
    window.show()
    app.processEvents()
    return window


def _cut(window, material="plywood_3_5"):
    """Homing, sheet, square loaded, autofocus, Start to the end."""
    for key in ("reset", "enter"):
        window.panel.press(key)
    while window.machine.state is not MachineState.READY:
        window.clock.advance(0.5)
    box = window.results.material_box
    box.setCurrentIndex(box.findData(material))
    window.set_sheet_geometry(60, 60, 300, 300)
    window.show_job(_square())
    window.machine.jog(120, 120)
    for key in ("z_minus", "focus", "enter", "start_pause"):
        assert window.panel.press(key) == "", key
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(1.0)
    window.refresh()
    window.clock.advance(window.machine.extraction_left + 1)


# --- Machine ------------------------------------------------------------------------------------


def _ready() -> Machine:
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    while machine.state is not MachineState.READY:
        machine.tick(0.5)
    return machine


def test_clear_job_keeps_power_and_homing():
    machine = _ready()
    machine.load_job(_square())
    machine.clear_job()
    assert machine.job is None and machine.state is MachineState.READY
    assert machine.head == (0.0, 0.0) and len(machine.memory) == 1  # memory kept


def test_clear_job_is_refused_while_moving():
    machine = _ready()
    machine.load_job(_square())
    machine.frame()
    with pytest.raises(TransitionError, match="Effacer le travail"):
        machine.clear_job()


def test_delete_from_memory_and_refusal_while_running():
    machine = _ready()
    first, second = _square(), _square()
    second.name = "autre"
    machine.load_job(first)
    machine.store(second)
    machine.press_focus()
    machine.press_enter()
    machine.start()
    with pytest.raises(TransitionError, match="en cours d'exécution"):
        machine.delete_from_memory(1)
    machine.delete_from_memory(2)  # another file: allowed
    assert machine.memory == [first]
    with pytest.raises(TransitionError, match="absent"):
        machine.delete_from_memory(5)


# --- Panel: File › CL › Enter -------------------------------------------------------------------


def test_panel_file_delete_with_confirmation(app):
    window = _window(app)
    window.show_job(_square())
    other = _square()
    other.name = "autre.rd"
    window.machine.store(other)
    assert len(window.machine.memory) == 2
    panel = window.panel
    assert panel.press("file") == ""
    assert panel.press("y_plus") == ""  # second file
    assert panel.press("cl") == ""  # « Delete »: confirmation asked
    lines = panel.state.menus.lines()
    assert lines[0] == "Delete" and "002 autre.rd" in lines[1]
    assert panel.press("esc") == ""  # Exit: nothing is deleted
    assert len(window.machine.memory) == 2
    assert panel.press("cl") == "" and panel.press("enter") == ""
    assert [job.name for job in window.machine.memory] == ["square_50mm.rd"]
    assert "supprimé de la mémoire" in panel.state.notice
    window.close()


def test_panel_delete_on_an_empty_memory_is_refused(app):
    window = _window(app)
    assert window.panel.press("file") == ""
    assert "mémoire est vide" in window.panel.press("cl")
    window.close()


# --- Window: menus --------------------------------------------------------------------------------


def test_menu_clear_job_empties_the_bed(app):
    window = _window(app)
    _cut(window)
    assert window.bed.job_items and window.bed.trace_items
    message = window.clear_bed_job()
    assert message.startswith("Travail effacé du plateau")
    assert window.machine.job is None and window.bed.job_items == []
    assert not any(window.bed.trace_items.values())
    assert window.machine.state is MachineState.READY  # powered on, homing kept
    assert window.windowTitle() == window._base_title
    results = [window.results.result_list.item(i).text()
               for i in range(window.results.result_list.count())]  # fmt: skip
    assert not any(line.startswith("calque") for line in results)  # no result any more
    window.close()


def test_menu_clear_job_asks_first(app):
    window = _window(app)
    window.show_job(_square())
    window.confirm = lambda question: False  # « Non » (No)
    assert window.clear_bed_job() == ""
    assert window.machine.job is not None
    window.close()


def test_menu_fresh_sheet_clears_traces_marks_and_energy(app):
    window = _window(app)
    _cut(window)
    machine = window.machine
    machine.fire_laser(10)
    window.clock.advance(1.0)
    assert machine.runs_on_sheet() and machine.marks
    sheet = machine.sheet
    message = window.fresh_sheet()
    assert message.startswith("Plaque neuve")
    assert machine.sheet == sheet  # same material, same size, same place
    assert machine.runs_on_sheet() == [] and machine.marks == []
    window.refresh()
    assert not any(window.bed.trace_items.values())
    window.close()


def test_menu_fresh_sheet_refused_without_material(app):
    window = _window(app)
    assert window.fresh_sheet().startswith("Choisir d'abord le matériau")
    window.close()


def test_menus_have_shortcuts(app):
    window = _window(app)
    assert window.actions_by_name["clear_job"].shortcut().toString()
    assert window.actions_by_name["fresh_sheet"].shortcut().toString()
    window.close()


def test_a_new_job_replaces_the_display_of_the_previous_one(app):
    """A job opened or received from LightBurn replaces the display of the previous one."""
    from simbrm.inputs.ruida_udp import ReceivedJob

    window = _window(app)
    _cut(window)
    old_items = list(window.bed.job_items)
    text = load_rd(SAMPLES / "text_brm.rd").job
    window.receive_job(ReceivedJob(text))  # like a send from LightBurn
    assert window.machine.job is text
    assert old_items and all(item.scene() is None for item in old_items)  # removed
    assert not any(window.bed.trace_items.values())  # old cut line erased
    text_items = list(window.bed.job_items)
    window.open_file(str(SAMPLES / "circle_30mm.rd"))  # like an opened file
    assert window.machine.job.layers[0].index == 1
    assert text_items and all(item.scene() is None for item in text_items)
    assert all(item.scene() is window.bed.scene() for item in window.bed.job_items)
    window.close()


# --- Counter, deletion of the loaded job, confirmation screen, refusals ---------------------


def test_clear_job_resets_count_and_stops_an_arrow_first():
    machine = _ready()
    machine.load_job(_square())
    machine.count = 3
    machine.jog(50, 0, 20)  # arrow moving
    machine.clear_job()
    assert machine.job is None and machine.count == 0
    assert machine.state is MachineState.READY


def test_deleting_the_loaded_job_at_rest_keeps_it_without_a_number():
    machine = _ready()
    machine.load_job(_square())
    assert machine.memory_number() == 1
    machine.delete_from_memory(1)
    assert machine.job is not None and machine.memory_number() is None


def test_confirm_screen_only_takes_enter_or_esc(app):
    window = _window(app)
    window.show_job(_square())
    panel = window.panel
    for key in ("file", "cl"):
        assert panel.press(key) == ""
    for key in ("y_plus", "z_plus", "cl"):
        assert panel.press(key) == "« Delete » : Enter (Ok) ou Esc (Exit)", key
    assert panel.state.menus.screen == "delete"
    window.close()


def test_delete_screen_closes_when_lightburn_starts_the_job(app):
    window = _window(app)
    for key in ("reset", "enter"):
        window.panel.press(key)
    while window.machine.state is not MachineState.READY:
        window.clock.advance(0.5)
    window.show_job(_square())
    for key in ("file", "cl"):
        window.panel.press(key)
    window.machine.press_focus()
    window.machine.press_enter()
    window.machine.start_from_lightburn()
    window.panel.state.sync()
    assert not window.panel.state.menus.is_open
    window.machine.stop()
    window.close()


def test_menu_commands_refused_during_a_frame_cost_no_mission_point(app):
    window = _window(app)
    for key in ("reset", "enter"):
        window.panel.press(key)
    while window.machine.state is not MachineState.READY:
        window.clock.advance(0.5)
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    window.show_job(_square())
    window.machine.frame()
    before = list(window.machine.actions)
    assert window.clear_bed_job().startswith("Effacer le travail : pas maintenant")
    assert window.fresh_sheet().startswith("Plaque : pas de nouvelle plaque")
    assert window.machine.actions == before  # nothing in the machine log
    window.close()
