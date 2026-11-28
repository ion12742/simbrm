"""The synthetic .rd samples: produced by this test, then checked.

On the first run, a missing sample is written to tests/fixtures/synthetic/.
After that, every sample must be identical, byte for byte, to the one the code produces
today: a sample changed by mistake (or an encoder that changes) makes the test fail.
To regenerate on purpose: remove the files then run the tests again, or
python -m simbrm.protocols.ruida.samples tests/fixtures/synthetic
"""

import math

import pytest

from helpers import FIXTURES
from simbrm.protocols.ruida.commands import (
    CutAbs,
    CutRel,
    CutRelX,
    CutRelY,
    LayerColor,
    LayerMaxPoint,
    LayerMinPoint,
    MaxLayer,
    MoveAbs,
    SelectLayer,
)
from simbrm.protocols.ruida.encoder import build_job
from simbrm.protocols.ruida.samples import SAMPLES, build_samples
from simbrm.protocols.ruida.scramble import DEFAULT_MAGIC, guess_magic


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_witness_file_matches_generator(name):
    """The sample file exists (written if needed) and matches the generator exactly."""
    expected = build_samples()[name]
    path = FIXTURES / name
    if not path.exists():
        FIXTURES.mkdir(parents=True, exist_ok=True)
        path.write_bytes(expected)
    assert path.read_bytes() == expected


def test_generation_is_replayable():
    """Two successive generations give the same bytes (no randomness, no date)."""
    assert build_samples() == build_samples()


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_witness_key_is_detectable(name):
    """The scrambling key is found by histogram, as for a real .rd file."""
    assert guess_magic(build_samples()[name]) == DEFAULT_MAGIC


# Check independent of the generator: layer, colour, expected bounds in µm.
EXPECTED = {
    "square_50mm.rd": (0, 0x000000, (100_000, 100_000), (150_000, 150_000)),
    "circle_30mm.rd": (1, 0xFF << 16, (185_000, 110_000), (215_000, 140_000)),
    "text_brm.rd": (2, 0xFF, (100_000, 200_000), (138_000, 220_000)),
}


def _cut_length_and_ends(job):
    """Total cut length (µm), first point and last point of the path."""
    x = y = None
    start = None
    length = 0.0
    for c in job:
        if isinstance(c, MoveAbs):
            x, y = c.x, c.y
            start = start or (x, y)
        elif isinstance(c, CutAbs):
            length += math.hypot(c.x - x, c.y - y)
            x, y = c.x, c.y
        elif isinstance(c, CutRel | CutRelX | CutRelY):
            dx, dy = getattr(c, "dx", 0), getattr(c, "dy", 0)
            length += math.hypot(dx, dy)
            x, y = x + dx, y + dy
    return length, start, (x, y)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_witness_layer_colour_and_bounds(name):
    layer, colour, low, high = EXPECTED[name]
    job = build_job(SAMPLES[name]())
    assert SelectLayer(layer) in job
    assert LayerColor(layer, colour) in job
    assert MaxLayer(layer) in job
    assert LayerMinPoint(layer, *low) in job
    assert LayerMaxPoint(layer, *high) in job


def test_square_is_closed_and_200mm_long():
    length, start, end = _cut_length_and_ends(build_job(SAMPLES["square_50mm.rd"]()))
    assert length == pytest.approx(200_000)
    assert start == end == (100_000, 100_000)


def test_circle_is_closed_with_the_right_perimeter():
    """72 chords of a circle of radius 15 mm: 2 × 72 × 15 × sin(π/72) ≈ 94.22 mm."""
    length, start, end = _cut_length_and_ends(build_job(SAMPLES["circle_30mm.rd"]()))
    assert length == pytest.approx(2 * 72 * 15_000 * math.sin(math.pi / 72), abs=50)
    assert start == end
