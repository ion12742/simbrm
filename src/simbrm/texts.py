"""Texts shown to the user: language (French or English) and formatting.

- **Program texts**: written in French in the code and passed through ``tr("…")``; their
  English translation is in ``locale/en.yaml``, keyed by the French text (like a Qt
  translation, with no extra tool). A single source per language: the code for French,
  the catalogue for English. A test checks that every text has its translation
  (``tests/test_language.py``).
- **Texts stored in advance** (constants, tables): marked ``N_("…")``, translated later
  by ``tr(variable)`` when they are shown; the test finds them too.
- **Texts of the machine files** (missions, training, parameter sheets, materials): a
  ``{fr: …, en: …}`` field in their YAML, read by ``pick``.
- **Machine panel and screen**: in English in both languages, as on the real BRM; they do
  not go through ``tr``.

The language is chosen in the « Langue / Language » menu, saved in the settings and applied
at the next start: the texts are read when the window is built.

What the SQLite log keeps (refusal messages, job names, corrections) is written in the
language of the session, like the message shown at that moment; no program reads these
texts back (the missions compare identifiers, never messages).
"""

from functools import cache
from pathlib import Path

import yaml

LANGUAGES = {"fr": "Français", "en": "English"}
DEFAULT_LANGUAGE = "fr"
CATALOGUE = Path(__file__).resolve().parent / "locale" / "en.yaml"

_language = DEFAULT_LANGUAGE


def set_language(code: object) -> str:
    """Chooses the language of the texts read afterwards; an unknown language gives French.
    Returns the language kept."""
    global _language
    _language = code if code in LANGUAGES else DEFAULT_LANGUAGE
    return _language


def language() -> str:
    """The current language ("fr" or "en")."""
    return _language


@cache
def english() -> dict[str, str]:
    """The English catalogue: French text → English text."""
    try:
        data = yaml.safe_load(CATALOGUE.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as error:
        raise ValueError(f"{CATALOGUE.name} illisible : {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{CATALOGUE.name} : il faut une table texte français → anglais")
    for key, value in data.items():
        # An unquoted "Oui: Yes" would give True; an empty value, None.
        if not isinstance(key, str) or not isinstance(value, str) or not value.strip():
            raise ValueError(f"{CATALOGUE.name} : entrée {key!r} → {value!r} : texte attendu")
    return data


def tr(text: str, /, **values: object) -> str:
    """``text`` (written in French) in the current language, with ``{name}`` replaced by
    ``values``. A text missing from the catalogue stays in French (the test reports it)."""
    if _language != DEFAULT_LANGUAGE:
        text = english().get(text, text)
    return text.format(**values) if values else text


def N_(text: str) -> str:  # noqa: N802 (usual name of this marker, as in gettext)
    """Marks a text to be translated later (constant, table); returns it unchanged."""
    return text


def pick(value: object) -> str:
    """A text read from a YAML file: a string (the same in both languages) or a table
    ``{fr: …, en: …}``; returns the one of the current language (French if it is missing)."""
    if isinstance(value, dict):
        chosen = value.get(_language) or value.get(DEFAULT_LANGUAGE)
        return "" if chosen is None else str(chosen)
    return "" if value is None else str(value)


def decimal(value: float, decimals: int) -> str:
    """Number with ``decimals`` decimals: comma in French ("3,5"), point in English
    ("3.5")."""
    text = f"{value:.{decimals}f}"
    return text.replace(".", ",") if _language == DEFAULT_LANGUAGE else text


def color_text(color: int) -> str:
    """Ruida colour (red in the low byte, ``ui/bed.ruida_color``,
    docs/RUIDA_PROTOCOL.md §4) as "#RRGGBB": a red layer is written "#FF0000"."""
    red, green, blue = color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF
    return f"#{red:02X}{green:02X}{blue:02X}"
