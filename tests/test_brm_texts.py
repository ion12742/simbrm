"""Tests of the BRM texts in the profile, and of the independent core."""

import ast
from dataclasses import replace
from pathlib import Path

import pytest

from helpers import BRM, PANEL
from simbrm.core.machine import ALERT_CODES, LID_OPEN, WATER_ERROR, Machine, TransitionError
from simbrm.core.profile import (
    _KNOWN_FIELDS,
    MACHINES_DIR,
    ProfileError,
    profile_from_dict,
    read_yaml,
)

CORE = Path(__file__).resolve().parents[1] / "src" / "simbrm" / "core"


def test_brm_profile_gives_the_texts():
    assert BRM.power_button_name == "bouton reset n° 2"
    assert BRM.alert_text(WATER_ERROR) == "Water Error / Work Paused"
    assert BRM.alert_text(LID_OPEN) == "Lid Open"  # hard stop, no pause any more


def test_profile_alert_codes_are_the_machine_codes():
    assert _KNOWN_FIELDS["alerts"] == ALERT_CODES


def test_another_machine_gets_readable_neutral_texts():
    other = replace(BRM, power_button_name="bouton d'allumage", alerts=())
    assert other.alert_text(WATER_ERROR) == "refroidisseur arrêté / pause"
    machine = Machine(other)
    machine.emergency_stop = True
    with pytest.raises(TransitionError, match="^bouton d'allumage sans effet"):
        machine.press_power_button()


@pytest.mark.parametrize("alerts", [{"watr": "X"}, [], {"water": ""}])
def test_badly_written_alerts_are_refused(alerts):
    data = read_yaml(MACHINES_DIR / "brm_pro_1300" / "profile.yaml", "profil")
    data["alerts"] = alerts
    with pytest.raises(ProfileError):
        profile_from_dict(data, "essai")


def _code_strings(path: Path) -> list[str]:
    """Strings of the code (docstrings excluded), concatenations and f-string parts included."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
        and node.body and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }  # fmt: skip
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and id(node) not in docstrings
    ]  # fmt: skip


def test_core_code_has_no_brm_screen_text():
    """No text of the BRM profile or panel written in the core code."""
    brm_texts = {text for _, text in BRM.alerts} | {BRM.power_button_name, BRM.power_button}
    brm_texts |= set(PANEL.alarm_texts.values())
    brm_texts |= {"water error", "work paused", "lid open"}
    for path in CORE.glob("*.py"):
        for string in _code_strings(path):
            for text in brm_texts:
                assert text.casefold() not in string.casefold(), (path.name, string)


def test_core_depends_on_no_protocol_input_or_interface():
    """core/ imports from the simulator only core/ (no Ruida protocol, no inputs, no
    interface), and no Qt; no relative import that would leave core/. Only exception:
    ``simbrm.texts`` (language of the messages), which imports nothing from the simulator."""
    for path in CORE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                assert node.level <= 1, (path.name, node.module)  # « from .. » leaves core/
                names = [node.module or ""] if node.level == 0 else []
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                assert not name.startswith("PySide6"), (path.name, name)
                if name.startswith("simbrm"):
                    assert name.startswith(("simbrm.core", "simbrm.texts")), (path.name, name)
