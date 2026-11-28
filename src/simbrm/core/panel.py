"""Control panel of a machine, described in ``machines/<machine>/panel.yaml``.

For each key, the file gives: its identifier, its label, its place in the grid (row, column),
its action in the simulator and its source. It also gives the English screen labels for each
machine state, and the settings of the manual keys.

The actions form a closed list (``ACTIONS``): a typo in the file is refused with a clear
message. A key without an action (``null``) shows "not simulated yet".

Texts shown to the user in French in the file (role and source of a key, source of the panel,
simulator texts of the menus): a string, or a ``{fr: …, en: …}`` table, read at load time in
the current language (``texts.pick``).
"""

import re
from dataclasses import dataclass
from math import isfinite

from simbrm.core.machine import MachineState
from simbrm.core.profile import MACHINES_DIR, ProfileError, read_yaml
from simbrm.texts import pick, tr

# Actions the simulator can perform (each name matches a key of the machine).
ACTIONS = frozenset({
    "press_reset", "press_home", "press_enter", "press_esc", "press_focus", "set_origin",
    "frame", "start", "stop",
    "jog_x_plus", "jog_x_minus", "jog_y_plus", "jog_y_minus", "jog_z_plus", "jog_z_minus",
    # Panel dialogs (core/panel_state.py).
    "open_speed", "open_max_power", "open_min_power", "open_diagnose",
    "type_char", "clear_field",
    # Panel menus (core/panel_menus.py).
    "open_menu", "open_file",
    # Laser key.
    "fire_laser",
})  # fmt: skip

_KEY_FIELDS = {
    "id", "label", "row", "col", "action", "source", "shape", "fill", "border", "role",
    "shortcut",
}  # fmt: skip
_REQUIRED_KEY_FIELDS = {"id", "label", "row", "col", "action", "source"}
# Key shapes the interface can draw.
SHAPES = frozenset({
    "rect", "circle", "triangle_up", "triangle_down", "triangle_left", "triangle_right",
})  # fmt: skip
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_MANUAL_FIELDS = {
    "speed_mm_s", "power_max_percent", "power_min_percent", "jog_step_mm", "z_step_mm",
}  # fmt: skip
_TOP_FIELDS = {
    "name", "source", "keys", "state_labels", "manual", "texts", "check_labels", "menus",
    "screen", "alarm_texts",
}  # fmt: skip
# Labels of the Menu and File menus (core/panel_menus.py).
MENU_TEXT_KEYS = frozenset({
    "menu_title", "menu_sys_info", "menu_sys_config", "menu_func", "menu_userpara",
    "menu_machpara", "sys_info_title", "laser_time", "on_time", "work_time", "pre_work_time",
    "work_times", "x_travel", "y_travel", "total_count", "file_title", "udisk_title",
    "not_simulated", "back", "empty", "no_usb", "delete_title", "delete_confirm",
    "deleted",
})  # fmt: skip
# Expected labels (the core needs them; their text comes from the panel).
TEXT_KEYS = frozenset({
    "speed", "max_power", "min_power", "ok_exit", "axis_reset", "focus", "check",
    "layer_set", "layer_field", "laser_field", "alarm_title", "alarm_buttons",
})  # fmt: skip
# Alarm codes that must have a screen text (core/machine.py).
# Alarm texts; those of the pause alerts (Water Error…) are in the profile.
ALARM_KEYS = frozenset({"emergency_stop", "out_of_area"})
CHECK_KEYS = (
    "limit_x_plus", "limit_x_minus", "limit_y_plus", "limit_y_minus",
    "limit_z_plus", "limit_z_minus", "water_1", "water_2", "lid",
)  # fmt: skip


@dataclass(frozen=True)
class PanelKey:
    """One key of the panel."""

    id: str
    label: str
    row: int
    col: int
    action: str | None  # None: key present but not simulated
    source: str
    shape: str = "rect"  # drawn shape (SHAPES)
    fill: str | None = None  # fill colour "#rrggbb", or the default one
    border: str | None = None  # border colour "#rrggbb", or the default one
    role: str = ""  # what the key is for (tooltip)
    shortcut: str = ""  # PC keyboard key(s) ("Up", "F5", "Return|Enter"…)

    @property
    def shortcuts(self) -> list[str]:
        """The keyboard keys, one per item ("Return|Enter" → two)."""
        return [part for part in self.shortcut.split("|") if part]


@dataclass(frozen=True)
class Panel:
    """The whole panel: keys, screen labels, manual settings."""

    name: str
    source: str
    keys: tuple[PanelKey, ...]
    state_labels: dict[MachineState, str]
    manual_speed: float  # mm/s
    manual_power_max: float  # %
    manual_power_min: float  # %
    jog_step: float  # mm per press on an arrow
    z_step: float  # mm per press on Z+ or Z−
    texts: dict[str, str]  # labels of menus and dialogs (keys: TEXT_KEYS)
    check_labels: dict[str, str]  # "Check" screen: input → label (order: CHECK_KEYS)
    menu_texts: dict[str, str]  # labels of the Menu and File menus (keys: MENU_TEXT_KEYS)
    alarm_texts: dict[str, str]  # on-screen message of each alarm (keys: ALARM_KEYS)
    # Place of the screen in the grid: (row, column, number of rows, of columns).
    screen_place: tuple[int, int, int, int] = (0, 0, 1, 1)

    def key(self, key_id: str) -> PanelKey:
        """The key ``key_id`` (KeyError if it does not exist)."""
        for key in self.keys:
            if key.id == key_id:
                return key
        raise KeyError(key_id)


def _text(value: object) -> str | None:
    """Text from the file: a string, or a ``{fr: …, en: …}`` table of non-empty texts
    (``fr`` required), read in the current language; None if it is neither."""
    if isinstance(value, str):
        return value
    if (
        isinstance(value, dict) and "fr" in value and set(value) <= {"fr", "en"}
        and all(isinstance(text, str) and text.strip() for text in value.values())
    ):  # fmt: skip
        return pick(value)
    return None


def _unknown(fields: dict, known: set[str], where: str, source: str) -> None:
    extra = sorted(str(k) for k in fields if k not in known)
    if extra:
        raise ProfileError(
            tr(
                "{source} : {where} : champ(s) inconnu(s) : {fields}",
                source=source, where=where, fields=", ".join(extra),
            )
        )  # fmt: skip


def _block(data: dict, name: str, source: str) -> dict:
    value = data.get(name)
    if not isinstance(value, dict):
        raise ProfileError(
            tr("{source} : « {name} » doit être un bloc de champs", source=source, name=name)
        )
    return value


def _number(block: dict, name: str, where: str, source: str) -> float:
    value = block.get(name)
    if isinstance(value, bool) or not isinstance(value, int | float):
        hint = tr(" ; écrivez par exemple 1000 ou 1.0e3") if isinstance(value, str) else ""
        raise ProfileError(
            tr(
                "{source} : {where}.{name} doit être un nombre (lu : {value!r}){hint}",
                source=source, where=where, name=name, value=value, hint=hint,
            )
        )  # fmt: skip
    if not isfinite(value) or value <= 0:
        raise ProfileError(
            tr(
                "{source} : {where}.{name} doit être un nombre fini > 0 (lu : {value})",
                source=source, where=where, name=name, value=value,
            )
        )  # fmt: skip
    return float(value)


def _labels(data: dict, name: str, keys: set[str] | frozenset[str], source: str) -> dict:
    """Block of labels: every expected key, each with a non-empty text."""
    block = _block(data, name, source)
    _unknown(block, set(keys), name, source)
    missing = sorted(set(keys) - block.keys())
    if missing:
        raise ProfileError(
            tr(
                "{source} : {name} : intitulé(s) manquant(s) : {missing}",
                source=source, name=name, missing=", ".join(missing),
            )
        )  # fmt: skip
    labels = {}
    for key, raw in block.items():
        text = _text(raw)
        if text is None or not text.strip():
            raise ProfileError(
                tr(
                    "{source} : {name} : « {key} » doit être un texte non vide",
                    source=source, name=name, key=key,
                )
            )  # fmt: skip
        labels[key] = text
    return labels


def _screen_place(raw: object, source: str) -> tuple[int, int, int, int]:
    """Place of the screen: row, col (≥ 0), rows, cols (≥ 1); by default one cell at the top."""
    if raw is None:
        return (0, 0, 1, 1)
    if not isinstance(raw, dict) or set(raw) != {"row", "col", "rows", "cols"}:
        raise ProfileError(
            tr("{source} : « screen » doit donner row, col, rows et cols", source=source)
        )
    values = []
    for name, low in (("row", 0), ("col", 0), ("rows", 1), ("cols", 1)):
        value = raw[name]
        if isinstance(value, bool) or not isinstance(value, int) or value < low:
            raise ProfileError(
                tr(
                    "{source} : screen.{name} doit être un entier ≥ {low}",
                    source=source, name=name, low=low,
                )
            )  # fmt: skip
        values.append(value)
    return tuple(values)


def _key(raw: object, number: int, source: str) -> PanelKey:
    where = tr("touche n° {number}", number=number)
    if not isinstance(raw, dict):
        raise ProfileError(
            tr("{source} : {where} doit être un bloc de champs", source=source, where=where)
        )
    _unknown(raw, _KEY_FIELDS, where, source)
    missing = sorted(_REQUIRED_KEY_FIELDS - raw.keys())
    if missing:
        raise ProfileError(
            tr(
                "{source} : {where} : champ(s) manquant(s) : {missing}",
                source=source, where=where, missing=", ".join(missing),
            )
        )  # fmt: skip
    key_source = _text(raw["source"])
    for name, value in (("id", raw["id"]), ("label", raw["label"]), ("source", key_source)):
        if not isinstance(value, str) or not value.strip():
            raise ProfileError(
                tr(
                    "{source} : {where} : « {name} » doit être un texte non vide",
                    source=source, where=where, name=name,
                )
            )  # fmt: skip
    for name in ("row", "col"):
        value = raw[name]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ProfileError(
                tr(
                    "{source} : {where} : « {name} » doit être un entier ≥ 0",
                    source=source, where=where, name=name,
                )
            )  # fmt: skip
    action = raw["action"]
    if action is not None and (not isinstance(action, str) or action not in ACTIONS):
        raise ProfileError(
            tr(
                "{source} : touche « {key} » : action inconnue « {action} »",
                source=source, key=raw["id"], action=action,
            )
        )  # fmt: skip
    shape = raw.get("shape", "rect")
    if not isinstance(shape, str) or shape not in SHAPES:
        raise ProfileError(
            tr(
                "{source} : touche « {key} » : forme inconnue « {shape} »",
                source=source, key=raw["id"], shape=shape,
            )
        )  # fmt: skip
    colors = {}
    for name in ("fill", "border"):
        value = raw.get(name)
        if value is not None and (not isinstance(value, str) or not _COLOR.fullmatch(value)):
            raise ProfileError(
                tr(
                    "{source} : touche « {key} » : « {name} » doit s'écrire #rrggbb",
                    source=source, key=raw["id"], name=name,
                )
            )  # fmt: skip
        colors[name] = value
    texts = {}
    for name in ("role", "shortcut"):
        value = raw.get(name, "")
        text = _text(value) if name == "role" else value
        if not isinstance(text, str):
            raise ProfileError(
                tr(
                    "{source} : touche « {key} » : « {name} » doit être un texte",
                    source=source, key=raw["id"], name=name,
                )
            )  # fmt: skip
        texts[name] = text
    return PanelKey(
        raw["id"], raw["label"], raw["row"], raw["col"], action, key_source,
        shape, colors["fill"], colors["border"], texts["role"], texts["shortcut"],
    )  # fmt: skip


def panel_from_dict(data: object, source: str = "panneau") -> Panel:
    """Check a panel already read (dictionary) and convert it into a ``Panel``."""
    if not isinstance(data, dict):
        raise ProfileError(
            tr("{source} : le fichier doit décrire un bloc de champs", source=source)
        )
    _unknown(data, _TOP_FIELDS, tr("panneau"), source)
    panel_source = _text(data.get("source"))
    for name, value in (("name", data.get("name")), ("source", panel_source)):
        if not isinstance(value, str) or not value.strip():
            raise ProfileError(
                tr("{source} : « {name} » doit être un texte non vide", source=source, name=name)
            )
    raw_keys = data.get("keys")
    if not isinstance(raw_keys, list) or not raw_keys:
        raise ProfileError(tr("{source} : « keys » doit être une liste de touches", source=source))
    keys = tuple(_key(raw, n, source) for n, raw in enumerate(raw_keys, start=1))
    screen_place = _screen_place(data.get("screen"), source)
    row0, col0, rows, cols = screen_place
    ids, places, shortcuts = set(), set(), {}
    for key in keys:
        if key.id in ids:
            raise ProfileError(
                tr("{source} : touche « {key} » décrite deux fois", source=source, key=key.id)
            )
        if (key.row, key.col) in places:
            raise ProfileError(
                tr(
                    "{source} : touche « {key} » : place ({row}, {col}) déjà prise",
                    source=source, key=key.id, row=key.row, col=key.col,
                )
            )  # fmt: skip
        if row0 <= key.row < row0 + rows and col0 <= key.col < col0 + cols:
            raise ProfileError(
                tr("{source} : touche « {key} » posée sur l'écran", source=source, key=key.id)
            )
        for shortcut in key.shortcuts:
            normal = shortcut.lower()  # "Return" and "return" are the same key
            if normal in shortcuts:
                raise ProfileError(
                    tr(
                        "{source} : raccourci « {shortcut} » donné deux fois ({first} et {second})",
                        source=source, shortcut=shortcut, first=shortcuts[normal], second=key.id,
                    )
                )  # fmt: skip
            shortcuts[normal] = key.id
        ids.add(key.id)
        places.add((key.row, key.col))

    raw_labels = _block(data, "state_labels", source)
    names = {state.name for state in MachineState}
    _unknown(raw_labels, names, "state_labels", source)
    missing = sorted(names - raw_labels.keys())
    if missing:
        raise ProfileError(
            tr(
                "{source} : state_labels : état(s) manquant(s) : {missing}",
                source=source, missing=", ".join(missing),
            )
        )  # fmt: skip
    if not all(isinstance(text, str) for text in raw_labels.values()):
        raise ProfileError(
            tr("{source} : state_labels : chaque intitulé doit être un texte", source=source)
        )
    labels = {MachineState[name]: text for name, text in raw_labels.items()}

    texts = _labels(data, "texts", TEXT_KEYS, source)
    check_labels = _labels(data, "check_labels", set(CHECK_KEYS), source)
    check_labels = {key: check_labels[key] for key in CHECK_KEYS}
    menu_texts = _labels(data, "menus", MENU_TEXT_KEYS, source)
    alarm_texts = _labels(data, "alarm_texts", ALARM_KEYS, source)

    manual = _block(data, "manual", source)
    _unknown(manual, _MANUAL_FIELDS, "manual", source)
    return Panel(
        name=data["name"],
        source=panel_source,
        keys=keys,
        state_labels=labels,
        manual_speed=_number(manual, "speed_mm_s", "manual", source),
        manual_power_max=_number(manual, "power_max_percent", "manual", source),
        manual_power_min=_number(manual, "power_min_percent", "manual", source),
        jog_step=_number(manual, "jog_step_mm", "manual", source),
        z_step=_number(manual, "z_step_mm", "manual", source),
        texts=texts,
        check_labels=check_labels,
        menu_texts=menu_texts,
        alarm_texts=alarm_texts,
        screen_place=screen_place,
    )


def load_panel(machine: str) -> Panel:
    """Panel shipped with the simulator, by folder name (e.g. "brm_pro_1300")."""
    path = MACHINES_DIR / machine / "panel.yaml"
    return panel_from_dict(read_yaml(path, "panneau"), source=str(path))
