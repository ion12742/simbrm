"""Writing of Ruida commands and .rd files (minimal version, for the sample files).

Two levels:
1. ``encode_command``: a command (class of commands.py) → plain bytes;
2. ``build_job`` / ``write_rd``: layers of paths in mm → list of commands → scrambled .rd
   file, in the order described by docs/RUIDA_PROTOCOL.md §6.

The file content follows the order written by MeerK40t (MIT license, rdjob.py:1401-1554,
commit d511944), reduced to the commands the simulator needs. A real LightBurn file contains
other commands: the parser must ignore them without crashing.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from simbrm.protocols.ruida import codec
from simbrm.protocols.ruida.commands import (
    BlockEnd,
    Command,
    CutAbs,
    CutRel,
    CutRelX,
    CutRelY,
    DocumentMaxPoint,
    DocumentMinPoint,
    EndOfFile,
    FileSum,
    Ignored,
    JobBottomRight,
    JobTopLeft,
    LayerColor,
    LayerEnd,
    LayerMaxPoint,
    LayerMinPoint,
    LayerMode,
    LayerPowerMax,
    LayerPowerMin,
    LayerSpeed,
    MaxLayer,
    MoveAbs,
    PowerMax,
    PowerMin,
    RefPointMachineZero,
    RefPointSet,
    SelectLayer,
    SetAbsolute,
    Speed,
    StartProcess,
    Unknown,
    WorkMode1,
    field_values,
)
from simbrm.protocols.ruida.scramble import DEFAULT_MAGIC, scramble

# "Line" layer mode (MeerK40t rdjob.py:1468), confirmed by real LightBurn files
# (tests/fixtures/real/README.md).
MODE_LINE = 0


def _encode_field(kind: str, value: object) -> bytes:
    """Encode a parameter according to its kind (see commands.FIELD_SIZES)."""
    if kind == "abs":
        return codec.encode_s32(int(value))
    if kind == "rel":
        return codec.encode_s14(int(value))
    if kind == "u8":
        if not 0 <= int(value) <= 0x7F:
            raise ValueError(f"octet de donnée hors limites : {value} (0 à 127)")
        return bytes([int(value)])
    if kind == "speed":
        return codec.encode_u35(codec.check_speed_raw(int(value)))
    if kind == "power":
        return codec.encode_u14(codec.check_power_raw(int(value)))
    if kind == "u35":
        return codec.encode_u35(int(value))
    raise ValueError(f"genre de champ inconnu : {kind}")


def encode_command(command: Command) -> bytes:
    """A command → its plain bytes (header then parameters)."""
    if isinstance(command, Unknown | Ignored):
        return bytes(command.raw)
    data = [command.PREFIX]
    for (_, kind), value in zip(command.FIELDS, field_values(command), strict=True):
        data.append(_encode_field(kind, value))
    return b"".join(data)


def encode_commands(commands: Iterable[Command]) -> bytes:
    """A sequence of commands → plain bytes, joined end to end."""
    return b"".join(encode_command(c) for c in commands)


@dataclass
class LayerSpec:
    """Simple description of a layer: settings and paths (lists of points in mm).

    Given in workshop units (mm/s, %); ``build_job`` converts them to raw values.
    """

    index: int
    speed: float
    power_min: float
    power_max: float
    color: int
    paths: list[list[tuple[float, float]]] = field(default_factory=list)
    mode: int = MODE_LINE
    # Fill: "Work Mode 1" is written before the layer selection, as MeerK40t does for a scan
    # (assumed for LightBurn); ``paths`` then holds the scan lines.
    fill: bool = False


def _to_um(value_mm: float) -> int:
    """Millimetres → whole micrometres (the unit of Ruida files)."""
    return round(value_mm * 1000)


def _path_commands(path: Sequence[tuple[float, float]]) -> list[Command]:
    """A path → an absolute move to its start, then one cut per segment.

    A short segment is written as relative (more compact), a long one as absolute, like
    MeerK40t (rdjob.py:1577-1595). But unlike MeerK40t (absolute if |d| > 8192), we stay
    within the true relative limits, −8192 to +8191 µm: +8192 would be read back as −8192.
    """
    if not path:
        return []
    x, y = _to_um(path[0][0]), _to_um(path[0][1])
    commands: list[Command] = [MoveAbs(x, y)]
    for point in path[1:]:
        nx, ny = _to_um(point[0]), _to_um(point[1])
        dx, dy = nx - x, ny - y
        if dx == 0 and dy == 0:
            continue
        fits = codec.REL_MIN <= dx <= codec.REL_MAX and codec.REL_MIN <= dy <= codec.REL_MAX
        if not fits:
            commands.append(CutAbs(nx, ny))
        elif dy == 0:
            commands.append(CutRelX(dx))
        elif dx == 0:
            commands.append(CutRelY(dy))
        else:
            commands.append(CutRel(dx, dy))
        x, y = nx, ny
    return commands


def _bounds(points: Iterable[tuple[float, float]]) -> tuple[int, int, int, int]:
    """Bounds (min x, min y, max x, max y) in µm of a set of points in mm."""
    xs, ys = [], []
    for px, py in points:
        xs.append(_to_um(px))
        ys.append(_to_um(py))
    if not xs:
        return 0, 0, 0, 0
    return min(xs), min(ys), max(xs), max(ys)


def _raw_settings(layer: LayerSpec) -> tuple[int, int, int]:
    """Settings of a layer as raw values: speed in µm/s, min and max powers."""
    return (
        codec.mm_per_s_to_raw(layer.speed),
        codec.percent_to_power(layer.power_min),
        codec.percent_to_power(layer.power_max),
    )


def build_job(layers: Sequence[LayerSpec]) -> list[Command]:
    """Layers → the list of commands of a file, from the header to the end of file.

    Order (docs/RUIDA_PROTOCOL.md §6): header and bounds, layer table, paths of each layer,
    file checksum, end of file. The "top-left" / "bottom-right" corners are written
    (min x, min y) / (max x, max y): assumed, MeerK40t writes them swapped in X because of
    its "Flip X" (rdjob.py:1419-1420).
    """
    if not layers:
        raise ValueError("un travail doit contenir au moins un calque")
    indexes = [layer.index for layer in layers]
    if len(set(indexes)) != len(indexes):
        raise ValueError(f"numéro de calque en double : {indexes}")
    all_points = [p for layer in layers for path in layer.paths for p in path]
    min_x, min_y, max_x, max_y = _bounds(all_points)

    commands: list[Command] = [
        RefPointMachineZero(),
        SetAbsolute(),
        RefPointSet(),
        StartProcess(),
        JobTopLeft(min_x, min_y),
        JobBottomRight(max_x, max_y),
        DocumentMinPoint(min_x, min_y),
        DocumentMaxPoint(max_x, max_y),
    ]
    for layer in layers:
        lx0, ly0, lx1, ly1 = _bounds(p for path in layer.paths for p in path)
        speed, power_min, power_max = _raw_settings(layer)
        commands += [
            LayerSpeed(layer.index, speed),
            LayerPowerMin(layer.index, power_min),
            LayerPowerMax(layer.index, power_max),
            LayerColor(layer.index, layer.color),
            LayerMode(layer.index, layer.mode),
            LayerMinPoint(layer.index, lx0, ly0),
            LayerMaxPoint(layer.index, lx1, ly1),
        ]
    commands.append(MaxLayer(max(layer.index for layer in layers)))

    for layer in layers:
        speed, power_min, power_max = _raw_settings(layer)
        if layer.fill:
            commands.append(WorkMode1())
        commands += [
            SelectLayer(layer.index),
            Speed(speed),
            PowerMin(power_min),
            PowerMax(power_max),
        ]
        for path in layer.paths:
            commands += _path_commands(path)
        commands += [BlockEnd(), LayerEnd()]

    # File checksum: plain bytes of everything before, plus 0xD7 for the end of file
    # (MeerK40t rdjob.py:631-632 and 1553).
    total = sum(encode_commands(commands)) + EndOfFile.PREFIX[0]
    commands += [FileSum(total), EndOfFile()]
    return commands


def write_rd(layers: Sequence[LayerSpec], magic: int = DEFAULT_MAGIC) -> bytes:
    """Layers → the content of a .rd file, scrambled with the given key."""
    return scramble(encode_commands(build_job(layers)), magic)
