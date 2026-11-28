"""Core texts in English: machine refusals, outcome of a line, panel tooltip, file reading
warning. The catalogue is ``locale/en.yaml``; conftest switches back to French after each
test."""

from pathlib import Path

import pytest

from helpers import BRM
from simbrm.core.machine import Machine, MachineState, TransitionError
from simbrm.core.panel import load_panel
from simbrm.inputs.gcode import job_from_gcode
from simbrm.inputs.ruida_file import load_rd_bytes
from simbrm.sim.material_model import Outcome
from simbrm.texts import set_language, tr


def test_machine_refusal_in_english():
    set_language("en")
    machine = Machine(BRM)  # powered off
    with pytest.raises(TransitionError) as frame:
        machine.frame()
    assert str(frame.value) == "“Frame” not possible: machine off"
    with pytest.raises(TransitionError) as jog:
        machine.jog(10, 0)
    assert str(jog.value) == "“move the head” not possible: machine off"


def test_outcome_and_state_labels_in_english():
    set_language("en")
    assert Outcome.BURNT.value == "traversé, bords brûlés"  # the value stays French
    assert tr(Outcome.BURNT.value) == "cut through, burnt edges"
    assert tr(MachineState.READY.value) == "ready"


def test_panel_tooltip_texts_in_english():
    set_language("en")
    panel = load_panel("brm_pro_1300")
    assert panel.key("reset").role == "resets the system and starts homing"
    assert panel.key("focus").source == "[FL], to be confirmed"
    assert panel.key("reset").label == "Reset"  # machine label: English everywhere


def test_panel_texts_stay_french_by_default():
    panel = load_panel("brm_pro_1300")
    assert panel.key("reset").role == "remet le système à zéro et lance la prise de référence"
    assert panel.menu_texts["back"] == "Esc : retour"


def test_file_reading_warnings_in_english():
    set_language("en")
    assert load_rd_bytes(b"", Path("empty.rd")).warnings == ["empty file"]
    job = job_from_gcode("G1 X10 Y10 F600 S500 M3\nG2 X20 Y0 R5\n")
    assert job.warnings[0] == "line 2: arc defined by R not supported: drawn as a straight line"


def test_max_job_text_matches_the_limit():
    """MAX_JOB_TEXT is written by hand (text to translate): it must follow MAX_JOB_BYTES."""
    from simbrm.inputs.ruida_file import MAX_JOB_BYTES, MAX_JOB_TEXT

    assert MAX_JOB_TEXT == f"plus de {MAX_JOB_BYTES // 2**20} Mo"


def test_ignored_and_unknown_commands_are_explained_in_english():
    """Requested copies and unknown command, in English."""
    from simbrm.protocols.ruida.commands import Ignored, ignored_warning
    from simbrm.protocols.ruida.parser import parse_plain
    from simbrm.texts import set_language

    set_language("en")
    raw = bytes.fromhex("e704" "0002" "0003") + bytes(10)
    copies = Ignored(raw, "répétition du travail (rdjob.py:1150)")
    assert ignored_warning(copies) == (
        "job repeat (rdjob.py:1150): 2 × 3 copies requested, not simulated"
    )
    result = parse_plain(bytes.fromhex("ee7701"))
    assert any("unknown" in w and "inconnue" not in w for w in result.warnings)


def test_report_shows_action_arguments_in_english():
    """The journal keeps "2 déplacement(s)" (compared by the missions); the report shows it
    in the language of the session."""
    from simbrm.storage.report import _shown_args
    from simbrm.texts import set_language

    assert _shown_args(("2 déplacement(s)", "travail", "on")) == "2 déplacement(s) travail on"
    set_language("en")
    assert _shown_args(("2 déplacement(s)", "travail", "on")) == "2 move(s) job on"
    assert _shown_args(("50 élément(s)",)) == "50 item(s)"
