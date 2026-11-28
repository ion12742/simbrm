"""Tests of the Ruida number encoding."""

import pytest

from simbrm.protocols.ruida import codec


def test_u14_examples():
    """2 bytes of 7 bits, most significant first."""
    assert codec.encode_u14(0) == b"\x00\x00"
    assert codec.encode_u14(0x3FFF) == b"\x7f\x7f"
    assert codec.encode_u14(200) == b"\x01\x48"  # 200 = 1 × 128 + 72
    assert codec.decode_u14(b"\x01\x48") == 200


@pytest.mark.parametrize("value", [-8192, -1, 0, 1, 8191])
def test_s14_round_trip(value):
    """Relative moves go from −8192 to +8191 µm and come back identical."""
    assert codec.decode_s14(codec.encode_s14(value)) == value


def test_s14_negative_example():
    """−1 in two's complement on 14 bits = 0x3FFF = 7F 7F."""
    assert codec.encode_s14(-1) == b"\x7f\x7f"


@pytest.mark.parametrize("value", [-8193, 8192])
def test_s14_out_of_range(value):
    with pytest.raises(ValueError, match="hors limites"):
        codec.encode_s14(value)


def test_s32_example():
    """100000 µm = 0x186A0 → 00 00 06 0D 20 (5 groups of 7 bits)."""
    assert codec.encode_s32(100_000) == b"\x00\x00\x06\x0d\x20"


@pytest.mark.parametrize("value", [-(2**31), -1, 0, 1_300_000, 2**31 - 1])
def test_s32_round_trip(value):
    assert codec.decode_s32(codec.encode_s32(value)) == value


def test_s32_negative_is_sign_extended_like_meerk40t():
    """−1 is written 7F 7F 7F 7F 7F (sign extended to 35 bits, MeerK40t encode32)."""
    assert codec.encode_s32(-1) == b"\x7f" * 5
    assert codec.decode_s32(b"\x7f" * 5) == -1


def test_s35_speed_sign():
    """Speeds are read signed on 35 bits: 2^34 and above are negative."""
    assert codec.decode_s35(codec.encode_u35(2**34 - 1)) == 2**34 - 1
    assert codec.decode_s35(codec.encode_u35(2**35 - 1)) == -1
    with pytest.raises(ValueError, match="vitesse"):
        codec.check_speed_raw(2**34)


def test_s32_out_of_range():
    with pytest.raises(ValueError, match="hors limites"):
        codec.encode_s32(2**31)


def test_u35_round_trip_and_limits():
    assert codec.decode_u35(codec.encode_u35(2**35 - 1)) == 2**35 - 1
    with pytest.raises(ValueError):
        codec.encode_u35(-1)


def test_power_scale():
    """100 % = 16383; 50 % rounded to the nearest; reading then writing again changes nothing."""
    assert codec.percent_to_power(100.0) == 16383
    assert codec.percent_to_power(0.0) == 0
    for raw in range(0, 16384, 7):
        assert codec.percent_to_power(codec.power_to_percent(raw)) == raw


def test_power_out_of_range():
    with pytest.raises(ValueError, match="puissance"):
        codec.percent_to_power(100.5)


def test_speed_conversion():
    """The speed is stored in µm/s."""
    assert codec.mm_per_s_to_raw(20.0) == 20_000
    assert codec.raw_to_mm_per_s(1_500_000) == 1500.0
    with pytest.raises(ValueError):
        codec.mm_per_s_to_raw(-1.0)
