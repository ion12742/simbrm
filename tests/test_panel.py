"""Tests for loading the panel: the BRM panel.yaml and clear errors."""

import copy

import pytest

from simbrm.core.machine import MachineState
from simbrm.core.panel import ACTIONS, load_panel, panel_from_dict
from simbrm.core.profile import MACHINES_DIR, ProfileError, read_yaml

RAW = read_yaml(MACHINES_DIR / "brm_pro_1300" / "panel.yaml", "panneau")


def _broken(change):
    data = copy.deepcopy(RAW)
    change(data)
    return data


def test_brm_panel_loads():
    panel = load_panel("brm_pro_1300")
    assert panel.name == "RD320-N"
    assert panel.key("focus").source.endswith("à confirmer")
    assert panel.state_labels[MachineState.READY] == "Idle"
    assert panel.jog_step > 0


def test_all_keys_of_the_manual_are_present():
    """Keys of the manual [M p.32-33], plus Focus [FL]."""
    labels = {key.label for key in load_panel("brm_pro_1300").keys}
    expected = {
        "Reset", "Origin", "Laser", "Frame", "File", "Speed", "Max Power", "Min Power", "Stop",
        "Start/Pause", "X+", "X−", "Y+", "Y−", "Z+", "Z−", "HOME", "Menu", "Diagnose", "Esc",
        "Enter", "CL", ".", "Focus", *"0123456789",
    }  # fmt: skip
    assert labels == expected


def test_wired_keys_are_the_expected_ones():
    """Reset, HOME, Origin, Frame, Start/Pause, Stop, Esc, Enter, arrows, Z±, Focus, Speed,
    Max Power, Min Power, Diagnose, numeric keypad, CL, Laser."""
    wired = {key.id for key in load_panel("brm_pro_1300").keys if key.action is not None}
    assert wired == {
        "reset", "home", "origin", "frame", "start_pause", "stop", "esc", "enter",
        "x_plus", "x_minus", "y_plus", "y_minus", "z_plus", "z_minus", "focus",
        "speed", "max_power", "min_power", "diagnose", "cl", "dot", "menu", "file", "laser",
        *(f"d{n}" for n in range(10)),
    }  # fmt: skip
    actions = {key.action for key in load_panel("brm_pro_1300").keys} - {None}
    assert actions == ACTIONS


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["keys"][0].update(action="press_resett"), "action inconnue"),
        (lambda d: d["keys"][0].update(action=["press_reset"]), "action inconnue"),
        (lambda d: d["manual"].update(jog_step_mm=float("inf")), "fini"),
        (lambda d: d["manual"].update(z_step_mm="1e3"), "1.0e3"),
        (lambda d: d["keys"][1].update(id="reset"), "décrite deux fois"),
        (lambda d: d["keys"][1].update(row=4, col=0), "déjà prise"),  # position of Reset
        (lambda d: d["keys"][1].update(row=0, col=0), "posée sur l'écran"),
        (lambda d: d["keys"][1].update(shape="star"), "forme inconnue"),
        (lambda d: d["keys"][1].update(fill="rouge"), "#rrggbb"),
        (lambda d: d.update(screen={"row": 0, "col": 0}), "rows et cols"),
        (lambda d: d["keys"][0].update(colour="red"), "inconnu"),
        (lambda d: d["keys"][0].pop("source"), "manquant"),
        (lambda d: d["keys"][0].update(row=-1), "entier"),
        (lambda d: d["keys"][0].update(label=""), "texte non vide"),
        (lambda d: d["state_labels"].pop("ALARM"), "manquant"),
        (lambda d: d["state_labels"].update(SLEEPING="Zz"), "inconnu"),
        (lambda d: d["manual"].update(jog_step_mm=0), "jog_step_mm"),
        (lambda d: d["manual"].update(speed_mm_s="vite"), "speed_mm_s"),
        (lambda d: d.update(keys=[]), "liste de touches"),
        (lambda d: d.update(extra=1), "inconnu"),
    ],
)
def test_invalid_panel_gives_a_clear_message(change, message):
    with pytest.raises(ProfileError, match=message):
        panel_from_dict(_broken(change), "panel.yaml")


def test_unquoted_off_is_caught(tmp_path):
    """Written without quotes, OFF becomes the boolean false in YAML: clearly refused."""
    text = (MACHINES_DIR / "brm_pro_1300" / "panel.yaml").read_text(encoding="utf-8")
    path = tmp_path / "panel.yaml"
    path.write_text(text.replace('"OFF":', "OFF:"), encoding="utf-8")
    with pytest.raises(ProfileError, match="False"):
        panel_from_dict(read_yaml(path, "panneau"), str(path))


def test_missing_panel_file(tmp_path):
    with pytest.raises(ProfileError, match="fichier de panneau introuvable"):
        read_yaml(tmp_path / "panel.yaml", "panneau")


def test_list_as_yaml_key_is_refused_clearly(tmp_path):
    path = tmp_path / "panel.yaml"
    path.write_text("? [a, b]\n: 1\n", encoding="utf-8")
    with pytest.raises(ProfileError, match="une clé doit être un texte"):
        read_yaml(path, "panneau")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["texts"].pop("speed"), "intitulé"),
        (lambda d: d["texts"].update(speed=""), "texte non vide"),
        (lambda d: d["texts"].update(extra="x"), "inconnu"),
        (lambda d: d["check_labels"].pop("lid"), "intitulé"),
    ],
)
def test_invalid_texts_give_a_clear_message(change, message):
    with pytest.raises(ProfileError, match=message):
        panel_from_dict(_broken(change), "panel.yaml")
