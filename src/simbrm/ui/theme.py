"""Interface theme: enforced light palette, text contrast, icon.

Why: under Windows in dark mode, Qt gives a dark palette (white text) while the simulator
draws several fixed light backgrounds (panel front, screen, bed). On the development PC,
the « Contrôle et matériau » (control and material) panel thus showed white text on grey,
hard to read. So the whole application gets a **light** palette, the same whatever the
Windows theme, with Qt's "Fusion" style, which follows the palette entirely (observed on
the development PC in dark mode: with the "windows11" style, the palette stays dark; with
Fusion and the light palette, menus, panels (then docks), lists and tooltips are light).

Contrast: luminance ratio of WCAG 2.1 (W3C, success criterion 1.4.3 "Contrast (Minimum)"):
(L1 + 0.05) / (L2 + 0.05), at least 4.5 to 1 for text. The tests check it for the palette
and for the colours fixed in the code (tests/test_theme.py).
"""

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPalette

# Minimum contrast ratio of a text (WCAG 2.1, criterion 1.4.3, level AA).
MIN_CONTRAST = 4.5

# Icon of the window and of the taskbar: the blue "BRM" square of the logo, taken from the
# BRM manual.
ICON_PATH = Path(__file__).with_name("brm.ico")
# Neutral icon drawn by code (tools/make_icon.py: a laser beam on a plate, no logo, no name),
# used when the BRM icon above is not installed (it may be left out of a copy).
NEUTRAL_ICON_PATH = Path(__file__).with_name("app.ico")
# Application identifier for Windows: the taskbar groups windows by identifier; without
# ours, it takes Python's, hence its icon (assumed from the Microsoft documentation of
# SetCurrentProcessExplicitAppUserModelID, "Application User Model IDs"; not checked on the
# development PC).
APP_USER_MODEL_ID = "FabLab.SimulateurBRM"

_R = QPalette.ColorRole
# Light palette (inspired by Fusion's light palette). The selection blue is darker than
# Fusion's (#308cc6): white text on it at 6.6 to 1 instead of 3.7.
LIGHT_COLORS: dict[QPalette.ColorRole, str] = {
    _R.Window: "#efefef",
    _R.WindowText: "#000000",
    _R.Base: "#ffffff",
    _R.AlternateBase: "#f5f5f5",
    _R.ToolTipBase: "#ffffdc",
    _R.ToolTipText: "#000000",
    _R.PlaceholderText: "#6b6b6b",
    _R.Text: "#000000",
    _R.Button: "#efefef",
    _R.ButtonText: "#000000",
    _R.BrightText: "#ffffff",
    _R.Light: "#ffffff",
    _R.Midlight: "#cacaca",
    _R.Mid: "#b8b8b8",
    _R.Dark: "#9f9f9f",
    _R.Shadow: "#767676",
    _R.Highlight: "#1f5f99",
    _R.HighlightedText: "#ffffff",
    _R.Link: "#1f5f99",
    _R.LinkVisited: "#6a1b9a",
}
# Text colours of the messages, readable on white and on the grey of the windows: red for
# errors (5.6 to 1 on white), dark orange for warnings (5.4 to 1; the former orange #b26a00
# only gave 4.2).
ERROR_TEXT = "#c62828"
WARNING_TEXT = "#9a5b00"

# Texts of disabled elements: greyed on purpose (WCAG requires no contrast for them).
DISABLED_TEXT = "#8a8a8a"

# (text, background) pairs of the palette that carry text: checked by the tests.
TEXT_ROLES: tuple[tuple[QPalette.ColorRole, QPalette.ColorRole], ...] = (
    (_R.WindowText, _R.Window),
    (_R.Text, _R.Base),
    (_R.Text, _R.AlternateBase),
    (_R.PlaceholderText, _R.Base),
    (_R.ButtonText, _R.Button),
    (_R.ToolTipText, _R.ToolTipBase),
    (_R.HighlightedText, _R.Highlight),
    (_R.Link, _R.Base),
    (_R.LinkVisited, _R.Base),
)


def _channel(value: float) -> float:
    """sRGB component (0 to 1) → linear component (WCAG 2.1 formula)."""
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def luminance(color: QColor) -> float:
    """Relative luminance of a colour (0 = black, 1 = white), according to WCAG 2.1."""
    r, g, b = (_channel(c) for c in (color.redF(), color.greenF(), color.blueF()))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(first: QColor | str, second: QColor | str) -> float:
    """Contrast ratio between two colours, from 1 (identical) to 21 (black on white)."""
    a, b = luminance(QColor(first)), luminance(QColor(second))
    light, dark = max(a, b), min(a, b)
    return (light + 0.05) / (dark + 0.05)


def readable_text(background: QColor | str) -> QColor:
    """Black or white, whichever reads best on ``background``."""
    black, white = QColor("#000000"), QColor("#ffffff")
    if contrast_ratio(black, background) >= contrast_ratio(white, background):
        return black
    return white


def light_palette() -> QPalette:
    """The light palette of the application, for active, inactive and disabled elements."""
    palette = QPalette()
    for role, value in LIGHT_COLORS.items():
        palette.setColor(role, QColor(value))  # all groups
    for role in (_R.WindowText, _R.Text, _R.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(DISABLED_TEXT))
    return palette


def apply_light_theme(app: QGuiApplication) -> None:
    """Enforces the light palette on the whole application, even if Windows is in dark mode.

    To be called before creating the window. Three settings: ask for the light colour scheme
    (``QStyleHints.setColorScheme``, Qt 6.8 and later as stated by the Qt documentation), the
    Fusion style (it follows the palette; the "windows11" style does not, see the module
    text), then the palette itself.
    """
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    if hasattr(app, "setStyle"):  # QApplication (widgets); not a bare QGuiApplication
        app.setStyle("Fusion")
    app.setPalette(light_palette())


def icon_path() -> Path:
    """The icon file to use: the BRM icon (``ICON_PATH``) if it is there, otherwise the
    neutral one (``NEUTRAL_ICON_PATH``). Both are read at each call."""
    return ICON_PATH if ICON_PATH.is_file() else NEUTRAL_ICON_PATH


def apply_icon(app: QGuiApplication) -> None:
    """BRM icon for all windows and, under Windows, for the taskbar.

    Without the BRM icon file, the neutral icon ``app.ico`` is used (see ``icon_path``).
    """
    app.setWindowIcon(QIcon(str(icon_path())))
    if sys.platform == "win32":
        import ctypes

        # Function of Windows 7 and later (Microsoft documentation); if it is missing, only
        # the window icon changes.
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except (AttributeError, OSError):
            pass
