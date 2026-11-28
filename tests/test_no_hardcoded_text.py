"""In English, no hard-coded French text is left in the window.

We build the full window in English, open its secondary windows, then read every text shown
(menus, tooltips, tabs, buttons, labels, lists, titles). A text that looks French is a text
written in the code, outside the catalogue.
"""

import re

import pytest
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QPlainTextEdit,
    QTableWidget,
    QTabWidget,
    QTextEdit,
    QWidget,
)

from simbrm.texts import english, set_language

# Letters and words that do not exist in plain technical English.
FRENCH = re.compile(
    r"[éèêàùçôîœÉÈÀÇ«»]|\b(le|la|les|des|du|une|et|pour|avec|sur|dans|pas|est|au|aux|ou)\b",
    re.IGNORECASE,
)
# Proper names and machine texts, the same in both languages.
ALLOWED = ("Français",)


def _texts(widget: QWidget, skip: tuple[QWidget, ...] = ()) -> list[tuple[str, str]]:
    """(text, where it comes from) for ``widget`` and everything it contains, except ``skip``
    and what they contain."""
    found = []
    skipped = set(skip)
    for part in skip:
        skipped.update(part.findChildren(QWidget))

    def add(text: str, where: str) -> None:
        if text and text.strip():
            found.append((text, where))

    for w in [widget, *widget.findChildren(QWidget)]:
        if w in skipped:
            continue
        kind = type(w).__name__
        add(w.toolTip(), f"{kind} (bulle)")
        add(w.windowTitle() if w.isWindow() else "", f"{kind} (titre)")
        if isinstance(w, QLabel):
            add(w.text(), kind)
        elif isinstance(w, QAbstractButton | QGroupBox):
            add(w.text() if isinstance(w, QAbstractButton) else w.title(), kind)
        elif isinstance(w, QLineEdit):
            add(w.placeholderText(), kind)
        elif isinstance(w, QTextEdit | QPlainTextEdit):
            add(w.toPlainText(), kind)
        elif isinstance(w, QComboBox):
            for i in range(w.count()):
                add(w.itemText(i), kind)
        elif isinstance(w, QListWidget):
            for i in range(w.count()):
                add(w.item(i).text(), kind)
                add(w.item(i).toolTip(), f"{kind} (bulle)")
        elif isinstance(w, QTabWidget):
            for i in range(w.count()):
                add(w.tabText(i), kind)
                add(w.tabToolTip(i), f"{kind} (bulle)")
        elif isinstance(w, QTableWidget):
            for i in range(w.columnCount()):
                item = w.horizontalHeaderItem(i)
                add(item.text() if item else "", kind)
        if isinstance(w, QMenu) or w is widget:
            for action in w.actions():
                add(action.text(), "action")
                add(action.toolTip(), "action (bulle)")
                if action.menu():
                    for sub in action.menu().actions():
                        add(sub.text(), "menu")
                        add(sub.toolTip(), "menu (bulle)")
    return found


def _untranslated() -> set[str]:
    """French catalogue texts whose English differs: seeing them unchanged in English means a
    forgotten translation (also catches « Fermer », « Vitesse »…)."""
    return {fr.replace("&", "") for fr, en in english().items() if fr != en}


def _looks_french(text: str, keys: set[str]) -> bool:
    if text in ALLOWED:
        return False
    lines = [line.strip() for line in text.replace("&", "").splitlines() if line.strip()]
    return bool(FRENCH.search(text)) or any(line in keys for line in lines)


def _french(found: list[tuple[str, str]]) -> list:
    keys = _untranslated()
    return sorted({(where, text) for text, where in found if _looks_french(text, keys)})


@pytest.fixture
def english_window(app):
    from simbrm.__main__ import build_window

    set_language("en")
    window = build_window(None)
    window.informed = []
    window.inform = lambda title, text: window.informed.append(text)
    yield window
    for widget in window._text_windows.values():
        widget.close()
    window.close()


def test_main_window_has_no_french_text_in_english(english_window):
    window = english_window
    window.show()
    window.refresh()
    found = _texts(window)
    found.append((window.statusBar().currentMessage(), "barre d'état"))
    window.run(window.machine.frame)  # a machine refusal, shown in the status bar
    found.append((window.statusBar().currentMessage(), "barre d'état (refus)"))
    assert "not possible" in found[-1][0]
    assert _french(found) == []


def test_secondary_windows_have_no_french_text_in_english(english_window):
    window = english_window
    window.show_text_window("keys")
    window.show_text_window("about")
    window.show_cards()
    found = []
    for widget in [*window._text_windows.values(), window._cards_dialog]:
        found += _texts(widget)
    assert _french(found) == []


def test_dialogs_have_no_french_text_in_english(english_window, tmp_path):
    """Calibration and sheet settings, caliper, loupe, journal."""
    from simbrm.storage.journal import Journal
    from simbrm.ui.calibration import (
        CaliperDialog,
        GridDialog,
        KerfDialog,
        LoupeDialog,
        RampDialog,
        SheetDialog,
    )

    window = english_window
    area = (window.profile.area_x, window.profile.area_y)
    dialogs = [GridDialog(area, window), KerfDialog(area, window), RampDialog(area, window)]
    dialogs += [CaliperDialog(window), LoupeDialog(window)]
    window.results.material_box.setCurrentIndex(1)  # a sheet on the bed
    dialogs.append(SheetDialog(window.machine.sheet, area, window))
    window.journal = Journal(tmp_path / "j.sqlite")
    dialogs.append(window.show_journal())
    found = []
    for dialog in dialogs:
        found += _texts(dialog)
    assert _french(found) == []
    for dialog in dialogs:
        dialog.close()
    window.journal.close()
    window.journal = None


def test_a_french_text_is_caught():
    """The test does catch a hard-coded French text."""
    from PySide6.QtWidgets import QLabel

    assert _french([("Ouvrir le fichier", "QLabel")]) == [("QLabel", "Ouvrir le fichier")]
    # A short word with no accent and no function word, but still in French.
    assert _french([("Fermer", "QPushButton")]) == [("QPushButton", "Fermer")]
    assert _french([("Open .rd file…", "QLabel"), ("Frame", "QLabel")]) == []
    assert QLabel  # import used


def test_missions_exam_and_report_have_no_french_text_in_english(english_window, tmp_path):
    """Mission started then graded, exam started, session report: in English."""
    import html
    from datetime import datetime

    from simbrm.storage.journal import Journal
    from simbrm.storage.report import session_report

    window = english_window
    start = datetime.now()
    window.journal = Journal(tmp_path / "j.sqlite")
    missions = window.missions
    missions.mission_box.setCurrentIndex(missions.mission_box.findData("square_cut"))
    missions.start()
    found = _texts(missions)
    missions.finish_button.click()  # graded without doing anything: corrections shown
    found += _texts(missions)
    missions.start_exam()
    found += _texts(missions)
    page = session_report(window.journal, start)
    text = html.unescape(re.sub(r"<[^>]+>", "\n", page))
    found += [(line, "rapport") for line in text.splitlines() if line.strip()]
    assert _french(found) == []
    window.journal.close()
    window.journal = None


def test_training_measures_and_questions_have_no_french_text_in_english(english_window):
    """Training started, caliper and loupe after a real cut, confirmation question: in
    English."""
    from simbrm.calibration.focus_ramp import RampSpec
    from simbrm.calibration.kerf import KerfSpec
    from simbrm.core.machine import MachineState

    window = english_window
    asked = []
    window.confirm = lambda question: asked.append(question) or False
    found = []

    def cut():
        for key in ("reset", "enter", "z_minus"):
            window.panel.press(key)
        while window.machine.state is MachineState.JOGGING:
            window.clock.advance(0.5)
        for key in ("focus", "enter", "start_pause"):
            window.panel.press(key)
        while window.machine.state is MachineState.RUNNING:
            window.clock.advance(1.0)
        window.refresh()

    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    window.make_kerf_comb(KerfSpec())
    cut()
    reading = window.measure_kerf_comb()
    assert "caliper" in reading  # the cut did take place
    found.append((reading, "pied à coulisse"))
    found += _texts(window._caliper)
    window.fresh_sheet(ask=False)
    window.make_focus_ramp(RampSpec())
    box.setCurrentIndex(box.findData("plywood_3_5"))
    cut()
    found.append((window.read_focus_ramp(), "loupe"))
    found += _texts(window._loupe)
    window.clear_bed_job()
    found += [(question, "confirmation") for question in asked]
    window.guide.start()  # last: training switches the machine off again
    found += _texts(window.guide)
    assert asked and _french(found) == []
    window._caliper.close()
    window._loupe.close()
