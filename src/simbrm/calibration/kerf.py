"""Kerf comb and kerf calculation.

The **kerf** is the width of material removed by the beam. Classic method: cut a rectangle
into ``n`` strips of nominal width ``p``. There are ``n − 1`` inner cuts (one full kerf each)
and two edge cuts (half a kerf on the strip side, the other half in the scrap). Once detached
and pressed against each other, the strips therefore measure ``n × p − n × kerf``, hence:

    kerf = (nominal length − measured length) / n

(beam centred on the cut, no kerf offset in LightBurn). The simulator acts as the
**caliper** (reading to 1/100 mm); the student computes the kerf, then checks.

- Not through: the strips do not come off, nothing to measure; the cause is given
  (autofocus not done, power below the material minimum, or energy too low).
- Through: kerf of the material (``Material.kerf``).
- Burnt edges: wider kerf (× ``BURNT_KERF_FACTOR``).

Cut order: inner cuts first, outline last, so that the part does not move before the end
(common practice; LightBurn option not checked, assumed).

Assumed (to be replaced by a real measurement with this comb): the kerf of each material
(materials.yaml), the burnt-edge factor, a kerf that does not depend on speed or power as
long as the cut goes through without burning; strips at least 2 mm wide; comb at most
150 mm (range of a common caliper).
"""

from dataclasses import dataclass

from simbrm.core.job import CutMode, Job, Layer, Segment
from simbrm.core.profile import MachineProfile
from simbrm.sim.material_model import Material, Outcome, cut_outcome
from simbrm.texts import N_, tr
from simbrm.texts import decimal as _fr

BURNT_KERF_FACTOR = 1.5  # assumed: burnt edges = wider kerf
MIN_PIECE_MM = 2.0  # assumed: a narrower strip breaks or burns
MAX_CALIPER_MM = 150.0  # assumed: range of a common caliper
ASSUMED_NOTE = N_(
    "Valeur du simulateur supposée (kerf du matériau pas encore mesuré sur la BRM) ; sur la "
    "vraie machine, le kerf varie aussi avec la focale, la vitesse et la puissance."
)


class KerfError(ValueError):
    """Impossible comb settings, or impossible measurement (message in French)."""


@dataclass(frozen=True)
class KerfSpec:
    """Comb settings (mm, mm/s, %)."""

    pieces: int = 10  # number of strips
    piece_mm: float = 10.0  # nominal width of a strip
    height_mm: float = 30.0  # length of the strips
    speed: float = 40.0  # setting that cuts through 3.5 mm plywood (test on the real BRM)
    power: float = 95.0
    origin: tuple[float, float] = (100.0, 300.0)  # corner of the comb (assumed)

    @property
    def nominal_mm(self) -> float:
        """Nominal length of the pressed strips: n × p."""
        return self.pieces * self.piece_mm


@dataclass(frozen=True)
class Measurement:
    """Reading of the virtual caliper, and the kerf deduced from it."""

    outcome: Outcome
    measured_mm: float | None  # None: strips not detached
    kerf_mm: float | None
    cause: str = ""  # why the strips do not come off

    def reading(self, spec: KerfSpec) -> str:
        """What the student reads on the caliper (without the calculation)."""
        if self.measured_mm is None:
            return tr(
                "Les bandes ne se détachent pas ({outcome}) : {cause}",
                outcome=tr(self.outcome.value), cause=self.cause,
            )  # fmt: skip
        text = tr(
            "Bandes serrées : {measured} mm au pied à coulisse, pour {pieces} bandes de "
            "{piece:g} mm ({nominal:g} mm prévus). Calculez le kerf, puis « Vérifier ».",
            measured=_fr(self.measured_mm, 2), pieces=spec.pieces, piece=spec.piece_mm,
            nominal=spec.nominal_mm,
        )  # fmt: skip
        if self.outcome is Outcome.BURNT:
            text += tr(" Bords brûlés : le kerf est plus large qu'avec un bon réglage.")
        return text

    def answer(self, spec: KerfSpec) -> str:
        """The formula and the right result, with the warning about the assumed value."""
        if self.measured_mm is None or self.kerf_mm is None:
            return tr("Rien à calculer : les bandes ne se sont pas détachées.")
        return tr(
            "Kerf = ({nominal:g} − {measured}) / {pieces} = {kerf} mm. {note}",
            nominal=spec.nominal_mm, measured=_fr(self.measured_mm, 2), pieces=spec.pieces,
            kerf=_fr(self.kerf_mm, 3), note=tr(ASSUMED_NOTE),
        )  # fmt: skip

    def check_answer(self, spec: KerfSpec, value: float) -> str:
        """Is the kerf computed by the student right (to 1/1000 mm)?"""
        if self.kerf_mm is None:
            return self.answer(spec)
        verdict = tr("Juste") if abs(value - self.kerf_mm) < 0.0005 else tr("Pas tout à fait")
        return tr(
            "{verdict} : vous avez trouvé {value} mm. {answer}",
            verdict=verdict, value=_fr(value, 3), answer=self.answer(spec),
        )  # fmt: skip


def check(spec: KerfSpec, area: tuple[float, float] | None = None) -> None:
    """Raise KerfError if the comb is impossible or leaves the work area."""
    if not 2 <= spec.pieces <= 50:
        raise KerfError(tr("nombre de bandes : de 2 à 50"))
    if spec.piece_mm < MIN_PIECE_MM or spec.height_mm <= 0:
        raise KerfError(
            tr("bandes d'au moins {width:g} mm de large, longueur positive", width=MIN_PIECE_MM)
        )
    if spec.nominal_mm > MAX_CALIPER_MM:
        raise KerfError(
            tr(
                "bandes serrées de {nominal:g} mm : plus que la course du pied à coulisse "
                "({caliper:g} mm)",
                nominal=spec.nominal_mm, caliper=MAX_CALIPER_MM,
            )
        )  # fmt: skip
    if spec.speed <= 0 or not 0 < spec.power <= 100:
        raise KerfError(tr("vitesse positive, puissance de 0 à 100 %"))
    if area is not None:
        x0, y0 = spec.origin
        if x0 < 0 or y0 < 0 or x0 + spec.nominal_mm > area[0] or y0 + spec.height_mm > area[1]:
            raise KerfError(
                tr(
                    "le peigne ({width:g} × {height:g} mm) sort de la zone de travail "
                    "{x:g} × {y:g} mm",
                    width=spec.nominal_mm, height=spec.height_mm, x=area[0], y=area[1],
                )
            )  # fmt: skip


def build_kerf_job(spec: KerfSpec, area: tuple[float, float] | None = None) -> Job:
    """The comb (one layer): the cuts between the strips first, back and forth, then the
    outline of the rectangle."""
    check(spec, area)
    job = Job(name=tr("peigne de kerf"))
    layer = job.layer(0)
    layer.speed, layer.power_max, layer.power_min = spec.speed, spec.power, spec.power
    x0, y0 = spec.origin
    x1, y1 = x0 + spec.nominal_mm, y0 + spec.height_mm
    position: tuple[float, float] | None = None
    for i in range(1, spec.pieces):
        x = x0 + i * spec.piece_mm
        start, end = ((x, y0), (x, y1)) if i % 2 else ((x, y1), (x, y0))  # back and forth
        if position is not None:
            job.add_segment(0, Segment(*position, *start, laser_on=False))
        job.add_segment(0, Segment(*start, *end, laser_on=True))
        position = end
    outline = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    job.add_segment(0, Segment(*position, *outline[0], laser_on=False))
    for (ax, ay), (bx, by) in zip(outline, outline[1:], strict=False):
        job.add_segment(0, Segment(ax, ay, bx, by, laser_on=True))
    return job


def kerf_from_measure(nominal_mm: float, measured_mm: float, pieces: int) -> float:
    """Kerf (mm) from the measurement of the pressed strips."""
    if pieces <= 0:
        raise KerfError(tr("nombre de bandes positif"))
    return (nominal_mm - measured_mm) / pieces


def _cause(material: Material, layer: Layer, focus: bool) -> str:
    """Why the cut did not go through, and what to do."""
    if not focus:
        return tr("autofocus pas fait au lancement : Focus puis Enter, puis redécouper.")
    if layer.power_max < material.min_power:
        return tr(
            "puissance trop faible pour traverser ({power:g} % < {minimum:g} %) : augmenter la "
            "puissance, puis redécouper.",
            power=layer.power_max, minimum=material.min_power,
        )  # fmt: skip
    return tr(
        "énergie trop faible : vitesse plus lente ou puissance plus forte, puis redécouper."
    )


def measure(
    spec: KerfSpec,
    material: Material,
    profile: MachineProfile,
    layer: Layer,
    focus: bool,
    air: bool = True,
) -> Measurement:
    """Virtual caliper on the cut comb (settings, autofocus and air assist at start; without
    air, the edges burn sooner). ``cut_outcome`` is enough: the comb has no overlapping cut
    (otherwise ``run_outcome`` would be needed)."""
    if material.kerf is None:
        raise KerfError(
            tr("kerf inconnu pour « {material} » (materials.yaml)", material=material.label)
        )
    if layer.mode is CutMode.FILL:
        raise KerfError(tr("calque Fill : c'est une gravure, pas une découpe"))
    outcome = cut_outcome(material, profile, layer, focus, air)
    if outcome is Outcome.NOT_THROUGH:
        return Measurement(outcome, None, None, _cause(material, layer, focus))
    kerf = material.kerf * (BURNT_KERF_FACTOR if outcome is Outcome.BURNT else 1.0)
    measured = round(spec.nominal_mm - spec.pieces * kerf, 2)  # caliper to 1/100
    return Measurement(outcome, measured, kerf_from_measure(spec.nominal_mm, measured, spec.pieces))
