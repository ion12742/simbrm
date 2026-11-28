"""Tests of writing the commands and the .rd files."""

import pytest

from simbrm.protocols.ruida.commands import (
    KNOWN_COMMANDS,
    CutAbs,
    CutRel,
    CutRelX,
    CutRelY,
    EndOfFile,
    FileSum,
    LayerColor,
    LayerEnd,
    MoveAbs,
    PowerMax,
    RefPointMachineZero,
    RefPointSet,
    SelectLayer,
    Speed,
    Unknown,
)
from simbrm.protocols.ruida.encoder import (
    LayerSpec,
    build_job,
    encode_command,
    encode_commands,
    write_rd,
)
from simbrm.protocols.ruida.scramble import unscramble


def test_move_abs_bytes():
    """88 then x and y on 5 bytes: 100000 µm = 00 00 06 0D 20."""
    assert encode_command(MoveAbs(100_000, 100_000)) == (
        b"\x88" + b"\x00\x00\x06\x0d\x20" * 2
    )


def test_cut_rel_bytes():
    """A9 then dx = −1 (7F 7F) and dy = 2 (00 02)."""
    assert encode_command(CutRel(-1, 2)) == b"\xa9\x7f\x7f\x00\x02"


def test_power_and_speed_bytes():
    """100 % = 16383 = 7F 7F; 20 mm/s = 20000 µm/s = 00 00 01 1C 20."""
    assert encode_command(PowerMax(16383)) == b"\xc6\x02\x7f\x7f"
    assert encode_command(Speed(20_000)) == b"\xc9\x02\x00\x00\x01\x1c\x20"
    assert PowerMax(16383).percent == 100.0
    assert Speed(20_000).mm_per_s == 20.0


def test_raw_values_out_of_range_are_refused():
    with pytest.raises(ValueError, match="puissance"):
        encode_command(PowerMax(16384))
    with pytest.raises(ValueError, match="vitesse"):
        encode_command(Speed(-1))


def test_commands_without_parameters():
    assert encode_command(LayerEnd()) == b"\xca\x01\x00"
    assert encode_command(EndOfFile()) == b"\xd7"
    assert encode_command(RefPointMachineZero()) == b"\xd8\x10"


def test_layer_color_bytes():
    """Blue = 0xFF << 16 (R | G<<8 | B<<16); layer on 1 byte."""
    assert encode_command(LayerColor(1, 0xFF << 16)) == b"\xca\x06\x01" + bytes(
        [0x00, 0x07, 0x7C, 0x00, 0x00]
    )


def test_unknown_is_written_as_is():
    assert encode_command(Unknown(b"\xf1\x7f\x00")) == b"\xf1\x7f\x00"


def test_layer_index_must_fit_7_bits():
    with pytest.raises(ValueError, match="hors limites"):
        encode_command(SelectLayer(128))


@pytest.mark.parametrize("cls", KNOWN_COMMANDS)
def test_every_command_has_the_announced_size(cls):
    """Each command, once written, has exactly the size announced by its table."""
    values = {"abs": 1, "rel": 1, "u8": 1, "speed": 1, "power": 1, "u35": 1}
    args = [values[kind] for _, kind in cls.FIELDS]
    data = encode_command(cls(*args))
    assert len(data) == cls.size()
    assert data[0] >= 0x80  # the header has bit 7 set
    assert all(b < 0x80 for b in data[len(cls.PREFIX) :])  # the data do not


def _square(size_mm):
    return [(0.0, 0.0), (size_mm, 0.0), (size_mm, size_mm), (0.0, size_mm), (0.0, 0.0)]


def test_short_segments_are_relative_long_ones_absolute():
    """+8.191 mm fits in relative, +8.192 mm goes absolute; −8.192 mm still fits in relative.

    Relative goes from −8192 to +8191 µm (signed 14 bits).
    """
    short = build_job([LayerSpec(0, 10, 50, 50, 0, paths=[_square(8.191)])])
    cuts = [c for c in short if isinstance(c, CutAbs | CutRel | CutRelX | CutRelY)]
    assert cuts == [CutRelX(8191), CutRelY(8191), CutRelX(-8191), CutRelY(-8191)]

    long = build_job([LayerSpec(0, 10, 50, 50, 0, paths=[_square(8.192)])])
    cuts = [c for c in long if isinstance(c, CutAbs | CutRel | CutRelX | CutRelY)]
    assert cuts == [CutAbs(8192, 0), CutAbs(8192, 8192), CutRelX(-8192), CutRelY(-8192)]


def test_settings_are_converted_to_raw_values():
    """The layer is entered in mm/s and %; the commands carry the raw values."""
    job = build_job([LayerSpec(0, 20.0, 60.0, 60.0, 0, paths=[_square(50)])])
    assert Speed(20_000) in job
    assert PowerMax(9830) in job  # 60 % of 16383 = 9829.8, rounded to 9830


def test_header_contains_ref_point_set():
    """Header: D8 10, E6 01, F0, D8 00 (docs/RUIDA_PROTOCOL.md §6)."""
    job = build_job([LayerSpec(0, 10, 50, 50, 0, paths=[_square(10)])])
    assert job[2] == RefPointSet()


def test_duplicate_layer_index_is_refused():
    with pytest.raises(ValueError, match="en double"):
        build_job([LayerSpec(0, 10, 50, 50, 0), LayerSpec(0, 20, 50, 50, 0)])


def test_each_path_starts_with_an_absolute_move():
    paths = [[(10.0, 10.0), (11.0, 11.0)], [(20.0, 20.0), (21.0, 20.0)]]
    job = build_job([LayerSpec(0, 10, 50, 50, 0, paths=paths)])
    moves = [c for c in job if isinstance(c, MoveAbs)]
    assert moves == [MoveAbs(10_000, 10_000), MoveAbs(20_000, 20_000)]


def test_file_sum_and_end():
    """The file ends with the sum then D7; sum = plain bytes before it + 0xD7."""
    job = build_job([LayerSpec(0, 20, 60, 60, 0, paths=[_square(50)])])
    assert isinstance(job[-2], FileSum)
    assert isinstance(job[-1], EndOfFile)
    assert job[-2].total == sum(encode_commands(job[:-2])) + 0xD7
    assert isinstance(job[0], RefPointMachineZero)


def test_write_rd_is_scrambled_and_reversible():
    layers = [LayerSpec(0, 20, 60, 60, 0, paths=[_square(50)])]
    data = write_rd(layers, magic=0x88)
    assert unscramble(data, 0x88) == encode_commands(build_job(layers))
    assert data[0] != 0xD8  # scrambled: the first byte is no longer D8


def test_job_needs_a_layer():
    with pytest.raises(ValueError, match="au moins un calque"):
        build_job([])
