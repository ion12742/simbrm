"""Virtual material test grid.

Like the LightBurn material test: a grid of small cut squares, the **speed** changes from one
column to the next and the **power** from one row to the next. Each square has its own layer,
hence its own result on the sheet (sim/material_model.py): after the cut, the grid shows at a
glance the "through", "not through" and "burnt edges" areas for the loaded material.

Layout: the first column has the lowest speed, the first row the lowest power; the square
(column c, row r) is layer ``r × columns + c``. The squares are cut row by row, X increasing.
On the BRM (machine zero at the back right), X grows to the left on screen: speeds therefore
increase to the left, and the power labels are to the right of the rows.

To read the cut grid, uncut **labels** (``grid_labels``) show the speed above each column and
the power on the smallest-X side of each row.

Assumed: values spread evenly between the minimum and the maximum, at least 0.1 apart;
Power Min of each square equal to its Power Max; a single pass; at most 10 × 10 squares
(100 layers; to be confirmed: maximum number of layers in an .rd file and how the LightBurn
material test encodes them); grid placed in absolute coordinates (Absolute Coords); default
maximum speed = recommended BRM cutting speed (60 mm/s, profile).
"""

from dataclasses import dataclass

from simbrm.core.job import Job, Segment
from simbrm.texts import N_, tr

MAX_CELLS_PER_SIDE = 10


class GridError(ValueError):
    """Impossible grid settings (message in French)."""


@dataclass(frozen=True)
class GridSpec:
    """Settings of a test grid (mm, mm/s, %)."""

    speed_min: float = 10.0
    # Value outside the profile; the window offers the recommended cutting speed of the profile.
    speed_max: float = 60.0
    speed_count: int = 5
    power_min: float = 20.0
    power_max: float = 100.0
    power_count: int = 5
    cell_mm: float = 10.0  # side of a square
    gap_mm: float = 3.0  # gap between two squares
    origin: tuple[float, float] = (100.0, 100.0)  # corner of the first square (assumed)


def spread(low: float, high: float, count: int) -> list[float]:
    """``count`` evenly spaced values from ``low`` to ``high`` (rounded to one decimal)."""
    if count == 1:
        return [round(low, 1)]
    step = (high - low) / (count - 1)
    return [round(low + i * step, 1) for i in range(count)]


def grid_size(spec: GridSpec) -> tuple[float, float]:
    """Width and height of the grid (mm)."""
    pitch = spec.cell_mm + spec.gap_mm
    return (
        spec.speed_count * pitch - spec.gap_mm,
        spec.power_count * pitch - spec.gap_mm,
    )


def check(spec: GridSpec, area: tuple[float, float] | None = None) -> None:
    """Raise GridError if the settings are impossible; with ``area`` (work area, mm), also if
    the grid leaves it."""
    for name, count in ((N_("vitesses"), spec.speed_count), (N_("puissances"), spec.power_count)):
        if not 1 <= count <= MAX_CELLS_PER_SIDE:
            raise GridError(
                tr("nombre de {name} : de 1 à {maximum}", name=tr(name), maximum=MAX_CELLS_PER_SIDE)
            )
    if not 0 < spec.speed_min <= spec.speed_max:
        raise GridError(tr("vitesses : il faut 0 < minimum ≤ maximum"))
    if not 0 < spec.power_min <= spec.power_max <= 100:
        raise GridError(tr("puissances : il faut 0 < minimum ≤ maximum ≤ 100 %"))
    for name, low, high, count in (
        (N_("vitesses"), spec.speed_min, spec.speed_max, spec.speed_count),
        (N_("puissances"), spec.power_min, spec.power_max, spec.power_count),
    ):
        if count > 1 and (high - low) / (count - 1) < 0.1 - 1e-9:
            raise GridError(
                tr("{name} : écart trop petit (au moins 0,1 d'un carré à l'autre)", name=tr(name))
            )
    if spec.cell_mm <= 0 or spec.gap_mm < 0:
        raise GridError(tr("taille des carrés positive, espace positif ou nul"))
    if area is not None:
        width, height = grid_size(spec)
        x0, y0 = spec.origin
        if x0 < 0 or y0 < 0 or x0 + width > area[0] or y0 + height > area[1]:
            raise GridError(
                tr(
                    "la grille ({width:g} × {height:g} mm depuis ({x0:g} ; {y0:g})) sort de la "
                    "zone de travail {x:g} × {y:g} mm",
                    width=width, height=height, x0=x0, y0=y0, x=area[0], y=area[1],
                )
            )  # fmt: skip


def build_grid_job(spec: GridSpec, area: tuple[float, float] | None = None) -> Job:
    """The grid job: one closed square per layer, laser-off moves between the squares.
    GridError if the settings are impossible or if the grid leaves ``area``."""
    check(spec, area)
    job = Job(name=tr("grille de test matériau"))
    speeds = spread(spec.speed_min, spec.speed_max, spec.speed_count)
    powers = spread(spec.power_min, spec.power_max, spec.power_count)
    x0, y0 = spec.origin
    pitch = spec.cell_mm + spec.gap_mm
    last: tuple[float, float] | None = None
    for row, power in enumerate(powers):
        for col, speed in enumerate(speeds):
            index = row * len(speeds) + col
            layer = job.layer(index)
            layer.speed, layer.power_max, layer.power_min = speed, power, power
            left, top = x0 + col * pitch, y0 + row * pitch
            corners = [
                (left, top), (left + spec.cell_mm, top),
                (left + spec.cell_mm, top + spec.cell_mm), (left, top + spec.cell_mm),
                (left, top),
            ]  # fmt: skip
            if last is not None:
                job.add_segment(index, Segment(*last, left, top, laser_on=False))
            for (ax, ay), (bx, by) in zip(corners, corners[1:], strict=False):
                job.add_segment(index, Segment(ax, ay, bx, by, laser_on=True))
            last = (left, top)
    return job


# Label size (bed mm): readable once the bed view is zoomed on the grid.
LABEL_MM = 3.0


def grid_labels(spec: GridSpec) -> list[tuple[float, float, str]]:
    """Grid labels (not cut): (x, y, text) in mm, text corner at the smallest x and y (the bed
    view keeps it readable, ui/bed.py). Speeds above the columns ("mm/s" once), powers before
    the first column (smaller X)."""
    x0, y0 = spec.origin
    pitch = spec.cell_mm + spec.gap_mm
    # Speeds: the number alone above each column (a 10 mm square is too narrow for the unit),
    # and "mm/s" once, at the start of the label row.
    labels = [(x0 - 5 * LABEL_MM, y0 - 2 * LABEL_MM, "mm/s")]
    labels += [
        (x0 + col * pitch, y0 - 2 * LABEL_MM, f"{speed:g}")
        for col, speed in enumerate(spread(spec.speed_min, spec.speed_max, spec.speed_count))
    ]
    labels += [
        (x0 - 5 * LABEL_MM, y0 + row * pitch + spec.cell_mm / 2 - LABEL_MM / 2, f"{power:g} %")
        for row, power in enumerate(spread(spec.power_min, spec.power_max, spec.power_count))
    ]
    return labels
