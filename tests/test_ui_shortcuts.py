"""Tests of the PC keyboard shortcuts and of the panel tooltips."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from helpers import BRM, PANEL
from simbrm.core.panel import panel_from_dict
from simbrm.core.profile import MACHINES_DIR, ProfileError, read_yaml
from simbrm.ui.main_window import MainWindow
from simbrm.ui.panel import key_tooltip


def _shown(app):
    window = MainWindow(BRM, PANEL)
    window.show()
    window.activateWindow()
    app.processEvents()
    return window


def test_every_key_has_a_role_and_a_unique_shortcut():
    shortcuts = [key.shortcut for key in PANEL.keys]
    assert all(key.role for key in PANEL.keys)
    assert all(shortcuts)
    assert len(set(shortcuts)) == len(shortcuts)


def test_arrows_follow_the_cross_of_the_panel():
    # The keyboard arrows follow the triangles (assumed).
    assert PANEL.key("y_plus").shortcut == "Down"
    assert PANEL.key("y_minus").shortcut == "Up"
    assert PANEL.key("x_minus").shortcut == "Right"  # X towards the left
    assert PANEL.key("x_plus").shortcut == "Left"


def test_tooltip_gives_role_shortcut_and_source():
    tip = key_tooltip(PANEL.key("reset"))
    assert tip.startswith("Reset : remet le système à zéro")
    assert "Clavier : F8" in tip
    assert "Source : [M p.32-33]" in tip
    assert "Non simulé" not in key_tooltip(PANEL.key("laser"))  # wired


def test_duplicate_shortcut_is_refused():
    raw = read_yaml(MACHINES_DIR / "brm_pro_1300" / "panel.yaml", "panneau")
    raw["keys"][1]["shortcut"] = raw["keys"][0]["shortcut"]
    with pytest.raises(ProfileError, match="donné deux fois"):
        panel_from_dict(raw, "panel.yaml")


@pytest.mark.parametrize(
    ("qt_key", "check"),
    [
        (Qt.Key.Key_F8, lambda w: w.machine.state.name == "AWAIT_ENTER"),
        (Qt.Key.Key_H, lambda w: w.machine.menu == "home"),
        (Qt.Key.Key_D, lambda w: w.panel.state.diagnose),
    ],
)
def test_pc_keys_press_panel_keys(app, qt_key, check):
    window = _shown(app)
    QTest.keyClick(window, qt_key)
    app.processEvents()
    assert check(window)
    window.close()


def test_keyboard_homing_then_arrows(app):
    """Keyboard only: F8 (Reset), Return (Enter), then left arrow = X+ (the head leaves the
    machine zero, on the right)."""
    window = _shown(app)
    QTest.keyClick(window, Qt.Key.Key_F8)
    QTest.keyClick(window, Qt.Key.Key_Return)
    QTest.keyClick(window, Qt.Key.Key_Left)
    app.processEvents()
    window.clock.advance(1.0)  # move at the speed of the Speed key
    assert window.machine.head == pytest.approx((PANEL.jog_step, 0.0))
    window.close()


def test_digits_go_to_the_open_dialog(app):
    window = _shown(app)
    for key in (Qt.Key.Key_F8, Qt.Key.Key_Return, Qt.Key.Key_S, Qt.Key.Key_Backspace,
                Qt.Key.Key_4, Qt.Key.Key_2, Qt.Key.Key_Return):
        QTest.keyClick(window, key)
    app.processEvents()
    assert window.panel.state.manual_speed == 42
    window.close()


# --- Keypad Enter, auto-repeat, focus and dialogs -----------------------------------------------


def test_keypad_enter_also_validates(app):
    window = _shown(app)
    QTest.keyClick(window, Qt.Key.Key_F8)
    QTest.keyClick(window, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
    app.processEvents()
    assert window.machine.state.name == "READY"
    window.close()


def test_only_moves_repeat_when_held(app):
    window = _shown(app)
    shortcuts = window.panel.shortcuts
    assert all(s.autoRepeat() for s in shortcuts["x_plus"] + shortcuts["z_minus"])
    assert not any(s.autoRepeat() for s in shortcuts["start_pause"] + shortcuts["reset"])
    window.close()


def test_material_list_keeps_its_keys(app):
    """When the material list has the focus, the panel shortcuts are suspended."""
    from simbrm.sim.material_model import load_materials

    window = MainWindow(BRM, PANEL, load_materials())
    window.show()
    window.panel.press("reset")
    window.panel.press("enter")
    box = window.results.material_box
    box.setFocus()
    app.processEvents()
    assert not window.panel.shortcuts["x_plus"][0].isEnabled()
    QTest.keyClick(box, Qt.Key.Key_Down)
    app.processEvents()
    assert window.machine.head == (0.0, 0.0)  # the head did not move
    assert box.currentIndex() == 1  # the list received the arrow
    window.bed.setFocus()
    app.processEvents()
    assert window.panel.shortcuts["x_plus"][0].isEnabled()
    window.close()


def test_escape_key_closes_a_dialog(app):
    window = _shown(app)
    QTest.keyClick(window, Qt.Key.Key_F8)
    QTest.keyClick(window, Qt.Key.Key_Return)
    QTest.keyClick(window, Qt.Key.Key_S)
    assert window.panel.state.entry is not None
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert window.panel.state.entry is None
    window.close()


def test_every_shortcut_is_a_real_key_and_unique_in_the_window(app):


    window = MainWindow(BRM, PANEL)
    sequences = [s.key().toString() for group in window.panel.shortcuts.values() for s in group]
    assert all(sequences)  # no typo (otherwise empty sequence)
    for action in window.actions_by_name.values():
        if not action.shortcut().isEmpty():
            sequences.append(action.shortcut().toString())
    assert len(sequences) == len(set(sequences))



def test_tooltip_uses_french_key_names():
    tip = key_tooltip(PANEL.key("enter"))
    assert "Clavier : Entrée ou Entrée du pavé" in tip
    assert "Maj+P" in key_tooltip(PANEL.key("min_power"))
    assert "lance ou met en pause" in key_tooltip(PANEL.key("start_pause"))


def test_shortcuts_work_right_after_opening(app):
    """At opening, the focus is on the bed, not on the material list."""
    from simbrm.sim.material_model import load_materials

    window = MainWindow(BRM, PANEL, load_materials())
    window.show()
    app.processEvents()
    assert window.panel.shortcuts["reset"][0].isEnabled()
    window.close()
