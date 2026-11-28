"""Tests of the guided training: file, order of the steps, window."""

import pytest

from helpers import BRM
from simbrm.core.machine import Machine, MachineState
from simbrm.core.sheet import Sheet
from simbrm.missions.guide import GuideProgress, load_guide, machine_guide
from simbrm.missions.mission import MissionError, prepare, sample_job

GUIDE = machine_guide("brm_pro_1300")
SQUARE = "tests/fixtures/synthetic/square_50mm.rd"


def test_brm_guide_follows_the_fab_lab_procedure():
    ids = [step.id for step in GUIDE.steps]
    assert ids[:5] == ["emergency_stop", "key_1", "key_3", "switch_4", "power_on"]
    assert ids[-3:] == ["focus_enter", "frame", "start"]
    assert all(step.source for step in GUIDE.steps)


@pytest.mark.parametrize(
    ("done", "message"),
    [
        ("{fact: flying}", "fait « flying » inconnu"),
        ("{fact: switch}", "fait « switch » inconnu"),
        ("{action: fly}", "fly"),
        ("{action: jog, fact: powered}", "« done » doit contenir"),
    ],
)
def test_badly_written_guide_is_refused(tmp_path, done, message):
    path = tmp_path / "guide.yaml"
    path.write_text(
        f"title: t\nsource: s\nsteps:\n  - {{id: a, text: t, source: s, done: {done}}}\n",
        encoding="utf-8",
    )
    with pytest.raises(MissionError, match=message):
        load_guide(path)


def test_steps_are_done_in_order_only():
    """A key turned too early is a fact: it counts when its step comes; an action done too
    early (Z− before choosing the material) does not count."""
    machine = Machine(BRM)
    prepare(GUIDE.as_mission(), machine)
    progress = GuideProgress(GUIDE, machine)
    progress.restart()
    machine.set_switch("key_3", True)  # too early, but it is a state: kept
    assert not progress.update() and progress.current.id == "emergency_stop"
    machine.release_emergency_stop()
    machine.set_switch("key_1", True)
    progress.update()
    assert progress.current.id == "switch_4"  # key no. 3 already "on"
    machine.set_switch("switch_4", True)
    machine.press_power_button()
    progress.update()
    assert progress.current.id == "reference_reset"
    machine.press_reset()
    machine.press_enter()
    progress.update()
    assert progress.current.id == "job"
    machine.load_job(sample_job("square_50mm.rd"))
    progress.update()
    assert progress.current.id == "material"
    machine.jog_z(-5)  # Z− too early
    machine.place_sheet(Sheet("plywood_3_5", 3.5))
    progress.update()
    assert progress.current.id == "bed"  # the earlier Z− does not count


def test_stopped_frame_or_cut_does_not_count():
    machine = Machine(BRM)
    prepare(GUIDE.as_mission(), machine)
    progress = GuideProgress(GUIDE, machine)
    progress.restart()
    progress.done = [s.id for s in GUIDE.steps].index("frame")
    for step in (machine.release_emergency_stop, machine.power_on):
        step()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(sample_job("square_50mm.rd"))
    machine.frame()
    machine.tick(0.2)
    machine.stop()
    progress.update()
    assert progress.current.id == "frame"


def test_window_guides_every_gesture(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    guide = window.guide
    side = window.panel.side
    guide.start_button.click()
    assert window.machine.state is MachineState.OFF
    assert guide.lines()[0].startswith("▶")

    def highlighted() -> list:
        """Highlighted widgets; each one has the glow, and only they do."""
        from PySide6.QtWidgets import QGraphicsDropShadowEffect

        glowing = window._highlighted
        assert all(isinstance(w.graphicsEffect(), QGraphicsDropShadowEffect) for w in glowing)
        others = [*window.panel.buttons.values(), side.estop, side.reset2]
        assert all(w.graphicsEffect() is None for w in others if w not in glowing)
        return glowing

    assert highlighted() == [side.estop]
    side.estop.click()
    for switch in ("key_1", "key_3", "switch_4"):
        assert highlighted() == [side.switches[switch]]
        side.switches[switch].setChecked(True)
    assert highlighted() == [side.reset2]
    side.reset2.click()
    for key in ("reset", "enter"):
        assert highlighted() == [window.panel.buttons[key]]
        window.panel.press(key)
    assert guide.progress.current.id == "job" and highlighted() == []
    assert window.open_file(SQUARE).startswith("square_50mm.rd")
    assert highlighted() == [window.results.material_box]
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    assert highlighted() == [window.panel.buttons["z_minus"]]
    window.panel.press("z_minus")
    assert len(highlighted()) == 4  # the four arrows
    for _ in range(12):
        for key in ("x_plus", "y_plus"):
            window.panel.press(key)
            while window.machine.state is MachineState.JOGGING:
                window.clock.advance(0.5)
    buttons = window.panel.buttons
    for key, targets in (("focus", ["focus"]), ("enter", ["enter", "esc"]), ("frame", ["frame"])):
        assert highlighted() == [buttons[t] for t in targets]
        assert window.panel.press(key) == ""
    while window.machine.state is MachineState.FRAMING:
        window.clock.advance(0.5)
    assert highlighted() == [window.panel.buttons["start_pause"]]
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(0.5)
    assert guide.current_label.text().startswith("Formation terminée")
    assert highlighted() == []
    assert all(line.startswith("✓") for line in guide.lines())
    window.clock.advance(window.machine.extraction_left + 1)
    window.close()


def test_every_target_is_a_window_element(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    for step in GUIDE.steps:
        for target in step.targets:
            assert window._target_widget(target) is not None, (step.id, target)
    window.close()


def test_guide_started_during_a_mission_abandons_it(app):
    """The mission is not graded on guided gestures: abandoned, nothing in the log."""
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.missions.start_button.click()
    window.guide.start_button.click()
    assert window.missions.current is None
    assert not window.missions.finish_button.isEnabled()
    assert window.guide.active
    window.guide.start_button.click()  # restart: back to the first step
    assert window.guide.progress.done == 0 and window._highlighted == [window.panel.side.estop]
    window.close()


def test_mission_stops_the_guide(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.guide.start_button.click()
    assert window._highlighted
    window.missions.start_button.click()
    assert not window.guide.active and window._highlighted == []
    window.close()
