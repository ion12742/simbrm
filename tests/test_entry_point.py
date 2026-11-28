"""Standard installation: the ``simbrm`` command declared in ``pyproject.toml``.

``pip install .`` creates a ``simbrm`` command that calls ``simbrm.__main__:main``; these tests
check that the declaration exists, that it points to a real function, and that this function
answers ``--version`` without opening the window.
"""

import importlib
import tomllib
from pathlib import Path

import pytest

import simbrm

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def entry_point() -> str:
    """Target of the ``simbrm`` command, as written in ``[project.scripts]``."""
    with PYPROJECT.open("rb") as file:
        data = tomllib.load(file)
    return data["project"]["scripts"]["simbrm"]


def test_entry_point_is_declared():
    """``[project.scripts]`` declares ``simbrm = "simbrm.__main__:main"``."""
    assert entry_point() == "simbrm.__main__:main"


def test_entry_point_target_is_callable():
    """The module and the function named by the entry point exist."""
    module_name, function_name = entry_point().split(":")
    function = getattr(importlib.import_module(module_name), function_name)
    assert callable(function)


def test_entry_point_prints_version(capsys):
    """``main(["--version"])`` prints "simbrm x.y.z" and exits with code 0 (argparse)."""
    module_name, function_name = entry_point().split(":")
    function = getattr(importlib.import_module(module_name), function_name)
    with pytest.raises(SystemExit) as stop:
        function(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.strip() == f"simbrm {simbrm.__version__}"
