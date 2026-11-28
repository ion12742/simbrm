"""The window in English: menus, status bar, tooltips, tabs and window messages read from
the ``locale/en.yaml`` catalogue. The machine panel and screen stay in English in both
languages: they are not checked here."""

import pytest
import yaml

from simbrm import texts
from simbrm.__main__ import build_window
from simbrm.texts import set_language
from simbrm.ui.about import shortcut_rows


@pytest.fixture
def window(app, monkeypatch):
    """The startup window, built in English with the repository catalogue."""
    catalogue = yaml.safe_load(texts.CATALOGUE.read_text(encoding="utf-8")) or {}
    monkeypatch.setattr(texts, "english", lambda: catalogue)
    set_language("en")
    window = build_window(None)
    yield window
    window.close()
    window.deleteLater()


def test_menu_titles_are_english(window):
    titles = [action.text() for action in window.menuBar().actions()]
    assert titles == [
        "&File", "&Link", "&Calibration", "&Sheet", "L&og", "Langue / Language", "&Help"
    ]
    assert window.actions_by_name["open"].text() == "&Open .rd file…"
    assert window.actions_by_name["step"].text() == "Step"
    assert window.actions_by_name["frame"].text() == "Frame"  # machine name, kept


def test_status_bar_and_title_are_english(window):
    assert window.windowTitle().startswith("Simulator — ")
    message = window.statusBar().currentMessage()
    assert message.startswith("Bed ") and "wheel: zoom" in message
    assert window.state_label.text().startswith("Machine: ")


def test_tooltips_and_tabs_are_english(window):
    assert window.actions_by_name["fast"].toolTip() == "Fast clock: 1 real s = 10 simulated s"
    tabs = window.left_tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == [
        "Missions", "Training", "Before sending"
    ]
    assert tabs.tabToolTip(1) == "Guided training"


def test_window_messages_are_english(window):
    assert window.clear_bed_job(ask=False) == "No job on the bed."
    assert window.fresh_sheet(ask=False) == "Choose the material first (“Checks and material”)."


def test_shortcuts_use_qt_key_names(window):
    """In English, Qt key names (Shift, Del), not Maj or Suppr."""
    rows = dict((what, keys) for keys, what in shortcut_rows(window))
    assert rows["Clear job from bed"] == "Ctrl+Shift+Del"


def test_number_fields_use_a_decimal_point_in_english(app, tmp_path):
    """In English, the input fields write "600.0 mm", not "600,0"."""
    from PySide6.QtCore import QLocale

    from simbrm.__main__ import build_window
    from simbrm.texts import set_language
    from simbrm.ui.calibration import SheetDialog

    set_language("en")
    try:
        window = build_window(None)
        box = window.results.material_box
        box.setCurrentIndex(box.findData("plywood_3_5"))
        area = (window.profile.area_x, window.profile.area_y)
        dialog = SheetDialog(window.machine.sheet, area, window)
        texts = [spin.text() for spin in dialog.findChildren(type(dialog.width_box))]
        assert texts and all("," not in text for text in texts)
        dialog.close()
        window.close()
    finally:
        set_language("fr")
        QLocale.setDefault(QLocale.system())
