"""Ruida commands → job (``Job``): used to read .rd files and the LightBurn link (kept
outside core/job.py, so that the core does not depend on the Ruida protocol)."""

from collections.abc import Iterable

from simbrm.core.job import CutMode, Job, Layer, Segment, StartFrom
from simbrm.protocols.ruida import commands as rd
from simbrm.texts import tr

# --- Conversion from Ruida commands --------------------------------------------------------

# Ruida layer mode (CA 41) → LightBurn mode: 0 = Line (MeerK40t rdjob.py:1468), 2 = Fill.
# Both found in real LightBurn 2.2.01 files, BRM profile (captures of 11/11/2026):
# "CA 41 n 00" for Line layers, "CA 41 n 02" for Fill.
_RUIDA_MODES = {0: CutMode.LINE, 2: CutMode.FILL}

_MOVES = (rd.MoveAbs, rd.MoveRel, rd.MoveRelX, rd.MoveRelY)
_CUTS = (rd.CutAbs, rd.CutRel, rd.CutRelX, rd.CutRelY)


def _target(command: rd.Command, x: int | None, y: int | None) -> tuple[int, int] | None:
    """End point (µm) of a move or a cut; None if the position is unknown."""
    if isinstance(command, rd.MoveAbs | rd.CutAbs):
        return command.x, command.y
    if x is None or y is None:
        return None
    return x + getattr(command, "dx", 0), y + getattr(command, "dy", 0)


def _set_setting(job: Job, layer: Layer, name: str, value: float, where: str) -> None:
    """Set the speed or a power of a layer; report if an already set value changes."""
    old = getattr(layer, name)
    if old not in (0.0, value):
        job.warnings.append(
            tr(
                "{where} : calque {layer}, {name} {old:g} remplacé par {value:g}",
                where=where, layer=layer.index, name=name, old=old, value=value,
            )
        )  # fmt: skip
    setattr(layer, name, value)


def job_from_ruida(
    commands: Iterable[rd.Command], name: str = "", report_unknown: bool = True
) -> Job:
    """Convert Ruida commands (in file order) into a job.

    ``report_unknown=False``: unknown commands are not reported again (useful when the
    parser already did it, so as not to count them twice).

    Rules (the "assumed" choices are to be confirmed on real captures):
    - the settings of the layer table (C9 04, C6 31/32, CA 06, CA 41) and those of the
      current layer (C9 02, C6 01/02, after CA 02) **replace** the previous value; a change
      of value is reported;
    - each move (88…8B) gives a laser-off segment, each cut (A8…AB) a laser-on segment, in
      the current layer, after the previous ones;
    - the first move starts from an unknown position (that of the head): it sets the
      position without creating a segment; a **cut** from an unknown position is reported;
    - assumed: the end of layer (CA 01 00) does not change the current layer;
    - the origin (D8 10, D8 11, D8 12) gives ``start_from``;
    - assumed (MeerK40t): "Work Mode 1" or "3" (CA 01 01, CA 01 03) announces that the
      layer selected next (CA 02) is a **Fill**; its scan lines are ordinary cuts;
    - assumed: the end of file (D7) stops the reading; what follows is reported and ignored;
    - a layer that has cuts but a zero or negative speed is reported: the motion
      computation will reject it.
    """
    job = Job(name=name, source="ruida")
    current: Layer | None = None
    x: int | None = None
    y: int | None = None
    fill_next = False  # "Work Mode" seen: the next selected layer is a Fill
    commands = list(commands)

    for position, command in enumerate(commands):
        where = tr("commande {number}", number=position)
        if isinstance(command, rd.EndOfFile):
            remaining = len(commands) - position - 1
            if remaining:
                job.warnings.append(
                    tr(
                        "{where} : {count} commande(s) après la fin de fichier, ignorée(s)",
                        where=where, count=remaining,
                    )
                )  # fmt: skip
            break
        if isinstance(command, rd.LayerSpeed):
            _set_setting(job, job.layer(command.layer), "speed", command.mm_per_s, where)
        elif isinstance(command, rd.LayerPowerMin):
            _set_setting(job, job.layer(command.layer), "power_min", command.percent, where)
        elif isinstance(command, rd.LayerPowerMax):
            _set_setting(job, job.layer(command.layer), "power_max", command.percent, where)
        elif isinstance(command, rd.LayerColor):
            job.layer(command.layer).color = command.color
        elif isinstance(command, rd.LayerMode):
            mode = _RUIDA_MODES.get(command.mode)
            if mode is None:
                job.warnings.append(
                    tr(
                        "{where} : mode de calque {mode} inconnu, Line supposé",
                        where=where, mode=command.mode,
                    )
                )  # fmt: skip
                mode = CutMode.LINE
            layer = job.layer(command.layer)
            # MeerK40t also writes "CA 41 … 00" for its raster layers (rdjob.py:1468): so
            # this code does not turn into Line a layer already announced Fill by "Work Mode".
            if not (mode is CutMode.LINE and layer.mode is CutMode.FILL):
                layer.mode = mode
        elif isinstance(command, rd.RefPointMachineZero):
            job.start_from = StartFrom.ABSOLUTE
        elif isinstance(command, rd.RefPointAnchor):
            job.start_from = StartFrom.USER_ORIGIN
        elif isinstance(command, rd.RefPointCurrent):
            job.start_from = StartFrom.CURRENT_POSITION
        elif isinstance(command, rd.WorkMode1 | rd.WorkMode3):
            fill_next = True
        elif isinstance(command, rd.LayerEnd) and fill_next:
            job.warnings.append(
                tr("{where} : « Work Mode » sans choix de calque, ignoré", where=where)
            )
            fill_next = False
        elif isinstance(command, rd.SelectLayer):
            current = job.layer(command.layer)
            if fill_next:
                current.mode = CutMode.FILL
                fill_next = False
        elif isinstance(command, rd.Speed | rd.PowerMin | rd.PowerMax):
            if current is None:
                job.warnings.append(tr("{where} : réglage avant tout calque, ignoré", where=where))
            elif isinstance(command, rd.Speed):
                _set_setting(job, current, "speed", command.mm_per_s, where)
            elif isinstance(command, rd.PowerMin):
                _set_setting(job, current, "power_min", command.percent, where)
            else:
                _set_setting(job, current, "power_max", command.percent, where)
        elif isinstance(command, _MOVES + _CUTS):
            is_cut = isinstance(command, _CUTS)
            target = _target(command, x, y)
            if target is None:
                job.warnings.append(
                    tr("{where} : déplacement relatif sans position connue, ignoré", where=where)
                )
                continue
            if x is None or y is None:
                if is_cut:
                    job.warnings.append(
                        tr(
                            "{where} : coupe depuis une position inconnue, segment ignoré",
                            where=where,
                        )
                    )
            elif target != (x, y):
                if current is None:
                    job.warnings.append(
                        tr("{where} : tracé hors calque, calque 0 supposé", where=where)
                    )
                    current = job.layer(0)
                job.add_segment(
                    current.index,
                    Segment(x / 1000, y / 1000, target[0] / 1000, target[1] / 1000, is_cut),
                )
            x, y = target
        elif isinstance(command, rd.Ignored):
            warning = rd.ignored_warning(command)
            if warning:
                job.warnings.append(tr("{where} : {warning}", where=where, warning=warning))
        elif isinstance(command, rd.Unknown) and report_unknown:
            job.warnings.append(
                tr(
                    "{where} : inconnue ({reason}), ignorée : {raw}",
                    where=where, reason=tr(command.reason), raw=command.raw.hex(" "),
                )
            )  # fmt: skip

    if fill_next:
        job.warnings.append(tr("« Work Mode » en fin de fichier, sans choix de calque, ignoré"))
    for layer in job.layers:
        if layer.segments(laser_on=True) and layer.speed <= 0:
            job.warnings.append(
                tr(
                    "calque {layer} : vitesse {speed:g} mm/s invalide pour une coupe",
                    layer=layer.index, speed=layer.speed,
                )
            )  # fmt: skip
    return job
