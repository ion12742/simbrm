"""Tests of the language: chosen in the menu, remembered, a single source of texts per
language, every text in both languages."""

import ast
import string
from pathlib import Path

import pytest

from simbrm import texts
from simbrm.texts import N_, decimal, english, language, pick, set_language, tr

SRC = Path(texts.__file__).resolve().parent


MARKS = ("tr", "N_")


def _scan() -> tuple[dict[str, str], list[str]]:
    """The texts passed to ``tr("…")`` or ``N_("…")`` in the code (text → file:line), and
    the uses that the test could not check (to be fixed)."""
    found, bad = {}, []
    for path in sorted(SRC.rglob("*.py")):
        where = path.relative_to(SRC)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module == "simbrm.texts":
                bad += [
                    f"{where}:{node.lineno} : {a.name} importé sous le nom {a.asname}"
                    for a in node.names
                    if a.name in MARKS and a.asname and a.asname != a.name
                ]
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in MARKS:
                bad.append(f"{where}:{node.lineno} : appel {func.attr} par un attribut")
                continue
            if not (isinstance(func, ast.Name) and func.id in MARKS):
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                found.setdefault(first.value, f"{where}:{node.lineno}")
            elif isinstance(first, ast.JoinedStr | ast.BinOp) or func.id == "N_":
                bad.append(f"{where}:{node.lineno} : {func.id}() sur un texte non littéral")
    return found, bad


def _marked_texts() -> dict[str, str]:
    return _scan()[0]


def test_texts_are_written_so_the_test_can_check_them():
    """First argument of tr()/N_(): a literal text (no f-string nor "+"), tr and N_ under
    their own name: otherwise a text could be missing from the catalogue unnoticed."""
    assert _scan()[1] == []


def test_catalogue_entries_are_texts(monkeypatch, tmp_path):
    """An unquoted "Oui: Yes" would give True: refused, like a badly written catalogue."""
    bad = tmp_path / "en.yaml"
    for content in ("Oui: Yes\n", "Vide:\n", "a: [b\n"):
        bad.write_text(content, encoding="utf-8")
        monkeypatch.setattr(texts, "CATALOGUE", bad)
        english.cache_clear()
        with pytest.raises(ValueError):
            english()
    english.cache_clear()


def _fields(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_every_text_exists_in_both_languages():
    """Every text of the code has its English translation, no extra entry, no missing name."""
    marked, catalogue = _marked_texts(), english()
    missing = {text: where for text, where in marked.items() if text not in catalogue}
    assert not missing, f"textes sans traduction anglaise : {missing}"
    unused = sorted(set(catalogue) - set(marked))
    assert not unused, f"entrées du catalogue que le code n'utilise plus : {unused}"
    for french, english_text in catalogue.items():
        assert english_text.strip(), f"traduction vide : {french!r}"
        assert _fields(french) == _fields(english_text), f"{{noms}} différents : {french!r}"


def test_tr_translates_and_fills_in():
    assert tr("x {n}", n=3) == "x 3"  # unknown text: kept as is
    set_language("en")
    assert language() == "en"
    assert tr("x {n}", n=3) == "x 3"


def test_unknown_language_gives_french():
    assert set_language("de") == "fr" and language() == "fr"
    assert set_language(None) == "fr"


def test_pick_reads_both_forms():
    assert pick({"fr": "bonjour", "en": "hello"}) == "bonjour"
    assert pick("Start") == "Start" and pick(None) == ""
    set_language("en")
    assert pick({"fr": "bonjour", "en": "hello"}) == "hello"
    assert pick({"fr": "bonjour"}) == "bonjour"  # English missing: the French one


def test_decimal_mark_follows_the_language():
    assert decimal(3.5, 1) == "3,5"
    set_language("en")
    assert decimal(3.5, 1) == "3.5"


def test_n_marks_without_changing():
    assert N_("à traduire plus tard") == "à traduire plus tard"


@pytest.fixture
def window(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.informed = []
    window.inform = lambda title, text: window.informed.append((title, text))
    yield window
    window.close()


def test_language_menu_has_both_languages(window):
    menus = [action.text() for action in window.menuBar().actions()]
    assert "Langue / Language" in menus
    assert menus.index("Langue / Language") == len(menus) - 2  # just before Help
    actions = window.language_actions
    assert [actions[c].text() for c in ("fr", "en")] == ["Français", "English"]
    assert actions["fr"].isChecked() and not actions["en"].isChecked()


def test_choice_is_kept_and_applied_at_next_start(window):
    from simbrm.ui.window_settings import LANGUAGE_CHANGED, saved_language

    assert saved_language() == "fr"
    window.language_actions["en"].trigger()
    assert window.language_actions["en"].isChecked()
    assert window.informed == [("Langue / Language", LANGUAGE_CHANGED)]
    assert "next time the simulator starts" in LANGUAGE_CHANGED
    assert "prochain démarrage" in LANGUAGE_CHANGED
    assert saved_language() == "en"  # remembered at once
    window.language_actions["fr"].trigger()  # back to the current language: nothing to say
    assert len(window.informed) == 1 and saved_language() == "fr"


def test_saved_language_survives_a_damaged_file():
    from simbrm.ui.window_settings import open_settings, saved_language

    settings = open_settings()
    settings.setValue("language", "klingon")
    settings.sync()
    assert saved_language() == "fr"
    # "language=fr, en" written by hand: QSettings reads it back as a list.
    path = settings.fileName()
    del settings
    text = Path(path).read_text(encoding="utf-8").replace("language=klingon", "language=fr, en")
    assert "language=fr, en" in text
    Path(path).write_text(text, encoding="utf-8")
    assert isinstance(open_settings().value("language"), list)
    assert saved_language() == "fr"


def test_start_uses_the_saved_language(app, monkeypatch):
    """At start, the remembered language is applied before the window is built."""
    from simbrm import __main__ as main
    from simbrm.ui.window_settings import open_settings

    settings = open_settings()
    settings.setValue("language", "en")
    settings.sync()
    seen = []

    def build(_journal):
        seen.append(language())
        raise ValueError("arrêt du test")

    monkeypatch.setattr(main, "build_window", build)
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.critical", lambda *args: None)
    assert main.run_window() == 1
    assert seen == ["en"]
