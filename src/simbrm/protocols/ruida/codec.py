"""Encoding of numbers in Ruida commands.

Each data byte carries 7 useful bits (bit 7 is reserved for command bytes).
A number therefore fits in 2 bytes (14 bits) or 5 bytes (35 bits), most significant first.

Rewritten from MeerK40t (MIT license, Copyright (c) 2021 meerk40t),
meerk40t/ruida/rdjob.py, lines 271-416, commit d511944. See docs/RUIDA_PROTOCOL.md §4.

Commands keep the **raw** values of the file (integers): µm for lengths, µm/s for speeds,
0 to 16383 for powers. Conversions to mm/s and % are only for display and input; this way,
reading a file back gives exactly the same commands.
"""

# Limits of signed numbers: 14 bits (relative) and 32 bits (absolute, MeerK40t rdjob.py:343-358).
REL_MIN, REL_MAX = -(1 << 13), (1 << 13) - 1
ABS_MIN, ABS_MAX = -(1 << 31), (1 << 31) - 1

# Speed: MeerK40t reads it as signed on 35 bits (rdjob.py:334-340, 403-404); a positive
# speed must therefore stay below 2^34 µm/s.
SPEED_RAW_MAX = (1 << 34) - 1

# Power: 100 % corresponds to 16383 (MeerK40t rdjob.py:316-318).
POWER_FULL_SCALE = 16383


def encode_u14(value: int) -> bytes:
    """Positive integer on 2 bytes of 7 bits (0 to 16383)."""
    if not 0 <= value <= 0x3FFF:
        raise ValueError(f"valeur sur 14 bits hors limites : {value}")
    return bytes([(value >> 7) & 0x7F, value & 0x7F])


def decode_u14(data: bytes) -> int:
    """Read a positive integer on 2 bytes of 7 bits."""
    return (data[0] & 0x7F) << 7 | (data[1] & 0x7F)


def encode_s14(value: int) -> bytes:
    """Signed integer on 14 bits (two's complement), for relative moves in µm."""
    if not REL_MIN <= value <= REL_MAX:
        raise ValueError(f"déplacement relatif hors limites : {value} µm (−8192 à +8191)")
    return encode_u14(value & 0x3FFF)


def decode_s14(data: bytes) -> int:
    """Read a signed integer on 14 bits."""
    value = decode_u14(data)
    return value - 0x4000 if value > 0x1FFF else value


def encode_u35(value: int) -> bytes:
    """Positive integer on 5 bytes of 7 bits (0 to 2^35 - 1)."""
    if not 0 <= value < (1 << 35):
        raise ValueError(f"valeur sur 35 bits hors limites : {value}")
    return bytes([(value >> shift) & 0x7F for shift in (28, 21, 14, 7, 0)])


def decode_u35(data: bytes) -> int:
    """Read a positive integer on 5 bytes of 7 bits."""
    value = 0
    for byte in data[:5]:
        value = (value << 7) | (byte & 0x7F)
    return value


def decode_s35(data: bytes) -> int:
    """Read a signed integer on 35 bits (speeds, MeerK40t rdjob.py:334-340)."""
    value = decode_u35(data)
    return value - (1 << 35) if value > (1 << 34) - 1 else value


def encode_s32(value: int) -> bytes:
    """Absolute coordinate in µm, signed on 32 bits, written on 5 bytes.

    Like MeerK40t (``encode32``, rdjob.py:281-291), the sign is extended over the 35 bits:
    −1 is written 7F 7F 7F 7F 7F.
    """
    if not ABS_MIN <= value <= ABS_MAX:
        raise ValueError(f"coordonnée hors limites : {value} µm")
    return encode_u35(value & ((1 << 35) - 1))


def decode_s32(data: bytes) -> int:
    """Read an absolute coordinate: the 32 low-order bits, signed (rdjob.py:343-349)."""
    value = decode_u35(data) & 0xFFFFFFFF
    return value - (1 << 32) if value > 0x7FFFFFFF else value


def check_speed_raw(raw: int) -> int:
    """Check a raw speed in µm/s (0 to 2^34 − 1) and return it."""
    if not 0 <= raw <= SPEED_RAW_MAX:
        raise ValueError(f"vitesse hors limites : {raw} µm/s")
    return raw


def check_power_raw(raw: int) -> int:
    """Check a raw power (0 to 16383) and return it."""
    if not 0 <= raw <= POWER_FULL_SCALE:
        raise ValueError(f"puissance brute hors limites : {raw} (0 à 16383)")
    return raw


def percent_to_power(percent: float) -> int:
    """Power in % → raw value (0 to 16383), rounded to the nearest.

    Assumed: MeerK40t truncates (``int``, rdjob.py:271-273, 316-318); rounding is more
    accurate. The LightBurn rule is to be confirmed on real captures.
    """
    if not 0.0 <= percent <= 100.0:
        raise ValueError(f"puissance hors limites : {percent} % (0 à 100)")
    return round(percent * POWER_FULL_SCALE / 100.0)


def power_to_percent(raw: int) -> float:
    """Raw value → power in %, for display (rounded to the thousandth)."""
    return round(raw * 100.0 / POWER_FULL_SCALE, 3)


def mm_per_s_to_raw(speed: float) -> int:
    """Speed in mm/s → raw value in µm/s (MeerK40t rdjob.py:321-323), rounded.

    Assumed, as for power: MeerK40t truncates, we round.
    """
    if speed < 0:
        raise ValueError(f"vitesse négative : {speed} mm/s")
    return check_speed_raw(round(speed * 1000))


def raw_to_mm_per_s(raw: int) -> float:
    """Raw value in µm/s → speed in mm/s."""
    return raw / 1000.0
