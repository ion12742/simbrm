"""Tests of the Ruida command reader."""

import random

import pytest

from helpers import FIXTURES
from simbrm.protocols.ruida.commands import (
    KNOWN_COMMANDS,
    CutRel,
    EndOfFile,
    LayerEnd,
    MoveAbs,
    RefPointMachineZero,
    Speed,
    StartProcess,
    Unknown,
)
from simbrm.protocols.ruida.encoder import build_job, encode_command, encode_commands
from simbrm.protocols.ruida.parser import (
    decode_command,
    parse_plain,
    parse_scrambled,
    split_commands,
)
from simbrm.protocols.ruida.samples import SAMPLES
from simbrm.protocols.ruida.scramble import DEFAULT_MAGIC, NO_SCRAMBLE, scramble


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_witnesses_are_read_back_identically(name):
    """Each reference .rd file reads back as exactly the commands that produced it."""
    expected = build_job(SAMPLES[name]())
    result = parse_scrambled((FIXTURES / name).read_bytes())
    assert result.magic == DEFAULT_MAGIC
    assert result.warnings == ["clé devinée (par histogramme) : 0x88"]
    assert result.commands == expected


@pytest.mark.parametrize(
    ("chunk", "expected"),
    [
        (b"\xca\x01\x00", LayerEnd()),
        (b"\xd8\x00", StartProcess()),
        (b"\xd8\x10", RefPointMachineZero()),
        (b"\xca\x01\x7f", Unknown(b"\xca\x01\x7f")),
        (b"\xd8\x13", Unknown(b"\xd8\x13")),
    ],
)
def test_prefixes_of_different_lengths(chunk, expected):
    """CA 01 00 (3 bytes) and D8 00 / D8 10 (2 bytes) are recognised; unknown neighbours are not."""
    assert decode_command(chunk) == expected


def test_known_prefix_with_wrong_length():
    command = decode_command(b"\xca\x01\x00\x00")
    assert isinstance(command, Unknown)
    assert "longueur" in command.reason


@pytest.mark.parametrize("cls", KNOWN_COMMANDS)
def test_every_command_round_trips(cls):
    """Writing then reading back each known command gives the same command."""
    values = {"abs": -123_456, "rel": -42, "u8": 7, "speed": 12_500, "power": 5000, "u35": 0xFF00}
    command = cls(*[values[kind] for _, kind in cls.FIELDS])
    assert decode_command(encode_command(command)) == command


def test_split_cuts_before_each_command_byte():
    data = encode_commands([MoveAbs(1, 2), CutRel(3, 4), LayerEnd(), EndOfFile()])
    chunks = split_commands(data)
    assert [c[0] for c in chunks] == [0x88, 0xA9, 0xCA, 0xD7]


def test_unknown_command_is_reported_and_skipped():
    """An unknown command (F1 7F 00, absent from MeerK40t and real files) does not crash."""
    data = encode_command(Speed(20_000)) + b"\xf1\x7f\x00" + encode_command(EndOfFile())
    result = parse_plain(data)
    assert result.commands == [Speed(20_000), Unknown(b"\xf1\x7f\x00"), EndOfFile()]
    assert result.unknown_count == 1
    assert len(result.warnings) == 1
    assert "octet 7" in result.warnings[0]
    assert "f1 7f 00" in result.warnings[0]


def test_truncated_command_is_unknown():
    """A truncated command (88 with 3 bytes instead of 10) becomes Unknown, without exception."""
    result = parse_plain(b"\x88\x00\x00\x00" + encode_command(EndOfFile()))
    assert isinstance(result.commands[0], Unknown)
    assert "longueur" in result.commands[0].reason
    assert result.commands[1] == EndOfFile()


def test_leading_data_bytes_are_unknown():
    result = parse_plain(b"\x01\x02" + encode_command(EndOfFile()))
    assert result.commands[0] == Unknown(b"\x01\x02", "données hors commande")
    assert result.commands[1] == EndOfFile()
    assert result.warnings[0].startswith("octet 0 :")


def test_warning_positions_with_several_unknowns():
    """Each warning gives the exact position of the skipped chunk."""
    data = (
        encode_command(MoveAbs(1, 2))  # 11 bytes: 0 to 10
        + b"\xf1\x7f\x00"  # unknown at byte 11
        + encode_command(LayerEnd())  # 3 bytes: 14 to 16
        + b"\xf2\x7f\x01"  # unknown at byte 17
    )
    result = parse_plain(data)
    assert [w.split(" :")[0] for w in result.warnings] == ["octet 11", "octet 17"]


def test_negative_speed_is_kept_with_a_warning():
    """C9 02 7F 7F 7F 7F 7F = −1 µm/s (signed 35 bits): kept, but reported."""
    result = parse_plain(b"\xc9\x02" + b"\x7f" * 5)
    assert result.commands == [Speed(-1)]
    assert "vitesse négative" in result.warnings[0]


@pytest.mark.parametrize("garbage", [b"", b"\x00", b"\xff", bytes(range(256)), b"\xca\x01"])
def test_garbage_never_crashes(garbage):
    """Arbitrary bytes give a result, never an exception."""
    parse_plain(garbage)
    parse_scrambled(garbage)


def test_random_and_mutated_data_never_crash():
    """Fixed seed: 1000 random buffers and 1000 mutations of a reference file.

    Splitting must always give back the input, and no exception may escape.
    """
    rng = random.Random(1234)
    witness = (FIXTURES / "text_brm.rd").read_bytes()
    inputs = [rng.randbytes(rng.randrange(0, 600)) for _ in range(1000)]
    for _ in range(1000):
        mutated = bytearray(witness)
        for _ in range(rng.randrange(1, 8)):
            mutated[rng.randrange(len(mutated))] = rng.randrange(256)
        inputs.append(bytes(mutated))
    for data in inputs:
        assert b"".join(split_commands(data)) == data
        parse_plain(data)
        parse_scrambled(data)
        parse_scrambled(data, magic=DEFAULT_MAGIC)


def test_magic_can_be_given_or_plain():
    data = encode_commands([MoveAbs(1000, 2000), EndOfFile()])
    assert parse_scrambled(scramble(data, 0x11), magic=0x11).commands[0] == MoveAbs(1000, 2000)
    assert parse_scrambled(data, magic=NO_SCRAMBLE).commands[0] == MoveAbs(1000, 2000)


def test_empty_data():
    result = parse_scrambled(b"")
    assert result.commands == []
    assert result.magic is None


def test_given_magic_gives_no_guess_warning():
    """For UDP the key is given: no "clé devinée" (guessed key) warning."""
    data = scramble(encode_commands([MoveAbs(1000, 2000), EndOfFile()]), DEFAULT_MAGIC)
    assert parse_scrambled(data, magic=DEFAULT_MAGIC).warnings == []
