"""Machine profile: its dimensions and limits, read from a YAML file.

The core knows no particular machine: every machine-specific value (the BRM Pro 1300 first)
lives in ``machines/<machine>/profile.yaml``. This module reads that file and checks it; an
error gives a clear message that names the field.

Unknown fields are rejected by name: a typo in a key must not go unnoticed (when the profile
grows, its new fields are added here).
"""

from dataclasses import dataclass
from math import isfinite
from pathlib import Path

import yaml

from simbrm.texts import N_, pick, tr

# Folder of the profiles shipped with the simulator.
MACHINES_DIR = Path(__file__).resolve().parent.parent / "machines"

# Margin (mm) of MachineProfile.contains, for rounding errors.
CONTAINS_TOLERANCE = 1e-6

# Neutral texts for a machine whose profile does not give its own screen texts.
DEFAULT_ALERTS = {
    "water": N_("refroidisseur arrêté / pause"), "lid": N_("capot ouvert / arrêt"),
}  # fmt: skip
DEFAULT_POWER_BUTTON_NAME = N_("bouton d'allumage")

# Known fields: name → sub-fields (None for a plain value).
_KNOWN_FIELDS: dict[str, set[str] | None] = {
    "name": None,
    "controller": None,
    "work_area_mm": {"x", "y", "z"},
    "max_speed_mm_s": {"x", "y"},
    "recommended_cut_speed_max_mm_s": None,
    "laser": {"type", "power_w"},
    "acceleration_mm_s2": {"cut", "travel"},
    "axis_acceleration_mm_s2": {"x", "y"},  # optional: maximum acceleration per axis
    "start_speed_mm_s": None,
    "idle_speed_mm_s": None,
    "power_switches": None,  # free block: identifier → label
    "fab_lab_power_min_percent": None,
    "power_button": None,  # label of the power button on the side panel
    "power_button_name": None,  # optional: its name in messages
    # Optional: screen text of each pause alert, by code
    # (``core.machine.ALERT_CODES``: chiller stopped, lid open).
    "alerts": {"water", "lid"},
    "focus": {"lens_focal_mm", "focal_plane_mm"},  # optional: optics
    "extraction_delay_s": None,  # optional: delayed extraction
    "origin": None,  # optional: corner of the machine zero
}

# Possible corners of the machine zero (seen from the front, the rear at the top of the screen).
# X grows moving away from the corner, and so does Y: "rear_right" = X towards the left, Y
# towards the front. Without the field: "rear_left" (X towards the right, Y towards the
# front), the former assumed choice.
ORIGINS = ("rear_left", "rear_right", "front_left", "front_right")


class ProfileError(ValueError):
    """Machine profile missing, unreadable or invalid."""


@dataclass(frozen=True)
class MachineProfile:
    """Machine characteristics used by the simulator. Units: mm, mm/s, mm/s², W."""

    name: str
    controller: str
    area_x: float
    area_y: float
    area_z: float
    max_speed_x: float
    max_speed_y: float
    recommended_cut_speed: float  # advice, not a machine limit
    laser_type: str
    laser_power_w: float
    cut_acceleration: float
    travel_acceleration: float
    start_speed: float
    idle_speed: float
    # Optics: focal length of the lens, and height of the focal point above the bottom of
    # the bed travel (mm); None: autofocus without a simulated height.
    lens_focal: float | None = None
    focal_plane: float | None = None
    # Delayed extraction (s): the extractor keeps running for this time after a cut;
    # 0: no delayed extraction.
    extraction_delay: float = 0.0
    # Maximum acceleration of each axis (mm/s²); None: no per-axis limit.
    axis_acceleration_x: float | None = None
    axis_acceleration_y: float | None = None
    # Power switches, in order: (identifier, label). Empty: none.
    power_switches: tuple[tuple[str, str], ...] = ()
    # Power Min set at the Fab Lab (%), which users must not change [FL]; None:
    # value not known yet (the error checker does not check it).
    fab_lab_power_min: float | None = None
    # Label of the button that turns the machine on (side panel), or "" if there is none.
    power_button: str = ""
    # Name of this button in messages ("reset button no. 2" on the BRM).
    power_button_name: str = DEFAULT_POWER_BUTTON_NAME
    # Screen text of the pause alerts, by code (``core.machine.ALERT_CODES``).
    alerts: tuple[tuple[str, str], ...] = ()
    # Corner of the machine zero (``ORIGINS``).
    origin: str = "rear_left"

    @property
    def mirror_x(self) -> bool:
        """True if X grows towards the left of the screen (machine zero on the right)."""
        return self.origin.endswith("right")

    @property
    def mirror_y(self) -> bool:
        """True if Y grows towards the top of the screen (machine zero at the front)."""
        return self.origin.startswith("front")

    def alert_text(self, code: str) -> str:
        """Screen text of a pause alert ("Water Error / Work Paused" on the BRM);
        without a text in the profile, a neutral French text."""
        return dict(self.alerts).get(code) or tr(DEFAULT_ALERTS.get(code, code))

    def contains(self, x: float, y: float) -> bool:
        """True if the point (x, y), in mm, is inside the work area (edges included).

        A margin of ``CONTAINS_TOLERANCE`` (1 nm) absorbs the rounding errors of the
        computations: a point at −1e-9 mm stays inside.
        """
        t = CONTAINS_TOLERANCE
        return -t <= x <= self.area_x + t and -t <= y <= self.area_y + t


def _get(data: dict, path: str, source: str) -> object:
    """Value of a field (dotted path "a.b"), or a clear error if it is missing."""
    value: object = data
    walked = []
    for key in path.split("."):
        if walked and not isinstance(value, dict):
            raise ProfileError(
                tr(
                    "{source} : « {field} » doit être un bloc de champs",
                    source=source, field=".".join(walked),
                )
            )  # fmt: skip
        if key not in value:
            raise ProfileError(tr("{source} : champ « {path} » manquant", source=source, path=path))
        value = value[key]
        walked.append(key)
    return value


def _positive(data: dict, path: str, source: str) -> float:
    """Finite, strictly positive number, or a clear error."""
    value = _get(data, path, source)
    if isinstance(value, bool) or not isinstance(value, int | float):
        hint = tr(" ; écrivez par exemple 1000 ou 1.0e3") if isinstance(value, str) else ""
        raise ProfileError(
            tr(
                "{source} : champ « {path} » doit être un nombre (lu : {value!r}){hint}",
                source=source, path=path, value=value, hint=hint,
            )
        )  # fmt: skip
    if not isfinite(value):
        raise ProfileError(
            tr(
                "{source} : champ « {path} » doit être un nombre fini (lu : {value})",
                source=source, path=path, value=value,
            )
        )  # fmt: skip
    if value <= 0:
        raise ProfileError(
            tr(
                "{source} : champ « {path} » doit être supérieur à 0 (lu : {value})",
                source=source, path=path, value=value,
            )
        )  # fmt: skip
    return float(value)


def _localized(value: object) -> object:
    """A text written ``{fr: …, en: …}``: the one of the current language; any other
    value is returned as is (and checked afterwards)."""
    if isinstance(value, dict) and set(value) <= {"fr", "en"} and isinstance(value.get("fr"), str):
        return pick(value)
    return value


def _text(data: dict, path: str, source: str) -> str:
    """Non-empty text (or ``{fr: …, en: …}``), or a clear error."""
    value = _localized(_get(data, path, source))
    if not isinstance(value, str) or not value.strip():
        raise ProfileError(
            tr(
                "{source} : champ « {path} » doit être un texte non vide (lu : {value!r})",
                source=source, path=path, value=value,
            )
        )  # fmt: skip
    return value


def _switches(data: dict, source: str) -> tuple[tuple[str, str], ...]:
    """Optional "power_switches" block: identifier → label, both texts."""
    block = data.get("power_switches")
    if block is None:
        return ()
    if not isinstance(block, dict) or not block:
        raise ProfileError(
            tr(
                "{source} : « power_switches » doit être un bloc identifiant: libellé",
                source=source,
            )
        )
    block = {key: _localized(label) for key, label in block.items()}
    for key, label in block.items():
        if not isinstance(key, str) or not isinstance(label, str) or not label.strip():
            raise ProfileError(
                tr(
                    "{source} : power_switches : « {key} » doit avoir un libellé en texte",
                    source=source, key=key,
                )
            )  # fmt: skip
    return tuple(block.items())


def _percent(data: dict, path: str, source: str) -> float | None:
    """Optional percentage, from 0 to 100; None if the field is absent."""
    if path not in data:
        return None
    value = data[path]
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 100:
        raise ProfileError(
            tr(
                "{source} : champ « {path} » doit valoir de 0 à 100 (lu : {value!r})",
                source=source, path=path, value=value,
            )
        )  # fmt: skip
    return float(value)


def _check_unknown_fields(data: dict, source: str) -> None:
    """Reject the fields the simulator does not know, naming them."""
    unknown = [key for key in data if key not in _KNOWN_FIELDS]
    for key, children in _KNOWN_FIELDS.items():
        if children is not None and isinstance(data.get(key), dict):
            unknown += [f"{key}.{sub}" for sub in data[key] if sub not in children]
    if unknown:
        raise ProfileError(
            tr(
                "{source} : champ(s) inconnu(s) : {fields}",
                source=source, fields=", ".join(map(str, unknown)),
            )
        )  # fmt: skip


def profile_from_dict(data: object, source: str = "profil") -> MachineProfile:
    """Check an already-read profile (dictionary) and convert it into a ``MachineProfile``."""
    if data is None:
        raise ProfileError(tr("{source} : profil vide", source=source))
    if not isinstance(data, dict):
        raise ProfileError(
            tr("{source} : le fichier doit décrire un bloc de champs (clé: valeur)", source=source)
        )
    _check_unknown_fields(data, source)
    profile = MachineProfile(
        name=_text(data, "name", source),
        controller=_text(data, "controller", source),
        area_x=_positive(data, "work_area_mm.x", source),
        area_y=_positive(data, "work_area_mm.y", source),
        area_z=_positive(data, "work_area_mm.z", source),
        max_speed_x=_positive(data, "max_speed_mm_s.x", source),
        max_speed_y=_positive(data, "max_speed_mm_s.y", source),
        recommended_cut_speed=_positive(data, "recommended_cut_speed_max_mm_s", source),
        laser_type=_text(data, "laser.type", source),
        laser_power_w=_positive(data, "laser.power_w", source),
        cut_acceleration=_positive(data, "acceleration_mm_s2.cut", source),
        travel_acceleration=_positive(data, "acceleration_mm_s2.travel", source),
        start_speed=_positive(data, "start_speed_mm_s", source),
        idle_speed=_positive(data, "idle_speed_mm_s", source),
        lens_focal=_positive(data, "focus.lens_focal_mm", source) if "focus" in data else None,
        # (check: focal point within the bed travel, see below)
        focal_plane=(
            _positive(data, "focus.focal_plane_mm", source) if "focus" in data else None
        ),
        extraction_delay=(
            _positive(data, "extraction_delay_s", source) if "extraction_delay_s" in data else 0.0
        ),
        axis_acceleration_x=(
            _positive(data, "axis_acceleration_mm_s2.x", source)
            if "axis_acceleration_mm_s2" in data
            else None
        ),
        axis_acceleration_y=(
            _positive(data, "axis_acceleration_mm_s2.y", source)
            if "axis_acceleration_mm_s2" in data
            else None
        ),
        power_switches=_switches(data, source),
        fab_lab_power_min=_percent(data, "fab_lab_power_min_percent", source),
        power_button=_text(data, "power_button", source) if "power_button" in data else "",
        power_button_name=(
            _text(data, "power_button_name", source)
            if "power_button_name" in data
            else DEFAULT_POWER_BUTTON_NAME
        ),
        alerts=_alerts(data, source),
        origin=_text(data, "origin", source) if "origin" in data else "rear_left",
    )
    if profile.origin not in ORIGINS:
        raise ProfileError(
            tr(
                "{source} : origin « {origin} » inconnue ; choisir parmi {choices}",
                source=source, origin=profile.origin, choices=", ".join(ORIGINS),
            )
        )  # fmt: skip
    if profile.focal_plane is not None and profile.focal_plane > profile.area_z:
        raise ProfileError(
            tr(
                "{source} : point de focale ({focal:g} mm) au-dessus de la course du lit "
                "({bed:g} mm)",
                source=source, focal=profile.focal_plane, bed=profile.area_z,
            )
        )  # fmt: skip
    fastest_axis = max(profile.max_speed_x, profile.max_speed_y)
    for label, speed in (
        (N_("vitesse de découpe conseillée"), profile.recommended_cut_speed),
        (N_("vitesse à vide"), profile.idle_speed),
        (N_("vitesse de départ"), profile.start_speed),
    ):
        if speed > fastest_axis:
            raise ProfileError(
                tr(
                    "{source} : la {label} ({speed:g} mm/s) dépasse la vitesse maximale des axes",
                    source=source, label=tr(label), speed=speed,
                )
            )  # fmt: skip
    return profile


def _alerts(data: dict, source: str) -> tuple[tuple[str, str], ...]:
    """Optional "alerts" block: code → non-empty screen text."""
    raw = data.get("alerts")
    if raw is None:
        return ()
    if not isinstance(raw, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in raw.items()
    ):
        raise ProfileError(
            tr("{source} : « alerts » doit associer un code à un texte non vide", source=source)
        )
    return tuple(raw.items())


class _StrictLoader(yaml.SafeLoader):
    """YAML loader that rejects a key written twice (otherwise the last one would silently win)."""


def _construct_mapping(loader: _StrictLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    keys = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        line = key_node.start_mark.line + 1
        if not isinstance(key, str | int | float | bool | None):
            raise ProfileError(
                tr("clé « {key} » : une clé doit être un texte (ligne {line})", key=key, line=line)
            )
        if key in keys:
            raise ProfileError(
                tr("clé « {key} » écrite deux fois (ligne {line})", key=key, line=line)
            )
        keys.add(key)
    return loader.construct_mapping(node, deep=deep)


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


# Files read by ``read_yaml``: their name (``what``) is shown in the error messages.
FILE_KINDS = (
    N_("profil"), N_("panneau"), N_("fiches"), N_("formation"), N_("mission"), N_("matériaux"),
)  # fmt: skip


def read_yaml(path: str | Path, what: str = "profil") -> object:
    """Read a machine YAML file (UTF-8, duplicate keys rejected); errors in the user's language.

    ``what`` names the file in the messages ("profil", "panneau"…).
    """
    path = Path(path)
    if not path.is_file():
        raise ProfileError(tr("{path} : fichier de {what} introuvable", path=path, what=tr(what)))
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise ProfileError(
            tr("{path} : le fichier doit être enregistré en UTF-8", path=path)
        ) from error
    except OSError as error:
        raise ProfileError(
            tr(
                "{path} : impossible de lire le {what} ({error})",
                path=path, what=tr(what), error=error.strerror,
            )
        ) from error  # fmt: skip
    try:
        return yaml.load(text, Loader=_StrictLoader)  # noqa: S506 (safe loader, derived from SafeLoader)
    except ProfileError as error:
        raise ProfileError(tr("{path} : {error}", path=path, error=error)) from error
    except yaml.YAMLError as error:
        raise ProfileError(
            tr("{path} : YAML invalide ({error})", path=path, error=error)
        ) from error


def load_profile(path: str | Path) -> MachineProfile:
    """Read and check a YAML profile file (saved in UTF-8)."""
    return profile_from_dict(read_yaml(path, "profil"), source=str(path))


def load_machine(machine: str) -> MachineProfile:
    """Profile shipped with the simulator, by folder name (e.g. "brm_pro_1300")."""
    return load_profile(MACHINES_DIR / machine / "profile.yaml")
