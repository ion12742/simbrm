"""Parameter sheets: English name, French name, place in LightBurn, effect, source.

The sheets are stored with the machine (``machines/<machine>/cards.yaml``), because they
contain the Fab Lab instructions (for example "do not change Power Min"). Each sheet can
name what leads to it with a right click (``keys``): a panel key (its identifier in
``panel.yaml``) or a screen field ("screen_spd" for "Spd:").

Everything is checked when reading: a sheet without a source or a place is refused
(``CardError``), so that no fact reaches the student without where it comes from.

Texts in two languages: each text is a string, or a ``{fr: …, en: …}`` table read at
loading time in the current language (``texts.pick``).
"""

from dataclasses import dataclass
from pathlib import Path

from simbrm.core.profile import MACHINES_DIR, ProfileError, read_yaml
from simbrm.texts import pick, tr

_KEYS = {"id", "english", "french", "lightburn", "effect", "source", "keys"}
_TEXTS = ("id", "english", "french", "lightburn", "effect", "source")


class CardError(ValueError):
    """Badly written sheet file (message in the current language)."""


@dataclass(frozen=True)
class Card:
    """A parameter sheet."""

    id: str
    english: str
    french: str
    lightburn: str  # where to find it in LightBurn (or "not in LightBurn")
    effect: str
    source: str
    keys: tuple[str, ...] = ()  # panel keys that lead to this sheet

    def text(self) -> str:
        """The sheet as text, as the student reads it."""
        return tr(
            "{english} — {french}\n\n"
            "Dans LightBurn : {lightburn}\n\n"
            "Effet : {effect}\n\n"
            "Source : {source}",
            english=self.english, french=self.french, lightburn=self.lightburn,
            effect=self.effect, source=self.source,
        )  # fmt: skip


def _text(value: object) -> str | None:
    """Text of the file: a string, or a ``{fr: …, en: …}`` table of non-empty texts (``fr``
    required), read in the current language; None if it is neither."""
    if isinstance(value, str):
        return value
    if (
        isinstance(value, dict) and "fr" in value and set(value) <= {"fr", "en"}
        and all(isinstance(text, str) and text.strip() for text in value.values())
    ):  # fmt: skip
        return pick(value)
    return None


def _card(raw: object, where: str) -> Card:
    if not isinstance(raw, dict):
        raise CardError(tr("{where} : une fiche doit être une table (id, english…)", where=where))
    unknown = set(raw) - _KEYS
    if unknown:
        raise CardError(
            tr(
                "{where} : clé(s) inconnue(s) : {keys}",
                where=where, keys=", ".join(sorted(unknown)),
            )
        )  # fmt: skip
    texts = {}
    for key in _TEXTS:
        value = _text(raw.get(key))
        if value is None or not value.strip():
            raise CardError(tr("{where} : « {key} » manquant ou vide", where=where, key=key))
        texts[key] = value.strip()
    keys = raw.get("keys", []) or []
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        raise CardError(tr("{where} : « keys » doit être une liste de touches", where=where))
    if len(set(keys)) != len(keys):
        raise CardError(tr("{where} : touche répétée dans « keys »", where=where))
    return Card(**texts, keys=tuple(keys))


def load_cards(path: str | Path) -> list[Card]:
    """Reads and checks a sheet file; CardError if it is badly written."""
    path = Path(path)
    try:
        raw = read_yaml(path, "fiches")
    except ProfileError as error:
        raise CardError(str(error)) from error
    items = raw.get("cards") if isinstance(raw, dict) else None
    if not isinstance(items, list) or not items:
        raise CardError(tr("{path} : « cards » doit être une liste non vide", path=path))
    cards = [
        _card(item, tr("{path}, fiche n° {number}", path=path, number=n))
        for n, item in enumerate(items, 1)
    ]
    ids = [card.id for card in cards]
    if len(set(ids)) != len(ids):
        raise CardError(tr("{path} : identifiant de fiche en double", path=path))
    keys = [k for card in cards for k in card.keys]
    if len(set(keys)) != len(keys):
        raise CardError(tr("{path} : une touche mène à deux fiches", path=path))
    return cards


def machine_cards(machine: str) -> list[Card]:
    """The sheets of a machine (``machines/<machine>/cards.yaml``), or [] if there are none."""
    path = MACHINES_DIR / machine / "cards.yaml"
    return load_cards(path) if path.is_file() else []


def card_for_key(cards: list[Card], key_id: str) -> Card | None:
    """The sheet of a panel key, or None."""
    return next((card for card in cards if key_id in card.keys), None)
