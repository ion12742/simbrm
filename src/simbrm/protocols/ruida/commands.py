"""The Ruida commands the simulator needs, as data classes.

Each class knows:
- ``PREFIX``: its header bytes (the first one always has bit 7 set);
- ``FIELDS``: the ordered list of its parameters, with their kind of encoding.

A single table is used to write (encoder.py) and to read (parser.py): both stay consistent.
Codes and meanings: docs/RUIDA_PROTOCOL.md §5, based on MeerK40t (MIT license),
meerk40t/ruida/rdjob.py lines 50-219 and 755-1330, commit d511944.

**Raw** values of the file (integers): µm for lengths, µm/s for speeds, 0 to 16383 for
powers. The ``mm_per_s`` and ``percent`` properties give the display units. This way a
command written then read back is exactly the same.
"""

from dataclasses import dataclass
from typing import ClassVar

from simbrm.protocols.ruida import codec
from simbrm.texts import N_, tr

# Field kinds: name → number of data bytes.
#   abs   : absolute coordinate in µm, signed 32 bits on 5 bytes
#   rel   : relative move in µm, signed 14 bits on 2 bytes
#   u8    : one data byte (layer number, mode) from 0 to 127
#   speed : raw speed in µm/s on 5 bytes (read as signed on 35 bits, rdjob.py:403-404)
#   power : raw power on 2 bytes, 100 % = 16383 (rdjob.py:316-318)
#   u35   : positive integer on 5 bytes (color, file checksum)
FIELD_SIZES = {"abs": 5, "rel": 2, "u8": 1, "speed": 5, "power": 2, "u35": 5}


@dataclass(frozen=True)
class Command:
    """Base class of all known commands."""

    PREFIX: ClassVar[bytes] = b""
    FIELDS: ClassVar[tuple[tuple[str, str], ...]] = ()
    DESCRIPTION: ClassVar[str] = ""

    @classmethod
    def size(cls) -> int:
        """Total length of the command in bytes (header + data)."""
        return len(cls.PREFIX) + sum(FIELD_SIZES[kind] for _, kind in cls.FIELDS)


# --- Moves, laser off (rdjob.py:52-57) -------------------------------------------------


@dataclass(frozen=True)
class MoveAbs(Command):
    PREFIX = b"\x88"
    FIELDS = (("x", "abs"), ("y", "abs"))
    DESCRIPTION = "déplacement absolu, laser éteint"
    x: int
    y: int


@dataclass(frozen=True)
class MoveRel(Command):
    PREFIX = b"\x89"
    FIELDS = (("dx", "rel"), ("dy", "rel"))
    DESCRIPTION = "déplacement relatif, laser éteint"
    dx: int
    dy: int


@dataclass(frozen=True)
class MoveRelX(Command):
    PREFIX = b"\x8a"
    FIELDS = (("dx", "rel"),)
    DESCRIPTION = "déplacement relatif en X, laser éteint"
    dx: int


@dataclass(frozen=True)
class MoveRelY(Command):
    PREFIX = b"\x8b"
    FIELDS = (("dy", "rel"),)
    DESCRIPTION = "déplacement relatif en Y, laser éteint"
    dy: int


# --- Cuts, laser on (rdjob.py:58-61) ----------------------------------------------------


@dataclass(frozen=True)
class CutAbs(Command):
    PREFIX = b"\xa8"
    FIELDS = (("x", "abs"), ("y", "abs"))
    DESCRIPTION = "coupe absolue, laser allumé"
    x: int
    y: int


@dataclass(frozen=True)
class CutRel(Command):
    PREFIX = b"\xa9"
    FIELDS = (("dx", "rel"), ("dy", "rel"))
    DESCRIPTION = "coupe relative, laser allumé"
    dx: int
    dy: int


@dataclass(frozen=True)
class CutRelX(Command):
    PREFIX = b"\xaa"
    FIELDS = (("dx", "rel"),)
    DESCRIPTION = "coupe relative en X, laser allumé"
    dx: int


@dataclass(frozen=True)
class CutRelY(Command):
    PREFIX = b"\xab"
    FIELDS = (("dy", "rel"),)
    DESCRIPTION = "coupe relative en Y, laser allumé"
    dy: int


# --- Powers and speeds (rdjob.py:70-99) -------------------------------------------------


@dataclass(frozen=True)
class PowerMin(Command):
    PREFIX = b"\xc6\x01"
    FIELDS = (("raw", "power"),)
    DESCRIPTION = "puissance min du laser 1, calque courant"
    raw: int

    @property
    def percent(self) -> float:
        """Power in % (for display)."""
        return codec.power_to_percent(self.raw)


@dataclass(frozen=True)
class PowerMax(Command):
    PREFIX = b"\xc6\x02"
    FIELDS = (("raw", "power"),)
    DESCRIPTION = "puissance max du laser 1, calque courant"
    raw: int

    @property
    def percent(self) -> float:
        """Power in % (for display)."""
        return codec.power_to_percent(self.raw)


@dataclass(frozen=True)
class LayerPowerMin(Command):
    PREFIX = b"\xc6\x31"
    FIELDS = (("layer", "u8"), ("raw", "power"))
    DESCRIPTION = "puissance min du laser 1 d'un calque"
    layer: int
    raw: int

    @property
    def percent(self) -> float:
        """Power in % (for display)."""
        return codec.power_to_percent(self.raw)


@dataclass(frozen=True)
class LayerPowerMax(Command):
    PREFIX = b"\xc6\x32"
    FIELDS = (("layer", "u8"), ("raw", "power"))
    DESCRIPTION = "puissance max du laser 1 d'un calque"
    layer: int
    raw: int

    @property
    def percent(self) -> float:
        """Power in % (for display)."""
        return codec.power_to_percent(self.raw)


@dataclass(frozen=True)
class Speed(Command):
    PREFIX = b"\xc9\x02"
    FIELDS = (("um_per_s", "speed"),)
    DESCRIPTION = "vitesse du calque courant"
    um_per_s: int

    @property
    def mm_per_s(self) -> float:
        """Speed in mm/s (for display)."""
        return codec.raw_to_mm_per_s(self.um_per_s)


@dataclass(frozen=True)
class LayerSpeed(Command):
    PREFIX = b"\xc9\x04"
    FIELDS = (("layer", "u8"), ("um_per_s", "speed"))
    DESCRIPTION = "vitesse d'un calque"
    layer: int
    um_per_s: int

    @property
    def mm_per_s(self) -> float:
        """Speed in mm/s (for display)."""
        return codec.raw_to_mm_per_s(self.um_per_s)


# --- Layers (rdjob.py:102-125) ----------------------------------------------------------


@dataclass(frozen=True)
class LayerEnd(Command):
    PREFIX = b"\xca\x01\x00"
    DESCRIPTION = "fin de calque"


@dataclass(frozen=True)
class WorkMode1(Command):
    """Work Mode 1: MeerK40t writes it just before selecting a **raster image** layer,
    when the step is in Y (rdjob.py:103 and 1524-1531; driver.py:189-191: only for an
    image, not for its vector hatches).

    The simulator infers from it that the layer selected next (CA 02) is a Fill: treating it
    as the LightBurn Fill is **assumed**, to be confirmed on a real capture.
    """

    PREFIX = b"\xca\x01\x01"
    DESCRIPTION = "mode de travail 1 (balayage, supposé)"


@dataclass(frozen=True)
class WorkMode3(Command):
    """Work Mode 3: like ``WorkMode1``, when the step is in X (rdjob.py:105, 1527)."""

    PREFIX = b"\xca\x01\x03"
    DESCRIPTION = "mode de travail 3 (balayage, supposé)"


@dataclass(frozen=True)
class SelectLayer(Command):
    PREFIX = b"\xca\x02"
    FIELDS = (("layer", "u8"),)
    DESCRIPTION = "choix du calque"
    layer: int


@dataclass(frozen=True)
class LayerColor(Command):
    PREFIX = b"\xca\x06"
    FIELDS = (("layer", "u8"), ("color", "u35"))
    DESCRIPTION = "couleur d'un calque (R | G<<8 | B<<16)"
    layer: int
    color: int


@dataclass(frozen=True)
class MaxLayer(Command):
    """Number of the last layer. Assumed: LightBurn also numbers layers from 0."""

    PREFIX = b"\xca\x22"
    FIELDS = (("layer", "u8"),)
    DESCRIPTION = "numéro du dernier calque"
    layer: int


@dataclass(frozen=True)
class LayerMode(Command):
    """Work mode of a layer.

    0 = Line (MeerK40t rdjob.py:1468), confirmed by real LightBurn files.
    """

    PREFIX = b"\xca\x41"
    FIELDS = (("layer", "u8"), ("mode", "u8"))
    DESCRIPTION = "mode de travail d'un calque"
    layer: int
    mode: int


# --- Job flow (rdjob.py:130-137, 173-177, 181, 196-199) ----------------------------------


@dataclass(frozen=True)
class EndOfFile(Command):
    PREFIX = b"\xd7"
    DESCRIPTION = "fin de fichier"


@dataclass(frozen=True)
class StartProcess(Command):
    PREFIX = b"\xd8\x00"
    DESCRIPTION = "début du travail"


@dataclass(frozen=True)
class RefPointMachineZero(Command):
    PREFIX = b"\xd8\x10"
    DESCRIPTION = "origine : zéro de la machine (Absolute Coords)"


@dataclass(frozen=True)
class RefPointAnchor(Command):
    PREFIX = b"\xd8\x11"
    DESCRIPTION = "origine : point d'ancrage (User Origin, supposé)"


@dataclass(frozen=True)
class RefPointCurrent(Command):
    PREFIX = b"\xd8\x12"
    DESCRIPTION = "origine : position courante (Current Position)"


@dataclass(frozen=True)
class RefPointSet(Command):
    """Set the reference point (no parameter, rdjob.py:207, 1271)."""

    PREFIX = b"\xf0"
    DESCRIPTION = "point de référence fixé"


@dataclass(frozen=True)
class FileSum(Command):
    PREFIX = b"\xe5\x05"
    FIELDS = (("total", "u35"),)
    DESCRIPTION = "somme du fichier"
    total: int


@dataclass(frozen=True)
class SetAbsolute(Command):
    PREFIX = b"\xe6\x01"
    DESCRIPTION = "coordonnées absolues"


@dataclass(frozen=True)
class BlockEnd(Command):
    PREFIX = b"\xe7\x00"
    DESCRIPTION = "fin de bloc"


@dataclass(frozen=True)
class JobTopLeft(Command):
    PREFIX = b"\xe7\x03"
    FIELDS = (("x", "abs"), ("y", "abs"))
    DESCRIPTION = "coin « haut-gauche » du travail"
    x: int
    y: int


@dataclass(frozen=True)
class JobBottomRight(Command):
    PREFIX = b"\xe7\x07"
    FIELDS = (("x", "abs"), ("y", "abs"))
    DESCRIPTION = "coin « bas-droit » du travail"
    x: int
    y: int


@dataclass(frozen=True)
class DocumentMinPoint(Command):
    PREFIX = b"\xe7\x50"
    FIELDS = (("x", "abs"), ("y", "abs"))
    DESCRIPTION = "point min du document"
    x: int
    y: int


@dataclass(frozen=True)
class DocumentMaxPoint(Command):
    PREFIX = b"\xe7\x51"
    FIELDS = (("x", "abs"), ("y", "abs"))
    DESCRIPTION = "point max du document"
    x: int
    y: int


@dataclass(frozen=True)
class LayerMinPoint(Command):
    PREFIX = b"\xe7\x52"
    FIELDS = (("layer", "u8"), ("x", "abs"), ("y", "abs"))
    DESCRIPTION = "borne min d'un calque"
    layer: int
    x: int
    y: int


@dataclass(frozen=True)
class LayerMaxPoint(Command):
    PREFIX = b"\xe7\x53"
    FIELDS = (("layer", "u8"), ("x", "abs"), ("y", "abs"))
    DESCRIPTION = "borne max d'un calque"
    layer: int
    x: int
    y: int


@dataclass(frozen=True)
class Unknown(Command):
    """Unrecognised (or malformed) command: kept as is, never executed."""

    DESCRIPTION = "commande inconnue"
    raw: bytes
    reason: str = N_("inconnue")  # translated at display time


@dataclass(frozen=True)
class Ignored(Command):
    """Command recognised but **without effect** in the simulator.

    LightBurn writes many of them (laser 2 settings, repeats, elements…): they change
    nothing in what the program simulates. Recognising them avoids dozens of "unknown
    command" warnings at each send. Kept as is (``raw``), with its meaning (``meaning``,
    based on MeerK40t).
    """

    DESCRIPTION = "commande reconnue, sans effet dans le simulateur"
    raw: bytes
    meaning: str = ""


# Commands without effect found in real LightBurn 2.2.01 files (BRM profile, captures of
# 11/11/2026): header → (total length in bytes, meaning).
# Lengths measured on these files; meanings based on MeerK40t (MIT license), rdjob.py,
# commit d511944, lines given.
IGNORED_COMMANDS: dict[bytes, tuple[int, str]] = {
    b"\xc6\x12": (7, N_("délai d'allumage du laser (rdjob.py:886)")),
    b"\xc6\x13": (7, N_("délai d'extinction du laser (rdjob.py:889)")),
    b"\xc6\x21": (4, N_("puissance min du laser 2, calque courant (rdjob.py:898)")),
    b"\xc6\x22": (4, N_("puissance max du laser 2, calque courant (rdjob.py:902)")),
    b"\xc6\x41": (5, N_("puissance min du laser 2 d'un calque (rdjob.py:931)")),
    b"\xc6\x42": (5, N_("puissance max du laser 2 d'un calque (rdjob.py:935)")),
    b"\xc6\x50": (4, N_("puissance de traversée, laser 1 (rdjob.py:938)")),
    b"\xc6\x51": (4, N_("puissance de traversée, laser 2 (rdjob.py:941)")),
    b"\xca\x01\x10": (3, N_("appareil du calque : 0 (rdjob.py:995)")),
    # Air assist per layer, a layer setting in LightBurn: in the three files of 11/11/2026,
    # off for Fill layers, on for Line layers. Not simulated yet: the simulator's air is the
    # panel peripheral, read at job start.
    b"\xca\x01\x12": (3, N_("air assisté coupé pour le calque (rdjob.py:999)")),
    b"\xca\x01\x13": (3, N_("air assisté allumé pour le calque (rdjob.py:1001)")),
    b"\xca\x01\x30": (3, N_("décalage du laser 2 désactivé (rdjob.py:1005)")),
    b"\xca\x03": (3, N_("démarrage du tube laser (rdjob.py:1012)")),
    b"\xda\x01": (14, N_("écriture d'une case mémoire du contrôleur (rdjob.py:1114)")),
    b"\xe7\x04": (16, N_("répétition du travail (rdjob.py:1150)")),
    b"\xe7\x05": (3, N_("sens du tableau de copies (rdjob.py:1153)")),
    b"\xe7\x06": (12, N_("répétition de l'avance (rdjob.py:1157)")),
    b"\xe7\x08": (16, N_("tableau de copies (rdjob.py:1170)")),
    b"\xe7\x13": (12, N_("point min du tableau de copies (rdjob.py:1188)")),
    b"\xe7\x17": (12, N_("point max du tableau de copies (rdjob.py:1192)")),
    b"\xe7\x23": (12, N_("ajout au tableau de copies (rdjob.py:1196)")),
    b"\xe7\x24": (3, N_("miroir du tableau de copies (rdjob.py:1199)")),
    b"\xe7\x37": (12, N_("espacement du tableau de copies (rdjob.py:1212)")),
    b"\xe7\x38": (3, N_("pause automatique de l'avance (rdjob.py:1215)")),
    b"\xe7\x54": (8, N_("décalage de plume (rdjob.py:1244)")),
    b"\xe7\x55": (8, N_("décalage de calque (rdjob.py:1248)")),
    b"\xe7\x60": (3, N_("numéro de l'élément courant (rdjob.py:1252)")),
    b"\xe7\x61": (13, N_("borne min étendue d'un calque (rdjob.py:1257)")),
    b"\xe7\x62": (13, N_("borne max étendue d'un calque (rdjob.py:1262)")),
    b"\xea": (2, N_("début du tableau de copies (rdjob.py:1268)")),
    b"\xeb": (1, N_("fin du tableau de copies (rdjob.py:1270)")),
    b"\xf1\x00": (3, N_("dernier numéro d'élément (rdjob.py:1276)")),
    b"\xf1\x01": (3, N_("dernier numéro de nom d'élément (rdjob.py:1279)")),
    b"\xf1\x02": (3, N_("découpe par blocs (rdjob.py:1282)")),
    b"\xf1\x03": (12, N_("décalage d'affichage (rdjob.py:1286)")),
    b"\xf2\x00": (3, N_("numéro de l'élément (rdjob.py:1295)")),
    b"\xf2\x01": (3, N_("numéro du nom de l'élément (rdjob.py:1298)")),
    b"\xf2\x02": (12, N_("nom de l'élément (rdjob.py:1301)")),
    b"\xf2\x03": (12, N_("point min de l'élément (rdjob.py:1305)")),
    b"\xf2\x04": (12, N_("point max de l'élément (rdjob.py:1309)")),
    b"\xf2\x05": (16, N_("copies de l'élément (rdjob.py:1318)")),
    b"\xf2\x06": (12, N_("ajout aux copies de l'élément (rdjob.py:1322)")),
    b"\xf2\x07": (3, N_("miroir des copies de l'élément (rdjob.py:1325)")),
}

# Ignored commands that **would change the path** if they did not have their neutral value:
# copies (E7 04, E7 08, F2 05: first two 2-byte fields = number of copies in X and in Y,
# rdjob.py:1142-1150, 1162-1170, 1310-1318) and offsets (E7 54/55: axis then coordinate,
# rdjob.py:1240-1248; F1 03: x then y, rdjob.py:1283-1286). In the real files: 1 × 1 copies
# and zero offsets.
_COPIES = (b"\xe7\x04", b"\xe7\x08", b"\xf2\x05")
_AXIS_OFFSETS = (b"\xe7\x54", b"\xe7\x55")
_XY_OFFSETS = (b"\xf1\x03",)


def ignored_warning(command: Ignored) -> str | None:
    """Warning if an ignored command asks for copies or an offset, which the simulator does
    not do; None if its value is neutral (or has no effect on the path)."""
    raw = command.raw
    if raw[:2] in _COPIES:
        counts = (codec.decode_u14(raw[2:4]), codec.decode_u14(raw[4:6]))
        if counts != (1, 1):
            return tr(
                "{meaning} : {x} × {y} copies demandées, non simulées",
                meaning=tr(command.meaning), x=counts[0], y=counts[1],
            )
    elif raw[:2] in _AXIS_OFFSETS:
        if codec.decode_s32(raw[3:8]) != 0:
            return tr("{meaning} : décalage non nul, non simulé", meaning=tr(command.meaning))
    elif raw[:2] in _XY_OFFSETS:
        if codec.decode_s32(raw[2:7]) or codec.decode_s32(raw[7:12]):
            return tr("{meaning} : décalage non nul, non simulé", meaning=tr(command.meaning))
    return None


# All known commands, indexed by their header.
KNOWN_COMMANDS: tuple[type[Command], ...] = (
    MoveAbs, MoveRel, MoveRelX, MoveRelY,
    CutAbs, CutRel, CutRelX, CutRelY,
    PowerMin, PowerMax, LayerPowerMin, LayerPowerMax, Speed, LayerSpeed,
    LayerEnd, WorkMode1, WorkMode3, SelectLayer, LayerColor, MaxLayer, LayerMode,
    EndOfFile, StartProcess, RefPointMachineZero, RefPointAnchor, RefPointCurrent,
    RefPointSet, FileSum, SetAbsolute, BlockEnd, JobTopLeft, JobBottomRight,
    DocumentMinPoint, DocumentMaxPoint, LayerMinPoint, LayerMaxPoint,
)  # fmt: skip

BY_PREFIX: dict[bytes, type[Command]] = {cls.PREFIX: cls for cls in KNOWN_COMMANDS}


def field_values(command: Command) -> list[object]:
    """Parameter values of a command, in the order of ``FIELDS``."""
    return [getattr(command, name) for name, _ in command.FIELDS]
