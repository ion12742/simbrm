"""Panel menus: "Menu" (settings, information) and "File" (memory, USB stick).

Sources: the manual [M p.35-43], menus [M p.36-42]. The displayed titles come
from the panel (``panel.yaml``, ``menus`` block); this module only chooses by identifiers:
the core knows no particular machine.

- **Menu** [M p.36]: Sys info, Sys config, Func, Userpara, Machpara. Only "Sys info" is
  simulated; it is the "System info" tab of p.37 (laser time, work time, number of jobs,
  X and Y distances). Not simulated: the "Limit info" tab, the Read and Clear buttons,
  "Total on time" (the simulator does not count the time when nothing moves), "Pre work
  time" and "Total count" (meaning not described). The four other Menu entries display
  "not simulated yet";
- **File** [M p.41]: the key opens the list of files in memory directly; Enter = "Read mem
  file": the chosen job is loaded. Z± switches to the **Udisk** window [M p.42] (the USB
  stick) and back; Enter there does "Copy to mem": the file is copied into memory (the
  manual does not describe reading directly from the stick). "Delete": CL on a file in
  memory, then Enter (Ok) or Esc (Exit); refused if that file is running. Assumed: the CL
  key (the manual shows the "Delete" function, not the key that selects it); exact page
  (p.41 memory or p.42 Udisk) to be confirmed in the manual; "Delete all" is not in our
  sources, not simulated. No Delete in the Udisk window: the stick is a folder of the PC
  there, so it would erase real files. Not simulated: the "Count" columns and the preview,
  "Other". The USB stick is a folder of the computer chosen by the user (assumed): only its
  top-level ``.rd`` files are listed, like a stick without sub-folders ([M p.35-43]).

Navigation (assumed: the manual says "X± and Y± = axes or cursor", "Z± = menu pages"):
Y+ and Y− move the cursor, Z± changes window (File ⇄ Udisk), Enter opens, loads or copies,
Esc goes back or closes. Assumed: Esc closes the menu without stopping a cut in progress
(Stop is for that).
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from simbrm.core.job import Job
from simbrm.core.machine import AT_REST_STATES, Machine, MachineState, TransitionError
from simbrm.core.panel import Panel
from simbrm.texts import tr

MENU_IDS = ("sys_info", "sys_config", "func", "userpara", "machpara")
_FILE_WINDOWS = ("memory", "udisk")


def hms(seconds: float) -> str:
    """Duration in the manual's "00:00:00" format (hours:minutes:seconds)."""
    total = int(seconds)
    return f"{total // 3600:02d}:{total // 60 % 60:02d}:{total % 60:02d}"


@dataclass
class _Screen:
    """An open screen: its identifier and the cursor position."""

    id: str  # "menu", "sys_info", "memory", "udisk", "delete" (confirmation)
    cursor: int = 0


class PanelMenus:
    """The panel's "Menu" and "File" menus, for a given machine.

    ``load_job``: loads a job from memory into the window (bed, title…) and returns a
    refusal or ""; without a window, the machine loads it on its own.
    ``read_usb_file``: reads an .rd file from the stick and returns (job, message); the
    job is None if the file is refused.
    """

    def __init__(
        self,
        panel: Panel,
        machine: Machine,
        load_job: Callable[[Job], str] | None = None,
        read_usb_file: Callable[[Path], tuple[Job | None, str]] | None = None,
    ) -> None:
        self.panel = panel
        self.machine = machine
        self.usb_dir: Path | None = None  # "USB stick" inserted (a folder), or none
        self._load_job = load_job
        self._read_usb_file = read_usb_file
        self.stack: list[_Screen] = []  # open screens, the last one is displayed
        # Last information message from Enter (copy, deletion), not a refusal.
        self.info = ""

    def _text(self, key: str) -> str:
        return self.panel.menu_texts[key]

    @property
    def is_open(self) -> bool:
        return bool(self.stack)

    @property
    def screen(self) -> str | None:
        """Identifier of the displayed screen, or None."""
        return self.stack[-1].id if self.stack else None

    # --- Open ---------------------------------------------------------------------------------

    def open_menu(self) -> None:
        """Menu key (powered, not in alarm)."""
        if self.machine.state in (MachineState.OFF, MachineState.ALARM):
            raise TransitionError(
                tr(
                    "« {action} » impossible : machine {state}",
                    action="Menu", state=tr(self.machine.state.value),
                )
            )  # fmt: skip
        self.stack = [_Screen("menu")]

    def open_file(self) -> None:
        """File key: list of the files in memory (at rest only, assumed)."""
        if self.machine.state not in AT_REST_STATES:
            raise TransitionError(
                tr(
                    "« {title} » : seulement au repos (machine {state})",
                    title="File", state=tr(self.machine.state.value),
                )
            )  # fmt: skip
        self.stack = [_Screen("memory")]

    def close(self) -> None:
        self.stack.clear()

    # --- Keys ---------------------------------------------------------------------------------

    def _items(self, screen_id: str) -> list:
        if screen_id == "menu":
            return list(MENU_IDS)
        if screen_id == "memory":
            return list(self.machine.memory)
        if screen_id == "udisk":
            return self._usb_files()
        return []

    def move(self, step: int) -> None:
        """Y±: cursor on the next (+1) or previous (−1) line, stopped at the ends."""
        screen = self.stack[-1]
        count = len(self._items(screen.id))
        if count:
            screen.cursor = min(count - 1, max(0, screen.cursor + step))

    def switch_window(self) -> None:
        """Z± in File: switch from memory to the USB stick (Udisk) and back."""
        screen = self.stack[-1]
        if screen.id not in _FILE_WINDOWS:
            raise TransitionError(tr("Z± : pas de fenêtre à changer ici"))
        self.stack[-1] = _Screen("udisk" if screen.id == "memory" else "memory")

    def ask_delete(self) -> None:
        """CL in the File window (memory): ask to confirm "Delete" of the file under the
        cursor."""
        screen = self.stack[-1]
        if screen.id != "memory":
            raise TransitionError(tr("CL : « Delete » seulement dans la fenêtre File (mémoire)"))
        items = self._items("memory")
        if not items:
            raise TransitionError(tr("« Delete » : la mémoire est vide"))
        self.stack.append(_Screen("delete", min(screen.cursor, len(items) - 1)))

    def back(self) -> None:
        """Esc: previous screen, or close."""
        self.stack.pop()

    def enter(self) -> str:
        """Enter: open, load or copy the choice under the cursor; return a message."""
        screen = self.stack[-1]
        if screen.id == "delete":  # "Delete" confirmed
            number = screen.cursor + 1
            name = self.machine.memory[screen.cursor].name or "-"
            self.machine.delete_from_memory(number)
            self.stack.pop()
            memory = self.stack[-1]
            memory.cursor = max(0, min(memory.cursor, len(self.machine.memory) - 1))
            self.info = f"{number:03d} {name} {self._text('deleted')}"
            return self.info
        items = self._items(screen.id)
        if not items:
            return ""
        choice = items[min(screen.cursor, len(items) - 1)]
        if screen.id == "menu":
            if choice == "sys_info":
                self.stack.append(_Screen("sys_info"))
                return ""
            raise TransitionError(
                tr("« {name} » : non simulé pour l'instant", name=self._text("menu_" + choice))
            )
        if screen.id == "memory":  # "Read mem file"
            if self._load_job is not None:
                refusal = self._load_job(choice)
                if refusal:
                    return refusal
            else:
                self.machine.load_job(choice)
            self.close()
            return ""
        if screen.id == "udisk":  # "Copy to mem"
            if self._read_usb_file is None:
                raise TransitionError(tr("clé USB : lecture non disponible"))
            job, message = self._read_usb_file(self.usb_dir / choice)
            if job is None:
                return message
            self.machine.store(job)
            self.info = tr("{name} copié en mémoire", name=choice)
            return self.info
        return ""

    # --- Contents -----------------------------------------------------------------------------

    def _usb_files(self) -> list[str]:
        if self.usb_dir is None or not self.usb_dir.is_dir():
            return []
        try:
            entries = list(self.usb_dir.iterdir())
        except OSError:
            return []  # unreadable stick: same as no stick
        return sorted(p.name for p in entries if p.is_file() and p.suffix.lower() == ".rd")

    def sys_info(self) -> list[str]:
        """Lines of the "System info" tab [M p.37] (titles from panel.yaml)."""
        m, t = self.machine, self._text
        not_simulated = t("not_simulated")
        return [
            f"{t('laser_time')} {hms(m.laser_time)}",
            f"{t('on_time')} {not_simulated}",
            f"{t('work_time')} {hms(m.work_time)}",
            f"{t('pre_work_time')} {not_simulated}",
            f"{t('work_times')} {m.total_runs}",
            f"{t('x_travel')} {m.distance_x / 1000:.3f}",
            f"{t('y_travel')} {m.distance_y / 1000:.3f}",
            f"{t('total_count')} {not_simulated}",
        ]

    def lines(self) -> list[str]:
        """Lines of the open screen (empty if none); it replaces the main screen."""
        if not self.stack:
            return []
        screen, t = self.stack[-1], self._text
        if screen.id == "sys_info":
            return [t("sys_info_title"), *self.sys_info(), t("back")]
        if screen.id == "delete":
            job = self.machine.memory[screen.cursor]
            name = f"{screen.cursor + 1:03d} {job.name or '-'}"
            return [t("delete_title"), f"  {name} ?", t("delete_confirm")]
        items = self._items(screen.id)
        if screen.id == "menu":
            labels = [t("menu_" + item) for item in items]
            title = t("menu_title")
        elif screen.id == "memory":
            labels = [f"{n:03d} {job.name or '-'}" for n, job in enumerate(items, start=1)]
            title = f"{t('file_title')}  (Z± : {t('udisk_title')})"
        else:
            labels = items
            title = f"{t('udisk_title')}  (Z± : {t('file_title')})"
            if self.usb_dir is None or not self.usb_dir.is_dir():
                return [title, t("no_usb")]
        lines = [title]
        if not labels:
            lines.append(t("empty"))
        cursor = min(screen.cursor, max(0, len(labels) - 1))
        for index, label in enumerate(labels):
            lines.append(("> " if index == cursor else "  ") + label)
        return lines
