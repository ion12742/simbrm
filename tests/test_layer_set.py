"""Tests of layer settings on the panel, "Layer set" window."""


import pytest

from helpers import BRM, PANEL
from helpers import panel_screen as _screen
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.encoder import write_rd
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.protocols.ruida.samples import circle_30mm, square_50mm, text_brm
from simbrm.ui.main_window import MainWindow


def _three_layers():
    data = write_rd(square_50mm() + circle_30mm() + text_brm())
    return job_from_ruida(parse_scrambled(data).commands, name="trois")


def _window():
    window = MainWindow(BRM, PANEL)
    window.show_job(_three_layers())
    for key in ("reset", "enter"):
        window.panel.press(key)
    return window


def _press(window, *keys):
    return [window.panel.press(key) for key in keys][-1]


def _type(window, text):
    keys = {".": "dot", **{str(n): f"d{n}" for n in range(10)}}
    for char in text:
        window.panel.press(keys[char])


def test_enter_selects_the_first_layer_and_z_changes_it(app):
    """§4.3.5: Enter selects the first layer, Z± another one; the bed does not move."""
    window = _window()
    z = window.machine.bed_z
    _press(window, "enter")
    assert window.panel.state.selected_layer == 0
    _press(window, "z_plus")
    assert window.panel.state.selected_layer == 1
    _press(window, "z_plus", "z_plus")
    assert window.panel.state.selected_layer == 2  # stops at the last one
    _press(window, "z_minus")
    assert window.panel.state.selected_layer == 1
    assert window.machine.bed_z == z
    assert "calque 1 choisi" in window.statusBar().currentMessage()  # help outside the screen
    assert "choisi" not in _screen(window)  # the machine screen stays in English


def test_cl_leaves_the_choice_then_z_moves_the_bed_again(app):
    window = _window()
    _press(window, "enter", "cl")
    assert window.panel.state.selected_layer is None
    z = window.machine.bed_z
    _press(window, "z_minus")
    assert window.machine.bed_z == z - PANEL.z_step


def test_layer_set_changes_speed_and_powers(app):
    window = _window()
    _press(window, "enter", "z_plus", "enter")  # layer 1, Layer set window
    assert "Layer set" in _screen(window)
    assert "  Layer: 1" in _screen(window)
    assert "> Speed: 20_ mm/s" in _screen(window)
    _press(window, "cl")
    _type(window, "35")
    _press(window, "z_plus", "cl")  # Max power
    _type(window, "80")
    _press(window, "z_plus", "cl")  # Min power
    _type(window, "15")
    assert _press(window, "enter") == ""  # Ok
    layer = window.machine.job.layer(1)
    assert (layer.speed, layer.power_max, layer.power_min) == (35, 80, 15)
    assert "Layer set" not in _screen(window)


def test_exit_cancels_layer_set(app):
    window = _window()
    _press(window, "enter", "enter", "cl")
    _type(window, "99")
    _press(window, "esc")
    assert window.machine.job.layer(0).speed == 20


@pytest.mark.parametrize(
    ("field_moves", "text", "message"),
    [(0, "0", "refusé"), (1, "150", "refusé"), (2, "90", "Max power")],
)
def test_invalid_layer_values_are_refused(app, field_moves, text, message):
    window = _window()
    _press(window, "enter", "enter")
    for _ in range(field_moves):
        _press(window, "z_plus")
    _press(window, "cl")
    _type(window, text)
    assert message in _press(window, "enter")
    assert window.panel.state.layer_edit is not None  # the window stays open


def test_other_keys_refused_but_stop_passes_in_layer_set(app):
    window = _window()
    _press(window, "enter", "enter")
    assert "Layer set" in _press(window, "x_plus")
    window.panel.press("start_pause")
    assert window.machine.state.name == "RUNNING"
    assert window.panel.state.layer_edit is None
    assert window.panel.state.selected_layer is None


def test_enter_still_homes_after_reset(app):
    """Enter keeps its homing role after Reset (no layer selection)."""
    window = _window()
    _press(window, "reset")
    _press(window, "enter")
    assert window.machine.state.name == "READY"
    assert window.panel.state.selected_layer is None


def test_selected_layer_is_highlighted_on_the_screen(app):
    window = _window()
    _press(window, "enter")
    window.panel.refresh()
    assert window.panel.screen._selected == 0


def test_a_new_job_drops_the_choice(app):
    window = _window()
    _press(window, "enter")
    window.show_job(_three_layers())
    window.panel.refresh()
    assert window.panel.state.selected_layer is None


def test_layer_set_shows_values_to_one_decimal(app):
    """A power read back from a .rd (60.001 %) is shown as 60, as on the screen."""
    window = _window()
    _press(window, "enter", "enter")
    assert "Max power: 60 %" in _screen(window)



# --- Edge cases ---------------------------------------------------------------------------------


def test_home_then_enter_homes_even_while_a_layer_is_chosen(app):
    """HOME drops the selection; Enter starts the homing."""
    window = _window()
    window.machine.jog(50, 50)
    _press(window, "enter", "home")
    assert window.panel.state.selected_layer is None
    _press(window, "enter")
    assert window.machine.head == (0.0, 0.0)
    assert window.panel.state.layer_edit is None


def test_focus_then_enter_while_a_layer_is_chosen(app):
    window = _window()
    _press(window, "z_minus", "enter", "focus", "enter")
    assert window.machine.focus_done is True


def test_speed_key_sets_the_chosen_layer(app):
    """p.32: Speed sets "the currently selected Layer"."""
    window = _window()
    _press(window, "enter", "z_plus", "speed", "cl")
    _type(window, "45")
    _press(window, "enter")
    assert window.machine.job.layer(1).speed == 45
    assert window.panel.state.manual_speed == PANEL.manual_speed


def test_unchanged_zero_min_power_from_a_file_is_kept(app):
    window = _window()
    window.machine.job.layer(0).power_min = 0
    _press(window, "enter", "enter", "enter")  # selection, Layer set, Ok without any change
    assert window.panel.state.layer_edit is None
    assert window.machine.job.layer(0).power_min == 0


def test_layer_change_reaches_the_plan_and_the_memory(app):
    from simbrm.core.motion import plan_job

    window = _window()
    before = plan_job(window.machine.job, BRM).total_time
    _press(window, "enter", "enter", "cl")
    _type(window, "40")
    _press(window, "enter")
    assert plan_job(window.machine.job, BRM).total_time < before
    assert window.machine.memory[0].layer(0).speed == 40  # same job in memory (assumed)


def test_new_settings_after_a_cut_mean_a_new_sheet(app):
    from simbrm.sim.material_model import load_materials

    window = MainWindow(BRM, PANEL, load_materials())
    window.show_job(_three_layers())
    for key in ("reset", "enter", "z_minus", "focus", "enter", "start_pause"):
        window.panel.press(key)
    window.clock.advance(1000.0)
    assert window.bed.trace_items
    _press(window, "enter", "enter", "cl")
    _type(window, "400")
    _press(window, "enter")
    window.refresh()
    assert not window.bed.trace_items  # the old result no longer matches the settings


def test_highlight_is_visible_on_the_screen(app):
    window = _window()
    _press(window, "enter")
    screen = window.panel.screen
    screen.resize(400, 300)
    window.panel.refresh()
    image = screen.grab().toImage()
    colors = {image.pixelColor(x, y).name() for x in range(258, 400) for y in range(150, 260)}
    assert "#ffe082" in colors  # line of the selected layer highlighted in yellow
