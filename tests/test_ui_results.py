"""Tests of the result on the sheet and of the on-screen alerts."""


from helpers import BRM, FIXTURES, MATERIALS, PANEL
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.sim.material_model import Outcome
from simbrm.ui.main_window import MainWindow
from simbrm.ui.results import OUTCOME_COLORS, layer_results


def _job(name="square_50mm.rd"):
    commands = parse_scrambled((FIXTURES / name).read_bytes()).commands
    return job_from_ruida(commands, name=name)


def _window(job=None, focus=True):
    """Window, job loaded, machine homed; autofocus done if ``focus``."""
    window = MainWindow(BRM, PANEL, MATERIALS)
    window.show_job(job or _job())
    keys = ("reset", "enter", "z_minus", "focus", "enter") if focus else ("reset", "enter")
    for key in keys:
        window.panel.press(key)
    return window


def _choose(window, material_id):
    box = window.results.material_box
    box.setCurrentIndex(box.findData(material_id))


def _cut(window):
    window.panel.press("start_pause")
    window.clock.advance(1000.0)


def _items(widget):
    return [widget.item(i).text() for i in range(widget.count())]


def test_no_material_asks_to_choose_one(app):
    window = _window()
    assert window.results.material is None
    assert _items(window.results.result_list) == ["Choisir un matériau avant de couper."]


def test_result_appears_only_once_the_layer_is_cut(app):
    """Provisional: the answer cannot be read before cutting."""
    window = _window()
    _choose(window, "plywood_3_5")
    assert window.results.results() == {}
    assert _items(window.results.result_list) == ["Le résultat apparaît quand un calque est coupé."]
    _cut(window)
    assert window.results.results() == {0: Outcome.THROUGH}
    assert _items(window.results.result_list) == ["calque 0 : 20 mm/s, 60 % → traversé"]


def test_fast_layer_does_not_cut_through(app):
    job = _job()
    job.layer(0).speed = 60
    job.layer(0).power_max = 85
    window = _window(job)
    _choose(window, "plywood_3_5")
    _cut(window)
    assert window.results.results() == {0: Outcome.NOT_THROUGH}


def test_without_autofocus_nothing_cuts_through(app):
    """Assumed: without autofocus, the beam is blurred (consistent with the blocking alert)."""
    window = _window(focus=False)
    _choose(window, "plywood_3_5")
    _cut(window)
    assert window.results.results() == {0: Outcome.NOT_THROUGH}
    assert "Autofocus non fait" in _items(window.results.result_list)[-1]


def test_trace_takes_the_result_color_and_a_new_material_is_a_new_sheet(app):
    window = _window()
    _choose(window, "plywood_3_5")
    _cut(window)
    assert window.bed.trace_items[0][0].pen().color() == OUTCOME_COLORS[Outcome.THROUGH]
    _choose(window, "mdf_3")  # another sheet: the cut trace is not on it
    assert not window.bed.trace_items
    assert window.results.results() == {}


def test_partial_segment_has_the_result_color_during_the_cut(app):
    window = _window()
    _choose(window, "plywood_3_5")
    window.panel.press("start_pause")
    window.clock.advance(window.machine.activity.plan.motions[0].duration + 0.5)
    assert window.bed.partial_item.isVisible()
    window.refresh()
    assert window.bed.partial_item.pen().color() == OUTCOME_COLORS[Outcome.THROUGH]


def test_material_list_is_locked_while_cutting(app):
    window = _window()
    _choose(window, "plywood_3_5")
    window.panel.press("start_pause")
    window.clock.advance(0.1)
    assert not window.results.material_box.isEnabled()
    window.panel.press("stop")
    assert window.results.material_box.isEnabled()


def test_alerts_are_listed_most_serious_first(app):
    job = _job()
    job.layer(0).speed = 80
    window = _window(job, focus=False)
    alerts = _items(window.results.alert_list)
    assert alerts[0].startswith("[bloquante] l'autofocus")
    assert alerts[-1].startswith("[attention] calque 0 : vitesse 80 mm/s")
    tip = window.results.alert_list.item(0).toolTip()
    assert "Focus et Enter" in tip and "Source :" in tip


def test_alerts_follow_the_machine_without_forcing(app):
    """Extractor off, emergency stop: the alerts follow at the normal refresh."""
    window = _window()
    assert _items(window.results.alert_list) == ["Aucune alerte."]
    window.run(lambda: window.machine.set_peripheral("extractor", False))
    assert any("extracteur" in a for a in _items(window.results.alert_list))
    window.run(window.machine.press_emergency_stop)
    window.run(window.machine.release_emergency_stop)
    alerts = _items(window.results.alert_list)
    assert any("bouton reset n° 2" in a for a in alerts)  # not "Reset puis Enter"


def test_results_are_not_recomputed_every_frame(app):
    window = _window()
    calls = []
    window.results.refresh = lambda: calls.append(1)
    window.panel.press("start_pause")
    window.clock.advance(window.machine.activity.plan.motions[0].duration + 0.5)
    before = len(calls)
    for _ in range(20):
        window.clock.advance(0.02)  # same segment: nothing to recompute
    assert len(calls) == before


def test_gcode_without_feed_says_speed_unknown(app):
    from simbrm.inputs.gcode import job_from_gcode

    window = _window(job_from_gcode("G0 X100 Y100\nM3 S600\nG1 X150\nM5\n"))
    _choose(window, "plywood_3_5")
    window.results.cut_layers = {0}
    window.results.refresh()
    assert "vitesse inconnue (F absent)" in _items(window.results.result_list)[-1]


def test_layer_results_skip_travel_only_layers():
    from simbrm.core.job import Job, Segment
    from simbrm.core.machine import Machine

    machine = Machine(BRM)
    machine.power_on()
    job = Job()
    job.add_segment(0, Segment(0, 0, 10, 0, laser_on=False))
    machine.load_job(job)
    assert layer_results(machine, MATERIALS["plywood_3_5"]) == {}


def test_window_without_materials_has_no_results_panel(app):
    assert MainWindow(BRM).results is None


def test_new_material_after_a_cut_stays_a_new_sheet(app):
    """The old trace does not come back at the next refresh."""
    window = _window()
    _choose(window, "plywood_3_5")
    _cut(window)
    _choose(window, "mdf_3")
    window.refresh()
    window.refresh()
    assert not window.bed.trace_items
