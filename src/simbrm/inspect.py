"""Former command ``python -m simbrm.inspect file.rd``, kept: the tool is now
``simbrm/inputs/rd_inspect.py`` (``python -m simbrm.inputs.rd_inspect``).

Run it with ``python -m``, not by executing this file: its name would shadow Python's
standard ``inspect`` module."""

import sys

from simbrm.inputs.rd_inspect import MAX_WARNINGS_SHOWN, main, report, run

__all__ = ["MAX_WARNINGS_SHOWN", "main", "report", "run"]

if __name__ == "__main__":
    sys.exit(run())
