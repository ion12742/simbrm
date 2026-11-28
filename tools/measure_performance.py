"""Performance measurement: a .rd file of 20,000 segments, from the opened file to the
finished cut, in the simulator window (headless).

Usage (from the repository root):

    $env:PYTHONPATH="src"; .\\.venv\\Scripts\\python.exe tools/measure_performance.py

"Fluid" means here: each clock step (machine advance + drawing) lasts less than the timer
interval (20 ms, ``ui/simulation.py``), at the start as at the end of the cut (the cost must
not grow with the progress). 1920 × 1080 window with the Windows fonts, like the
screenshots: without them, the panels get wider and the bed, hardly drawn, distorts the
measurement. The measurement file is written to a temporary folder, never to the
repository.
"""

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Settings and journal in a temporary folder: closing the headless windows never overwrites
# the user's real settings.
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="simbrm_tool_")
_WINDOWS_FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
if "QT_QPA_FONTDIR" not in os.environ and _WINDOWS_FONTS.is_dir():
    os.environ["QT_QPA_FONTDIR"] = str(_WINDOWS_FONTS)

from PySide6.QtWidgets import QApplication  # noqa: E402

from simbrm.__main__ import build_window  # noqa: E402
from simbrm.core.machine import MachineState  # noqa: E402
from simbrm.protocols.ruida.encoder import MODE_LINE, LayerSpec, write_rd  # noqa: E402
from simbrm.ui.simulation import TICK_INTERVAL_MS  # noqa: E402

SEGMENTS = 20000
MIN_BED_WIDTH_PX = 800  # below this, the bed is too small for the measurement to count


def dense_layer(segments: int = SEGMENTS) -> LayerSpec:
    """Line layer of ``segments`` segments of 1 mm: 100 rows of 200 segments, like a very
    fine vectorised text (many small relative moves)."""
    rows = segments // 200
    paths = [[(100.0 + col, 100.0 + 2.0 * row) for col in range(201)] for row in range(rows)]
    return LayerSpec(index=0, speed=200.0, power_min=30.0, power_max=40.0, color=0,
                     paths=paths, mode=MODE_LINE)  # fmt: skip


def measure(folder: Path, speed_up: float = 30.0, segments: int = SEGMENTS) -> dict[str, float]:
    """Plays the dense file in the window; returns the durations (ms) and the number of steps."""
    app = QApplication.instance() or QApplication([])
    path = folder / f"dense_{segments}.rd"
    path.write_bytes(write_rd([dense_layer(segments)]))
    window = build_window(None)
    window.resize(1920, 1080)
    window.show()
    app.processEvents()
    results: dict[str, float] = {"bed width (px)": window.bed.viewport().width()}
    try:
        start = time.perf_counter()
        message = window.open_file(path)
        app.processEvents()
        results["opening and drawing (ms)"] = 1000 * (time.perf_counter() - start)
        if window.machine.job is None:
            raise RuntimeError(f"file refused: {message}")
        box = window.results.material_box
        box.setCurrentIndex(box.findData("plywood_3_5"))
        for key in ("reset", "enter", "z_minus"):
            window.panel.press(key)
        x, y = window.machine.head
        window.machine.jog(150 - x, 150 - y)
        while window.machine.state is MachineState.JOGGING:
            window.clock.advance(0.5)
        for key in ("focus", "enter"):
            window.panel.press(key)
        start = time.perf_counter()
        window.panel.press("start_pause")
        results["start (ms)"] = 1000 * (time.perf_counter() - start)
        durations = []
        while window.machine.state is MachineState.RUNNING and len(durations) < 100000:
            t0 = time.perf_counter()
            window.clock.advance(TICK_INTERVAL_MS / 1000 * speed_up)
            # The Qt timer must not add its own steps during the drawing.
            window.clock._timer.stop()
            app.processEvents()
            durations.append(time.perf_counter() - t0)
        tenth = max(1, len(durations) // 10)
        results["clock steps"] = len(durations)
        results["mean step (ms)"] = 1000 * sum(durations) / max(len(durations), 1)
        results["first tenth (ms)"] = 1000 * sum(durations[:tenth]) / tenth
        results["last tenth (ms)"] = 1000 * sum(durations[-tenth:]) / tenth
        results["worst step (ms)"] = 1000 * max(durations, default=0.0)
        results["cut finished"] = float(window.machine.state is MachineState.FINISHED)
    finally:
        window.clock.advance(window.machine.extraction_left + 1)
        window.close()
    return results


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        results = measure(Path(folder))
    for name, value in results.items():
        print(f"{name:28s} {value:9.1f}")
    if results["bed width (px)"] < MIN_BED_WIDTH_PX:
        print(f"measurement not representative: bed narrower than {MIN_BED_WIDTH_PX} px")
        return 2
    slowest = max(results["first tenth (ms)"], results["last tenth (ms)"])
    fluid = slowest < TICK_INTERVAL_MS and results["cut finished"] == 1.0
    print("fluid" if fluid else f"NOT fluid: an average step exceeds {TICK_INTERVAL_MS} ms")
    return 0 if fluid else 1


if __name__ == "__main__":
    sys.exit(main())
