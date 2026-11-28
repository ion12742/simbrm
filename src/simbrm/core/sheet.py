"""Virtual sheet placed on the bed.

A **sheet**: a material (identifier from materials/materials.yaml), its thickness, its size
and its position on the bed (corner with the smallest x and y, in mm, like the job; on
screen, the top-right corner on the BRM, machine zero at the back right). The simulator
uses it to report a job that goes beyond the sheet (error checker) and for autofocus (sheet
height).

Assumed (to be confirmed): default size 600 × 400 mm, placed at the bed zero; only one sheet
at a time; the sheet stays inside the bed; moving or resizing the sheet after a cut places a
new sheet (the cut line and the marks disappear); no move during a cut.
"""

from dataclasses import dataclass, replace

from simbrm.texts import tr

DEFAULT_SIZE = (600.0, 400.0)  # mm, assumed
MIN_SIZE_MM = 10.0


class SheetError(ValueError):
    """Impossible sheet (message in French)."""


@dataclass(frozen=True)
class Sheet:
    """A sheet: material, thickness, position and size (mm)."""

    material_id: str
    thickness: float
    x: float = 0.0
    y: float = 0.0
    width: float = DEFAULT_SIZE[0]
    height: float = DEFAULT_SIZE[1]
    label: str = ""  # readable material name (« contreplaqué 3,5 mm »), for display

    def contains_box(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        """Does the rectangle (x0, y0)–(x1, y1) fit on the sheet?"""
        eps = 1e-6
        return (
            x0 >= self.x - eps and y0 >= self.y - eps
            and x1 <= self.x + self.width + eps and y1 <= self.y + self.height + eps
        )  # fmt: skip

    def placed(self, x: float, y: float, area: tuple[float, float]) -> "Sheet":
        """The sheet moved to (x, y), brought back inside the bed ``area`` (mm)."""
        x = min(max(x, 0.0), max(0.0, area[0] - self.width))
        y = min(max(y, 0.0), max(0.0, area[1] - self.height))
        return replace(self, x=x, y=y)


def make_sheet(
    material_id: str,
    thickness: float,
    area: tuple[float, float],
    size: tuple[float, float] = DEFAULT_SIZE,
    position: tuple[float, float] = (0.0, 0.0),
    label: str = "",
) -> Sheet:
    """A checked sheet: size of at least ``MIN_SIZE_MM``, fitting inside the bed."""
    width, height = size
    if width < MIN_SIZE_MM or height < MIN_SIZE_MM:
        raise SheetError(tr("plaque d'au moins {size:g} × {size:g} mm", size=MIN_SIZE_MM))
    if width > area[0] or height > area[1]:
        raise SheetError(
            tr(
                "plaque de {width:g} × {height:g} mm : plus grande que le plateau "
                "{bed_x:g} × {bed_y:g} mm",
                width=width, height=height, bed_x=area[0], bed_y=area[1],
            )
        )  # fmt: skip
    if thickness <= 0:
        raise SheetError(tr("épaisseur positive"))
    return Sheet(material_id, thickness, 0.0, 0.0, width, height, label).placed(*position, area)
