"""State of the control panel: which key does what, dialogs, "Check" screen.

For each key press, this module decides what happens: a machine action (move, Start…), a
machine menu (HOME, Focus) or a panel dialog. It depends on no interface: the Qt screen
(ui/panel.py) displays it, the tests drive it directly (``call_for``). The displayed labels
come from the panel (``panel.yaml``, ``texts`` and ``check_labels``): the core knows no
specific machine.

Dialogs ([M p.35-43], in particular [M p.35] and [M p.43]):

- **Speed**: "Speed: 123 mm/s", Ok/Exit; **Max Power** (MaxPower1) and **Min Power**: same
  method. Values are typed on the keypad: CL clears the old value, digits and the point are
  appended (without CL, they are appended to the old value, assumed), Enter = Ok,
  Esc = Exit. Assumed: only laser 1 can be set (MaxPower2 is not shown); the Min Power
  dialog copies the Max Power one (p.35 does not show it); the dialogs only open at rest;
  speed from 0.1 mm/s to the highest axis speed, power above 0 and up to 100 %, Min Power
  at most equal to Max Power. The manual also moves the input cursor with +/−: not
  simulated;
- **Diagnose**: "Check" screen (limit switches, water protection, switch; "red = active",
  written "ON" here). Assumed: a limit switch is active when the axis is at the end of its
  travel; water protection 1 when the chiller is off, 2 never; the switch when the lid is
  open. Enter or Esc closes the screen.

Menu and File menus (core/panel_menus.py): Y± moves the cursor, Z± changes window
(File ⇄ Udisk), Enter opens, loads or copies, Esc goes back; Stop and Start/Pause also go
through. The File windows close when the machine leaves rest.

Layer settings ([M p.36], §4.3.5 of the manual): at rest, with a job loaded, Enter selects
the first layer; Z± goes to the previous or next layer (the bed does not move during this
choice); CL (or Esc) leaves the choice; Enter opens the "Layer set" window: Layer and Laser
shown, Speed, Max power, Min power editable. Z± goes from one setting to the next; digits,
point and CL edit the chosen setting, as for Speed; Enter (Ok) applies to the layer, Esc
(Exit) cancels. During the choice, Speed, Max Power and Min Power set the chosen layer
(p.32: "the currently selected Layer"). Assumed: the value is typed without the separate
Speed dialog; Layer and Laser are only shown (Z± skips them; the picture shows them as
lists); a single Laser key ("1"); Esc also leaves the choice (the manual only mentions CL);
only modified settings are checked; Min power may be 0 and stays at most Max power; the
modified layer is also the one of the file in memory (same job). HOME or Focus during the
choice abandons it: Enter then keeps its role (homing, autofocus).

Alarms ([M p.43]): an "RDLaser" window shows the message (English text from
panel.yaml). Emergency stop: the message stays until Enter, after unlocking and reset
button no. 2; then HOME homes again. Water Error: Ok (Enter) or Exit (Esc) closes the
window; the machine stays paused (Start resumes once the chiller is back on); each new cut
reopens the window. Assumed: Exit acts like Ok, here as for clearing the emergency stop
message.

The manual settings (Spd, Pow at rest) are used by the manual keys: the arrows move the head
at the Speed speed, the Laser key fires a pulse at the Max Power power.

Priority rules (assumed, so as never to teach a bad habit):

- Stop and Start/Pause always go through, and close the open dialog;
- a dialog closes by itself when the machine leaves the state where it makes sense (alarm,
  emergency stop, power cut, cutting, new job);
- while a dialog is open, only input, Enter, Esc, Stop and Start/Pause go through;
- a dialog does not open while a machine menu (HOME, Focus) is waiting for Enter.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from simbrm.core.job import Job
from simbrm.core.machine import (
    AT_REST_STATES,
    HOME_CHOICES,
    Machine,
    MachineState,
    TransitionError,
)
from simbrm.core.panel import Panel, PanelKey
from simbrm.core.panel_menus import PanelMenus
from simbrm.texts import N_, tr

_NO_FIELD = N_("aucun champ à remplir : ouvrir d'abord Speed, Max Power ou Min Power")
_ALWAYS = ("stop", "start")  # actions that go through even with a dialog open
# Help shown in the window status bar (not on the machine screen).
_CHOICE_HELP = N_(
    "calque {layer} choisi : Z± autre calque, Enter réglages (Layer set), Speed / Max Power / "
    "Min Power pour ce calque, CL pour sortir"
)
MIN_SPEED = 0.1  # mm/s, assumed

# Input dialogs: label key in ``panel.texts``, unit, setting changed.
_ENTRY_DIALOGS = {
    "speed": ("speed", "mm/s", "manual_speed"),
    "max_power": ("max_power", "%", "manual_power_max"),
    "min_power": ("min_power", "%", "manual_power_min"),
}


# Layer setting changed by each dialog when a layer is selected.
_LAYER_ATTRIBUTE = {"speed": "speed", "max_power": "power_max", "min_power": "power_min"}
# Settings editable in "Layer set", in the order of the window [M p.36].
LAYER_FIELDS = (("speed", "Speed", "mm/s"), ("power_max", "Max power", "%"),
                ("power_min", "Min power", "%"))  # fmt: skip


@dataclass
class LayerEdit:
    """Open "Layer set" window: which layer, which setting, the typed texts."""

    layer: int
    field: int  # index in LAYER_FIELDS
    texts: dict[str, str]
    original: dict[str, str]  # texts at opening (an unchanged setting is not checked)


@dataclass
class Entry:
    """Input in progress in a dialog: which setting, and the typed text."""

    kind: str  # "speed", "max_power" or "min_power"
    text: str
    layer: int | None = None  # layer being set (chosen with Enter, Z±), or None: manual setting


def _refuse(message: str) -> Callable[[], None]:
    """Action that refuses with ``message`` (shown in the status bar)."""

    def refused() -> None:
        raise TransitionError(message)

    return refused


def _number(value: float) -> str:
    """Readable number without scientific notation ("45", "12.3")."""
    return f"{value:.3f}".rstrip("0").rstrip(".")


class PanelState:
    """Keys, dialogs and manual settings of the panel, for a given machine."""

    def __init__(
        self,
        panel: Panel,
        machine: Machine,
        load_job: Callable[[Job], str] | None = None,
        read_usb_file: Callable[[Path], tuple[Job | None, str]] | None = None,
    ) -> None:
        self.panel = panel
        self.machine = machine
        self.menus = PanelMenus(panel, machine, load_job, read_usb_file)
        # Settings of the manual keys, shown in Idle (at start: those of panel.yaml).
        self.manual_speed = panel.manual_speed
        self.manual_power_max = panel.manual_power_max
        self.manual_power_min = panel.manual_power_min
        self.entry: Entry | None = None
        self.diagnose = False
        self.selected_layer: int | None = None  # layer chosen with Enter, Z±
        self.layer_edit: LayerEdit | None = None  # "Layer set" window open
        self.notice = ""  # last information message from the menus
        self._alert_closed = 0  # number of the last alert closed with Ok or Exit
        self._job_when_opened = None
        self._power_cycle_when_opened = machine.power_cycles

    @property
    def is_open(self) -> bool:
        """True if a dialog occupies the screen (keys go to it first)."""
        self.sync()
        return (
            self.entry is not None or self.diagnose or self.menus.is_open
            or self.layer_edit is not None
        )  # fmt: skip

    def sync(self) -> None:
        """Close the dialog if the machine has left the state where it makes sense."""
        state = self.machine.state
        power_cut = self.machine.power_cycles != self._power_cycle_when_opened
        if self.entry is not None and (
            power_cut
            or state not in AT_REST_STATES
            or self.machine.job is not self._job_when_opened
        ):
            self.entry = None
        if self.diagnose and (power_cut or state in (MachineState.OFF, MachineState.ALARM)):
            self.diagnose = False
        if self.menus.is_open and (power_cut or state in (MachineState.OFF, MachineState.ALARM)):
            self.menus.close()
        if self.menus.screen in ("memory", "udisk", "delete") and state not in AT_REST_STATES:
            self.menus.close()  # File: only at rest
        layer_ok = (
            # An arrow does not close the layer choice.
            state in (*AT_REST_STATES, MachineState.JOGGING)
            and self.machine.job is not None and not power_cut
            and self.machine.job is self._job_when_opened
        )  # fmt: skip
        if (self.selected_layer is not None or self.layer_edit is not None) and not layer_ok:
            self.selected_layer = None
            self.layer_edit = None

    def _text(self, key: str) -> str:
        return self.panel.texts[key]

    # --- Which key does what ----------------------------------------------------------------

    def call_for(self, key: PanelKey) -> Callable[[], None]:
        """Function to run for a press on ``key`` (including a possible refusal)."""
        action, m = key.action, self.machine
        if action is None:
            return _refuse(tr("« {name} » : non simulé pour l'instant", name=key.label))
        self.sync()
        if self.alarm_window() and action in ("press_enter", "press_esc"):
            if self.machine.alert:  # Water Error: Ok or Exit closes the window
                return self._close_alert
            if action == "press_esc" and m.state is MachineState.AWAIT_ENTER:
                return m.press_enter  # Exit acts like Ok: the message is cleared (assumed)
        if self.menus.is_open:
            return self._menu_call(action)
        if self.layer_edit is not None:
            return self._layer_edit_call(action, key.label)
        if action in ("press_home", "press_focus") and self.selected_layer is not None:
            # The layer choice ends: Enter will then go to the HOME or Focus menu.
            machine_call = self._machine_call(action)

            def leave_then_open() -> None:
                machine_call()
                self.selected_layer = None

            return leave_then_open
        if (
            self.selected_layer is not None and self.entry is None and not self.diagnose
            and not m.menu
        ):  # fmt: skip
            call = self._layer_choice_call(action)
            if call is not None:
                return call
        if self.is_open:
            if action in _ALWAYS:
                call = self._machine_call(action)
                return lambda: self._close_then(call)
            if action == "press_enter":
                return self.validate
            if action == "press_esc":
                return self.cancel
            if action == "type_char":
                return lambda: self.type_char(key.label)
            if action == "clear_field":
                return self.clear
            return _refuse(tr("dialogue ouvert : Enter (Ok) ou Esc (Exit) d'abord"))
        dialogs = {
            "open_speed": lambda: self.open_entry("speed"),
            "open_max_power": lambda: self.open_entry("max_power"),
            "open_min_power": lambda: self.open_entry("min_power"),
            "open_diagnose": self.open_diagnose,
            "open_menu": self._open_menu,
            "open_file": self._open_file,
        }
        if action in dialogs:
            return dialogs[action]
        if action in ("type_char", "clear_field"):
            return _refuse(tr(_NO_FIELD))
        if (
            action == "press_enter" and not m.menu and m.state in AT_REST_STATES
            and m.job is not None and m.job.layers
        ):  # fmt: skip
            return self._select_first_layer
        if m.menu == "home" and action in ("jog_x_plus", "jog_y_plus"):
            return lambda: m.select_home_axes(1)
        if m.menu == "home" and action in ("jog_x_minus", "jog_y_minus"):
            return lambda: m.select_home_axes(-1)
        return self._machine_call(action)

    def _close_alert(self) -> None:
        self._alert_closed = self.machine.alert_count

    def alarm_window(self) -> list[str]:
        """Alarm window "RDLaser" (empty if there is none): title, message, buttons."""
        m, texts = self.machine, self.panel.alarm_texts
        if m.state is MachineState.OFF:
            return []  # machine powered off: screen dark, no window
        title, buttons = self._text("alarm_title"), self._text("alarm_buttons")
        if m.alert and m.alert_count != self._alert_closed:
            message = m.profile.alert_text(m.alert)  # screen text: from the profile
            # p.43: message on two lines ("Water Error", then "Work Paused").
            return [title, *message.split(" / "), buttons]
        if m.alarm_code:
            message = texts.get(m.alarm_code, m.alarm_message)
            lines = [title, *message.split(" / ")]
            # Assumed: the buttons are only shown when they are useful (while "waiting for
            # Enter", Ok or Exit clears the message); the picture on p.43 always shows them.
            if m.state is MachineState.AWAIT_ENTER:
                lines.append(buttons)
            return lines
        return []

    def _close_then(self, call: Callable[[], None]) -> None:
        self.entry = None
        self.diagnose = False
        self.layer_edit = None
        self.selected_layer = None
        self.menus.stack.clear()
        call()

    def _open_menu(self) -> None:
        self._require_no_machine_menu("Menu")
        self.menus.open_menu()
        self._power_cycle_when_opened = self.machine.power_cycles

    def _open_file(self) -> None:
        self._require_no_machine_menu("File")
        self.menus.open_file()
        self._power_cycle_when_opened = self.machine.power_cycles

    def _menu_call(self, action: str) -> Callable[[], None]:
        """Key pressed while a Menu or File screen is open."""
        if action in _ALWAYS:
            call = self._machine_call(action)
            return lambda: self._close_then(call)
        if self.menus.screen == "delete" and action not in ("press_enter", "press_esc"):
            # "Delete" confirmation: only Ok or Exit.
            return _refuse(tr("« Delete » : Enter (Ok) ou Esc (Exit)"))
        if action == "jog_y_plus":
            return lambda: self.menus.move(1)
        if action == "jog_y_minus":
            return lambda: self.menus.move(-1)
        if action in ("jog_z_plus", "jog_z_minus"):
            return self.menus.switch_window
        if action == "press_enter":
            return self._menu_enter
        if action == "press_esc":
            return self.menus.back
        if action == "clear_field":  # "Delete" in the File window
            return self.menus.ask_delete
        return _refuse(tr("menu ouvert : Y± pour choisir, Enter, ou Esc pour revenir"))

    def _menu_enter(self) -> None:
        self.menus.info = ""
        message = self.menus.enter()
        if message and message != self.menus.info:  # otherwise: information (copy, Delete)
            raise TransitionError(message)
        self.notice = message  # information message (copy), shown by the interface

    def _machine_call(self, action: str) -> Callable[[], None]:
        m, step, z = self.machine, self.panel.jog_step, self.panel.z_step
        calls: dict[str, Callable[[], None]] = {
            "press_reset": m.press_reset,
            "press_home": m.press_home,
            "press_enter": m.press_enter,
            "press_esc": m.press_esc,
            "press_focus": m.press_focus,
            "set_origin": m.set_origin,
            "frame": m.frame,
            "start": m.start,
            "stop": m.stop,
            # Fire at the power of the Laser key, set by Max Power [M p.32-33].
            "fire_laser": lambda: m.fire_laser(self.manual_power_max),
            # X+ and Y+ increase X and Y. On screen (machine zero at the back right):
            # X+ goes to the left, Y+ goes down (towards the front). Assumed, as are the
            # triangles drawn on the keys (provisional).
            # Arrows at the speed of the Speed key [M p.32-33].
            "jog_x_plus": lambda: m.jog(step, 0, self.manual_speed),
            "jog_x_minus": lambda: m.jog(-step, 0, self.manual_speed),
            "jog_y_plus": lambda: m.jog(0, step, self.manual_speed),
            "jog_y_minus": lambda: m.jog(0, -step, self.manual_speed),
            "jog_z_plus": lambda: m.jog_z(z),
            "jog_z_minus": lambda: m.jog_z(-z),
        }
        return calls.get(action, _refuse(tr("action « {action} » non disponible", action=action)))

    # --- Layer settings -------------------------------------------------------------------------

    def _select_first_layer(self) -> None:
        """Enter at rest: the first layer is selected (§4.3.5)."""
        self.selected_layer = self.machine.job.layers[0].index
        self._job_when_opened = self.machine.job
        self._power_cycle_when_opened = self.machine.power_cycles
        self.notice = tr(_CHOICE_HELP, layer=self.selected_layer)

    def _layer_choice_call(self, action: str) -> Callable[[], None] | None:
        """Key pressed during a layer choice; None: the key keeps its usual role."""
        if action in ("jog_z_plus", "jog_z_minus"):
            step = 1 if action == "jog_z_plus" else -1
            return lambda: self._move_layer(step)
        if action == "press_enter":
            return self._open_layer_set
        if action in ("clear_field", "press_esc"):
            return self._leave_layer_choice
        return None

    def _leave_layer_choice(self) -> None:
        self.selected_layer = None

    def _move_layer(self, step: int) -> None:
        """Z±: next or previous layer (stopped at the ends); the bed does not move."""
        indexes = [layer.index for layer in self.machine.job.layers]
        position = indexes.index(self.selected_layer) + step
        self.selected_layer = indexes[min(len(indexes) - 1, max(0, position))]
        self.notice = tr(_CHOICE_HELP, layer=self.selected_layer)

    def _open_layer_set(self) -> None:
        """Enter on a selected layer: "Layer set" window."""
        layer = self.machine.job.layer(self.selected_layer)
        # To one decimal, like the screen (a power read back from a .rd is e.g. 60.001 %).
        texts = {name: _number(round(getattr(layer, name), 1)) for name, _, _ in LAYER_FIELDS}
        self.layer_edit = LayerEdit(layer.index, 0, texts, dict(texts))

    def _layer_edit_call(self, action: str, label: str) -> Callable[[], None]:
        """Key pressed while "Layer set" is open."""
        edit = self.layer_edit
        if action in _ALWAYS:
            call = self._machine_call(action)
            return lambda: self._close_then(call)
        if action in ("jog_z_plus", "jog_z_minus"):
            step = 1 if action == "jog_z_plus" else -1

            def move() -> None:
                edit.field = min(len(LAYER_FIELDS) - 1, max(0, edit.field + step))

            return move
        name = LAYER_FIELDS[edit.field][0]
        if action == "type_char":

            def type_char() -> None:
                text = edit.texts[name]
                if not (label == "." and "." in text) and len(text) < 8:
                    edit.texts[name] = text + label

            return type_char
        if action == "clear_field":
            return lambda: edit.texts.__setitem__(name, "")
        if action == "press_esc":
            return self._close_layer_set
        if action == "press_enter":
            return self._apply_layer_set
        return _refuse(tr("fenêtre « Layer set » ouverte : Enter (Ok) ou Esc (Exit) d'abord"))

    def _checked_value(self, name: str, title: str, unit: str, text: str) -> float:
        """Value typed for a layer setting, checked (refused with a clear message)."""
        try:
            value = float(text)
        except ValueError:
            raise TransitionError(
                tr("« {title} » : valeur « {text} » illisible", title=title, text=text)
            ) from None
        low, high = self._limits("speed" if name == "speed" else "power")
        if name == "power_min":
            ok = 0 <= value <= high  # Min power may be 0 (assumed)
            limits = tr("de 0 à {high} {unit}", high=_number(high), unit=unit)
        else:
            ok = low <= value <= high and value > 0
            limits = tr("au-dessus de 0 et jusqu'à {high} {unit}", high=_number(high), unit=unit)
        if not ok:
            raise TransitionError(
                tr(
                    "« {title} » : {value} {unit} refusé ({limits})",
                    title=title, value=_number(value), unit=unit, limits=limits,
                )
            )  # fmt: skip
        return value

    def _close_layer_set(self) -> None:
        self.layer_edit = None

    def _apply_layer_set(self) -> None:
        """Ok: check the three settings, then apply them to the layer."""
        edit = self.layer_edit
        layer = self.machine.job.layer(edit.layer)
        values = {}
        for name, title, unit in LAYER_FIELDS:
            text = edit.texts[name]
            if text == edit.original[name]:
                continue  # unchanged: keep the file value as it is
            values[name] = self._checked_value(name, title, unit, text)
        power_max = values.get("power_max", layer.power_max)
        power_min = values.get("power_min", layer.power_min)
        if power_min > power_max:
            raise TransitionError(tr("« Min power » au-dessus de « Max power » (refusé, supposé)"))
        for name, value in values.items():
            setattr(layer, name, value)
        self.layer_edit = None

    # --- Opening --------------------------------------------------------------------------------

    def _require_no_machine_menu(self, name: str) -> None:
        if self.machine.menu:
            raise TransitionError(
                tr("« {action} » impossible : menu ouvert, faites Enter ou Esc", action=name)
            )

    def open_entry(self, kind: str) -> None:
        """Speed, Max Power, Min Power keys: open the input dialog (at rest)."""
        title_key, _, attribute = _ENTRY_DIALOGS[kind]
        title = self._text(title_key)
        if self.machine.state not in AT_REST_STATES:
            raise TransitionError(
                tr(
                    "« {title} » : seulement au repos (machine {state})",
                    title=title, state=tr(self.machine.state.value),
                )
            )  # fmt: skip
        self._require_no_machine_menu(title)
        self.diagnose = False
        if self.selected_layer is not None and self.machine.job is not None:
            # p.32: the key also sets "the currently selected Layer".
            layer = self.machine.job.layer(self.selected_layer)
            value = round(getattr(layer, _LAYER_ATTRIBUTE[kind]), 1)
            self.entry = Entry(kind, _number(value), self.selected_layer)
        else:
            self.entry = Entry(kind, _number(getattr(self, attribute)))
        self._job_when_opened = self.machine.job
        self._power_cycle_when_opened = self.machine.power_cycles

    def open_diagnose(self) -> None:
        """Diagnose key: "Check" screen."""
        if self.machine.state in (MachineState.OFF, MachineState.ALARM):
            raise TransitionError(
                tr(
                    "« {action} » impossible : machine {state}",
                    action="Diagnose", state=tr(self.machine.state.value),
                )
            )  # fmt: skip
        self._require_no_machine_menu("Diagnose")
        self.entry = None
        self.diagnose = True
        self._power_cycle_when_opened = self.machine.power_cycles

    # --- Keys inside a dialog ---------------------------------------------------------------

    def type_char(self, char: str) -> None:
        """Digit or point typed on the keypad."""
        if self.entry is None:
            raise TransitionError(tr(_NO_FIELD))
        if char == "." and "." in self.entry.text:
            return  # a single decimal point
        if len(self.entry.text) < 8:
            self.entry.text += char

    def clear(self) -> None:
        """CL: clear the field."""
        if self.entry is None:
            raise TransitionError(tr(_NO_FIELD))
        self.entry.text = ""

    def cancel(self) -> None:
        """Esc (Exit): close the dialog without changing anything."""
        self.entry = None
        self.diagnose = False

    def validate(self) -> None:
        """Enter (Ok): store the value if it is allowed, then close the dialog."""
        if self.diagnose:
            self.diagnose = False
            return
        if self.entry is None:
            raise TransitionError(tr(_NO_FIELD))
        kind, text = self.entry.kind, self.entry.text
        title_key, unit, attribute = _ENTRY_DIALOGS[kind]
        title = self._text(title_key)
        try:
            value = float(text)
        except ValueError:
            raise TransitionError(
                tr("« {title} » : valeur « {text} » illisible", title=title, text=text)
            ) from None
        low, high = self._limits(kind)
        if not low <= value <= high or value <= 0:
            raise TransitionError(
                tr(
                    "« {title} » : {value} {unit} refusé (de {low} à {high} {unit})",
                    title=title, value=_number(value), unit=unit, low=_number(low),
                    high=_number(high),
                )
            )  # fmt: skip
        if self.entry.layer is not None:
            layer = self.machine.job.layer(self.entry.layer)
            low_power, high_power = layer.power_min, layer.power_max
        else:
            low_power, high_power = self.manual_power_min, self.manual_power_max
        if kind == "min_power" and value > high_power:
            raise TransitionError(
                tr("« {title} » : au-dessus de Max Power (refusé, supposé)", title=title)
            )
        if kind == "max_power" and value < low_power:
            raise TransitionError(tr("« {title} » : sous Min Power (refusé, supposé)", title=title))
        if self.entry.layer is not None:
            setattr(layer, _LAYER_ATTRIBUTE[kind], value)
        else:
            setattr(self, attribute, value)
        self.entry = None

    def _limits(self, kind: str) -> tuple[float, float]:
        """Bounds of a setting: speed (0.1 mm/s to the highest axis speed) or
        power (0 to 100 %)."""
        if kind == "speed":
            profile = self.machine.profile
            return MIN_SPEED, max(profile.max_speed_x, profile.max_speed_y)
        return 0.0, 100.0

    # --- Screen ---------------------------------------------------------------------------------

    def lines(self) -> list[str]:
        """Lines added to the screen: machine menu, then the open dialog."""
        self.sync()
        lines: list[str] = []
        m = self.machine
        if m.menu == "home":
            # The four choices of the menu, cursor ">" (the manual shows them all, p.35).
            lines.append(tr("{title} (X±/Y± choix, Enter)", title=self._text("axis_reset")))
            for choice in HOME_CHOICES:
                marker = "> " if choice == m.home_axes else "  "
                lines.append(f"{marker}{choice} Axis Reset")
        elif m.menu == "focus":
            lines.append(self._text("focus"))
        lines += self.menus.lines()
        if self.layer_edit is not None:
            edit = self.layer_edit
            t = self._text
            lines.append(t("layer_set"))
            lines.append(f"  {t('layer_field')}: {edit.layer}")
            for position, (name, title, unit) in enumerate(LAYER_FIELDS):
                chosen = position == edit.field
                cursor = "_" if chosen else ""
                marker = "> " if chosen else "  "
                lines.append(f"{marker}{title}: {edit.texts[name]}{cursor} {unit}")
                if name == "speed":
                    lines.append(f"  {t('laser_field')}: 1")
            lines.append(t("ok_exit"))
        if self.entry is not None:
            title_key, unit, _ = _ENTRY_DIALOGS[self.entry.kind]
            lines += [f"{self._text(title_key)}: {self.entry.text}_ {unit}", self._text("ok_exit")]
        elif self.diagnose:
            lines.append(self._text("check"))
            lines += [f"{name}: {'ON' if on else 'off'}" for name, on in self.check_inputs()]
        return lines

    def check_inputs(self) -> list[tuple[str, bool]]:
        """Inputs of the "Check" screen and their state (true = active, red on the machine)."""
        m, p = self.machine, self.machine.profile
        x, y = m.head if m.head is not None else (None, None)

        def at(value: float | None, end: float) -> bool:
            return value is not None and abs(value - end) < 1e-6

        active = {
            "limit_x_plus": at(x, p.area_x),
            "limit_x_minus": at(x, 0.0),
            "limit_y_plus": at(y, p.area_y),
            "limit_y_minus": at(y, 0.0),
            "limit_z_plus": at(m.bed_z, p.area_z),
            "limit_z_minus": at(m.bed_z, 0.0),
            "water_1": not m.peripherals["chiller"],
            "water_2": False,
            "lid": not m.peripherals["lid_closed"],
        }
        return [(label, active[key]) for key, label in self.panel.check_labels.items()]
