"""Tests of the Ruida scrambling."""

import pytest

from simbrm.protocols.ruida.scramble import (
    DEFAULT_MAGIC,
    NO_SCRAMBLE,
    add_checksum,
    checksum,
    guess_magic,
    scramble,
    scramble_byte,
    split_checksum,
    unscramble,
    unscramble_byte,
)

ALL_BYTES = bytes(range(256))

# Known vectors: the "read card ID" command DA 00 05 7E, scrambled with 8 keys.
# Source: MeerK40t test/test_ruida.py:11-18 (commit d511944, MIT license).
KNOWN_VECTORS = [
    (0x88, b"\xd4\x89\r\xf7"),
    (0x83, b"\xd9\x84\x08\xfe"),
    (0x33, b"i4\xb8N"),
    (0x13, b"I\x14\x98n"),
    (0x22, b"z#\xa7]"),
    (0x11, b"K\x12\x96p"),
    (0x77, b"-x\xf4\n"),
    (0xEE, b"\xb6\xefk\x91"),
]
CARD_ID_COMMAND = b"\xda\x00\x05\x7e"


@pytest.mark.parametrize(("magic", "expected"), KNOWN_VECTORS)
def test_known_vectors(magic, expected):
    """Scrambling reproduces the vectors published by MeerK40t, and the inverse gives back
    the plain bytes."""
    assert scramble(CARD_ID_COMMAND, magic) == expected
    assert unscramble(expected, magic) == CARD_ID_COMMAND


@pytest.mark.parametrize("magic", [0x00, 0x11, 0x38, 0x88, 0xFF])
def test_round_trip_256_bytes(magic):
    """Round trip over the 256 possible bytes: the data comes back exactly."""
    assert unscramble(scramble(ALL_BYTES, magic), magic) == ALL_BYTES


@pytest.mark.parametrize("magic", [0x11, 0x88])
def test_scramble_is_a_permutation(magic):
    """Two different bytes stay different after scrambling (no loss of information)."""
    assert sorted(scramble(ALL_BYTES, magic)) == list(range(256))


def test_byte_functions_match_bulk_functions():
    """The byte-by-byte functions and the functions on a sequence give the same result."""
    assert bytes(scramble_byte(b) for b in ALL_BYTES) == scramble(ALL_BYTES)
    assert bytes(unscramble_byte(b) for b in ALL_BYTES) == unscramble(ALL_BYTES)


def test_zero_becomes_magic_plus_one():
    """Byte 0 scrambled equals "key + 1" (basis of the histogram detection)."""
    assert scramble_byte(0, 0x88) == 0x89
    assert scramble_byte(0, 0xFF) == 0x00


def test_default_magic_is_0x88():
    assert DEFAULT_MAGIC == 0x88


@pytest.mark.parametrize("bad", [-2, 256])
def test_out_of_range_is_refused(bad):
    """Byte or key outside 0 to 255: refused with a clear message, in both directions."""
    calls = (
        lambda: scramble_byte(bad),
        lambda: unscramble_byte(bad),
        lambda: scramble_byte(0, bad),
        lambda: unscramble_byte(0, bad),
        lambda: scramble(b"\x00", bad),
        lambda: unscramble(b"\x00", bad),
    )
    for call in calls:
        with pytest.raises(ValueError, match="hors limites"):
            call()


@pytest.mark.parametrize("bad", [True, 1.5, None])
def test_non_integer_key_is_refused(bad):
    with pytest.raises(ValueError, match="invalide"):
        scramble(b"\x00", bad)


def test_no_scramble_key_leaves_data_unchanged():
    """The special key NO_SCRAMBLE leaves the bytes as they are (file already plain)."""
    assert scramble(ALL_BYTES, NO_SCRAMBLE) == ALL_BYTES
    assert unscramble(ALL_BYTES, NO_SCRAMBLE) == ALL_BYTES


def test_checksum_wraps_at_65536():
    """The sum is taken modulo 65536."""
    assert checksum(b"") == 0
    assert checksum(b"\x01\x02\x03") == 6
    assert checksum(b"\xff" * 300) == (255 * 300) & 0xFFFF


def test_packet_checksum_round_trip():
    """A packet built then read back gives a correct checksum and the same data."""
    data = scramble(CARD_ID_COMMAND)
    packet = add_checksum(data)
    assert packet[:2] == checksum(data).to_bytes(2, "big")
    assert split_checksum(packet) == (True, data)


def test_corrupted_packet_is_detected():
    """A byte changed on the way makes the checksum wrong."""
    packet = bytearray(add_checksum(scramble(CARD_ID_COMMAND)))
    packet[3] ^= 0x01
    ok, _ = split_checksum(bytes(packet))
    assert not ok


def test_too_short_packet_is_ignored():
    """Fewer than 2 bytes: no checksum possible, None (the server ignores it without
    answering)."""
    assert split_checksum(b"") is None
    assert split_checksum(b"\x00") is None


def test_guess_magic_on_file_like_data():
    """Data where 0 dominates (like a .rd file) reveals the key."""
    plain = b"\x88" + b"\x00" * 20 + b"\x01\x02\x03" + b"\x00" * 10
    for magic in (0x11, 0x38, 0x88):
        assert guess_magic(scramble(plain, magic)) == magic


def test_guess_magic_on_empty_data():
    assert guess_magic(b"") is None


def test_guess_magic_on_plain_data():
    """If 0 dominates without scrambling, the file is plain: NO_SCRAMBLE."""
    assert guess_magic(b"\x88" + b"\x00" * 20) == NO_SCRAMBLE


def test_guess_magic_counts_repeats_five_times():
    """A byte repeated in a row wins over a more frequent but isolated byte.

    0x10 appears 6 times isolated (6 points); 0x20 appears 3 times in a row (1 + 5 + 5 = 11).
    """
    data = bytes([0x10, 0x01] * 6) + bytes([0x20, 0x20, 0x20])
    assert guess_magic(data) == 0x1F


def test_guess_magic_tie_picks_smallest_byte():
    """On a tie, the smallest byte wins, as in MeerK40t."""
    assert guess_magic(bytes([0x30, 0x10])) == 0x0F
