"""Simulator of the BRM Pro 1300 laser cutter of a fab lab.

The package is split into subpackages: ``core`` (core independent of any machine),
``machines`` (profiles, including the BRM), ``protocols`` (Ruida protocol), ``inputs``
(files and network), ``ui`` (PySide6 interface), ``sim`` and ``materials`` (material
model), ``checks`` (error checker), ``missions`` (missions and training),
``calibration``, ``help`` (parameter sheets) and ``storage`` (log, report, technical log).
"""

__version__ = "0.1.0"
