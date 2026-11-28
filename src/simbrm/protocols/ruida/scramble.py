"""Scrambling ("swizzle") of Ruida bytes and checksum of UDP packets.

A Ruida controller does not exchange commands in plain form: each byte is transformed with
a one-byte key ("magic"). This module does the transformation in both directions.

Rewritten from MeerK40t (MIT license, Copyright (c) 2021 meerk40t),
file meerk40t/ruida/rdjob.py, lines 434-505, commit d511944.
See docs/RUIDA_PROTOCOL.md §1 and §3.
"""

from functools import cache

# Most common key (MeerK40t emulator.py:41). The BRM key is assumed identical,
# to be confirmed with real captures.
DEFAULT_MAGIC = 0x88

# Special "no scrambling" key: bytes stay as they are. MeerK40t uses -1 the same way
# (rdjob.py:452-455) when a file is already plain.
NO_SCRAMBLE = -1


def _swap_bits_7_and_0(value: int) -> int:
    """Swap the most significant bit (7) and the least significant bit (0) of a byte."""
    bit7 = (value >> 7) & 1
    bit0 = value & 1
    middle = value & 0b0111_1110
    return (bit0 << 7) | middle | bit7


def scramble_byte(value: int, magic: int = DEFAULT_MAGIC) -> int:
    """Scramble a byte: swap bits 7 and 0, exclusive OR with the key, then + 1."""
    _check_byte(value, "octet")
    _check_byte(magic, "clé")
    return ((_swap_bits_7_and_0(value) ^ magic) + 1) & 0xFF


def unscramble_byte(value: int, magic: int = DEFAULT_MAGIC) -> int:
    """Inverse operation: - 1, exclusive OR with the key, then swap bits 7 and 0."""
    _check_byte(value, "octet")
    _check_byte(magic, "clé")
    return _swap_bits_7_and_0(((value - 1) & 0xFF) ^ magic)


@cache
def _tables(magic: int) -> tuple[bytes, bytes]:
    """Lookup tables of the 256 bytes (computed once per key)."""
    forward = bytes(scramble_byte(b, magic) for b in range(256))
    backward = bytes(unscramble_byte(b, magic) for b in range(256))
    return forward, backward


def scramble(data: bytes, magic: int = DEFAULT_MAGIC) -> bytes:
    """Scramble a sequence of bytes (plain commands → bytes sent to the controller).

    With the ``NO_SCRAMBLE`` key, the bytes are returned unchanged.
    """
    if magic == NO_SCRAMBLE and not isinstance(magic, bool):
        return bytes(data)
    _check_byte(magic, "clé")
    return bytes(data).translate(_tables(magic)[0])


def unscramble(data: bytes, magic: int = DEFAULT_MAGIC) -> bytes:
    """Unscramble a sequence of bytes (received bytes → plain commands).

    With the ``NO_SCRAMBLE`` key, the bytes are returned unchanged.
    """
    if magic == NO_SCRAMBLE and not isinstance(magic, bool):
        return bytes(data)
    _check_byte(magic, "clé")
    return bytes(data).translate(_tables(magic)[1])


def checksum(data: bytes) -> int:
    """Checksum of a UDP packet: sum of the bytes, modulo 65536.

    It covers the **already scrambled** bytes (MeerK40t udp_connection.py:145-147).
    """
    return sum(data) & 0xFFFF


def add_checksum(scrambled: bytes) -> bytes:
    """Prefix a scrambled packet with its checksum (2 bytes, most significant first)."""
    return checksum(scrambled).to_bytes(2, "big") + bytes(scrambled)


def split_checksum(packet: bytes) -> tuple[bool, bytes] | None:
    """Split a packet received on port 50200 into (checksum correct?, scrambled data).

    A packet shorter than 2 bytes cannot contain a checksum: returns None. The server then
    ignores it without answering, like the MeerK40t emulator (emulator.py:110-111), whereas
    a wrong checksum calls for a NAK 0xCF (emulator.py:122-123).
    """
    if len(packet) < 2:
        return None
    expected = int.from_bytes(packet[:2], "big")
    data = bytes(packet[2:])
    return checksum(data) == expected, data


def guess_magic(data: bytes) -> int | None:
    """Guess the key of a scrambled .rd file.

    In a Ruida file, the most frequent plain byte is 0; once scrambled, 0 becomes
    "key + 1". The most frequent byte minus 1 therefore gives, most of the time, the key.
    A byte repeated in a row counts more (5 instead of 1), as in MeerK40t
    (rdjob.py:469-490). On a tie, the smallest byte wins (like MeerK40t).

    Returns None if the data is empty, and ``NO_SCRAMBLE`` if the most frequent byte is 0:
    the file is then very likely plain (MeerK40t returns -1 in this case).
    """
    if not data:
        return None
    histogram = [0] * 256
    previous = -1
    for value in data:
        histogram[value] += 5 if value == previous else 1
        previous = value
    most_frequent = max(range(256), key=lambda b: (histogram[b], -b))
    if most_frequent == 0:
        return NO_SCRAMBLE
    return most_frequent - 1


def _check_byte(value: int, name: str) -> None:
    """Reject any value that is not a byte (integer from 0 to 255), with a clear message."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{name} invalide : {value!r} (attendu un entier de 0 à 255)")
    if not 0 <= value <= 0xFF:
        raise ValueError(f"{name} hors limites : {value} (attendu 0 à 255)")
