"""Draw the neutral application icon ``src/simbrm/ui/app.ico`` with QPainter.

The picture is a generic motif: a laser head sending its beam onto a plate, with the line it
has already cut. No logo, no brand, no name: this icon can be published with the code. The
simulator uses it when the machine's own icon (``brm.ico``) is not installed.

Usage, from the root of the repository:
    .venv\\Scripts\\python.exe tools/make_icon.py [output.ico]

The ICO file holds one PNG image per size (16 to 256 pixels), as Windows reads it since
Windows Vista (Microsoft documentation, "Icons", ICO file format with PNG images). Each size
is drawn again, not scaled down, so that thin lines stay visible in the small sizes.
"""

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no window is needed to draw

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QBrush,
    QColor,
    QGuiApplication,
    QImage,
    QPainter,
    QPen,
    QPolygonF,
    QRadialGradient,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "src" / "simbrm" / "ui" / "app.ico"
SIZES = (16, 24, 32, 48, 64, 128, 256)
DESIGN = 256.0  # the drawing is described on a 256 x 256 grid, then scaled to each size

PLATE = "#d8b67c"  # light plywood
PLATE_EDGE = "#9c7539"
CUT_LINE = "#3b2a1a"  # burnt line already cut
HEAD = "#4a5260"
HEAD_DARK = "#2f343d"
BEAM = "#e53935"


def _pen(color: QColor, width: float) -> QPen:
    """Solid pen with flat ends (the beam stops exactly at the nozzle and at the plate)."""
    return QPen(QBrush(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)


def draw(size: int) -> QImage:
    """The icon drawn at ``size`` x ``size`` pixels, on a transparent background."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / DESIGN, size / DESIGN)
    # Lines keep at least about 1.5 pixel in the small sizes.
    min_width = 1.5 * DESIGN / size

    # Plate, seen slightly from above (a parallelogram), with its edge.
    plate = QPolygonF([QPointF(40, 170), QPointF(216, 170), QPointF(244, 228), QPointF(12, 228)])
    painter.setPen(QPen(QColor(PLATE_EDGE), max(6.0, min_width)))
    painter.setBrush(QColor(PLATE))
    painter.drawPolygon(plate)

    # Line already cut, ending at the spot of the beam.
    painter.setPen(
        QPen(QColor(CUT_LINE), max(9.0, min_width), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    )
    painter.drawLine(QPointF(58, 202), QPointF(128, 202))

    # Beam: a soft glow, then the bright core.
    glow = QColor(BEAM)
    glow.setAlpha(90)
    painter.setPen(_pen(glow, max(26.0, 2.5 * min_width)))
    painter.drawLine(QPointF(128, 112), QPointF(128, 200))
    painter.setPen(_pen(QColor(BEAM), max(10.0, min_width)))
    painter.drawLine(QPointF(128, 112), QPointF(128, 200))

    # Spot where the beam touches the plate.
    spot = QRadialGradient(QPointF(128, 202), 30)
    spot.setColorAt(0.0, QColor("#ffffff"))
    spot.setColorAt(0.35, QColor("#ffcc66"))
    spot.setColorAt(1.0, QColor(255, 120, 0, 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(spot))
    painter.drawEllipse(QPointF(128, 202), 30, 30)

    # Laser head: body, then the nozzle that narrows towards the plate.
    painter.setPen(QPen(QColor(HEAD_DARK), max(5.0, min_width)))
    painter.setBrush(QColor(HEAD))
    painter.drawRoundedRect(QRectF(90, 14, 76, 66), 10, 10)
    nozzle = QPolygonF([QPointF(102, 80), QPointF(154, 80), QPointF(138, 114), QPointF(118, 114)])
    painter.setBrush(QColor(HEAD_DARK))
    painter.drawPolygon(nozzle)
    painter.end()
    return image


def png_bytes(image: QImage) -> bytes:
    """The image encoded as PNG."""
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


def ico_bytes(images: list[QImage]) -> bytes:
    """An ICO file holding ``images`` as PNG entries.

    Layout: a 6-byte header (reserved 0, type 1 = icon, image count), one 16-byte entry per
    image (width, height, colour count, reserved, planes, bits per pixel, data size, data
    offset), then the PNG data. A width or height of 256 is written as 0.
    """
    pngs = [png_bytes(image) for image in images]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries = b""
    for image, png in zip(images, pngs, strict=True):
        side = image.width() if image.width() < 256 else 0
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    return header + entries + b"".join(pngs)


def main(argv: list[str] | None = None) -> int:
    """Draw every size and write the ICO file (default: ``src/simbrm/ui/app.ico``)."""
    args = sys.argv[1:] if argv is None else argv
    output = Path(args[0]) if args else DEFAULT_OUTPUT
    _app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    output.write_bytes(ico_bytes([draw(size) for size in SIZES]))
    print(f"icon written: {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
