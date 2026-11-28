"""Tests of the real LightBurn captures (tests/fixtures/real/README.md).

The UDP log recorded on 11/11/2026 is replayed and the three .rd files saved by LightBurn
are read back: key, layers, speeds and powers must be those of the projects, without any
unknown command.
"""

from pathlib import Path

import pytest

from helpers import needs_real_files
from simbrm.core.fill import scan_interval
from simbrm.core.job import CutMode
from simbrm.core.profile import load_machine
from simbrm.inputs.ruida_file import load_rd
from simbrm.inputs.ruida_udp import RuidaProtocol
from simbrm.protocols.ruida.commands import (
    BY_PREFIX,
    IGNORED_COMMANDS,
    Ignored,
    Unknown,
    ignored_warning,
)
from simbrm.protocols.ruida.parser import decode_command
from simbrm.protocols.ruida.scramble import split_checksum, unscramble

REAL = Path(__file__).parent / "fixtures" / "real"
CAPTURE = REAL / "capture_lightburn_20261111.txt"
LIGHTBURN_KEY = 0x13

# Expected settings, layer by layer: (mode, speed mm/s, max power %).
# Tower Bridge: BRM project settings sheet, not included (coated MDF 3 mm, 20 mm/s, 60 %);
# the others: settings noted when sending (capture of 11/11/2026); BRM 15 years: its
# settings sheet also gives 600 mm/s, 20 % for the engraving.
PROJECTS = {
    "tower_bridge_3mm.rd": [(CutMode.LINE, 20, 60)],
    "spinning_top_fill.rd": [(CutMode.FILL, 400, 20), (CutMode.LINE, 20, 60)],
    "brm_15_years_engraving.rd": [(CutMode.FILL, 600, 20)] * 3 + [(CutMode.LINE, 20, 85)],
}
# The real captures and projects are optional (not in every copy): skipped when absent.
needs_captures = needs_real_files(CAPTURE, *(REAL / name for name in PROJECTS))


def _settings(job):
    return [(layer.mode, round(layer.speed), round(layer.power_max)) for layer in job.layers]


@needs_captures
@pytest.mark.parametrize(("name", "expected"), PROJECTS.items())
def test_real_files_read_without_unknown_commands(name, expected):
    rd = load_rd(REAL / name)
    assert rd.magic == LIGHTBURN_KEY
    assert rd.unknown_count == 0 and rd.warnings == []
    assert _settings(rd.job) == expected
    assert all(round(layer.power_min) == round(layer.power_max) for layer in rd.job.layers)


@needs_captures
def test_spinning_top_is_no_longer_misread():
    """The histogram guessed 0x11 (all unknown): key 0x13 is now tried."""
    rd = load_rd(REAL / "spinning_top_fill.rd")
    assert rd.looks_like_ruida and len(rd.job.layers) == 2


@needs_captures
def test_engraving_interval_matches_the_brm_sheet():
    """BRM 15 years settings sheet (not included): 0.04 mm interval on the three Fill layers."""
    rd = load_rd(REAL / "brm_15_years_engraving.rd")
    for layer in rd.job.layers[:3]:
        assert scan_interval(layer.segments(laser_on=True)) == pytest.approx(0.04)


@needs_captures
def test_real_drawings_fit_the_bed():
    """File coordinates, as LightBurn writes them (before any change of origin: the
    rear-right origin must not change this test)."""
    bed_x, bed_y = 1300, 900  # Pro 1300 (BRM profile of LightBurn)
    for name in PROJECTS:
        for layer in load_rd(REAL / name).job.layers:
            for s in layer.segments(laser_on=True):
                assert 0 <= min(s.x0, s.x1) and max(s.x0, s.x1) <= bed_x
                assert 0 <= min(s.y0, s.y1) and max(s.y0, s.y1) <= bed_y


@pytest.mark.parametrize(
    ("raw", "meaning"),
    [
        (b"\xf1\x02\x00", "découpe par blocs"),  # "octet 5" of the 44 warnings
        (b"\xca\x01\x13", "air assisté allumé"),
        (b"\xe7\x38\x00", "pause automatique"),
    ],
)
def test_lightburn_commands_without_effect_are_recognised(raw, meaning):
    command = decode_command(raw)
    assert isinstance(command, Ignored) and meaning in command.meaning


def test_ignored_and_known_prefixes_never_overlap():
    """No "without effect" prefix starts with a known prefix, nor the reverse: otherwise one
    of the two tables would hide the other."""
    for ignored in IGNORED_COMMANDS:
        for known in BY_PREFIX:
            assert not ignored.startswith(known) and not known.startswith(ignored)


@needs_captures
def test_real_files_ask_for_no_copies_and_no_offset():
    for name in PROJECTS:
        rd = load_rd(REAL / name)
        ignored = [c for c in rd.commands if isinstance(c, Ignored)]
        assert ignored and all(ignored_warning(c) is None for c in ignored)


@pytest.mark.parametrize(
    ("raw", "text"),
    [
        (b"\xe7\x04\x00\x02\x00\x03" + bytes(10), "2 × 3 copies"),
        (b"\xf2\x05\x00\x01\x00\x02" + bytes(10), "1 × 2 copies"),
        (b"\xe7\x55\x00\x00\x00\x00\x07\x50", "décalage non nul"),
        (b"\xf1\x03" + bytes(5) + b"\x00\x00\x00\x01\x00", "décalage non nul"),
    ],
)
def test_copies_or_offsets_are_reported(raw, text):
    from simbrm.inputs.ruida_job import job_from_ruida

    job = job_from_ruida([decode_command(raw)])
    assert len(job.warnings) == 1 and text in job.warnings[0]


def test_ignored_command_with_wrong_length_is_unknown():
    command = decode_command(b"\xf1\x02\x00\x00")
    assert isinstance(command, Unknown) and "longueur 4 au lieu de 3" in command.reason


# --- Replay the UDP log ------------------------------------------------------------------------


def _packets():
    for line in CAPTURE.read_text(encoding="ascii").splitlines():
        _, direction, port, hexa = line.split()
        yield direction, int(port), bytes.fromhex(hexa)


def _replay():
    """Replay the received packets; return (protocol, jobs, replies, recorded replies)."""
    protocol = RuidaProtocol(load_machine("brm_pro_1300"))
    jobs, replies, recorded = [], [], []
    for direction, port, data in _packets():
        assert port == 50200
        if direction == "recu":
            replies += protocol.handle_data(data)
            jobs += protocol.take_jobs()
        else:
            recorded.append(data)
    return protocol, jobs, replies, recorded


@needs_captures
def test_replay_gives_the_four_jobs_without_warnings():
    protocol, jobs, _, _ = _replay()
    assert [job.name for job in jobs] == ["TOWER BR", "BRM_SPIN", "SPIN_FIL", "BRM 15 J"]
    assert [job.warnings for job in jobs] == [[], [], [], []]
    assert _settings(jobs[0].job) == PROJECTS["tower_bridge_3mm.rd"]
    assert _settings(jobs[1].job) == [(CutMode.LINE, 20, 60)]
    assert _settings(jobs[2].job) == PROJECTS["spinning_top_fill.rd"]
    assert _settings(jobs[3].job) == PROJECTS["brm_15_years_engraving.rd"]
    assert protocol.magic == LIGHTBURN_KEY
    assert not any("NAK" in w for w in protocol.warnings)


@needs_captures
def test_jobs_received_by_udp_are_the_saved_files():
    """The job received over the link is, byte for byte, the LightBurn .rd file."""
    _, jobs, _, _ = _replay()
    by_name = {job.name: job.plain for job in jobs}
    for name, saved in (("TOWER BR", "tower_bridge_3mm.rd"),
                        ("SPIN_FIL", "spinning_top_fill.rd"),
                        ("BRM 15 J", "brm_15_years_engraving.rd")):  # fmt: skip
        assert by_name[name] == unscramble((REAL / saved).read_bytes(), LIGHTBURN_KEY)


@needs_captures
def test_replay_answers_like_the_capture():
    """Same replies as at capture time: acknowledgements, then each memory read at the same
    address. The values may change (free memory…): only the first 4 bytes ("DA 01" +
    address) are compared. Scrambling is byte by byte: comparing scrambled bytes is the same
    as comparing plain bytes."""
    _, _, replies, recorded = _replay()
    assert len(replies) == len(recorded)
    assert [r[:4] for r in replies] == [r[:4] for r in recorded]


@needs_captures
def test_lightburn_switches_to_key_0x13_with_the_probe():
    protocol = RuidaProtocol(load_machine("brm_pro_1300"))
    keys = []
    for direction, _, data in _packets():
        if direction == "recu":
            protocol.handle_data(data)
            if not keys or keys[-1] != protocol.magic:
                keys.append(protocol.magic)
    assert keys[0] == 0x88 and keys[-1] == LIGHTBURN_KEY


@needs_captures
def test_every_packet_of_the_capture_has_a_good_checksum():
    for direction, _, data in _packets():
        if direction == "recu":
            valid, _ = split_checksum(data)
            assert valid
