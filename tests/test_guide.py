"""Tests of the user guide ``docs/GUIDE.md`` and of its screenshots, and of the links of the
READMEs.

The user guide is an optional file: its tests are skipped when it is absent."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "GUIDE.md"
IMAGES = ROOT / "docs" / "guide"

needs_guide = pytest.mark.skipif(
    not GUIDE.is_file(), reason="optional file not present: docs/GUIDE.md"
)


def _linked_images() -> list[str]:
    return re.findall(r"!\[[^\]]*\]\(guide/([^)]+)\)", GUIDE.read_text(encoding="utf-8"))


@needs_guide
def test_every_image_of_the_guide_exists_and_is_used():
    linked = _linked_images()
    assert linked, "le guide montre des captures"
    assert all((IMAGES / name).is_file() for name in linked)
    assert sorted(p.name for p in IMAGES.glob("*.png")) == sorted(linked)


@pytest.mark.parametrize("readme", ["README.md", "README.fr.md"])
def test_every_local_link_of_the_readmes_exists(readme):
    """The READMEs only point to files of the repository that exist."""
    text = (ROOT / readme).read_text(encoding="utf-8")
    links = [link for link in re.findall(r"\]\(([^)#]+)\)", text) if "://" not in link]
    assert links, "le README renvoie vers les autres documents"
    assert all((ROOT / link).is_file() for link in links), links


@needs_guide
def test_guide_captures_are_made_again(app, tmp_path, capsys):
    """``tools/screenshots.py --guide`` makes the 6 screenshots again, checking each step
    (refusal, autofocus, Frame gone to the end); the guide quotes the result obtained
    (40 mm/s, 95 %, cut through)."""
    spec = importlib.util.spec_from_file_location("captures", ROOT / "tools" / "screenshots.py")
    captures = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(captures)
    paths = captures.capture_guide(app, tmp_path)
    assert [p.name for p in paths] == sorted(_linked_images())
    assert all(p.stat().st_size > 0 for p in paths)
    assert "calque 0 : 40 mm/s, 95 % → traversé" in capsys.readouterr().out
    text = GUIDE.read_text(encoding="utf-8")
    assert "40 mm/s et 95 %" in text and "le carré traverse" in text
