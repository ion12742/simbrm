"""Tests of the parameter cards."""

import pytest

from helpers import PANEL
from simbrm.help.cards import CardError, card_for_key, load_cards, machine_cards

CARDS = machine_cards("brm_pro_1300")


def test_brm_cards_cover_the_fab_lab_settings():
    """The settings quoted by the fab lab training guide (§4) each have their card."""
    ids = {f.id for f in CARDS}
    assert {"speed", "power_max", "power_min", "passes", "mode", "output", "air",
            "start_from", "frame", "preview", "autofocus"} <= ids  # fmt: skip
    power_min = next(f for f in CARDS if f.id == "power_min")
    assert "ne pas la changer" in power_min.effect


def test_every_card_has_a_source_and_every_lightburn_place_says_where_it_comes_from():
    for card in CARDS:
        assert card.source
        assert "Supposé" in card.lightburn or "[" in card.lightburn, card.id


def test_panel_keys_lead_to_existing_keys_or_screen_fields():
    from simbrm.ui.screen import FIELDS

    targets = {key.id for key in PANEL.keys} | {f"screen_{f.lower()}" for f in FIELDS}
    for card in CARDS:
        assert set(card.keys) <= targets, card.id
    assert card_for_key(CARDS, "max_power").id == "power_max"
    assert card_for_key(CARDS, "d5") is None


def test_card_text_shows_every_part():
    text = next(f for f in CARDS if f.id == "speed").text()
    for part in ("Speed — Vitesse", "Dans LightBurn :", "Effet :", "Source :"):
        assert part in text


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("cards: []", "liste non vide"),
        ("cards:\n  - {id: a, english: A, french: a, lightburn: x, effect: e}", "source"),
        (
            "cards:\n  - {id: a, english: A, french: a, lightburn: x, effect: e, source: s, x: 1}",
            "inconnue",
        ),  # fmt: skip
        (
            "cards:\n"
            "  - {id: a, english: A, french: a, lightburn: x, effect: e, source: s, keys: [k]}\n"
            "  - {id: b, english: B, french: b, lightburn: x, effect: e, source: s, keys: [k]}",
            "deux fiches",
        ),
    ],
)
def test_badly_written_cards_are_refused(tmp_path, body, message):
    path = tmp_path / "cards.yaml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(CardError, match=message):
        load_cards(path)


def test_machine_without_cards(app, tmp_path, monkeypatch):
    from simbrm.core.profile import load_machine
    from simbrm.help import cards as module
    from simbrm.ui.main_window import MainWindow

    monkeypatch.setattr(module, "MACHINES_DIR", tmp_path)
    assert module.machine_cards("brm_pro_1300") == []
    window = MainWindow(load_machine("brm_pro_1300"))
    assert not window.actions_by_name["cards"].isEnabled()
    assert window.show_cards() is None
    window.close()


def test_help_menu_opens_the_cards(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    assert window.actions_by_name["cards"].isEnabled()
    dialog = window.show_cards("power_min")
    assert dialog.current_text().startswith("Min Power — Puissance minimale")
    assert not dialog.select("inconnue")
    assert window.show_cards("frame") is dialog  # a single window, reused
    assert dialog.current_text().startswith("Frame — Cadrage")
    dialog.close()
    window.close()


# --- Context help ----------------------------------------------------------------------------


def _right_click(widget, x: int, y: int) -> None:
    """A real right click: the context menu event, as Qt sends it."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtWidgets import QApplication

    point = QPoint(x, y)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, widget.mapToGlobal(point))
    QApplication.sendEvent(widget, event)


def _window():
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.panel.screen.resize(480, 360)
    return window


def _column_point(screen, row: float):
    from PySide6.QtCore import QPointF

    _, _, column, _ = screen._layout()
    return QPointF(column.center().x(), column.top() + 4 + row * screen._row_height(column))


def test_right_click_on_a_key_opens_its_card_without_pressing_it(app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = _window()
    button = window.panel.buttons["min_power"]
    QTest.mouseClick(button, Qt.MouseButton.RightButton)  # does not press the key
    assert not window.panel.screen._overlay  # no « Min Power » dialog opened
    _right_click(button, 5, 5)
    dialog = window._cards_dialog
    assert dialog is not None and dialog.isVisible()
    assert dialog.current_text().startswith("Min Power")
    assert window.panel.ask_help("d5", "5") == ""  # key without a card: message only
    assert window.statusBar().currentMessage() == "Pas de fiche pour « 5 » (menu Aide › Fiches)."
    assert dialog.current_text().startswith("Min Power")
    window.close()


def test_right_click_on_a_screen_field_opens_its_card(app):
    window = _window()
    screen = window.panel.screen
    spd = _column_point(screen, 1.5)  # 2nd row: Spd
    assert screen.field_at(spd) == "Spd"
    assert screen.field_at(_column_point(screen, 2.5)) == "Pow"
    from PySide6.QtCore import QPointF

    assert screen.field_at(QPointF(5, 5)) == ""  # preview, not a field
    _right_click(screen, int(spd.x()), int(spd.y()))
    assert window._cards_dialog.current_text().startswith("Speed")
    _right_click(screen, int(spd.x()), int(_column_point(screen, 3.5).y()))  # X:
    assert window.statusBar().currentMessage().startswith("Pas de fiche pour « X: »")
    window.close()


def test_open_window_hides_the_fields_and_its_lines_lead_to_their_card(app):
    """Max Power dialog opened over the column: no « Speed » card hidden below it; a line of
    « Layer set » leads to the card of its setting."""
    window = _window()
    for key in ("reset", "enter"):
        window.panel.press(key)
    screen = window.panel.screen
    window.panel.press("max_power")
    assert screen.field_at(_column_point(screen, 1.5)) == ""
    window.panel.press("esc")
    window.show_job(_square())
    for key in ("enter", "enter"):  # layer choice, then « Layer set »
        window.panel.press(key)
    from PySide6.QtCore import QPointF

    lines = [screen.overlay_line_at(QPointF(40, 12 + 15 * n)) for n in range(6)]
    row = next(n for n, line in enumerate(lines) if "Max power" in line)
    _right_click(screen, 40, 12 + 15 * row)
    assert window._cards_dialog.current_text().startswith("Max Power")
    window.close()


def _square():
    from simbrm.missions.mission import sample_job

    return sample_job("square_50mm.rd")


def test_screen_off_has_no_fields(app):
    window = _window()
    window.guide.start_button.click()  # training: machine powered off, screen off
    screen = window.panel.screen
    assert screen.field_at(_column_point(screen, 0.5)) == ""
    window.close()
