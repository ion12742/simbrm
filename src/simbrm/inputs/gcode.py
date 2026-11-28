"""Input C (fallback): simplified G-code reader → ``Job``.

If the network link with LightBurn does not work, the job can be exported as G-code
(GRBL profile in LightBurn) and opened here. Only the commands the simulator needs are
read:

- ``G0`` rapid move (laser off); ``G1`` line; ``G2`` / ``G3`` clockwise / counterclockwise
  arc, centre given by ``I`` and ``J`` (offset from the start point);
- ``G20`` / ``G21`` inches / millimetres; ``G90`` / ``G91`` absolute / relative coordinates;
- ``F`` speed (mm/min, converted to mm/s); ``S`` power;
- ``M3`` / ``M4`` laser on (M4: dynamic power, treated as M3); ``M5`` off.

Assumed: ``S`` goes from 0 to 1000 for 100 % (GRBL default setting, ``$30=1000``); it can
be changed with ``s_max``. G-code has no layers: a layer is created for each pair (speed,
power rounded to the percent) met, in order of appearance (rounding avoids hundreds of
layers for a greyscale engraving).
G-code has no Power Min: it is taken equal to the S power (warning).
All moves go into the first layer (no effect: their speed is the travel speed).
Assumed (limit): a ``G1`` with the laser off (S0 or M5) is a move at travel speed, not at
F; fill times will therefore be a little short. Arcs are cut into segments of at most
``ARC_STEP_DEG`` degrees. Coordinates are taken as they are; the arc direction follows the
G-code convention (Y upwards: G2 clockwise).
Assumed: on the simulator bed (Y downwards, and X towards the left on the BRM: two flips),
a G2 therefore looks clockwise; the link between the G-code axes and the BRM axes is to be
confirmed. Everything else (other G and M, ``R`` arcs) is ignored with a warning; Z and
line numbers N are ignored silently. LightBurn writes "G00 G17 G40 G21 G54" at the top
(LightBurn forum): these codes are recognised.
"""

import math
import re
from pathlib import Path

from simbrm.core.job import Job, Segment
from simbrm.texts import tr

DEFAULT_S_MAX = 1000.0
ARC_STEP_DEG = 5.0
INCH_MM = 25.4

# A G-code word: a letter followed by a number (sign and decimals allowed).
_WORD = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
# Comment between parentheses (up to the end of line if not closed), or after ";".
_COMMENT = re.compile(r"\([^)]*(?:\)|$)|;.*")
_IGNORED_SILENTLY = {"G17", "G40", "G54", "G94", "M2", "M30", "M8", "M9", "G4"}
MAX_WARNINGS = 200
# Tolerance on the radius of an arc (start and end): 0.005 mm and 0.1 %, like GRBL (assumed).
ARC_TOLERANCE_MM, ARC_TOLERANCE_RATIO = 0.005, 0.001


def _number_text(value: float) -> str:
    """Number written without useless zeros ("G1", "S1000")."""
    return f"{value:g}"


class _Reader:
    """Reader state line after line (position, modes, settings)."""

    def __init__(self, name: str, s_max: float) -> None:
        self.job = Job(name=name, source="gcode")
        self.s_max = s_max
        self.x = self.y = 0.0
        self.absolute = True
        self.scale = 1.0  # 1 in millimetres, 25.4 in inches
        self.motion = "G0"  # active motion mode ("modal" G-code)
        self.feed = 0.0  # mm/s
        self.power = 0.0  # %
        self.laser = False  # M3/M4 active
        self.layers: dict[tuple[float, float], int] = {}
        self.dropped = 0  # warnings beyond the cap

    def warn(self, line_number: int, text: str) -> None:
        if len(self.job.warnings) < MAX_WARNINGS:
            self.job.warnings.append(tr("ligne {line} : {text}", line=line_number, text=text))
        else:
            self.dropped += 1

    def layer_index(self) -> int:
        """Layer of the current settings (created on first use; power to the nearest percent)."""
        key = (self.feed, float(round(self.power)))
        if key not in self.layers:
            index = len(self.layers)
            self.layers[key] = index
            layer = self.job.layer(index)
            layer.speed = self.feed
            layer.power_max = layer.power_min = key[1]
        return self.layers[key]

    def add(self, x1: float, y1: float, cut: bool) -> None:
        """Segment from the current position to (x1, y1); a cut goes in the settings layer."""
        if (x1, y1) != (self.x, self.y):
            index = self.layer_index() if cut else (min(self.layers.values()) if self.layers else 0)
            self.job.add_segment(index, Segment(self.x, self.y, x1, y1, laser_on=cut))
        self.x, self.y = x1, y1

    def arc(
        self, number: int, x1: float, y1: float, i: float, j: float, clockwise: bool, cut: bool
    ) -> None:
        """Arc from the current position to (x1, y1), centre offset by (i, j), in small segments."""
        cx, cy = self.x + i, self.y + j
        radius = math.hypot(i, j)
        gap = abs(math.hypot(x1 - cx, y1 - cy) - radius)
        if gap > ARC_TOLERANCE_MM and gap > ARC_TOLERANCE_RATIO * radius:
            self.warn(
                number,
                tr("arc incohérent : rayons de début et de fin écartés de {gap:.3f} mm", gap=gap),
            )
        start = math.atan2(self.y - cy, self.x - cx)
        end = math.atan2(y1 - cy, x1 - cx)
        sweep = end - start
        if clockwise and sweep >= 0:
            sweep -= 2 * math.pi
        elif not clockwise and sweep <= 0:
            sweep += 2 * math.pi
        steps = max(1, math.ceil(abs(math.degrees(sweep)) / ARC_STEP_DEG))
        for k in range(1, steps):
            angle = start + sweep * k / steps
            self.add(cx + radius * math.cos(angle), cy + radius * math.sin(angle), cut)
        self.add(x1, y1, cut)  # the last point exactly

    def line(self, number: int, text: str) -> None:
        words = [(letter.upper(), float(value)) for letter, value in _WORD.findall(text)]
        values: dict[str, float] = {}
        feed = None  # raw F, converted after reading G20/G21 (the word order does not matter)
        for letter, value in words:
            code = f"{letter}{_number_text(value)}"
            if letter == "G":
                if code in ("G0", "G1", "G2", "G3"):
                    self.motion = code
                elif code == "G20":
                    self.scale = INCH_MM
                elif code == "G21":
                    self.scale = 1.0
                elif code == "G90":
                    self.absolute = True
                elif code == "G91":
                    self.absolute = False
                elif code not in _IGNORED_SILENTLY:
                    self.warn(number, tr("{code} ignoré", code=code))
            elif letter == "M":
                if code in ("M3", "M4"):
                    self.laser = True
                elif code == "M5":
                    self.laser = False
                elif code not in _IGNORED_SILENTLY:
                    self.warn(number, tr("{code} ignoré", code=code))
            elif letter == "F":
                feed = value
            elif letter == "S":
                if not 0 <= value <= self.s_max:
                    limit = _number_text(self.s_max)
                    self.warn(
                        number,
                        tr(
                            "S{value} hors de 0-{limit}, borné",
                            value=_number_text(value), limit=limit,
                        ),
                    )  # fmt: skip
                self.power = max(0.0, min(100.0, value / self.s_max * 100))
            elif letter in "XYIJR":
                values[letter] = value
            elif letter not in "NZ":
                self.warn(number, tr("mot {word} ignoré", word=f"{letter}{_number_text(value)}"))
        if feed is not None:
            self.feed = feed * self.scale / 60  # mm/min (or inches/min) → mm/s
        if "X" in values or "Y" in values:
            self.move(number, values)
        elif self.motion in ("G2", "G3") and ("I" in values or "J" in values):
            self.warn(number, tr("arc sans X ni Y : ignoré"))

    def move(self, number: int, values: dict[str, float]) -> None:
        def target(axis: str, current: float) -> float:
            if axis not in values:
                return current
            value = values[axis] * self.scale
            return value if self.absolute else current + value

        x1, y1 = target("X", self.x), target("Y", self.y)
        cut = self.motion != "G0" and self.laser and self.power > 0
        if cut and self.feed <= 0:
            self.warn(number, tr("coupe sans vitesse F : le simulateur refusera Start"))
        if self.motion in ("G2", "G3"):
            if "R" in values:
                self.warn(number, tr("arc défini par R non géré : tracé en ligne droite"))
                self.add(x1, y1, cut)
                return
            i = values.get("I", 0.0) * self.scale
            j = values.get("J", 0.0) * self.scale
            self.arc(number, x1, y1, i, j, clockwise=self.motion == "G2", cut=cut)
        else:
            self.add(x1, y1, cut)


def job_from_gcode(text: str, name: str = "", s_max: float = DEFAULT_S_MAX) -> Job:
    """G-code text → ``Job`` (no exception on the content: warnings)."""
    if s_max <= 0:
        raise ValueError("s_max doit être positif")
    reader = _Reader(name, s_max)
    # Split on "\n" only: splitlines() would also split on other characters and shift the
    # line numbers.
    for number, raw in enumerate(text.split("\n"), start=1):
        line = _COMMENT.sub(" ", raw.rstrip("\r")).strip()
        if line and not line.startswith("%"):
            reader.line(number, line)
    if reader.dropped:
        reader.job.warnings.append(
            tr("… et {count} autre(s) avertissement(s)", count=reader.dropped)
        )
    if any(stroke.laser_on for stroke in reader.job.strokes):
        reader.job.warnings.append(
            tr("G-code : pas de Power Min dans le fichier, prise égale à la puissance S")
        )
    return reader.job


def load_gcode(path: str | Path, s_max: float = DEFAULT_S_MAX) -> Job:
    """Read a G-code file (UTF-8, or Latin-1 as fallback); same errors as ``open``."""
    path = Path(path)
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return job_from_gcode(text, path.name, s_max)
