"""Tests of the panel layout according to the picture of the manual p.32."""

import pytest

from helpers import BRM, PANEL
from simbrm.core.panel import SHAPES
from simbrm.ui.keys import KeyButton
from simbrm.ui.main_window import MainWindow


def _place(key_id):
    key = PANEL.key(key_id)
    return key.row, key.col


def test_screen_is_top_left():
    assert PANEL.screen_place == (0, 0, 4, 6)


def test_keypad_on_the_right_of_the_screen():
    """[M p.32]: 1 2 3 / 4 5 6 / 7 8 9 / 0 . CL, right of the screen, round keys."""
    rows = [["d1", "d2", "d3"], ["d4", "d5", "d6"], ["d7", "d8", "d9"], ["d0", "dot", "cl"]]
    for row, ids in enumerate(rows):
        for col, key_id in enumerate(ids):
            assert _place(key_id) == (row, 6 + col)
            assert PANEL.key(key_id).shape == "circle"


def test_two_rows_under_the_screen():
    first = ["reset", "origin", "diagnose", "frame", "menu", "stop"]
    second = ["laser", "speed", "min_power", "max_power", "file", "start_pause"]
    for row, ids in ((4, first), (5, second)):
        assert [_place(key_id) for key_id in ids] == [(row, col) for col in range(6)]


def test_movement_block_bottom_right():
    """Z+ Y+ Enter / X− HOME X+ / Z− Y− Esc, places of the manual [M p.32]; the triangle shows
    where the head goes (assumed): X+ goes left, Y+ towards the bottom of the screen
    (machine zero at the back right); the triangles point towards HOME."""
    block = [["z_plus", "y_plus", "enter"], ["x_minus", "home", "x_plus"],
             ["z_minus", "y_minus", "esc"]]  # fmt: skip
    for row, ids in enumerate(block, start=4):
        assert [_place(key_id) for key_id in ids] == [(row, 6), (row, 7), (row, 8)]
    shapes = {k: PANEL.key(k).shape for k in ("y_plus", "y_minus", "x_minus", "x_plus")}
    assert shapes == {
        "y_plus": "triangle_down", "y_minus": "triangle_up",
        "x_minus": "triangle_right", "x_plus": "triangle_left",
    }  # fmt: skip


def test_colors_of_the_manual():
    """Photo of the panel, BRM manual p.13: green keys, red Reset and Stop, orange arrow
    cross, green keypad; yellow HOME [M p.32]."""
    assert PANEL.key("reset").fill == PANEL.key("stop").fill == "#c62828"  # red
    arrows = {PANEL.key(k).fill for k in ("x_plus", "x_minus", "y_plus", "y_minus")}
    assert arrows == {"#fb8c00"}  # orange
    others = {k.fill for k in PANEL.keys if k.id not in
              {"reset", "stop", "x_plus", "x_minus", "y_plus", "y_minus", "home"}}  # fmt: skip
    assert others == {"#2e7d32"}  # green, keypad included
    home = PANEL.key("home")
    assert (home.shape, home.fill) == ("circle", "#fbc02d")  # yellow circle


def test_focus_is_apart_and_marked():
    row, _ = _place("focus")
    assert row > 6
    assert "à confirmer" in PANEL.key("focus").source


def test_every_shape_is_drawable(app):
    """Every shape paints without error (offscreen)."""
    from dataclasses import replace

    for shape in SHAPES:
        button = KeyButton(replace(PANEL.key("reset"), shape=shape))
        button.resize(60, 40)
        assert not button.grab().isNull()


def _shown(app):
    window = MainWindow(BRM, PANEL)
    window.resize(1500, 950)
    window.show()
    window.panel.press("reset")
    window.panel.press("enter")
    app.processEvents()
    return window


def _box(window, widget):
    """Rectangle of the widget in the panel coordinates."""
    top_left = widget.mapTo(window.panel, widget.rect().topLeft())
    return top_left.x(), top_left.y(), widget.width(), widget.height()


def test_groups_sit_where_the_manual_puts_them(app):
    """p.32: keypad right of the screen, two rows under the screen, movement block right of
    the two rows."""
    window = _shown(app)
    screen = _box(window, window.panel.screen)
    one = _box(window, window.panel.buttons["d1"])
    reset = _box(window, window.panel.buttons["reset"])
    home = _box(window, window.panel.buttons["home"])
    assert one[0] > screen[0] + screen[2]  # keypad right of the screen
    assert reset[1] > screen[1] + screen[3]  # rows under the screen
    assert home[0] > reset[0] + reset[2]  # movement block right of the rows
    window.close()


@pytest.mark.parametrize("keys", [("home",), ("diagnose",), ("menu",), ("speed",)])
def test_long_menus_fit_in_the_screen(app, keys):
    """The screen must not be limited by the height of the keys."""
    window = _shown(app)
    for key in keys:
        window.panel.press(key)
    app.processEvents()
    screen = window.panel.screen
    assert screen.height() >= screen.sizeHint().height()
    window.close()


def test_focus_is_visible(app):
    window = _shown(app)
    button = window.panel.buttons["frame"]
    before = button.grab().toImage()
    button.setFocus()
    app.processEvents()
    assert button.hasFocus()
    assert button.grab().toImage() != before
    window.close()


def test_click_counts_only_inside_the_shape(app):
    from PySide6.QtCore import QPoint

    button = KeyButton(PANEL.key("y_minus"))  # triangle pointing up
    button.resize(40, 40)
    assert not button.hitButton(QPoint(3, 3))  # empty corner of the triangle
    assert button.hitButton(QPoint(20, 30))  # inside the triangle


def test_tab_order_follows_the_screen_order(app):
    window = _shown(app)
    order = list(window.panel.buttons)
    assert order.index("reset") < order.index("origin") < order.index("laser")
    window.close()


@pytest.mark.parametrize(("key_id", "effect"), [
    ("home", lambda w: w.machine.menu == "home"),
    ("diagnose", lambda w: w.panel.state.diagnose),
    # arrow: move at the speed of the Speed key, started
    ("y_plus", lambda w: w.machine.state.name == "JOGGING"),
])  # fmt: skip
def test_drawn_keys_still_click(app, key_id, effect):
    window = _shown(app)
    window.panel.buttons[key_id].click()
    assert effect(window)
    window.close()
