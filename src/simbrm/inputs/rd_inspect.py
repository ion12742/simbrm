"""Inspection tool for a .rd file: ``python -m simbrm.inputs.rd_inspect file.rd``
(the old command ``python -m simbrm.inspect`` still works).

Prints, in French, the scrambling key, each layer (mode, color, speed, powers, lengths),
the laser-on and laser-off lengths, and the bounds of the drawing.

Exit codes: 0 file read; 1 file cannot be opened; 2 missing argument.

Placed in ``inputs/``: at the package root, its old name ``inspect`` shadowed Python's
standard ``inspect`` module when the file itself was run.
"""

import argparse
import sys
from pathlib import Path

from simbrm.inputs.ruida_file import RdFile, load_rd
from simbrm.protocols.ruida.scramble import NO_SCRAMBLE
from simbrm.texts import color_text as _colour_text
from simbrm.texts import decimal as _number

# Maximum number of warnings shown; the others are only counted.
MAX_WARNINGS_SHOWN = 20


def _magic_text(rd: RdFile) -> str:
    """Scrambling key as text, marked "devinée" (guessed) when relevant."""
    if rd.magic is None:
        return "aucune (fichier vide)"
    if rd.magic == NO_SCRAMBLE:
        return "aucune (fichier en clair)"
    return f"0x{rd.magic:02X}" + (" (devinée)" if rd.magic_guessed else "")


def _mm(value: float) -> str:
    """Length in mm, to the nearest 0.01 mm."""
    return _number(value, 2) + " mm"


def report(rd: RdFile) -> str:
    """Readable report of a .rd file already read."""
    job = rd.job
    unknown = f" (dont {rd.unknown_count} inconnues)" if rd.unknown_count else ""
    lines = [
        f"Fichier : {rd.path.name}",
        f"Clé d'embrouillage : {_magic_text(rd)}",
        f"Commandes : {len(rd.commands)}{unknown}",
        f"Calques : {len(job.layers)}",
    ]
    for layer in job.layers:
        lit = layer.segments(laser_on=True)
        lines += [
            f"  Calque {layer.index} ({layer.mode.value}, couleur {_colour_text(layer.color)})",
            f"    vitesse {_number(layer.speed, 1)} mm/s ; "
            f"puissance max {_number(layer.power_max, 1)} % ; "
            f"min {_number(layer.power_min, 1)} % ; passages {layer.passes} (supposé)",
            f"    {len(lit)} segments allumés, {_mm(sum(s.length for s in lit))}",
        ]
    lines += [
        f"Longueur laser allumé : {_mm(job.cut_length)}",
        f"Longueur laser éteint : {_mm(job.travel_length)} "
        "(sans le trajet depuis la position de départ de la tête)",
    ]
    bounds = job.bounds()
    if bounds is None:
        lines.append("Bornes : aucun tracé allumé")
    else:
        x0, y0, x1, y1 = bounds
        lines.append(
            f"Bornes : X de {_mm(x0)} à {_mm(x1)}, Y de {_mm(y0)} à {_mm(y1)} "
            f"(largeur {_mm(x1 - x0)}, hauteur {_mm(y1 - y0)})"
        )
    if rd.warnings:
        lines.append(f"Avertissements ({len(rd.warnings)}) :")
        lines += [f"  - {w}" for w in rd.warnings[:MAX_WARNINGS_SHOWN]]
        if len(rd.warnings) > MAX_WARNINGS_SHOWN:
            lines.append(f"  … et {len(rd.warnings) - MAX_WARNINGS_SHOWN} autres")
    else:
        lines.append("Avertissements : aucun")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Read the command line, print the report; return the exit code."""
    parser = argparse.ArgumentParser(
        prog="python -m simbrm.inputs.rd_inspect",
        description="Inspecte un fichier .rd (Ruida) : calques, longueurs, bornes.",
    )
    parser.add_argument("path", type=Path, metavar="fichier", help="chemin du fichier .rd")
    args = parser.parse_args(argv)
    try:
        rd = load_rd(args.path)
    except (FileNotFoundError, IsADirectoryError) as error:
        print(f"Impossible d'ouvrir : {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"Impossible d'ouvrir {args.path} : {error.strerror or error}", file=sys.stderr)
        return 1
    print(report(rd))
    return 0


def run() -> int:
    """Command-line launch: redirected output without crashing, then ``main()``."""
    # Redirected output on Windows: the encoding may not know every character; replace
    # rather than crash (set here only, not when main() is imported).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    return main()


if __name__ == "__main__":
    sys.exit(run())
