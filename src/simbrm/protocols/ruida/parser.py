"""Reading of Ruida commands: bytes → list of typed commands (classes of commands.py).

Principle (docs/RUIDA_PROTOCOL.md §4): a command byte has bit 7 set, a data byte has it
cleared. So the stream is cut before each byte ≥ 0x80, then each chunk is recognised by its
header in the ``commands.BY_PREFIX`` table.

An unknown or malformed command never stops the reading: it becomes ``Unknown``, a warning
is added, and the reading goes on. A command of ``commands.IGNORED_COMMANDS`` (written by
LightBurn, without effect here) becomes ``Ignored``, without a warning.

Splitting rewritten from MeerK40t (MIT license, Copyright (c) 2021 meerk40t),
meerk40t/ruida/rdjob.py lines 419-431, commit d511944.
"""

from dataclasses import dataclass, field

from simbrm.protocols.ruida import codec
from simbrm.protocols.ruida.commands import (
    BY_PREFIX,
    FIELD_SIZES,
    IGNORED_COMMANDS,
    Command,
    Ignored,
    LayerSpeed,
    Speed,
    Unknown,
)
from simbrm.protocols.ruida.scramble import DEFAULT_MAGIC, NO_SCRAMBLE, guess_magic, unscramble
from simbrm.texts import N_, tr

# Known keys tried when the histogram is wrong (docs/RUIDA_PROTOCOL.md §3): plain file,
# common key 0x88, 0x11 (634XG), 0x38, and 0x13: key of LightBurn 2.2.01 with the official
# BRM profile (Pro 1300), found on the captures of 11/11/2026 against the simulator.
# LightBurn then showed "RDC6445G found". Key of the real BRM: assumed the same, not read
# on the machine.
KNOWN_KEYS = (NO_SCRAMBLE, DEFAULT_MAGIC, 0x11, 0x38, 0x13)

# Possible header lengths, from longest to shortest: "CA 01 00" (end of layer) must be
# recognised before "CA 01 …", which is not in the table.
_PREFIX_LENGTHS = sorted({len(prefix) for prefix in BY_PREFIX}, reverse=True)
_IGNORED_LENGTHS = sorted({len(prefix) for prefix in IGNORED_COMMANDS}, reverse=True)


@dataclass
class ParseResult:
    """Result of a reading: the commands in order, and the warnings."""

    commands: list[Command] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    magic: int | None = None

    @property
    def unknown_count(self) -> int:
        """Number of unrecognised commands (kept as ``Unknown``)."""
        return sum(isinstance(c, Unknown) for c in self.commands)


def split_commands(plain: bytes) -> list[bytes]:
    """Cut a plain stream into chunks that each start with a byte ≥ 0x80.

    Leading data bytes (before any command) form a separate first chunk, which will be
    reported as unknown.
    """
    chunks = []
    start = 0
    for i, value in enumerate(plain):
        if value >= 0x80 and i != start:
            chunks.append(bytes(plain[start:i]))
            start = i
    if start < len(plain):
        chunks.append(bytes(plain[start:]))
    return chunks


def _decode_field(kind: str, data: bytes) -> object:
    """Read a parameter according to its kind (see commands.FIELD_SIZES)."""
    if kind == "abs":
        return codec.decode_s32(data)
    if kind == "rel":
        return codec.decode_s14(data)
    if kind == "u8":
        return data[0]
    if kind == "speed":
        # µm/s, signed on 35 bits as in MeerK40t (rdjob.py:403-404).
        return codec.decode_s35(data)
    if kind == "power":
        return codec.decode_u14(data)
    if kind == "u35":
        return codec.decode_u35(data)
    raise ValueError(f"genre de champ inconnu : {kind}")


def decode_command(chunk: bytes) -> Command:
    """A chunk (one plain command) → the typed command, ``Ignored`` (recognised, without
    effect in the simulator) or ``Unknown``."""
    if not chunk or chunk[0] < 0x80:
        return Unknown(bytes(chunk), tr("données hors commande"))
    for length in _PREFIX_LENGTHS:
        cls = BY_PREFIX.get(bytes(chunk[:length]))
        if cls is None:
            continue
        if len(chunk) != cls.size():
            return Unknown(
                bytes(chunk),
                tr(
                    "longueur {length} au lieu de {size} ({name})",
                    length=len(chunk), size=cls.size(), name=cls.__name__,
                ),
            )  # fmt: skip
        values = []
        offset = len(cls.PREFIX)
        for _, kind in cls.FIELDS:
            size = FIELD_SIZES[kind]
            values.append(_decode_field(kind, chunk[offset : offset + size]))
            offset += size
        return cls(*values)
    # Commands recognised but without effect: kept, without a warning.
    for length in _IGNORED_LENGTHS:
        known = IGNORED_COMMANDS.get(bytes(chunk[:length]))
        if known is None:
            continue
        size, meaning = known
        if len(chunk) != size:
            return Unknown(
                bytes(chunk),
                tr(
                    "longueur {length} au lieu de {size} ({name})",
                    length=len(chunk), size=size, name=tr(meaning),
                ),
            )  # fmt: skip
        return Ignored(bytes(chunk), meaning)
    return Unknown(bytes(chunk))


def parse_plain(plain: bytes) -> ParseResult:
    """Read a stream of **plain** commands."""
    result = ParseResult()
    offset = 0
    for chunk in split_commands(plain):
        command = decode_command(chunk)
        if isinstance(command, Unknown):
            result.warnings.append(
                tr(
                    "octet {offset} : commande ignorée, {reason} : {raw}",
                    offset=offset, reason=tr(command.reason), raw=chunk.hex(" "),
                )
            )  # fmt: skip
        elif isinstance(command, Speed | LayerSpeed) and command.um_per_s < 0:
            # Read as signed like MeerK40t; a negative speed makes no sense: it is kept,
            # with a warning.
            result.warnings.append(
                tr(
                    "octet {offset} : vitesse négative ({speed} µm/s)",
                    offset=offset, speed=command.um_per_s,
                )
            )  # fmt: skip
        result.commands.append(command)
        offset += len(chunk)
    return result


def parse_scrambled(data: bytes, magic: int | None = None) -> ParseResult:
    """Read a **scrambled** stream.

    - .rd file: the key can be guessed by histogram (``magic=None``), which works on a whole
      file where byte 0 dominates; a warning recalls the guessed key.
    - UDP packet: too short to guess; pass the known key (0x88 by default, or the one
      detected on the DA 00 05 7E command, docs/RUIDA_PROTOCOL.md §3).
    - Dense file: with many small relative moves, byte 0 no longer dominates and the
      histogram is wrong. If the guessed key leaves unknown commands, the known keys
      (``KNOWN_KEYS``: plain, 0x88, 0x11, 0x38, 0x13, docs/RUIDA_PROTOCOL.md §3) are also
      tried; the reading that leaves the fewest is kept (on a tie, the guessed key).
      Limit: a dense file scrambled with an unknown key is still rejected.
    """
    guessed = magic is None
    if guessed:
        magic = guess_magic(data)
    if magic is None:
        return ParseResult(magic=None)
    result = parse_plain(unscramble(data, magic))
    result.magic = magic
    if not guessed:
        return result
    how = N_("par histogramme")
    for key in KNOWN_KEYS:
        if not result.unknown_count:
            break
        if key == magic:
            continue
        other = parse_plain(unscramble(data, key))
        if other.unknown_count < result.unknown_count:
            result, how = other, N_("clé connue, l'histogramme se trompait")
            result.magic = key
    label = tr("fichier en clair") if result.magic == NO_SCRAMBLE else f"0x{result.magic:02X}"
    result.warnings.insert(0, tr("clé devinée ({how}) : {key}", how=tr(how), key=label))
    return result
