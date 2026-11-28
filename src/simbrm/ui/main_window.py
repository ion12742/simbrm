"""Main window of the simulator: the bed, the machine and its clock.

Toolbar: the commands launched from the PC (Frame, Start/Pause, Stop, single step, ×10 clock).

Machine panel: on the right, the screen and keys described by ``panel.yaml``; Reset, Enter,
HOME, Focus… are only there, as on the real machine.

Opening a .rd file: menu "Fichier › Ouvrir" (Ctrl+O), or drag the file onto the bed. A read
error or a warning is shown in the status bar; the warnings (20 at most) are in the status bar
tooltip. A file that is not Ruida is refused: the current job stays loaded.

Link with LightBurn (opens a network port): menu "Liaison › Recevoir de LightBurn". The virtual
Ruida controller then listens on 127.0.0.1 only (inputs/ruida_udp.py); a job sent by
LightBurn arrives like an opened file. The choice is remembered from one start to the next
(settings). "Liaison › Enregistrer les échanges" writes each raw packet to
``%LOCALAPPDATA%\\simbrm\\captures`` (no longer in the repository test folder; the captures
useful to the tests are copied there by hand).

Other features:

- "Contrôle et matériau" (``ui/results.py``): material on the bed, result on the sheet
  (cumulated energy), alerts of the error checker;
- missions (``ui/missions.py``) and SQLite journal (``storage/journal.py``): each finished
  cut is recorded once (``_note_finished_run``, ``_journal_cut``);
- "Calibration" menu: test grid, kerf comb and caliper, focus ramp and loupe; a piece is
  measured after a single cut on a fresh sheet;
- "Plaque" menu: size and position, or Ctrl + drag on the bed; a sheet moved after a cut is
  a fresh sheet.

Split: the methods for calibration (``window_calibration.py``), the sheet
(``window_sheet.py``), help and the journal (``window_journal.py``), the link
(``window_link.py``) and the remembered settings (``window_settings.py``) are in mixins that
``MainWindow`` inherits; this file keeps the window construction, files, missions and
display.
"""

import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from simbrm.calibration.focus_ramp import RampSpec
from simbrm.calibration.kerf import KerfSpec
from simbrm.checks.rules import checks_signature
from simbrm.core.job import Job
from simbrm.core.machine import CLEARABLE_STATES, Machine, MachineState, RunRecord
from simbrm.core.panel import Panel
from simbrm.core.profile import MachineProfile
from simbrm.help.cards import Card
from simbrm.inputs.ruida_file import MAX_JOB_BYTES, MAX_JOB_TEXT, RdFile, load_rd
from simbrm.inputs.ruida_udp import DATA_PORT, JOG_PORT, RuidaUdpServer
from simbrm.missions.guide import Guide
from simbrm.missions.mission import EXAM_ID, Mission, Score
from simbrm.sim.material_model import Material
from simbrm.storage.journal import Journal, JournalError, default_path
from simbrm.texts import LANGUAGES, language, tr
from simbrm.ui.about import about_dialog, shortcuts_dialog
from simbrm.ui.bed import BedView
from simbrm.ui.calibration import (
    CaliperDialog,
    LoupeDialog,
)
from simbrm.ui.cards import CardsDialog
from simbrm.ui.checklist import ChecklistPanel
from simbrm.ui.guide import GuidePanel, set_highlight
from simbrm.ui.missions import MissionPanel
from simbrm.ui.panel import ControlPanel
from simbrm.ui.results import OUTCOME_COLORS, ResultsPanel
from simbrm.ui.simulation import SimulationClock, progress_text
from simbrm.ui.window_calibration import CalibrationMixin
from simbrm.ui.window_journal import JournalMixin
from simbrm.ui.window_link import LinkMixin
from simbrm.ui.window_settings import SettingsMixin
from simbrm.ui.window_sheet import SheetMixin

CAPTURES_FOLDER = "captures"  # recorded packets, next to the journal

# Warnings shown in the tooltip: the first ones, then "… and N others".
MAX_TOOLTIP_WARNINGS = 20


def _read_error(path: Path, error: OSError) -> str:
    """Message (in the chosen language) for a file read error."""
    if isinstance(error, FileNotFoundError):
        reason = tr("fichier introuvable")
    elif isinstance(error, IsADirectoryError):
        reason = tr("c'est un dossier, pas un fichier")
    elif isinstance(error, PermissionError):
        reason = tr("accès refusé (droits de lecture)")
    else:
        reason = tr("erreur de lecture ({error})", error=error.strerror or error)
    return tr("impossible d'ouvrir {name} : {reason}", name=path.name, reason=reason)


def warnings_tooltip(warnings: list[str]) -> str:
    """Tooltip text: the first warnings, then the number of the others."""
    shown = warnings[:MAX_TOOLTIP_WARNINGS]
    rest = len(warnings) - len(shown)
    lines = list(shown)
    if rest:
        lines.append(tr("… et {rest} autre(s)", rest=rest))
    return "\n".join(lines)



def _scrolled(widget: QWidget, title: str = "") -> QScrollArea:
    """A scroll area around ``widget``: what does not fit scrolls instead of being cut off;
    with ``title``, a title above it, like the former dock."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(_titled(widget, title) if title else widget)
    return area


def _scroll_area_of(widget: QWidget) -> QScrollArea | None:
    """The scroll area that contains ``widget``, or None."""
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QScrollArea):
            return parent
        parent = parent.parentWidget()
    return None


def _titled(widget: QWidget, title: str) -> QWidget:
    """``widget`` with a title above it (the areas of the former dock window)."""
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(4, 4, 4, 4)
    layout.addWidget(QLabel(title))
    layout.addWidget(widget, 1)
    return box


class MainWindow(
    CalibrationMixin, SheetMixin, JournalMixin, LinkMixin, SettingsMixin, QMainWindow
):
    """Simulator window for a given machine."""

    def __init__(
        self,
        profile: MachineProfile,
        panel: Panel | None = None,
        materials: dict[str, Material] | None = None,
        missions: list[Mission] | None = None,
        journal: Journal | None = None,
        guide: Guide | None = None,
        cards: list[Card] | None = None,
    ) -> None:
        """``panel``: the machine panel (without it, no panel is shown); ``materials``:
        materials offered (without them, no "Contrôle et matériau" panel); ``missions``:
        missions offered (without them, no "Missions" panel); ``journal``: journal of tests
        and scores (without it, nothing is recorded); ``guide``: guided training (without it,
        no "Formation guidée" panel); ``cards``: parameter cards ("Aide" menu)."""
        super().__init__()
        self.profile = profile
        self.cards = cards or []
        self.exam_active = False  # exam in progress: help removed
        self._exam_start: datetime | None = None
        self._session_start = datetime.now()  # start of the session (report)
        self._mission_cuts: list[int] = []  # tests made during the current mission
        self._actions_seen = 0  # machine actions already seen (refusals outside a mission)
        self._cards_dialog: CardsDialog | None = None
        self._text_windows: dict[str, QWidget] = {}  # shortcuts, about
        self._base_title = tr("Simulateur — {name}", name=profile.name)
        self.setWindowTitle(self._base_title)
        self.rd_file: RdFile | None = None  # last .rd file opened
        self._last_dir = Path.home()
        self.link: RuidaUdpServer | None = None  # LightBurn link, when it is on
        self.link_ports = (DATA_PORT, JOG_PORT)  # menu ports (the tests use other ones)
        # Recorded packets ("Enregistrer les échanges"): local folder, outside the repository.
        self.captures_dir = default_path().parent / CAPTURES_FOLDER
        self.record_to: Path | None = None  # current capture file, if any
        self._lightburn_moves: list = []  # "Cadrer" moves received, waiting
        self.journal = journal
        self._kerf: tuple[Job, KerfSpec] | None = None  # kerf comb loaded
        self._caliper: CaliperDialog | None = None  # caliper window (only one)
        self._ramp: tuple[Job, RampSpec] | None = None  # focus ramp loaded
        self._loupe: LoupeDialog | None = None  # loupe window (only one)
        self._ramp_recorded_run = None  # ramp engraving already recorded in the journal
        self._kerf_recorded_run = None  # comb cut already recorded in the journal
        # Material on the bed when the last cut finished: (cut, material).
        self._run_material: tuple[RunRecord | None, Material | None] = (None, None)
        self._mission_start: datetime | None = None  # start of the current mission
        self._noted_run = None  # last finished cut already taken into account
        self.machine = Machine(profile)
        self.machine.power_on()  # assumed: the machine is on when the simulator opens
        self.clock = SimulationClock(self.machine, self)
        self.clock.changed.connect(self.refresh)

        self.bed = BedView(profile, self)
        self.bed.file_dropped.connect(self.open_file)
        self.bed.sheet_moved.connect(self.move_sheet)
        # Layout: three columns separated by adjustable QSplitters; on the left the tabs
        # (training, missions, before sending), in the middle the bed, on the right the panel
        # then, below it, side panel, peripherals and checks.
        # What does not fit scrolls (QScrollArea): nothing is cut off at the bottom of the screen.
        self.left_tabs = QTabWidget()
        self.left_tabs.setDocumentMode(True)
        # The three tabs stay visible: shortened text rather than scroll arrows.
        self.left_tabs.setUsesScrollButtons(False)
        self.left_tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.right_bottom = QWidget()
        self._right_bottom_layout = QVBoxLayout(self.right_bottom)
        self._right_bottom_layout.setContentsMargins(0, 0, 0, 0)
        self.right = QSplitter(Qt.Orientation.Vertical)
        self.right.setChildrenCollapsible(False)
        self.columns = QSplitter(Qt.Orientation.Horizontal)
        self.columns.setChildrenCollapsible(False)
        self.columns.addWidget(self.left_tabs)
        self.columns.addWidget(self.bed)
        self.columns.addWidget(self.right)
        self.columns.setStretchFactor(1, 1)  # the bed takes the extra space
        self.setCentralWidget(self.columns)
        self.resize(1200, 860)
        self._fitted = False  # "show all" on the first appearance only

        self.actions_by_name: dict[str, QAction] = {}
        self._build_menu()
        self._build_toolbar()

        self.panel: ControlPanel | None = None
        if panel is not None:
            self.panel = ControlPanel(
                panel, self.machine, self.run, self._show_message, self,
                load_job=self.show_job,
                read_usb_file=self.read_rd,
            )  # fmt: skip
            self.panel.help = self.help_for  # right click → card
            self.right.addWidget(_scrolled(self.panel, tr("Panneau de la machine")))
            # Side panel and peripherals: below the panel, in the scroll area.
            for widget in self.panel.detach_side():
                self._right_bottom_layout.addWidget(widget)

        self.results: ResultsPanel | None = None
        self._results_key: object = None
        self._loads = 0  # number of loads (identifies the displayed job, without id())
        self._settings_seen: tuple | None = None  # layer settings at the last computation
        self._old_sheet = None  # cut of a replaced sheet (not to be drawn again)
        self._material_index = 0
        if materials is not None:
            self.results = ResultsPanel(self.machine, materials, self)
            self.results.material_box.currentIndexChanged.connect(self._refresh_results)
            self.results.material_box.currentIndexChanged.connect(self._material_to_sheet)
            self._right_bottom_layout.addWidget(
                _titled(self.results, tr("Contrôle et matériau"))
            )

        self.missions: MissionPanel | None = None
        if missions:
            self.missions = MissionPanel(
                self.machine, missions, self.mission_started, self, self.mission_finished,
                self.set_exam,
            )  # fmt: skip
            self.left_tabs.addTab(_scrolled(self.missions), tr("Missions"))
            self.left_tabs.setTabToolTip(self.left_tabs.count() - 1, tr("Missions et examen"))

        # Guided training: on the left, in a tab next to the missions.
        self.guide: GuidePanel | None = None
        self._highlighted: list[QWidget] = []
        if guide is not None:
            self.guide = GuidePanel(self.machine, guide, self.mission_started, self.highlight, self)
            self.left_tabs.addTab(_scrolled(self.guide), tr("Formation"))
            self.left_tabs.setTabToolTip(self.left_tabs.count() - 1, tr("Formation guidée"))

        # "Before sending" list: in a tab next to the missions and the training; the tab
        # visible at start stays the previous one (the training if there is one).
        self.checklist = ChecklistPanel(self.machine, self.show_cards, self)
        self._checklist_tab = self.left_tabs.addTab(_scrolled(self.checklist), tr("Avant envoi"))
        self.left_tabs.setTabToolTip(self._checklist_tab, tr("Liste « avant d'envoyer »"))
        if self.guide is not None:  # the tab visible at start: the training
            self.left_tabs.setCurrentIndex(1 if self.missions is not None else 0)
        self.right.addWidget(_scrolled(self.right_bottom))
        self.right.setStretchFactor(0, 0)  # the panel keeps its natural height
        self.right.setStretchFactor(1, 1)  # the extra height goes to checks and material
        if self.panel is not None:
            # The panel keeps its natural size (screen + keys): the right column does not go
            # below it, nor does its top area; the rest of the column scrolls.
            panel_area = self.right.widget(0)
            bar = panel_area.verticalScrollBar().sizeHint().width()
            need = self.panel.minimumSizeHint()
            self.right.setMinimumWidth(need.width() + bar + 8)
            panel_area.setMinimumHeight(need.height() + 40)  # + title "Panneau de la machine"
        self._place_columns()

        self.state_label = QLabel()
        self.progress_label = QLabel()
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setMaximumWidth(220)
        status = self.statusBar()
        status.addPermanentWidget(self.progress_label)
        status.addPermanentWidget(self.progress_bar)
        status.addPermanentWidget(self.state_label)
        status.showMessage(
            tr(
                "Plateau {x:g} × {y:g} mm — molette : zoom, glisser : déplacer, double-clic : "
                "tout voir",
                x=profile.area_x, y=profile.area_y,
            )
        )
        self.refresh()

    # --- Commands ---------------------------------------------------------------------------

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu(tr("&Fichier"))
        open_action = QAction(tr("&Ouvrir un fichier .rd…"), self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self.choose_file)
        menu.addAction(open_action)
        self.actions_by_name["open"] = open_action
        usb_action = QAction(tr("Insérer une &clé USB (dossier)…"), self)
        usb_action.setToolTip(tr("Le dossier choisi joue la clé USB du panneau (touche File)"))
        usb_action.triggered.connect(self.choose_usb_folder)
        menu.addAction(usb_action)
        self.actions_by_name["usb"] = usb_action
        menu.addSeparator()
        # Clean up: no more job on the bed, machine still on.
        clear_action = QAction(tr("&Effacer le travail du plateau"), self)
        clear_action.setShortcut(QKeySequence("Ctrl+Shift+Delete"))
        clear_action.setToolTip(
            tr("Plus aucun travail chargé ; la machine reste allumée, la référence est gardée")
        )
        clear_action.triggered.connect(lambda: self.clear_bed_job())
        menu.addAction(clear_action)
        self.actions_by_name["clear_job"] = clear_action

        link_menu = self.menuBar().addMenu(tr("&Liaison"))
        link_action = QAction(tr("Recevoir de &LightBurn (127.0.0.1)"), self)
        link_action.setCheckable(True)
        link_action.setToolTip(
            tr("Contrôleur Ruida virtuel : LightBurn envoie ses travaux à l'adresse 127.0.0.1")
        )
        link_action.toggled.connect(self._toggle_link)
        link_menu.addAction(link_action)
        self.actions_by_name["link"] = link_action
        record_action = QAction(tr("Enregistrer les é&changes avec LightBurn"), self)
        record_action.setToolTip(
            tr("Chaque paquet reçu ou envoyé est noté dans un fichier texte (étude du protocole)")
        )
        record_action.setCheckable(True)
        record_action.toggled.connect(self._toggle_record)
        link_menu.addAction(record_action)
        self.actions_by_name["record"] = record_action

        calibration_menu = self.menuBar().addMenu(tr("&Calibration"))
        grid_action = QAction(tr("&Grille de test matériau…"), self)
        grid_action.setToolTip(tr("Grille de carrés : vitesse en colonnes, puissance en lignes"))
        grid_action.triggered.connect(self.choose_material_grid)
        calibration_menu.addAction(grid_action)
        self.actions_by_name["material_grid"] = grid_action
        kerf_action = QAction(tr("&Peigne de kerf…"), self)
        kerf_action.setToolTip(tr("Rectangle découpé en bandes, pour mesurer le kerf"))
        kerf_action.triggered.connect(self.choose_kerf_comb)
        calibration_menu.addAction(kerf_action)
        self.actions_by_name["kerf_comb"] = kerf_action
        measure_action = QAction(tr("&Mesurer le peigne (pied à coulisse)"), self)
        measure_action.setToolTip(tr("Bandes serrées mesurées, kerf calculé"))
        measure_action.triggered.connect(self.measure_kerf_comb)
        calibration_menu.addAction(measure_action)
        self.actions_by_name["kerf_measure"] = measure_action
        ramp_action = QAction(tr("&Rampe de focale…"), self)
        ramp_action.setToolTip(tr("Ligne gravée sur une plaque inclinée"))
        ramp_action.triggered.connect(self.choose_focus_ramp)
        calibration_menu.addAction(ramp_action)
        self.actions_by_name["focus_ramp"] = ramp_action
        loupe_action = QAction(tr("&Lire la rampe (loupe)"), self)
        loupe_action.setToolTip(tr("Largeur du trait le long de la rampe"))
        loupe_action.triggered.connect(self.read_focus_ramp)
        calibration_menu.addAction(loupe_action)
        self.actions_by_name["ramp_read"] = loupe_action

        sheet_menu = self.menuBar().addMenu(tr("&Plaque"))
        sheet_action = QAction(tr("&Dimensions et position…"), self)
        sheet_action.setToolTip(tr("Taille et coin de la plaque posée sur le plateau"))
        sheet_action.triggered.connect(self.choose_sheet)
        sheet_menu.addAction(sheet_action)
        self.actions_by_name["sheet"] = sheet_action
        # Fresh sheet, same material, same size and place.
        fresh_action = QAction(tr("&Nouvelle plaque"), self)
        fresh_action.setShortcut(QKeySequence("Ctrl+Shift+N"))
        fresh_action.setToolTip(
            tr(
                "Même matériau, plaque neuve : traits, marques, résultats et énergie cumulée "
                "effacés"
            )
        )
        fresh_action.triggered.connect(lambda: self.fresh_sheet())
        sheet_menu.addAction(fresh_action)
        self.actions_by_name["fresh_sheet"] = fresh_action

        journal_menu = self.menuBar().addMenu(tr("&Journal"))
        journal_action = QAction(tr("&Scores et essais…"), self)
        journal_action.setToolTip(tr("Missions corrigées et essais de découpe"))
        journal_action.triggered.connect(self.show_journal)
        journal_action.setEnabled(self.journal is not None)
        journal_menu.addAction(journal_action)
        self.actions_by_name["journal"] = journal_action
        report_action = QAction(tr("&Rapport de séance (HTML)…"), self)
        report_action.setToolTip(tr("Missions, essais, réglages et erreurs de la séance"))
        report_action.triggered.connect(self.choose_session_report)
        report_action.setEnabled(self.journal is not None)
        journal_menu.addAction(report_action)
        self.actions_by_name["session_report"] = report_action

        # Language: same title in both languages, so that it can always be found.
        language_menu = self.menuBar().addMenu("Langue / Language")
        group = QActionGroup(self)
        group.setExclusive(True)
        self.language_actions: dict[str, QAction] = {}
        for code, name in LANGUAGES.items():
            action = QAction(name, self, checkable=True)
            action.setChecked(code == language())
            action.triggered.connect(lambda _on, code=code: self.choose_language(code))
            group.addAction(action)
            language_menu.addAction(action)
            self.language_actions[code] = action

        help_menu = self.menuBar().addMenu(tr("&Aide"))  # last, as usual
        cards_action = QAction(tr("&Fiches des paramètres…"), self)
        cards_action.setToolTip(
            tr("Nom anglais et français, place dans LightBurn, effet, source")
        )
        cards_action.triggered.connect(lambda: self.show_cards())
        cards_action.setEnabled(bool(self.cards))
        help_menu.addAction(cards_action)
        self.actions_by_name["cards"] = cards_action
        keys_action = QAction(tr("&Raccourcis clavier…"), self)
        keys_action.setToolTip(tr("Raccourcis des menus et des touches du panneau"))
        keys_action.triggered.connect(lambda: self.show_text_window("keys"))
        help_menu.addAction(keys_action)
        self.actions_by_name["shortcuts"] = keys_action
        help_menu.addSeparator()
        about_action = QAction(tr("À &propos du simulateur…"), self)
        about_action.setToolTip(tr("Version, sources et licences"))
        about_action.triggered.connect(lambda: self.show_text_window("about"))
        help_menu.addAction(about_action)
        self.actions_by_name["about"] = about_action

    def _build_toolbar(self) -> None:
        bar = QToolBar(tr("Commandes"), self)
        bar.setObjectName("commands")
        self.addToolBar(bar)
        m = self.machine
        entries = [
            ("frame", "Frame", m.frame),
            ("start", "Start/Pause", m.start),
            ("stop", "Stop", m.stop),
            ("step", tr("Pas à pas"), m.step),
        ]
        for name, text, method in entries:
            action = QAction(text, self)
            action.triggered.connect(lambda _=False, f=method: self.run(f))
            bar.addAction(action)
            self.actions_by_name[name] = action
        fast = QAction("×10", self)
        fast.setCheckable(True)
        fast.setToolTip(tr("Horloge accélérée : 1 s réelle = 10 s simulées"))
        fast.toggled.connect(lambda on: self.machine.set_clock_speed(10.0 if on else 1.0))
        bar.addAction(fast)
        self.actions_by_name["fast"] = fast

    def _show_message(self, text: str) -> None:
        self.statusBar().showMessage(text, 6000)

    def run(self, action) -> str:
        """Runs a machine command; a refusal is shown in the status bar."""
        message = self.clock.do(action)
        if message:
            self._show_message(message)
        return message

    def load(self, job: Job, source: str, warnings: list[str] | None = None) -> str:
        """Single entry point for a job (file, LightBurn send, tests).

        Loads the job into the machine, displays it, updates the title and the warnings
        tooltip. Returns the machine refusal (during a cut…) or "".
        """
        refusal = self.run(lambda: self.machine.load_job(job))
        if not refusal:
            self._loads += 1
        if refusal:
            return refusal
        warnings = warnings or []
        self.bed.show_job(job)
        self.setWindowTitle(f"{self._base_title} — {source}")
        message = tr("{source} : {count} calque(s)", source=source, count=len(job.layers))
        if warnings:
            message += tr(
                " — {count} avertissement(s) : {first}", count=len(warnings), first=warnings[0]
            )
        self.statusBar().showMessage(message)
        self.statusBar().setToolTip(warnings_tooltip(warnings))
        self.rd_file = None
        return ""

    def set_exam(self, active: bool) -> None:
        """Exam: no help. Guided training stopped and blocked, cards and right click off,
        "before sending" list and checker alerts hidden."""
        self.exam_active = active
        self._exam_start = datetime.now() if active else self._exam_start
        if self.guide is not None:
            if active:
                self.guide.stop()
            self.guide.start_button.setEnabled(not active)
            self.guide.step_list.setVisible(not active)  # the procedure would be the answer
            self.guide.current_label.setVisible(not active)
        self.actions_by_name["cards"].setEnabled(not active and bool(self.cards))
        if active and self._cards_dialog is not None:
            self._cards_dialog.close()
        self.actions_by_name["journal"].setEnabled(not active and self.journal is not None)
        # The session report would show the scores that the exam hides until the end.
        self.actions_by_name["session_report"].setEnabled(
            not active and self.journal is not None
        )
        if self.panel is not None:
            self.panel.help = None if active else self.help_for
        self.checklist.setVisible(not active)
        # Tab hidden too: no empty tab during the exam.
        self.left_tabs.setTabVisible(self._checklist_tab, not active)
        if self.results is not None:
            self.results.alert_list.setVisible(not active)
            self.results.alerts_title.setVisible(not active)

    def highlight(self, targets: tuple[str, ...]) -> None:
        """Highlights the named controls (guided training): panel keys, emergency stop,
        keys, reset button no. 2, material list."""
        for widget in self._highlighted:
            set_highlight(widget, False)
        self._highlighted = [w for w in map(self._target_widget, targets) if w is not None]
        for widget in self._highlighted:
            set_highlight(widget, True)
        # A control inside a scroll area is brought into view (otherwise the student does
        # not see what they are asked to click).
        for widget in self._highlighted:
            area = _scroll_area_of(widget)
            if area is not None:
                area.ensureWidgetVisible(widget, 20, 20)

    def _target_widget(self, name: str) -> QWidget | None:
        if name == "material":
            return self.results.material_box if self.results is not None else None
        if self.panel is None:
            return None
        side = self.panel.side
        if name == "estop":
            return side.estop
        if name == "power_button":
            return side.reset2
        return side.switches.get(name) or self.panel.buttons.get(name)

    def mission_started(self, mission: Mission) -> None:
        """After a mission is prepared: the starting job (or nothing) displayed, everything
        redrawn."""
        if self.guide is not None and mission is self.guide.mission:
            if self.missions is not None:
                self.missions.abandon()  # the training replaces the current mission
        elif self.guide is not None:
            self.guide.stop()  # a mission starts: the training no longer guides
        self._mission_start = datetime.now()
        self._mission_cuts = []
        self.bed.clear_job()
        self.bed.clear_trace()
        if self.machine.job is not None:
            self._loads += 1  # new job displayed (results computed again)
            self.bed.show_job(self.machine.job)
        if self.results is not None:
            # Material set by the mission: locked until « Terminer et corriger ».
            self.results.material_locked = bool(mission.start.material)
            if mission.start.material:
                box = self.results.material_box
                box.setCurrentIndex(max(0, box.findData(mission.start.material)))
        self.rd_file = None
        # Neutral during an exam; the guided training also goes through here.
        title = self.missions.shown_title(mission) if self.missions else mission.title
        self.setWindowTitle(f"{self._base_title} — {title}")
        self.statusBar().showMessage(tr("Mission commencée : {title}", title=title))
        job = self.machine.job  # starting job of the mission, or nothing
        self.statusBar().setToolTip(warnings_tooltip(list(job.warnings)) if job else "")
        self._material_to_sheet()  # the mission reset the machine: sheet put back
        self.refresh()

    def mission_finished(self, mission: Mission, score: Score) -> None:
        """After grading: the score in the status bar and in the journal; material
        unlocked."""
        title = self.missions.shown_title(mission) if self.missions else mission.title
        message = tr(
            "Mission corrigée : {title} — {points} / {total}",
            title=title, points=score.points, total=score.total,
        )
        if self.journal is not None:
            started = self._mission_start or datetime.now()
            actions = list(self.machine.actions)
            if mission.id == EXAM_ID:  # overall score: start of the exam, no actions
                started, actions = self._exam_start or started, []
            self._mission_start = None
            try:
                cuts = self._mission_cuts if mission.id != EXAM_ID else []
                self.journal.record_mission(mission, score, actions, started, cuts)
                if mission.id != EXAM_ID:
                    self._mission_cuts = []
            except JournalError as error:
                message += f" — {error}"  # the score stays readable, and so does the error
        if self.results is not None:
            self.results.material_locked = False
            self.results.refresh()
        self.statusBar().showMessage(message)

    def show_text_window(self, which: str):
        """Help › Keyboard shortcuts (``keys``) or About (``about``): a non-modal window,
        reused; returns the window."""
        dialog = self._text_windows.get(which)
        if dialog is None:
            dialog = shortcuts_dialog(self) if which == "keys" else about_dialog(self)
            self._text_windows[which] = dialog
        dialog.show()
        dialog.raise_()
        return dialog

    def inform(self, title: str, text: str) -> None:
        """Message to read (language change). The tests replace it: a modal window would
        block the offscreen tests."""
        QMessageBox.information(self, title, text)

    def confirm(self, question: str) -> bool:
        """Asks for a confirmation (Yes / No) before clearing. The tests replace it: a modal
        window would block the offscreen tests."""
        answer = QMessageBox.question(
            self, tr("Confirmer"), question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )  # fmt: skip
        return answer == QMessageBox.StandardButton.Yes

    def clear_bed_job(self, ask: bool = True) -> str:
        """Menu "Effacer le travail du plateau": no job loaded any more, no drawing and no cut
        line; the machine stays on, the reference is kept.
        Returns the refusal or the message shown; "" if the user gives up."""
        if self.machine.job is None:
            message = tr("Aucun travail sur le plateau.")
            self._show_message(message)
            return message
        if self.machine.state not in CLEARABLE_STATES:
            # Refusal by the window, not by the machine: a menu command does not cost the
            # "no refusal" point in a mission.
            message = tr(
                "Effacer le travail : pas maintenant (machine {state}).",
                state=tr(self.machine.state.value),
            )
            self._show_message(message)
            return message
        if ask and not self.confirm(tr("Effacer le travail du plateau ?")):
            return ""
        refusal = self.run(self.machine.clear_job)
        if refusal:
            return refusal
        self.bed.clear_job()
        self.bed.clear_trace()
        self.rd_file = None
        self.setWindowTitle(self._base_title)
        message = tr(
            "Travail effacé du plateau (la mémoire du panneau le garde : File › Delete)."
        )
        self._show_message(message)
        self.refresh()
        self._refresh_results()
        return message

    def show_job(self, job: Job) -> str:
        """Loads an already built job (its name is used as the title)."""
        return self.load(job, job.name or tr("travail sans nom"), list(job.warnings))

    # --- Files ------------------------------------------------------------------------------

    def choose_file(self) -> str:
        """Menu "Ouvrir": chooses a file then opens it; returns the message shown."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("Ouvrir un fichier Ruida"),
            str(self._last_dir),
            tr("Fichiers Ruida (*.rd);;Tous les fichiers (*)"),
        )
        if not path:  # cancelled
            return ""
        return self.open_file(path)

    def choose_usb_folder(self) -> str:
        """Menu "Insérer une clé USB": a folder plays the panel USB stick."""
        folder = QFileDialog.getExistingDirectory(
            self, tr("Clé USB du panneau"), str(self._last_dir)
        )
        if not folder:
            return ""
        return self.insert_usb(Path(folder))

    def insert_usb(self, folder: Path) -> str:
        """The folder ``folder`` becomes the panel USB stick; returns the message shown."""
        if self.panel is None:
            return ""
        self.panel.state.menus.usb_dir = folder
        message = tr("clé USB : {folder}", folder=folder)
        self._show_message(message)
        return message

    def read_rd(self, path: Path) -> tuple[Job | None, str]:
        """Reads a .rd file without loading it: (job, "") or (None, refusal message)."""
        rd, message = self._read_rd_file(Path(path))
        return (rd.job if rd is not None else None), message

    def _read_rd_file(self, path: Path) -> tuple[RdFile | None, str]:
        """Reading and checks shared by the menu, drag and drop and the USB stick."""
        try:
            if path.is_file() and path.stat().st_size > MAX_JOB_BYTES:
                return None, tr(
                    "impossible d'ouvrir {name} : fichier trop gros ({limit})",
                    name=path.name, limit=tr(MAX_JOB_TEXT),
                )
            rd = load_rd(path)
        except OSError as error:
            logging.getLogger("simbrm").warning("lecture impossible de %s : %r", path, error)
            return None, _read_error(path, error)
        if not rd.looks_like_ruida:
            reason = rd.warnings[0] if rd.warnings else tr("contenu inconnu")
            return None, tr(
                "{name} refusé : {reason} ; le travail en cours reste chargé",
                name=path.name, reason=reason,
            )
        return rd, ""

    def open_file(self, path: str | Path) -> str:
        """Opens a .rd file, loads it into the machine and displays it.

        Returns the message shown in the status bar: read error, machine refusal (for
        example during a cut), or summary with the first warning.
        """
        path = Path(path)
        rd, message = self._read_rd_file(path)
        if rd is None:
            self._show_message(message)
            return message
        refusal = self.load(rd.job, path.name, rd.warnings)
        if refusal:
            return refusal
        self.rd_file = rd
        self._last_dir = path.parent
        return self.statusBar().currentMessage()

    # --- Closing (gives back the link ports, window_link.py) --------------------------

    def closeEvent(self, event) -> None:
        """When the window closes, the network ports are given back; an exam in progress is
        recorded in the journal as interrupted."""
        interrupted = self.missions.interrupted_exam() if self.missions is not None else None
        if interrupted is not None:
            self.missions.exam = None
            self.mission_finished(*interrupted)
        self.save_settings()  # before cutting the link: its state is remembered
        self.stop_link()
        super().closeEvent(event)

    # --- Display ----------------------------------------------------------------------------

    def refresh(self) -> None:
        """Redraws the head, the cut line, the progress and the state."""
        m = self.machine
        if self.guide is not None:
            self.guide.refresh()  # next step of the guided training
        self.checklist.refresh()  # "before sending" list
        self._note_finished_run()
        self._note_refusals()  # refusals outside a mission, to the journal
        self.bed.show_head(m.head, m.laser_on)
        self.bed.show_marks(m.marks, m.marks_version)  # shots of the Laser key
        self.bed.set_sheet_movable(not self._cutting())  # sheet fixed during a cut
        self.actions_by_name["sheet"].setEnabled(m.sheet is not None and not self._cutting())
        self.bed.set_job_offset(m.display_offset())  # preview placed according to the origin
        activity = m.activity or m.last_activity
        # After a "fresh sheet" (material or setting changed), the former cut is no longer
        # drawn.
        if activity is not None and activity.is_job and activity is not self._old_sheet:
            self.bed.show_trace(activity.plan, activity.elapsed)
        self.progress_label.setText(progress_text(m))
        if m.activity is not None:
            progress = m.activity.progress
        else:
            progress = 1.0 if m.state is MachineState.FINISHED else 0.0
        self.progress_bar.setValue(round(progress * 1000))
        self.state_label.setText(tr("Machine : {state}", state=tr(m.state.value)))
        if self.panel is not None:
            self.panel.refresh()
        self._refresh_results(force=False)
        self.clock.sync()  # in case a command came from somewhere other than run()

    def _refresh_results(self, *_args, force: bool = True) -> None:
        """Result on the sheet and alerts: computed again only if something that matters has
        changed (not at each animation frame)."""
        if self.results is None:
            return
        box = self.results.material_box
        if box.currentIndex() != self._material_index:
            # New material = fresh sheet: the former cut line is not on it.
            self._material_index = box.currentIndex()
            self._new_sheet(new_material=True)
        cut_layers = {layer for layer, chunks in self.bed.trace_items.items() if chunks}
        if self.bed.partial_item.isVisible() and self.machine.current_layer is not None:
            cut_layers.add(self.machine.current_layer)
        layers = self.machine.job.layers if self.machine.job else []
        settings = tuple((ly.speed, ly.power_max, ly.power_min) for ly in layers)
        if (
            self._settings_seen is not None and settings != self._settings_seen[1]
            and self._settings_seen[0] == self._loads and self.bed.trace_items
        ):  # fmt: skip
            # A layer setting changed after a cut: fresh sheet (the cut result no longer
            # matches the settings).
            self._new_sheet()
            cut_layers = set()
        self._settings_seen = (self._loads, settings)
        key = (
            checks_signature(self.machine), self._loads, box.currentIndex(),
            frozenset(cut_layers), settings,
        )  # fmt: skip
        if not force and key == self._results_key:
            return
        self._results_key = key
        self.results.cut_layers = cut_layers
        self.results.refresh()
        self.bed.set_trace_colors(
            {layer: OUTCOME_COLORS[outcome] for layer, outcome in self.results.results().items()}
        )

    def _place_columns(self) -> None:
        """Starting widths of the columns: on the left 280 pixels at most, on the right the
        panel minimum, the bed takes the rest; on the right, the panel at the top at its
        natural height, the rest below (scrolling if needed)."""
        width = max(self.columns.width(), 1)
        left = min(280, max(self.left_tabs.minimumSizeHint().width(), width // 5))
        right = self.right.minimumWidth() or 560
        self.columns.setSizes([left, max(1, width - left - right), right])
        if self.right.count() == 2:
            top = self.right.widget(0).minimumHeight()
            self.right.setSizes([top, max(1, self.right.height() - top)])

    def fit_to_screen(self) -> None:
        """Whole window inside the usable area of its screen: without the taskbar, frame and
        title included. To be called once the window is shown (the frame is then known);
        measured target screens: 1536 × 912 (laptop at 125 %), 1920 × 1032."""
        screen = self.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        frame, inner = self.frameGeometry(), self.geometry()
        extra_w, extra_h = frame.width() - inner.width(), frame.height() - inner.height()
        self.resize(area.width() - extra_w, area.height() - extra_h)
        self.move(area.topLeft())
        self._place_columns()
        QTimer.singleShot(0, self, self._place_columns)  # after the real resize

    def showEvent(self, event) -> None:
        """First appearance: the whole bed visible, and the focus on the bed (the panel
        shortcuts work right away); afterwards the chosen zoom is kept."""
        super().showEvent(event)
        if not self._fitted:
            self._place_columns()
            self.bed.fit_all()
            self.bed.setFocus()
            self._fitted = True
