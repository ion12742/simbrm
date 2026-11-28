"""Fill engraving: scanning a surface with parallel lines.

A **Fill** layer is not followed along its outline: the head scans the surface in
horizontal lines, spaced by the **interval** (in mm), laser on inside the outline and off
to move from one line to the next.

In a Ruida file, this scan is **already done** by the software: the lines arrive as
ordinary moves and cuts, preceded by a "Work Mode" command (MeerK40t, MIT license:
rdjob.py:103-105 and 1524-1531, driver.py:189-191, main branch read on 11/11/2026). In
MeerK40t, this "Work Mode" is only output for a **raster image**; its hatches are vector
lines without "Work Mode". Treating it as the LightBurn Fill is **assumed**. So this module
has two uses:

- ``scan_lines`` builds the scan of a closed outline, for the synthetic samples
  (protocols/ruida/samples.py);
- ``scan_interval`` finds the interval of a received layer, to display it.

Assumed (to be compared with a real LightBurn file): horizontal lines run back and forth
(direction alternating from one line to the next), without overscan; the first line is half
an interval above the bottom of the surface; the inside follows the even-odd rule (an
outline inside another one makes a hole).
"""

from collections import Counter
from collections.abc import Iterable, Sequence

from simbrm.core.job import Segment

Point = tuple[float, float]

# Computation margin (mm): a line does not start exactly on the top of the surface.
_EPSILON = 1e-9


def scan_lines(outlines: Sequence[Sequence[Point]], interval: float) -> list[list[Point]]:
    """Scan lines (two points each, in mm) that fill the closed outlines.

    The lines are returned in execution order: from bottom to top (increasing y), the first
    with increasing X, the next with decreasing X, and so on (on the BRM screen, X grows
    towards the left).
    Raises ValueError if the interval is not positive or if an outline is not closed.
    """
    if interval <= 0:
        raise ValueError(f"intervalle {interval:g} mm : il doit être positif")
    edges: list[tuple[Point, Point]] = []
    for outline in outlines:
        if tuple(outline[0]) != tuple(outline[-1]):
            raise ValueError("un contour Fill doit être fermé (dernier point = premier point)")
        if len(outline) < 4:
            raise ValueError("un contour Fill doit avoir au moins 3 sommets")
        edges += [(p, q) for p, q in zip(outline, outline[1:], strict=False) if p[1] != q[1]]
    if not edges:
        return []
    ys = [p[1] for p, q in edges] + [q[1] for p, q in edges]
    bottom, top = min(ys), max(ys)
    lines: list[list[Point]] = []
    row = 0
    y = bottom + interval / 2
    while y < top - _EPSILON:
        xs = sorted(_crossings(edges, y))
        pieces = [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2) if xs[i + 1] > xs[i]]
        if row % 2:  # return line: from right to left
            pieces = [(b, a) for a, b in reversed(pieces)]
        y_mm = round(y, 6)
        lines += [[(round(a, 6), y_mm), (round(b, 6), y_mm)] for a, b in pieces]
        row += 1
        y = bottom + interval * (row + 0.5)
    return lines


def _crossings(edges: Iterable[tuple[Point, Point]], y: float) -> list[float]:
    """X coordinates where the horizontal line ``y`` crosses the edges (bottom included, top
    excluded)."""
    xs = []
    for (x0, y0), (x1, y1) in edges:
        if min(y0, y1) <= y < max(y0, y1):
            xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
    return xs


def scan_interval(segments: Iterable[Segment]) -> float | None:
    """Interval of a received scan (mm, to a tenth of a µm), or None if there is none.

    Gap between two neighbouring lit lines, horizontal (or vertical if there are no
    horizontal ones: "Work Mode 3", step in X). Ask for it on a Fill layer only: for a cut
    outline, it would be the gap between its sides, which means nothing.

    Coordinates in a file are in µm: an interval such as 0.127 mm (200 DPI) gives gaps from
    0.126 to 0.128 mm. If all gaps are within 1 µm of their mean over the whole height, that
    mean is returned; otherwise (hole, separate bands), the most frequent gap.
    """
    segments = [s for s in segments if s.laser_on]
    rows = sorted({round(s.y0, 3) for s in segments if s.y0 == s.y1 and s.x0 != s.x1})
    if len(rows) < 2:
        rows = sorted({round(s.x0, 3) for s in segments if s.x0 == s.x1 and s.y0 != s.y1})
    gaps = [round(b - a, 3) for a, b in zip(rows, rows[1:], strict=False)]
    if not gaps:
        return None
    mean = (rows[-1] - rows[0]) / len(gaps)
    if all(abs(gap - mean) <= 0.001 + _EPSILON for gap in gaps):
        return round(mean, 4)
    return Counter(gaps).most_common(1)[0][0]
