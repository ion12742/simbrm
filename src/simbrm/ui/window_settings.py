"""Settings kept from one launch to the next: « Recevoir de LightBurn » (receive from
LightBurn), « Enregistrer les échanges avec LightBurn » (record the exchanges), size and
place of the window, positions of the splitters.

File: ``%LOCALAPPDATA%\\simbrm\\settings.ini`` (Qt INI format, ``QSettings``), next to the
log, on this PC only (never synchronised, never in the repository). A missing or damaged
file prevents nothing: the default settings apply.

At launch (``__main__.run_window``): ``restore_geometry`` before showing the window (no
jump in size), then ``restore_settings`` once it is shown.

The off-screen tools (tools/screenshots.py, tools/measure_performance.py) point
``LOCALAPPDATA`` to a temporary folder: they never overwrite the real settings.

Methods of ``MainWindow`` (ui/main_window.py) in a mixin: they use the attributes of the
window (``self``).
"""

from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings, QTimer

from simbrm.storage.journal import default_path
from simbrm.texts import LANGUAGES, language, tr

LANGUAGE_KEY = "language"
# Language change message, in both languages: it is understood whatever the language
# chosen.
LANGUAGE_CHANGED = (
    "La langue sera changée au prochain démarrage du simulateur.\n"
    "The language will change the next time the simulator starts."
)

SETTINGS_FILE = "settings.ini"
# Settings file and keys written by older versions: read once, when settings.ini does not
# exist yet, and copied under the new keys. The old file is left untouched.
LEGACY_SETTINGS_FILE = "reglages.ini"
LEGACY_KEYS = {
    "langue": LANGUAGE_KEY,
    "fenetre/geometrie": "window/geometry",
    "fenetre/colonnes": "window/columns",
    "fenetre/droite": "window/right",
    "liaison/recevoir": "link/receive",
    "liaison/enregistrer": "link/record",
}


def settings_path() -> Path:
    """Location of the settings file: the local folder of the log."""
    return default_path().parent / SETTINGS_FILE


def _migrate_legacy_settings(path: Path) -> None:
    """Copy the settings of an older version (``reglages.ini``) into ``settings.ini``."""
    legacy_path = path.with_name(LEGACY_SETTINGS_FILE)
    if path.exists() or not legacy_path.is_file():
        return
    legacy = QSettings(str(legacy_path), QSettings.Format.IniFormat)
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    for old_key, new_key in LEGACY_KEYS.items():
        value = legacy.value(old_key)
        if value is not None:
            settings.setValue(new_key, value)
    settings.sync()


def open_settings() -> QSettings:
    """The simulator settings (INI file, created at the first write)."""
    path = settings_path()
    _migrate_legacy_settings(path)
    return QSettings(str(path), QSettings.Format.IniFormat)


def saved_language() -> str:
    """The language chosen last time ("fr" by default, or if the file is damaged)."""
    code = open_settings().value(LANGUAGE_KEY, "fr")
    return code if isinstance(code, str) and code in LANGUAGES else "fr"  # list: damaged


def _as_bool(value: object) -> bool:
    """A boolean read back from an INI file (QSettings sometimes returns the text "true")."""
    if isinstance(value, str):
        return value.lower() == "true"
    return bool(value)


class SettingsMixin:
    """Methods of the main window (see the module text)."""

    # True if the wanted link could not be turned back on at launch (port taken): the wish is
    # kept as long as the user does not touch the checkbox.
    _link_wish_kept = False

    def save_settings(self) -> None:
        """Saves the settings (when the window closes)."""
        settings = open_settings()
        settings.setValue("window/geometry", self.saveGeometry())
        settings.setValue("window/columns", self.columns.saveState())
        settings.setValue("window/right", self.right.saveState())
        settings.setValue("link/receive", self.link is not None or self._link_wish_kept)
        settings.setValue("link/record", self.actions_by_name["record"].isChecked())
        settings.sync()

    def choose_language(self, code: str) -> str:
        """Language chosen in the menu: saved at once, applied at the next start (the texts
        are read when the window is built). Returns the message shown ("" if the language
        does not change)."""
        settings = open_settings()
        settings.setValue(LANGUAGE_KEY, code)
        settings.sync()
        for name, action in self.language_actions.items():
            action.setChecked(name == code)
        if code == language():
            return ""
        self.inform("Langue / Language", LANGUAGE_CHANGED)
        return LANGUAGE_CHANGED

    def restore_geometry(self) -> bool:
        """Size and place from last time, before showing the window; False if there are none
        (or if they are damaged). Qt brings the window back onto a visible screen if the
        screens have changed, and keeps the "maximised" state."""
        geometry = open_settings().value("window/geometry")
        return isinstance(geometry, QByteArray) and self.restoreGeometry(geometry)

    def restore_settings(self, geometry_restored: bool = False) -> str:
        """The rest, once the window is shown; returns the displayed message (or "").
        Without saved geometry: the window takes the available area of the screen.
        The splitters are restored again after the real resize by Windows (maximised
        window). The link is turned back on if it was on (127.0.0.1 only); a taken port
        gives its usual message and the wish is kept for the next time."""
        settings = open_settings()
        if not geometry_restored:
            self.fit_to_screen()
        keys = (("window/columns", self.columns), ("window/right", self.right))
        states = {splitter: settings.value(key) for key, splitter in keys}

        def apply_states() -> None:
            for splitter, state in states.items():
                if isinstance(state, QByteArray):
                    splitter.restoreState(state)

        apply_states()
        QTimer.singleShot(0, self, apply_states)  # after the real resize
        notes = []
        if _as_bool(settings.value("link/record", False)):
            self.actions_by_name["record"].setChecked(True)
            notes.append(tr("paquets enregistrés dans {path}", path=self.record_to))
        if _as_bool(settings.value("link/receive", False)):
            self.actions_by_name["link"].setChecked(True)  # turns the link on
            if self.link is None:  # port taken: message already shown, wish kept
                self._link_wish_kept = True
                return ""
            notes.insert(
                0,
                tr("liaison LightBurn rallumée (127.0.0.1, port {port})", port=self.link.data_port),
            )
        message = tr(" ; ").join(notes)
        if message:
            self._show_message(message)
        return message
