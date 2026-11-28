"""Helpers shared by several test files.

Imported with ``from helpers import …``: pytest puts the tests/ folder in the import path
(no ``__init__.py``)."""

from pathlib import Path

import pytest

from simbrm.core.machine import Machine, MachineState
from simbrm.core.panel import load_panel
from simbrm.core.profile import MACHINES_DIR, load_machine
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.sim.material_model import load_materials

# Common constants: the BRM, its panel, its materials, the samples.
# Frozen objects (frozen dataclasses): sharing them between files changes nothing.
FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"
BRM = load_machine("brm_pro_1300")
PANEL = load_panel("brm_pro_1300")
MATERIALS = load_materials()
PLYWOOD = MATERIALS["plywood_3_5"]
S = MachineState

# Optional BRM files: the real projects of the machine and the real LightBurn captures may be
# left out of a copy of the simulator. Tests that read them are skipped when they are absent.
REAL = Path(__file__).parent / "fixtures" / "real"
BRM_PROJECTS = MACHINES_DIR / "brm_pro_1300" / "projects"
BRM_PROJECT_FILES = ("tower_bridge_3mm.rd", "brm_15_years_engraving.rd")


def needs_real_files(*paths: Path):
    """``skipif`` marker: skip the test when one of ``paths`` is missing, and name it."""
    missing = [path.name for path in paths if not path.is_file()]
    return pytest.mark.skipif(
        bool(missing),
        reason=f"optional BRM file(s) not present: {', '.join(missing)}",
    )


# The two missions built on the real BRM projects (missions 07 and 08).
needs_brm_projects = needs_real_files(*(BRM_PROJECTS / name for name in BRM_PROJECT_FILES))


def square_job():
    """The synthetic sample: 50 mm square."""
    return job_from_ruida(parse_scrambled((FIXTURES / "square_50mm.rd").read_bytes()).commands)


def panel_screen(window) -> str:
    """The text of the panel screen of the window."""
    return window.panel.screen.text()


def machine_in(state):
    """Machine brought to the requested state by the normal path (job: the square)."""
    machine = Machine(BRM)
    if state is S.OFF:
        return machine
    machine.power_on()
    if state is S.NOT_HOMED:
        machine.load_job(square_job())
        return machine
    machine.press_reset()
    if state is S.AWAIT_ENTER:
        return machine
    machine.press_enter()
    machine.load_job(square_job())
    if state is S.FRAMING:
        machine.frame()
    elif state is S.JOGGING:
        machine.jog(10, 0, speed=50)  # arrow at the speed of the Speed key
    elif state in (S.RUNNING, S.PAUSED):
        machine.start()
        machine.tick(1.0)
        if state is S.PAUSED:
            machine.start()
    elif state is S.FINISHED:
        machine.start()
        machine.tick(1000.0)
    elif state is S.ALARM:
        machine.jog(-5, 0)
    assert machine.state is state
    return machine
