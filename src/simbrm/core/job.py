"""Common model of a cutting job, independent of the machine and of the input format.

A **job** (``Job``) contains:
- **layers** (``Layer``): settings (Line/Fill mode, speed, powers, passes);
- **strokes** (``Stroke``) **in execution order**: each stroke is a sequence of continuous
  **segments**, all laser on or all laser off, and carries the number of its layer.
  ``Layer.strokes`` gives the strokes of a layer, in the same order.

Keeping the real order is essential: the head animation and the time computation chain the
segments as the machine executes them, even when layers alternate.
Units: mm, mm/s, %.

``inputs/ruida_job.job_from_ruida`` converts a list of Ruida commands (protocols/ruida) into
a job; inputs/gcode.py does the same for G-code.
"""

from dataclasses import dataclass, field, replace
from enum import Enum
from math import hypot


class CutMode(Enum):
    """Layer mode, as in LightBurn: Line (vector cut or engraving) or Fill."""

    LINE = "Line"
    FILL = "Fill"


class StartFrom(Enum):
    """Job origin, the LightBurn "Start From" ([FL] fab lab training guide §4, [FL+] fab lab
    advanced guide).

    In a Ruida file: D8 10 / D8 11 / D8 12 (MeerK40t rdjob.py:135-137, "Machine
    Zero/Absolute Position", "Anchor Point", "Current Position"). Assumed (inferred, not a
    MeerK40t fact): "Anchor Point" = User Origin. Also assumed: LightBurn does write these
    commands, and in User Origin and Current Position the file coordinates start from the
    job origin ("Job Origin"; so they can be negative). To be confirmed on a LightBurn .rd
    saved in each of the three modes.
    """

    ABSOLUTE = "Absolute Coords"  # machine zero
    USER_ORIGIN = "User Origin"  # point set with the Origin key
    CURRENT_POSITION = "Current Position"  # head position at start


@dataclass(frozen=True)
class Segment:
    """A straight-line move, from (x0, y0) to (x1, y1), in mm."""

    x0: float
    y0: float
    x1: float
    y1: float
    laser_on: bool

    @property
    def length(self) -> float:
        """Segment length in mm."""
        return hypot(self.x1 - self.x0, self.y1 - self.y0)


@dataclass
class Stroke:
    """Sequence of continuous segments of one layer, all laser on or all laser off."""

    layer: int
    laser_on: bool
    segments: list[Segment] = field(default_factory=list)

    @property
    def length(self) -> float:
        return sum(s.length for s in self.segments)

    def continues_with(self, layer: int, segment: Segment) -> bool:
        """True if the segment extends this stroke: same layer, same laser state, no jump."""
        if self.layer != layer or self.laser_on != segment.laser_on or not self.segments:
            return False
        last = self.segments[-1]
        return (last.x1, last.y1) == (segment.x0, segment.y0)


@dataclass
class Layer:
    """A layer: its settings, and its strokes (in execution order)."""

    index: int
    mode: CutMode = CutMode.LINE
    speed: float = 0.0
    power_min: float = 0.0
    power_max: float = 0.0
    # Number of passes. Assumed: no known Ruida command carries it; LightBurn probably
    # repeats the geometry for each pass (to be confirmed). So the value stays 1 for a .rd
    # file, and the lengths are not multiplied by it.
    passes: int = 1
    color: int = 0
    strokes: list[Stroke] = field(default_factory=list)

    def repeats(self) -> tuple[int, int]:
        """Number of times the layer strokes are cut: (least repeated, most repeated). The
        same lit segment, in either direction, to within a µm, counts several times.
        Assumed: this is how LightBurn repeats the geometry for several passes. Known limit:
        segments that partly overlap (a circle redone from another point, two halves of a
        line) are not recognised. (1, 1) with no repetition and no stroke."""
        counts: dict[tuple, int] = {}
        for s in self.segments(laser_on=True):
            a, b = (round(s.x0, 3), round(s.y0, 3)), (round(s.x1, 3), round(s.y1, 3))
            key = (a, b) if a <= b else (b, a)
            counts[key] = counts.get(key, 0) + 1
        return (min(counts.values(), default=1), max(counts.values(), default=1))

    def segments(self, laser_on: bool | None = None) -> list[Segment]:
        """Layer segments in order; filtered by ``laser_on`` if it is given."""
        return [
            s
            for stroke in self.strokes
            for s in stroke.segments
            if laser_on is None or s.laser_on == laser_on
        ]


@dataclass
class Job:
    """A complete job: layers (sorted by number) and strokes in execution order."""

    layers: list[Layer] = field(default_factory=list)
    strokes: list[Stroke] = field(default_factory=list)
    name: str = ""
    warnings: list[str] = field(default_factory=list)
    # Where the job comes from: "ruida" (.rd file, sent by LightBurn), "gcode", or ""
    # (built by hand, tests). The error checker uses it (Power Min).
    source: str = ""
    # Job origin. Assumed: Absolute Coords when the file does not say.
    start_from: StartFrom = StartFrom.ABSOLUTE

    def layer(self, index: int) -> Layer:
        """The layer with this number, created if it does not exist yet (list kept sorted)."""
        for layer in self.layers:
            if layer.index == index:
                return layer
        layer = Layer(index)
        self.layers.append(layer)
        self.layers.sort(key=lambda item: item.index)
        return layer

    def add_segment(self, layer_index: int, segment: Segment) -> None:
        """Add a segment at the end of the job.

        It extends the last stroke if it is of the same layer, the same laser state and
        starts at its end; otherwise a new stroke begins.
        """
        if not self.strokes or not self.strokes[-1].continues_with(layer_index, segment):
            stroke = Stroke(layer_index, segment.laser_on)
            self.strokes.append(stroke)
            self.layer(layer_index).strokes.append(stroke)
        self.strokes[-1].segments.append(segment)

    def shifted(self, dx: float, dy: float) -> "Job":
        """Copy of the job moved by (dx, dy) mm: same layers and settings, same strokes."""
        # ``replace`` keeps every field of the job, including those added later.
        moved = replace(
            self,
            layers=[replace(layer, strokes=[]) for layer in self.layers],
            strokes=[],
            warnings=list(self.warnings),
        )
        for stroke in self.strokes:
            copy = Stroke(stroke.layer, stroke.laser_on, [
                Segment(s.x0 + dx, s.y0 + dy, s.x1 + dx, s.y1 + dy, s.laser_on)
                for s in stroke.segments
            ])  # fmt: skip
            moved.strokes.append(copy)
            moved.layer(stroke.layer).strokes.append(copy)  # layer created if missing
        return moved

    def segments(self, laser_on: bool | None = None) -> list[Segment]:
        """All segments in execution order (filtered by laser state if asked)."""
        return [
            s
            for stroke in self.strokes
            for s in stroke.segments
            if laser_on is None or s.laser_on == laser_on
        ]

    @property
    def cut_length(self) -> float:
        """Length travelled with the laser on (mm)."""
        return sum(s.length for s in self.segments(laser_on=True))

    @property
    def travel_length(self) -> float:
        """Length travelled with the laser off (mm)."""
        return sum(s.length for s in self.segments(laser_on=False))

    def bounds(self, laser_on: bool | None = True) -> tuple[float, float, float, float] | None:
        """Bounds (min x, min y, max x, max y) in mm of the chosen segments (lit by default).

        Returns None if there is no segment.
        """
        xs: list[float] = []
        ys: list[float] = []
        for s in self.segments(laser_on):
            xs += [s.x0, s.x1]
            ys += [s.y0, s.y1]
        if not xs:
            return None
        return min(xs), min(ys), max(xs), max(ys)
