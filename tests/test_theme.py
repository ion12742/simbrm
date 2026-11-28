"""Tests of the forced light palette, text contrast and the BRM icon.

The contrast (WCAG 2.1, criterion 1.4.3) must be at least 4.5 to 1 for every text, whether
Windows is in light or dark theme: we simulate both system palettes, apply the simulator
theme, then check the palette, every widget of the window and the colours set in the code.
"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QWidget

from simbrm.core.panel import load_panel
from simbrm.ui import bed, keys, results, screen, side_panel
from simbrm.ui.checklist import STATUS_COLORS
from simbrm.ui.panel import PANEL_BACKGROUND, PANEL_HEADING
from simbrm.ui.theme import (
    ERROR_TEXT,
    ICON_PATH,
    LIGHT_COLORS,
    MIN_CONTRAST,
    NEUTRAL_ICON_PATH,
    TEXT_ROLES,
    WARNING_TEXT,
    apply_icon,
    apply_light_theme,
    contrast_ratio,
    icon_path,
    readable_text,
)

_R = QPalette.ColorRole
WHITE, WINDOW = "#ffffff", LIGHT_COLORS[_R.Window]

# Windows 11 dark palette: Window #1e1e1e, Base #2d2d2d, white text, tooltips #d4d4d4 on
# #3c3c3c (measured on the development PC in dark theme, "windows11" style); the other values
# are approximate. Offscreen, asking for the dark colour scheme has no effect, so the
# "dark" case simulates the theme with this palette.
WINDOWS_DARK = {
    _R.Window: "#1e1e1e", _R.WindowText: "#ffffff", _R.Base: "#2d2d2d", _R.Text: "#ffffff",
    _R.AlternateBase: "#353535", _R.Button: "#2d2d2d", _R.ButtonText: "#ffffff",
    _R.ToolTipBase: "#3c3c3c", _R.ToolTipText: "#d4d4d4", _R.Highlight: "#0078d4",
    _R.HighlightedText: "#ffffff", _R.PlaceholderText: "#9d9d9d",
}  # fmt: skip


@pytest.fixture
def system(app):
    """Simulates the Windows theme ("light" or "dark"); restores everything afterwards."""
    style, palette = app.style().name(), app.palette()

    def set_scheme(scheme: str) -> None:
        if scheme == "dark":
            dark = QPalette()
            for role, value in WINDOWS_DARK.items():
                dark.setColor(role, QColor(value))
            app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
            app.setPalette(dark)
        else:
            app.styleHints().setColorScheme(Qt.ColorScheme.Light)

    yield set_scheme
    app.styleHints().unsetColorScheme()
    app.setStyle(style)
    app.setPalette(palette)


def test_contrast_ratio_known_values():
    assert contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast_ratio("#777777", "#777777") == pytest.approx(1.0)
    # Reference value: #767676 on white gives 4.54 (the lightest grey allowed).
    assert contrast_ratio("#767676", "#ffffff") == pytest.approx(4.54, abs=0.01)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_application_palette_is_light_and_readable(app, system, scheme):
    system(scheme)
    apply_light_theme(app)
    palette = app.palette()
    assert palette.color(_R.Window) == QColor(LIGHT_COLORS[_R.Window])
    assert app.style().name().lower() == "fusion"
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        for text, background in TEXT_ROLES:
            ratio = contrast_ratio(palette.color(group, text), palette.color(group, background))
            assert ratio >= MIN_CONTRAST, (scheme, group, text, background, ratio)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_widget_of_the_window_is_readable(app, system, scheme):
    """Every widget of the window: its text colour on its background colour (the widget's own
    palette, style sheets included once the window is shown), in the "active" group.
    Disabled widgets are greyed on purpose: WCAG asks no contrast for them (criterion 1.4.3,
    "incidental").

    Limit: this walk only sees palettes. Colours in HTML (legend), set widget by widget or
    painted by hand (keys, screen) are checked separately, on white and on the window grey
    (``_fixed_pairs``)."""
    from simbrm.__main__ import build_window

    system(scheme)
    apply_light_theme(app)
    window = build_window(None)
    window.show()
    app.processEvents()
    failures = []
    active = QPalette.ColorGroup.Active
    checked = 0
    for widget in [window, *window.findChildren(QWidget)]:
        if not widget.isEnabled():
            continue
        checked += 1
        palette = widget.palette()
        fg = palette.color(active, widget.foregroundRole())
        bg = palette.color(active, widget.backgroundRole())
        text_on_base = contrast_ratio(
            palette.color(active, _R.Text), palette.color(active, _R.Base)
        )
        for name, ratio in (("text/bg", contrast_ratio(fg, bg)), ("Text/Base", text_on_base)):
            if ratio < MIN_CONTRAST:
                failures.append((type(widget).__name__, widget.objectName(), name, ratio))
    window.close()
    assert checked > 100 and failures == []


def test_the_dark_windows_palette_alone_would_be_unreadable_on_the_panel():
    """The observed defect: white text of the dark theme on the light front of the panel."""
    assert contrast_ratio(WINDOWS_DARK[_R.WindowText], PANEL_BACKGROUND) < MIN_CONTRAST


def _fixed_pairs():
    """Text colours set in the code, with the background they are written on."""
    pairs = [
        ("panel heading", PANEL_HEADING, PANEL_BACKGROUND),
        ("error (window)", ERROR_TEXT, WINDOW),
        ("error (field)", ERROR_TEXT, WHITE),
        ("warning (window)", WARNING_TEXT, WINDOW),
        ("warning (list)", WARNING_TEXT, WHITE),
        ("screen", screen.TEXT, screen.SCREEN_BG),
        ("screen, column", screen.TEXT, screen.COLUMN_BG),
        ("screen, field", screen.TEXT, screen.FIELD_BG),
        ("screen, selected layer", screen.TEXT, screen.SELECTED_BG),
        ("screen, status bar", screen.STATUS_TEXT, screen.STATUS_BG),
        ("screen, help", screen.OVERLAY_TEXT, screen.OVERLAY_BG),
        ("bed", bed.LABEL_COLOR, bed.PLATE_COLOR),
        ("emergency stop", side_panel.ESTOP_TEXT, side_panel.ESTOP_FILL),
        ("emergency stop pressed", side_panel.ESTOP_TEXT, side_panel.ESTOP_PRESSED_FILL),
    ]
    for background in (WHITE, WINDOW):  # lists (white) and legend (window grey)
        for outcome, color in results.OUTCOME_COLORS.items():
            pairs.append((f"result {outcome.value}", color, background))
        for severity, color in results.SEVERITY_COLORS.items():
            pairs.append((f"alert {severity.value}", color, background))
    for status, color in STATUS_COLORS.items():
        pairs.append((f"pre-send checklist: {status.name}", color, WHITE))
    for outcome, color in results.OUTCOME_COLORS.items():  # cells of the grid table
        pairs.append((f"cell {outcome.value}", readable_text(color), color))
    for key in load_panel("brm_pro_1300").keys:
        fill = QColor(key.fill) if key.fill else keys.DEFAULT_FILL
        for state, shown in (("", fill), (" pressed", fill.darker(120))):
            pairs.append((f"key {key.id}{state}", keys.key_text_color(shown), shown))
    return pairs


@pytest.mark.parametrize(("where", "text", "background"), _fixed_pairs())
def test_fixed_text_colours_are_readable(where, text, background):
    assert contrast_ratio(text, background) >= MIN_CONTRAST, where


def test_readable_text_picks_black_or_white():
    assert readable_text("#ffffff") == QColor("#000000")
    assert readable_text("#1f5f99") == QColor("#ffffff")


@pytest.mark.skipif(
    not ICON_PATH.is_file(), reason="optional BRM file not present: brm.ico"
)
def test_brm_icon_is_in_the_package_and_set(app):
    from PySide6.QtGui import QIcon

    assert icon_path() == ICON_PATH  # the BRM icon wins when it is there
    sizes = {size.width() for size in QIcon(str(ICON_PATH)).availableSizes()}
    assert {16, 32, 256} <= sizes  # small (taskbar) and large (desktop)
    previous = app.windowIcon()
    apply_icon(app)
    assert not app.windowIcon().isNull()
    app.setWindowIcon(previous)


def test_neutral_icon_is_in_the_package_with_every_size():
    """The neutral icon (tools/make_icon.py) is always there, small and large sizes."""
    from PySide6.QtGui import QIcon

    assert NEUTRAL_ICON_PATH.name == "app.ico" and NEUTRAL_ICON_PATH.is_file()
    sizes = {size.width() for size in QIcon(str(NEUTRAL_ICON_PATH)).availableSizes()}
    assert {16, 32, 256} <= sizes


def test_without_the_brm_icon_the_neutral_icon_is_loaded(app, tmp_path, monkeypatch):
    """Without ``brm.ico``, ``apply_icon`` loads ``app.ico``."""
    from PySide6.QtGui import QIcon

    from simbrm.ui import theme

    monkeypatch.setattr(theme, "ICON_PATH", tmp_path / "brm.ico")  # absent
    assert icon_path() == NEUTRAL_ICON_PATH
    previous = app.windowIcon()
    apply_icon(app)
    loaded = app.windowIcon().pixmap(32, 32).toImage()
    assert loaded == QIcon(str(NEUTRAL_ICON_PATH)).pixmap(32, 32).toImage()
    app.setWindowIcon(previous)


def test_neutral_icon_script_writes_a_readable_icon(app, tmp_path):
    """tools/make_icon.py writes an ICO file that Qt reads, with every size of the script."""
    import importlib.util
    from pathlib import Path

    from PySide6.QtGui import QIcon

    script = Path(__file__).parents[1] / "tools" / "make_icon.py"
    spec = importlib.util.spec_from_file_location("make_icon", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    output = tmp_path / "app.ico"
    assert module.main([str(output)]) == 0
    sizes = sorted(size.width() for size in QIcon(str(output)).availableSizes())
    assert sizes == list(module.SIZES)
    # The packaged icon was written by this script: same sizes.
    packaged = sorted(size.width() for size in QIcon(str(NEUTRAL_ICON_PATH)).availableSizes())
    assert packaged == sizes


def test_launch_applies_the_theme_and_the_icon():
    """The launch (run_window) applies the theme and the icon before creating the window."""
    import ast
    import inspect

    from simbrm import __main__

    calls = [
        node.func.id
        for node in ast.walk(ast.parse(inspect.getsource(__main__.run_window)))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    ]
    assert calls.index("apply_light_theme") < calls.index("build_window")
    assert calls.index("apply_icon") < calls.index("build_window")


def test_icon_is_declared_as_package_data():
    import tomllib
    from pathlib import Path

    pyproject = Path(__file__).parents[1] / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    assert data["tool"]["setuptools"]["package-data"]["simbrm.ui"] == ["*.ico"]
