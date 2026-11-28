"""Focus ramp.

Method: the sheet is tilted with a **shim under the end of the line** (X+ side: the sheet is
``rise_mm`` higher there) and a straight line is engraved along the slope. The surface height
changes along the line; the line is **thinnest** where the surface is at the focal point. The
position of the thinnest line gives the focus offset.

Surface height at position ``x`` (relative to the middle, + = higher, so closer to the lens):
``h(x) = (x / length − ½) × shim``. The student reads the widths with the **magnifier**, finds
the thinnest line, computes ``h`` there (this is the focus offset), then checks. Positive
offset: the focal point is above the surface, the bed should go up (Z+ raises the bed,
[FL] fab lab training guide §4).

Model (assumed, to be confirmed and calibrated against a test on the real BRM):

- autofocus done **with the head at the middle of the line**: the focal point is at the
  surface there. The simulated autofocus sets the bed height, but the exact position of the
  head on the slope is not taken into account yet;
- the real machine offset at start (bed, sheet, focal point) is used when known; otherwise,
  without autofocus, the focal point is shifted by ``UNFOCUSED_SHIFT_MM`` (+3 mm);
- line width (Gaussian beam): ``w(d) = w0 × √(1 + (d / zR)²)``, ``d`` = distance from the
  focal point; ``w0`` approximated by the material kerf (in truth the kerf of a cut is not the
  diameter of the focal spot); ``zR`` = ``RAYLEIGH_MM`` = 1 mm, **unsourced order of
  magnitude** (with zR = π·w0²/(M²·λ), λ = 10.6 µm, it would need M² ≈ 3 for 0.2 mm);
- the magnifier reads every 10 mm, to the nearest 0.05 mm; a ramp whose height changes by
  more than 1 mm between two readings is refused (length ≥ 10 × shim);
- light engraving by default (100 mm/s, 20 %, assumed): the line must not cut through.
"""

from dataclasses import dataclass
from math import sqrt

from simbrm.core.job import Job, Segment
from simbrm.sim.material_model import Material
from simbrm.texts import N_, tr
from simbrm.texts import decimal as _fr

RAYLEIGH_MM = 1.0  # assumed: unsourced order of magnitude
UNFOCUSED_SHIFT_MM = 3.0  # assumed: focal point shift without autofocus
DEFAULT_SPOT_MM = 0.2  # assumed, if the material has no kerf
READING_STEP_MM = 10.0  # the magnifier reads every 10 mm
LOUPE_RESOLUTION_MM = 0.05  # the magnifier reads the width to the nearest 0.05 mm (assumed)
MAX_HEIGHT_STEP_MM = 1.0  # maximum height change between two readings
ASSUMED_NOTE = N_(
    "Modèle du simulateur supposé (pente droite, faisceau gaussien, longueur de Rayleigh "
    "1 mm non sourcée) ; à comparer à un vrai essai sur la BRM. Sur la vraie machine, un écart "
    "qui reste après l'autofocus vient du réglage de la distance de focale (lentille 50,8 mm, "
    "supposée), pas d'un autofocus à refaire."
)


class RampError(ValueError):
    """Impossible ramp settings (message in French)."""


@dataclass(frozen=True)
class RampSpec:
    """Ramp settings (mm, mm/s, %)."""

    length_mm: float = 100.0  # length of the engraved line
    rise_mm: float = 10.0  # shim under the end of the line (X+ side)
    speed: float = 100.0  # light engraving (assumed)
    power: float = 20.0  # assumed: does not cut through 3.5 mm plywood at 100 mm/s
    origin: tuple[float, float] = (100.0, 370.0)  # on the default sheet (assumed)

    def height(self, x: float) -> float:
        """Surface height at ``x`` mm from the start, relative to the middle (+ = higher)."""
        return (x / self.length_mm - 0.5) * self.rise_mm


@dataclass(frozen=True)
class RampReading:
    """Magnifier reading: line width along the line, and the right answer."""

    spec: RampSpec
    positions: tuple[float, ...]  # mm from the start of the line
    widths: tuple[float, ...]  # line width (mm), to the nearest 0.05 mm
    focus_offset_mm: float  # focus offset (+ = focal point above the surface)
    focus: bool  # autofocus done at start
    warning: str = ""  # for example: the line cut through

    @property
    def out_of_ramp(self) -> bool:
        """Is the focal point outside the ramp (thinnest line at the end of the line)?"""
        return abs(self.focus_offset_mm) > self.spec.rise_mm / 2

    def table(self) -> str:
        """What the student reads (fixed-width font)."""
        lines = [
            tr(
                "Cale de {rise} mm sous la fin de la ligne (côté X+).",
                rise=_fr(self.spec.rise_mm, 1),
            ),
            tr("Position (mm)   Largeur du trait (mm)"),
        ]
        lines += [
            f"{x:>12g}   {_fr(w, 2):>10}" for x, w in zip(self.positions, self.widths, strict=True)
        ]
        lines += [
            tr("Trouvez le trait le plus fin ; sa hauteur par rapport au milieu est"),
            tr(
                "h = (position / longueur − ½) × cale (+ = plus haut). Donnez h, puis "
                "« Vérifier »."
            ),
            tr("« Pas traversé » dans « Contrôle et matériau » est normal : c'est une gravure."),
        ]
        if self.warning:
            lines.append(self.warning)
        return "\n".join(lines)

    def check_answer(self, value: float) -> str:
        """Is the entered offset right (within half a height step, at least 0.5 mm)?"""
        if self.out_of_ramp:
            return (
                tr(
                    "Le trait le plus fin est au bout de la ligne : la focale est hors de la "
                    "rampe. Mettre une cale plus haute, puis regraver. "
                )
                + tr(ASSUMED_NOTE)
            )
        step = self.spec.rise_mm * READING_STEP_MM / self.spec.length_mm
        tolerance = max(0.5, step / 2)
        right = abs(value - self.focus_offset_mm) <= tolerance
        verdict = tr("Juste") if right else tr("Pas tout à fait")
        offset = self.focus_offset_mm
        if abs(offset) < 0.5:
            meaning = tr("la mise au point est bonne.")
        else:
            gap = _fr(abs(offset), 1)
            if offset > 0:
                meaning = tr(
                    "la focale est {gap} mm au-dessus de la surface (le lit devrait monter de "
                    "{gap} mm).",
                    gap=gap,
                )
            else:
                meaning = tr(
                    "la focale est {gap} mm au-dessous de la surface (le lit devrait descendre "
                    "de {gap} mm).",
                    gap=gap,
                )
            if not self.focus:
                meaning += tr(
                    " Cause : autofocus pas fait au lancement : Focus puis Enter (tête au milieu"
                    " de la ligne), puis regraver."
                )
        return tr(
            "{verdict} : vous avez trouvé {value} mm ; le trait le plus fin est à {offset} mm : "
            "{meaning} {note}",
            verdict=verdict, value=_fr(value, 1), offset=_fr(offset, 1), meaning=meaning,
            note=tr(ASSUMED_NOTE),
        )  # fmt: skip


def check(spec: RampSpec, area: tuple[float, float] | None = None) -> None:
    """Raise RampError if the ramp is impossible, unreadable or leaves the work area."""
    if not 20 <= spec.length_mm <= 500:
        raise RampError(tr("longueur de la ligne : de 20 à 500 mm"))
    if not 1 <= spec.rise_mm <= 30:
        raise RampError(tr("hauteur de la cale : de 1 à 30 mm"))
    if spec.rise_mm * READING_STEP_MM / spec.length_mm > MAX_HEIGHT_STEP_MM + 1e-9:
        raise RampError(
            tr(
                "pente trop forte pour la loupe : la ligne doit faire au moins 10 fois la "
                "hauteur de la cale"
            )
        )
    if spec.speed <= 0 or not 0 < spec.power <= 100:
        raise RampError(tr("vitesse positive, puissance de 0 à 100 %"))
    if area is not None:
        x0, y0 = spec.origin
        if x0 < 0 or y0 < 0 or x0 + spec.length_mm > area[0] or y0 > area[1]:
            raise RampError(
                tr(
                    "la ligne ({length:g} mm) sort de la zone de travail {x:g} × {y:g} mm",
                    length=spec.length_mm, x=area[0], y=area[1],
                )
            )  # fmt: skip


def build_ramp_job(spec: RampSpec, area: tuple[float, float] | None = None) -> Job:
    """The ramp: a single straight line (one layer), along the slope."""
    check(spec, area)
    job = Job(name=tr("rampe de focale"))
    layer = job.layer(0)
    layer.speed, layer.power_max, layer.power_min = spec.speed, spec.power, spec.power
    x0, y0 = spec.origin
    job.add_segment(0, Segment(x0, y0, x0 + spec.length_mm, y0, laser_on=True))
    return job


def line_width(defocus_mm: float, spot_mm: float) -> float:
    """Line width at ``defocus_mm`` from the focal point (Gaussian beam, assumed)."""
    return spot_mm * sqrt(1 + (defocus_mm / RAYLEIGH_MM) ** 2)


def _loupe(width: float) -> float:
    """Width read with the magnifier, to the nearest 0.05 mm."""
    return round(round(width / LOUPE_RESOLUTION_MM) * LOUPE_RESOLUTION_MM, 2)


def read_ramp(
    spec: RampSpec,
    material: Material | None,
    focus: bool,
    warning: str = "",
    defocus: float | None = None,
) -> RampReading:
    """Virtual magnifier on the engraved ramp (autofocus at start).

    ``defocus``: focus offset of the machine at start (``Machine.defocus``, + = surface too
    high), known when a sheet is in place. Here the offset is counted the other way
    (+ = focal point above the surface): shift = −defocus.
    Unknown: 0 with autofocus, ``UNFOCUSED_SHIFT_MM`` without (assumed).
    """
    spot = material.kerf if material is not None and material.kerf else DEFAULT_SPOT_MM
    if defocus is not None:
        shift = -defocus
    else:
        shift = 0.0 if focus else UNFOCUSED_SHIFT_MM
    count = int(spec.length_mm // READING_STEP_MM) + 1
    positions = tuple(i * READING_STEP_MM for i in range(count))
    widths = tuple(_loupe(line_width(spec.height(x) - shift, spot)) for x in positions)
    return RampReading(spec, positions, widths, shift, focus, warning)
