"""Machine control panel: the screen and the keys, described by ``panel.yaml``.

The screen follows the main screen of the manual [M p.34]:
``File:``, ``Spd:``, ``Pow:`` (max %/min %), ``X:`` ``Y:`` ``Z:`` to a tenth of a millimetre,
the layers, and the status bar "Idle  Count:n". In Idle, Spd and Pow are those of the manual
keys; in Run or Pause, those of the current layer.

Each key calls the machine through the window (which shows the refusals).
A key without an action shows « non simulé pour l'instant ».

What each key does (machine, HOME or Focus menu, Speed, Max Power, Min Power dialogs,
"Check" screen) is decided by core/panel_state.py; this module only displays and passes on.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from simbrm.core.job import Job
from simbrm.core.machine import CUTTING_STATES, Machine, MachineState
from simbrm.core.panel import Panel
from simbrm.core.panel_state import PanelState
from simbrm.texts import DEFAULT_LANGUAGE, language, tr
from simbrm.ui.keys import KeyButton
from simbrm.ui.peripherals import PeripheralsPanel
from simbrm.ui.screen import PanelScreen
from simbrm.ui.side_panel import SidePanel

# Panel front, light grey as in the manual picture [M p.32], and its dark title.
PANEL_BACKGROUND = "#e9eaee"
PANEL_HEADING = "#222222"


def _mm(value: float | None) -> str:
    """Coordinate to a tenth of a millimetre, or "?" if it is unknown."""
    return "?" if value is None else f"{value:.1f}"


@dataclass
class ScreenData:
    """What the screen shows: text lines (``text()``), fields of the right column, status
    bar, window on top (menu, dialog, alarm)."""

    lines: list[str] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)
    status: str = ""
    overlay: list[str] = field(default_factory=list)
    selected_layer: int | None = None  # layer chosen on the panel, highlighted


def number_ranges(numbers: list[int]) -> str:
    """"0, 1, 2, 3, 7" → "0–3, 7": three or more consecutive numbers become a range."""
    parts: list[str] = []
    start = previous = None
    for n in sorted(numbers) + [None]:
        if start is not None and n == previous + 1:
            previous = n
            continue
        if start is not None:
            if previous - start >= 2:
                parts.append(f"{start}–{previous}")
            else:
                parts += [str(x) for x in range(start, previous + 1)]
        start = previous = n
    return ", ".join(parts)


def screen_data(panel: Panel, machine: Machine, state: PanelState | None = None) -> ScreenData:
    """Content of the panel screen for the current state of the machine (and of the dialogs)."""
    if machine.state is MachineState.OFF:
        return ScreenData()
    state = state if state is not None else PanelState(panel, machine)
    state.sync()  # closes what no longer makes sense (power cut, cut started…)
    job = machine.job
    speed, power_max, power_min = (
        state.manual_speed, state.manual_power_max, state.manual_power_min,
    )  # fmt: skip
    if machine.state in CUTTING_STATES and job is not None:
        # Current layer; during the approach, before the first path, the first cut layer
        # (assumed: the machine already shows the job settings).
        index = machine.current_layer
        if index is None:
            index = next((s.layer for s in job.strokes if s.laser_on), None)
        if index is not None:
            layer = job.layer(index)
            speed, power_max, power_min = layer.speed, layer.power_max, layer.power_min
    x, y = machine.head if machine.head is not None else (None, None)
    # Assumed: the manual shows a list of layer colours; in text, their count and their
    # numbers ("Layers: 1 (n° 2)" = one layer, no. 2); on screen, bars.
    if job:
        numbers = number_ranges([layer.index for layer in job.layers])
        layers = f"{len(job.layers)} (n° {numbers})" if job.layers else "0"
    else:
        layers = "-"
    # "File:" = number of the file in memory [M p.34]; the name is added in the text
    # (assumed, more telling for the user); the screen field shows the number.
    number = machine.memory_number()
    if job is None:
        name, file_field = "-", ""
    elif number is None:
        # Assumed: a job outside the memory shows its name, cut to 8 characters.
        name, file_field = job.name or "-", (job.name or "")[:8]
    else:
        name, file_field = f"{number:03d} {job.name or ''}".rstrip(), f"{number:03d}"
    status = f"{panel.state_labels[machine.state]}  Count:{machine.count}"
    fields = {
        "File": file_field,
        "Spd": f"{speed:g}mm/s",
        "Pow": f"{power_max:.1f}%/{power_min:.1f}%",
        # Assumed: empty fields as long as the position is unknown (before homing).
        "X": _mm(x).replace("?", ""),
        "Y": _mm(y).replace("?", ""),
        "Z": _mm(machine.bed_z).replace("?", ""),
    }
    # "RDLaser" alarm window [M p.43]: English texts of panel.yaml.
    alerts = state.alarm_window()
    overlay = [*state.lines(), *alerts]  # HOME or Focus menu, open dialog, alerts
    if state.menus.is_open:
        # A menu window (Menu, File) replaces the main screen in the text, and is drawn on
        # top of the screen; the alerts stay visible under the menu.
        menu = [*state.menus.lines(), *alerts]
        return ScreenData(menu, fields, status, menu)
    lines = [
        f"File: {name}",
        f"Spd: {speed:g} mm/s",
        f"Pow: {power_max:.1f}%/{power_min:.1f}%",
        f"X: {_mm(x)}",
        f"Y: {_mm(y)}",
        f"Z: {_mm(machine.bed_z)}",
        f"Layers: {layers}",
        status,
        *overlay,
    ]
    return ScreenData(lines, fields, status, overlay, state.selected_layer)


def screen_lines(panel: Panel, machine: Machine, state: PanelState | None = None) -> list[str]:
    """Text lines of the screen (what ``PanelScreen.text()`` reads)."""
    return screen_data(panel, machine, state).lines


# French names of the keyboard keys for the tooltips (an AZERTY keyboard).
_KEY_NAMES_FR = {
    "Return": "Entrée", "Enter": "Entrée du pavé", "Escape": "Échap", "Esc": "Échap",
    "PgUp": "Pg préc", "PgDown": "Pg suiv", "Backspace": "Retour arrière", "Shift": "Maj",
    "Up": "flèche haut", "Down": "flèche bas", "Left": "flèche gauche",
    "Right": "flèche droite", "Del": "Suppr", "Delete": "Suppr", "Ctrl": "Ctrl",
}  # fmt: skip
# Keys that repeat when held down (moves); the others do not.
_REPEATING = {"jog_x_plus", "jog_x_minus", "jog_y_plus", "jog_y_minus",
              "jog_z_plus", "jog_z_minus"}  # fmt: skip


def _french(shortcut: str) -> str:
    """"Shift+P" → "Maj+P", "PgUp" → "Pg préc" in French; in English, the Qt names as they
    are ("Shift+P")."""
    if language() != DEFAULT_LANGUAGE:
        return shortcut
    return "+".join(_KEY_NAMES_FR.get(part, part) for part in shortcut.split("+"))


def key_tooltip(key) -> str:
    """Tooltip of a key: its role, its keyboard shortcut, its source."""
    lines = [tr("{label} : {role}", label=key.label, role=key.role) if key.role else key.label]
    if key.shortcuts:
        keys = tr(" ou ").join(_french(s) for s in key.shortcuts)
        lines.append(tr("Clavier : {keys}", keys=keys))
    lines.append(tr("Source : {source}", source=key.source))
    if key.action is None:
        lines.append(tr("Non simulé pour l'instant"))
    return "\n".join(lines)


def _overlay_target(title: str) -> str:
    """Key whose card explains a window line: "Speed" (dialog or "Layer set") → speed,
    "Max power", "MaxPower1" → max_power…; "" otherwise."""
    name = "".join(c for c in title.lower() if c.isalpha())
    for prefix, key in (("speed", "speed"), ("maxpower", "max_power"), ("minpower", "min_power")):
        if name.startswith(prefix):
            return key
    return ""


class ControlPanel(QWidget):
    """The screen and the keys of the panel, connected to a machine."""

    def __init__(
        self,
        panel: Panel,
        machine: Machine,
        run: Callable[[Callable[[], None]], str],
        message: Callable[[str], None],
        parent: QWidget | None = None,
        load_job: Callable[[Job], str] | None = None,
        read_usb_file: Callable[[Path], tuple[Job | None, str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.panel = panel
        self.machine = machine
        # ``load_job`` and ``read_usb_file`` come from the window: load a job from the
        # memory (bed, title) and read a file from the USB stick (File menu).
        self.state = PanelState(panel, machine, load_job, read_usb_file)
        self._run = run  # runs an action and returns the refusal, if any
        self._message = message  # shows a message (window status bar)
        layout = QVBoxLayout(self)
        # Panel front, light grey as in the manual picture [M p.32].
        self.setStyleSheet(f"ControlPanel {{ background: {PANEL_BACKGROUND}; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        heading = QLabel("LASER CONTROL SYSTEMS")
        heading.setStyleSheet(f"font-weight: bold; font-size: 9pt; color: {PANEL_HEADING};")
        layout.addWidget(heading)

        # Graphic screen of p.34 [M p.34], close to 4:3; high enough for the longest menus
        # (Check).
        self.screen = PanelScreen()
        # Preview flipped like the bed (assumed: see ui/screen.py).
        self.screen.mirror = (machine.profile.mirror_x, machine.profile.mirror_y)
        self.screen.setMinimumSize(360, 300)
        # Right click on a field (Spd:, Pow:…) → its card.
        self.screen.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.screen.customContextMenuRequested.connect(self._screen_help)
        # Help asked from the window (``MainWindow.help_for``); nothing without it.
        self.help: Callable[[str, str], str] | None = None
        # Four blocks, as on p.32 [M p.32]: at the top the screen | the keypad; at the bottom
        # the two rows of keys | the move block. A key goes to the left if its column is under
        # the screen, to the right otherwise; at the top if its row is level with the screen.
        # So the screen no longer depends on the height of the round keys, and the move block
        # lines up with the two rows.
        row0, col0, rows, cols = panel.screen_place
        blocks = {name: QGridLayout() for name in ("keypad", "rows", "move")}
        for grid in blocks.values():
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(6)
        self.buttons: dict[str, QPushButton] = {}
        self.shortcuts: dict[str, list[QShortcut]] = {}
        # Creation order = Tab order: left block then right block, row then column.
        for key in sorted(panel.keys, key=lambda k: (k.col >= col0 + cols, k.row, k.col)):
            button = KeyButton(key)
            button.setToolTip(key_tooltip(key))
            for sequence in key.shortcuts:
                # PC keyboard shortcut, valid in the whole window.
                shortcut = QShortcut(QKeySequence(sequence), self)
                shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
                shortcut.setAutoRepeat(key.action in _REPEATING)
                shortcut.activated.connect(lambda k=key.id: self.press(k))
                self.shortcuts.setdefault(key.id, []).append(shortcut)
            button.clicked.connect(lambda _=False, k=key.id: self.press(k))
            # Context help: right click → card of the key.
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda _pos, k=key.id, t=key.label: self.ask_help(k, t)
            )
            if key.col < col0 + cols:
                blocks["rows"].addWidget(button, key.row - (row0 + rows), key.col - col0)
            elif key.row < row0 + rows:
                blocks["keypad"].addWidget(button, key.row - row0, key.col - (col0 + cols))
            else:
                blocks["move"].addWidget(button, key.row - (row0 + rows), key.col - (col0 + cols))
            self.buttons[key.id] = button
        face = self.face = QGridLayout()
        face.setHorizontalSpacing(12)
        face.addWidget(self.screen, 0, 0)
        face.addLayout(blocks["keypad"], 0, 1, Qt.AlignmentFlag.AlignTop)
        face.addLayout(blocks["rows"], 1, 0, Qt.AlignmentFlag.AlignTop)
        face.addLayout(blocks["move"], 1, 1, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(face)
        title = QLabel(f"{panel.name} — {panel.source}")
        title.setWordWrap(True)
        layout.addWidget(title)
        # Power-on panel on the right side: emergency stop, keys, reset no. 2.
        # Next to it: the peripherals, in a grid, so as not to make the window longer.
        self.side = SidePanel(machine, run, self)
        self.peripherals = PeripheralsPanel(machine, run, self)
        row = self._side_row = QHBoxLayout()
        row.addWidget(self.side, 2)
        row.addWidget(self.peripherals, 1)
        layout.addLayout(row)
        # A machine without power switches in its profile does not have this panel.
        self.side.setVisible(bool(machine.profile.power_switches))
        layout.addStretch(1)
        # When the material list has the focus, its arrows and letters go to it: the panel
        # shortcuts are suspended.
        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._follow_focus)
        self.refresh()

    def detach_side(self) -> tuple[QWidget, QWidget]:
        """Removes the side panel and the peripherals from this panel, so that the window places
        them elsewhere (under the panel, in a scroll area); the panel then keeps the width of
        its screen and its keys."""
        layout = self.layout()
        layout.removeItem(self._side_row)
        for widget in (self.side, self.peripherals):
            self._side_row.removeWidget(widget)
        return self.side, self.peripherals

    def ask_help(self, target: str, label: str = "") -> str:
        """Context help on a key or a field (identifier from ``cards.yaml``; ``label``: what the
        student pointed at, for the message); returns the identifier of the opened card, or
        ""."""
        return self.help(target, label) if self.help is not None else ""

    def _screen_help(self, pos) -> None:
        """Right click on the screen: a field of the column, or a line of the open window
        ("Layer set", Speed, Max Power, Min Power dialogs)."""
        point = QPointF(pos)
        field = self.screen.field_at(point)
        if field:
            self.ask_help(f"screen_{field.lower()}", f"{field}:")
            return
        line = self.screen.overlay_line_at(point)
        if line:
            title = line.lstrip("> ").split(":")[0].strip()
            self.ask_help(_overlay_target(title), title)

    def _follow_focus(self, _old, new) -> None:
        enabled = not isinstance(new, QComboBox)
        for shortcuts in self.shortcuts.values():
            for shortcut in shortcuts:
                shortcut.setEnabled(enabled)

    def press(self, key_id: str) -> str:
        """Key press; returns the message shown (refusal or « non simulé »)."""
        key = self.panel.key(key_id)
        self.state.notice = ""
        message = self._run(self.state.call_for(key))
        if not message and self.state.notice:
            self._message(self.state.notice)
        self.refresh()  # a dialog may have changed without the machine changing
        return message

    def refresh(self) -> None:
        """Updates the screen."""
        data = screen_data(self.panel, self.machine, self.state)
        profile = self.machine.profile
        self.side.refresh()
        self.peripherals.refresh()
        # Provisional: the screen draws the job at the file coordinates, without the offset
        # of its origin; what the real RDC shows is unknown (to be confirmed).
        self.screen.set_content(
            data, self.machine.job, self.machine.head, (profile.area_x, profile.area_y)
        )
