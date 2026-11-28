"""The synthetic .rd sample files.

- square_50mm.rd: 50 mm square, layer 0, cut;
- circle_30mm.rd: circle of 30 mm diameter (72 segments), layer 1, cut;
- text_brm.rd: the word "BRM" drawn in strokes, layer 2, light engraving;
- fill_square_20mm.rd: 20 mm square engraved as Fill (scan every 0.1 mm), layer 3.

The settings imitate a realistic job on the BRM Pro 1300 but are **assumed** (no value from
the Fab Lab); the colors follow the LightBurn palette (black, blue, red) with the Ruida
encoding R | G<<8 | B<<16 (docs/RUIDA_PROTOCOL.md §4); the green of the Fill layer is
assumed.

Command line, to regenerate the files:
    python -m simbrm.protocols.ruida.samples tests/fixtures/synthetic
"""

import math
import sys
from pathlib import Path

from simbrm.core.fill import scan_lines
from simbrm.protocols.ruida.encoder import LayerSpec, write_rd
from simbrm.protocols.ruida.scramble import DEFAULT_MAGIC

BLACK = 0x000000
BLUE = 0xFF << 16
RED = 0xFF
GREEN = 0xFF << 8  # assumed: the 4th LightBurn color is not checked


def square_50mm() -> list[LayerSpec]:
    """Square with 50 mm sides, corner at (100 mm, 100 mm), cut (layer 0)."""
    corners = [(100.0, 100.0), (150.0, 100.0), (150.0, 150.0), (100.0, 150.0), (100.0, 100.0)]
    return [LayerSpec(index=0, speed=20.0, power_min=60.0, power_max=60.0, color=BLACK,
                      paths=[corners])]  # fmt: skip


def circle_30mm(segments: int = 72) -> list[LayerSpec]:
    """Circle of 30 mm diameter centred at (200 mm, 125 mm), cut (layer 1)."""
    cx, cy, r = 200.0, 125.0, 15.0
    points = [
        (round(cx + r * math.cos(2 * math.pi * k / segments), 3),
         round(cy + r * math.sin(2 * math.pi * k / segments), 3))
        for k in range(segments)
    ]  # fmt: skip
    points.append(points[0])
    return [LayerSpec(index=1, speed=20.0, power_min=60.0, power_max=60.0, color=BLUE,
                      paths=[points])]  # fmt: skip


# Very simple stroke font: each letter fits in a 10 × 20 mm box, origin at top left,
# y downwards, as we read; ``text_brm`` flips it in X for the BRM (machine zero on the
# right).
_STROKES: dict[str, list[list[tuple[float, float]]]] = {
    "B": [
        [(0, 0), (0, 20)],
        [(0, 0), (7, 0), (10, 3), (10, 7), (7, 10), (0, 10)],
        [(7, 10), (10, 13), (10, 17), (7, 20), (0, 20)],
    ],
    "R": [
        [(0, 20), (0, 0), (7, 0), (10, 3), (10, 7), (7, 10), (0, 10)],
        [(4, 10), (10, 20)],
    ],
    "M": [
        [(0, 20), (0, 0), (5, 10), (10, 0), (10, 20)],
    ],
}


def text_brm(
    origin: tuple[float, float] = (100.0, 200.0), spacing: float = 14.0
) -> list[LayerSpec]:
    """The word "BRM" in strokes, 20 mm high, lightly engraved (layer 2).

    Written for the BRM, machine zero at the back right (X towards the left): like
    LightBurn, the text is flipped in X within its own box, so that it reads the right way
    on the machine (and on the simulator bed). Same box as before.
    """
    ox, oy = origin
    right = ox + 2 * spacing + 10  # right edge of the word box (3 letters of 10 mm)
    paths = []
    for i, letter in enumerate("BRM"):
        for stroke in _STROKES[letter]:
            paths.append([(right - (i * spacing + x), oy + y) for x, y in stroke])
    return [LayerSpec(index=2, speed=200.0, power_min=15.0, power_max=20.0, color=RED,
                      paths=paths)]  # fmt: skip


def fill_square_20mm(interval: float = 0.1) -> list[LayerSpec]:
    """20 mm square, corner at (100 mm, 20 mm), engraved as Fill (layer 3): 200 lines.

    Assumed settings of a light engraving: 300 mm/s, 20 %.
    """
    outline = [(100.0, 20.0), (120.0, 20.0), (120.0, 40.0), (100.0, 40.0), (100.0, 20.0)]
    return [LayerSpec(index=3, speed=300.0, power_min=20.0, power_max=20.0, color=GREEN,
                      paths=scan_lines([outline], interval), fill=True)]  # fmt: skip


SAMPLES = {
    "square_50mm.rd": square_50mm,
    "circle_30mm.rd": circle_30mm,
    "text_brm.rd": text_brm,
    "fill_square_20mm.rd": fill_square_20mm,
}


def build_samples(magic: int = DEFAULT_MAGIC) -> dict[str, bytes]:
    """Content of the sample files: file name → scrambled bytes."""
    return {name: write_rd(make(), magic) for name, make in SAMPLES.items()}


def write_samples(directory: Path, magic: int = DEFAULT_MAGIC) -> list[Path]:
    """Write the sample files to a folder (created if needed) and return their paths."""
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for name, data in build_samples(magic).items():
        path = directory / name
        path.write_bytes(data)
        written.append(path)
    return written


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("tests/fixtures/synthetic")
    for written_path in write_samples(target):
        print(f"écrit : {written_path}")
