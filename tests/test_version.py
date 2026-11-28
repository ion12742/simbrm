"""First test: the package imports and ``python -m simbrm --version`` answers."""

import os
import subprocess
import sys
from pathlib import Path

import simbrm

SRC = Path(__file__).resolve().parent.parent / "src"


def test_version_is_text():
    """The version is a non-empty string of the form "x.y.z"."""
    assert isinstance(simbrm.__version__, str)
    assert len(simbrm.__version__.split(".")) == 3


def test_module_prints_version():
    """The command ``python -m simbrm --version`` prints "simbrm x.y.z"."""
    env = dict(os.environ, PYTHONPATH=str(SRC))
    result = subprocess.run(
        [sys.executable, "-m", "simbrm", "--version"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"simbrm {simbrm.__version__}"
