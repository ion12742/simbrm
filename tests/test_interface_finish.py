"""Tests of the interface finish: user-facing labels, listed shortcuts, "About" window,
readable left tabs."""

import re
import tomllib
from pathlib import Path

import pytest

from simbrm import __version__
from simbrm.texts import set_language
from simbrm.ui.about import about_html, shortcut_rows, shortcuts_html


def _window(app, size=(1536, 912)):
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.resize(*size)
    window.show()
    app.processEvents()
    return window


# Developer words not to show in the menus (plan part numbers, captures "5.2").
JARGON = re.compile(r"\bpartie\b|\(\d+\.\d+\)|\bcaptures?\b", re.IGNORECASE)


def test_menus_speak_to_the_user(app):
    window = _window(app)
    texts = []
    for menu_action in window.menuBar().actions():
        texts.append(menu_action.text())
        for action in menu_action.menu().actions():
            texts += [action.text(), action.toolTip()]
    bad = [t for t in texts if JARGON.search(t)]
    window.close()
    assert bad == []


@pytest.mark.parametrize("size", [(1536, 912), (1920, 1032), (1280, 720)])
def test_left_tab_titles_are_shown_whole(app, size):
    """Tab titles such as « Miss… » or « Formation gui… » must not be cut. Reads the text
    that Qt really draws (elided or not), with the Windows font."""
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QStyleOptionTab

    previous = app.font()
    app.setFont(QFont("Segoe UI", 9))
    try:
        window = _window(app, size)
        bar = window.left_tabs.tabBar()
        for index in range(bar.count()):
            option = QStyleOptionTab()
            bar.initStyleOption(option, index)
            assert option.text == bar.tabText(index), option.text
        window.close()
    finally:
        app.setFont(previous)


def test_shortcuts_list_has_menus_and_panel_keys(app):
    window = _window(app)
    rows = dict((what, seq) for seq, what in shortcut_rows(window))
    assert rows["Ouvrir un fichier .rd…"] == "Ctrl+O"
    assert rows["Effacer le travail du plateau"] == "Ctrl+Maj+Suppr"
    assert rows["touche Reset du panneau"] == "F8"
    assert "Raccourcis clavier" in shortcuts_html(window)
    dialog = window.show_text_window("keys")
    assert dialog.isVisible() and window.show_text_window("keys") is dialog
    window.close()


def test_about_gives_version_sources_and_licences(app):
    text = about_html()
    assert f"Version {__version__}" in text
    for word in ("MeerK40t", "MIT", "PySide6", "LGPL", "PyYAML", "fab lab", "LightBurn"):
        assert word in text
    assert "Licence du simulateur : Apache License 2.0." in text
    window = _window(app)
    dialog = window.show_text_window("about")
    assert dialog.windowTitle() == "À propos du simulateur" and dialog.isVisible()
    window.close()


# Full name of each license identifier (SPDX) that pyproject.toml may give.
LICENSE_NAMES = {"Apache-2.0": "Apache License 2.0"}


def test_about_cites_the_license_of_pyproject():
    """The "About" window, in French and in English, cites the license of pyproject.toml."""
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with pyproject.open("rb") as file:
        spdx = tomllib.load(file)["project"]["license"]["text"]
    name = LICENSE_NAMES[spdx]
    assert f"Licence du simulateur : {name}." in about_html()
    set_language("en")
    assert f"Simulator license: {name}." in about_html()


def test_help_menu_has_the_new_entries(app):
    window = _window(app)
    help_menu = window.menuBar().actions()[-1].menu()
    names = [a.text().replace("&", "") for a in help_menu.actions() if a.text()]
    assert names == ["Fiches des paramètres…", "Raccourcis clavier…", "À propos du simulateur…"]
    window.close()


# Internal references never to show to the learner.
# The sample tests/fixtures/synthetic/square_50mm.rd, which the learner opens, stays allowed.
INTERNAL = re.compile(
    r"\bpartie \d|\(\d+\.\d+\)|docs/|tests/(?!fixtures/synthetic)|\[PLAN\]|décision de"
)


def test_no_internal_reference_reaches_the_learner(app):
    """Tooltips of the whole window, keys, alerts, cards, guided training."""
    from PySide6.QtWidgets import QWidget

    from simbrm.help.cards import machine_cards
    from simbrm.missions.guide import machine_guide
    from simbrm.ui.panel import key_tooltip

    window = _window(app)
    window.show_job(window.machine.job or _square())  # some alerts to show
    window.refresh()
    texts = [w.toolTip() for w in window.findChildren(QWidget)]
    texts += [key_tooltip(key) for key in window.panel.state.panel.keys]
    alerts = window.results.alert_list
    texts += [alerts.item(i).toolTip() for i in range(alerts.count())]
    for card in machine_cards("brm_pro_1300"):
        texts += [str(value) for value in vars(card).values()]
    guide = machine_guide("brm_pro_1300")
    texts += [guide.source] + [str(vars(step)) for step in guide.steps]
    texts += [about_html(), shortcuts_html(window)]
    bad = sorted({t for t in texts if t and INTERNAL.search(t)})
    window.close()
    assert bad == []


def _square():
    from pathlib import Path

    from simbrm.inputs.ruida_file import load_rd

    return load_rd(Path(__file__).parent / "fixtures" / "synthetic" / "square_50mm.rd").job
