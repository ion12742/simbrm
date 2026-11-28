"""Screenshot tool of the interface: headless PNG screenshots, also used for the user guide.

Usage (from the repository root, with the .venv environment active):

    $env:PYTHONPATH="src"; python tools/screenshots.py screenshots_out

With ``--guide`` instead of the folder (``$env:PYTHONPATH="src"`` as well): the screenshots of
the user guide, written to docs/guide/ and published with the guide.
With ``--guide-en``: the same ones, with the interface in English, in docs/en/guide/.

The ``capture_`` functions below write the screenshots, one or more each. Texts are drawn
with the Windows fonts (without them, the headless mode shows small squares).
"""

import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
# Settings and journal in a temporary folder: closing the headless windows never overwrites
# the user's real settings.
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="simbrm_tool_")
_WINDOWS_FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
if "QT_QPA_FONTDIR" not in os.environ and _WINDOWS_FONTS.is_dir():
    os.environ["QT_QPA_FONTDIR"] = str(_WINDOWS_FONTS)

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from simbrm.core.panel import load_panel  # noqa: E402
from simbrm.core.profile import load_machine  # noqa: E402
from simbrm.inputs.ruida_job import job_from_ruida  # noqa: E402
from simbrm.missions.mission import machine_missions  # noqa: E402
from simbrm.protocols.ruida.commands import RefPointCurrent, RefPointMachineZero  # noqa: E402
from simbrm.protocols.ruida.encoder import build_job, write_rd  # noqa: E402
from simbrm.protocols.ruida.parser import parse_scrambled  # noqa: E402
from simbrm.protocols.ruida.samples import (  # noqa: E402
    circle_30mm,
    fill_square_20mm,
    square_50mm,
    text_brm,
)
from simbrm.sim.material_model import load_materials  # noqa: E402
from simbrm.ui.main_window import MainWindow  # noqa: E402


def three_samples_job():
    """The three samples (square, circle, text) in a single job of 3 layers."""
    data = write_rd(square_50mm() + circle_30mm() + text_brm())
    return job_from_ruida(parse_scrambled(data).commands, name="trois témoins")


def capture_bed(app: QApplication, target: Path) -> list[Path]:
    """The whole bed, then a zoom on the samples."""
    window = MainWindow(load_machine("brm_pro_1300"))
    window.show_job(three_samples_job())
    window.show()
    app.processEvents()
    whole, zoomed = target / "bed.png", target / "bed-zoom.png"
    window.grab().save(str(whole))
    window.bed.zoom(5)
    window.bed.centerOn(220, 150)
    app.processEvents()
    window.grab().save(str(zoomed))
    window.close()
    return [whole, zoomed]


def capture_cut_in_progress(app: QApplication, target: Path) -> list[Path]:
    """Cut in progress (cut line, head, progress), zoom on the samples."""
    window = MainWindow(load_machine("brm_pro_1300"))
    window.run(window.machine.press_reset)
    window.run(window.machine.press_enter)
    window.show_job(three_samples_job())
    window.show()
    app.processEvents()
    window.run(window.machine.start)
    plan = window.machine.activity.plan
    window.clock.advance(plan.total_time * 0.45)  # a little less than half of the job
    window.bed.zoom(5)
    window.bed.centerOn(220, 150)
    app.processEvents()
    path = target / "cut-in-progress.png"
    window.grab().save(str(path))
    window.run(window.machine.stop)
    window.close()
    return [path]


def capture_panel_homing(app: QApplication, target: Path) -> list[Path]:
    """Window with the panel, homing done with Reset then Enter, cut in progress."""
    window = MainWindow(load_machine("brm_pro_1300"), load_panel("brm_pro_1300"))
    window.show_job(three_samples_job())
    window.resize(1400, 860)
    window.show()
    app.processEvents()
    window.panel.press("reset")
    window.panel.press("enter")
    window.panel.press("start_pause")
    window.clock.advance(window.machine.activity.plan.total_time * 0.45)
    window.bed.zoom(5)
    window.bed.centerOn(220, 150)
    app.processEvents()
    path = target / "panel-homing.png"
    window.grab().save(str(path))
    window.panel.press("stop")
    window.close()
    return [path]


def capture_rd_file_frame_start(app: QApplication, target: Path) -> list[Path]:
    """.rd file opened, then Frame, Start and Finish from the panel."""
    fixtures = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "synthetic"
    window = MainWindow(load_machine("brm_pro_1300"), load_panel("brm_pro_1300"))
    window.resize(1400, 860)
    window.show()
    app.processEvents()
    window.open_file(fixtures / "text_brm.rd")
    for key in ("reset", "enter", "frame"):
        window.panel.press(key)
    window.clock.advance(1000.0)
    window.panel.press("start_pause")
    window.clock.advance(1000.0)
    window.bed.zoom(6)
    window.bed.centerOn(130, 230)
    app.processEvents()
    path = target / "rd-file-frame-start.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_speed_dialog(app: QApplication, target: Path) -> list[Path]:
    """Speed dialog opened with the keypad, then the "Check" screen."""
    window = MainWindow(load_machine("brm_pro_1300"), load_panel("brm_pro_1300"))
    window.resize(1400, 860)
    window.show()
    app.processEvents()
    for key in ("reset", "enter", "speed", "cl", "d4", "d5"):
        window.panel.press(key)
    app.processEvents()
    speed = target / "speed-dialog.png"
    window.grab().save(str(speed))
    window.panel.press("esc")
    window.panel.press("diagnose")
    app.processEvents()
    check = target / "speed-dialog-check.png"
    window.grab().save(str(check))
    window.close()
    return [speed, check]


def capture_sys_info(app: QApplication, target: Path) -> list[Path]:
    """The "Sys info" screen after a cut."""
    fixtures = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "synthetic"
    window = MainWindow(load_machine("brm_pro_1300"), load_panel("brm_pro_1300"))
    window.resize(1400, 860)
    window.show()
    app.processEvents()
    window.open_file(fixtures / "square_50mm.rd")
    for key in ("reset", "enter", "start_pause"):
        window.panel.press(key)
    while window.machine.state.name == "RUNNING":
        window.clock.advance(0.05)
    for key in ("menu", "enter"):
        window.panel.press(key)
    app.processEvents()
    path = target / "sys-info.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_three_samples(app: QApplication, target: Path) -> list[Path]:
    """Three samples on 3.5 mm plywood, autofocus done: the three colours (square cut
    through, slow circle burnt, fast text not cut through) and the alerts."""
    window = MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials()
    )
    window.resize(1500, 900)
    window.show()
    app.processEvents()
    job = three_samples_job()
    job.layer(1).speed = 10  # slow circle: 150 W × 60 % / 10 mm/s = 9 J/mm → burnt edges
    window.show_job(job)
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    for key in ("reset", "enter", "z_minus", "focus", "enter", "start_pause"):
        window.panel.press(key)
    while window.machine.state.name == "RUNNING":
        window.clock.advance(0.05)
    window.bed.zoom(5)
    window.bed.centerOn(220, 150)
    app.processEvents()
    path = target / "three-samples.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_panel(app: QApplication, target: Path) -> list[Path]:
    """The panel alone, laid out like the picture of the manual p.32."""
    window = MainWindow(load_machine("brm_pro_1300"), load_panel("brm_pro_1300"))
    window.resize(1500, 900)
    window.show()
    app.processEvents()
    for key in ("reset", "enter"):
        window.panel.press(key)
    app.processEvents()
    path = target / "panel.png"
    window.panel.grab().save(str(path))
    window.close()
    return [path]


def capture_graphic_screen(app: QApplication, target: Path) -> list[Path]:
    """Graphic screen as on p.34, job loaded, then the HOME menu opened."""
    window = MainWindow(load_machine("brm_pro_1300"), load_panel("brm_pro_1300"))
    window.resize(1500, 900)
    window.show()
    app.processEvents()
    window.show_job(three_samples_job())
    for key in ("reset", "enter"):
        window.panel.press(key)
    app.processEvents()
    main_screen = target / "graphic-screen.png"
    window.panel.grab().save(str(main_screen))
    window.panel.press("home")
    app.processEvents()
    menu = target / "graphic-screen-home.png"
    window.panel.grab().save(str(menu))
    window.close()
    return [main_screen, menu]


def capture_layer_select(app: QApplication, target: Path) -> list[Path]:
    """Layer 1 selected (Enter, Z+), then the "Layer set" window opened."""
    window = MainWindow(load_machine("brm_pro_1300"), load_panel("brm_pro_1300"))
    window.resize(1500, 900)
    window.show()
    app.processEvents()
    window.show_job(three_samples_job())
    for key in ("reset", "enter", "enter", "z_plus"):
        window.panel.press(key)
    app.processEvents()
    chosen = target / "layer-select.png"
    window.panel.grab().save(str(chosen))
    window.panel.press("enter")
    app.processEvents()
    layer_set = target / "layer-set.png"
    window.panel.grab().save(str(layer_set))
    window.close()
    return [chosen, layer_set]


def capture_emergency_stop(app: QApplication, target: Path) -> list[Path]:
    """Emergency stop pressed during a cut; alarm and side panel."""
    window = MainWindow(load_machine("brm_pro_1300"), load_panel("brm_pro_1300"))
    window.resize(1500, 950)
    window.show()
    app.processEvents()
    window.show_job(three_samples_job())
    for key in ("reset", "enter", "start_pause"):
        window.panel.press(key)
    window.clock.advance(3.0)
    window.panel.side.estop.click()
    app.processEvents()
    path = target / "emergency-stop.png"
    window.panel.grab().save(str(path))
    window.close()
    return [path]


def capture_fill_engraving(app: QApplication, target: Path) -> list[Path]:
    """20 mm square engraved in Fill (200 lines at 0.1 mm), engraving finished."""
    window = MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials()
    )
    window.resize(1500, 900)
    window.show()
    app.processEvents()
    window.show_job(job_from_ruida(parse_scrambled(write_rd(fill_square_20mm())).commands))
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    for key in ("reset", "enter", "z_minus", "focus", "enter", "start_pause"):
        window.panel.press(key)
    while window.machine.state.name == "RUNNING":
        window.clock.advance(0.05)
    window.bed.zoom(12)
    window.bed.centerOn(110, 30)
    app.processEvents()
    path = target / "fill-engraving.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_current_position(app: QApplication, target: Path) -> list[Path]:
    """50 mm square in "Current Position"; head moved to (400, 300): the job preview starts
    from the head, not from the machine zero."""
    window = MainWindow(load_machine("brm_pro_1300"), load_panel("brm_pro_1300"))
    window.resize(1500, 900)
    window.show()
    app.processEvents()
    # In Current Position, the file coordinates start from the job origin (assumed): the
    # sample square is brought back from (100, 100) to (0, 0).
    commands = [RefPointCurrent()] + [
        c for c in build_job(square_50mm()) if not isinstance(c, RefPointMachineZero)
    ]
    window.show_job(job_from_ruida(commands).shifted(-100.0, -100.0))
    for key in ("reset", "enter"):
        window.panel.press(key)
    window.machine.jog(400.0, 300.0)
    window.refresh()
    window.bed.zoom(3)
    window.bed.centerOn(450, 350)
    app.processEvents()
    path = target / "current-position.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_mission_1(app: QApplication, target: Path) -> list[Path]:
    """Mission 1 done with the mouse (key no. 3 before key no. 1), then graded."""
    window = MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials(),
        machine_missions("brm_pro_1300"),
    )  # fmt: skip
    window.resize(1700, 950)
    window.show()
    app.processEvents()
    window.missions.start()
    side = window.panel.side
    side.estop.click()
    for key in ("key_3", "key_1", "switch_4"):
        side.switches[key].setChecked(True)
    side.reset2.click()
    for key in ("reset", "enter"):
        window.panel.press(key)
    window.missions.finish()
    app.processEvents()
    path = target / "mission-1.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_mission_2(app: QApplication, target: Path) -> list[Path]:
    """Mission 2 without autofocus (Frame then Start), cut finished, graded."""
    window = MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials(),
        machine_missions("brm_pro_1300"),
    )  # fmt: skip
    window.resize(1700, 950)
    window.show()
    app.processEvents()
    window.missions.mission_box.setCurrentIndex(1)
    window.missions.start()
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))  # result visible on the sheet
    window.panel.press("frame")
    while window.machine.state.name == "FRAMING":
        window.clock.advance(0.5)
    window.panel.press("start_pause")
    while window.machine.state.name == "RUNNING":
        window.clock.advance(0.5)
    window.missions.finish()
    window.bed.zoom(4)
    window.bed.centerOn(125, 125)
    app.processEvents()
    path = target / "mission-2.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_mission_3(app: QApplication, target: Path) -> list[Path]:
    """Mission 3, layer set to 40 mm/s and 95 % ("Layer set" on the panel), autofocus,
    Frame, Start: the square cuts through the plywood; mission graded."""
    window = MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials(),
        machine_missions("brm_pro_1300"),
    )  # fmt: skip
    window.resize(1700, 950)
    window.show()
    app.processEvents()
    window.missions.mission_box.setCurrentIndex(2)
    window.missions.start()
    # The student's path: "Layer set" on the panel (40 mm/s, 95 %), Esc, then the procedure.
    keys = ["enter", "enter", "cl", "d4", "d0", "z_plus", "cl", "d9", "d5", "enter", "esc"]
    for key in keys:
        window.panel.press(key)
    window.machine.jog(120, 120)  # head over the mission sheet
    for key in ["z_minus", "focus", "enter", "frame"]:
        window.panel.press(key)
    while window.machine.state.name == "FRAMING":
        window.clock.advance(0.5)
    window.panel.press("start_pause")
    while window.machine.state.name == "RUNNING":
        window.clock.advance(0.5)
    window.missions.finish()
    window.bed.zoom(4)
    window.bed.centerOn(125, 125)
    app.processEvents()
    path = target / "mission-3.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_journal(app: QApplication, target: Path) -> list[Path]:
    """The "Journal" window after two attempts at mission 3 (60/85 then 40/95), journal in a
    temporary folder (never in the repository)."""
    import tempfile

    from simbrm.storage.journal import Journal

    with tempfile.TemporaryDirectory() as folder:
        journal = Journal(Path(folder) / "journal.sqlite")
        window = MainWindow(
            load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials(),
            machine_missions("brm_pro_1300"), journal,
        )  # fmt: skip
        window.missions.mission_box.setCurrentIndex(2)
        window.missions.start()
        for keys in (["esc"], ["enter", "enter", "cl", "d4", "d0", "z_plus", "cl", "d9", "d5",
                               "enter", "esc"]):  # fmt: skip
            for key in keys:
                window.panel.press(key)
            x, y = window.machine.head
            window.machine.jog(120 - x, 120 - y)  # head over the sheet
            for key in ["z_minus", "focus", "enter", "frame"]:
                window.panel.press(key)
            while window.machine.state.name == "FRAMING":
                window.clock.advance(0.5)
            window.panel.press("start_pause")
            while window.machine.state.name == "RUNNING":
                window.clock.advance(0.5)
            window.refresh()
        window.missions.finish()
        dialog = window.show_journal()
        app.processEvents()
        path = target / "journal.png"
        dialog.grab().save(str(path))
        dialog.close()
        window.close()
        journal.close()
    return [path]


def capture_test_grid(app: QApplication, target: Path) -> list[Path]:
    """5 × 5 test grid cut in 3.5 mm plywood, autofocus done: each square takes the colour
    of its result."""
    from simbrm.calibration.material_grid import GridSpec

    window = MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials()
    )
    window.resize(1500, 950)
    window.show()
    app.processEvents()
    for key in ("reset", "enter"):
        window.panel.press(key)
    window.make_material_grid(GridSpec())
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    for key in ("z_minus", "focus", "enter", "start_pause"):
        window.panel.press(key)
    while window.machine.state.name == "RUNNING":
        window.clock.advance(1.0)
    window.refresh()
    window.bed.zoom(6)
    window.bed.centerOn(131, 131)
    app.processEvents()
    path = target / "test-grid.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_kerf_comb(app: QApplication, target: Path) -> list[Path]:
    """Kerf comb (10 strips of 10 mm) cut in 3.5 mm plywood, then measured with the virtual
    caliper; kerf computed by the student and checked."""
    from simbrm.calibration.kerf import KerfSpec

    window = MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials()
    )
    window.resize(1500, 950)
    window.show()
    app.processEvents()
    for key in ("reset", "enter"):
        window.panel.press(key)
    window.make_kerf_comb(KerfSpec())
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    for key in ("z_minus", "focus", "enter", "start_pause"):
        window.panel.press(key)
    while window.machine.state.name == "RUNNING":
        window.clock.advance(1.0)
    window.refresh()
    window.measure_kerf_comb()
    dialog = window._caliper
    dialog.answer.setValue(0.2)  # the student computed (100 − 98.00) / 10
    dialog.verify()
    window.bed.zoom(6)
    window.bed.centerOn(150, 315)
    app.processEvents()
    whole, caliper = target / "kerf-comb.png", target / "kerf-comb-caliper.png"
    window.grab().save(str(whole))
    dialog.grab().save(str(caliper))
    dialog.close()
    window.close()
    return [whole, caliper]


def capture_focus_ramp(app: QApplication, target: Path) -> list[Path]:
    """Focus ramp engraved WITHOUT autofocus; the loupe shows the thinnest line at a height
    of 3 mm; the student finds the offset and checks it."""
    from simbrm.calibration.focus_ramp import RampSpec

    window = MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials()
    )
    window.show()
    app.processEvents()
    for key in ("reset", "enter"):
        window.panel.press(key)
    window.make_focus_ramp(RampSpec())
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    window.panel.press("start_pause")
    while window.machine.state.name == "RUNNING":
        window.clock.advance(1.0)
    window.refresh()
    window.read_focus_ramp()
    loupe = window._loupe
    loupe.answer.setValue(3.0)
    loupe.verify()
    app.processEvents()
    path = target / "focus-ramp-loupe.png"
    loupe.grab().save(str(path))
    loupe.close()
    window.close()
    return [path]


def capture_sheet_edge(app: QApplication, target: Path) -> list[Path]:
    """Plywood sheet laid down, moved so that the 50 mm square goes past its edge; the error
    checker reports it."""
    window = MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials()
    )
    window.resize(1500, 950)
    window.show()
    app.processEvents()
    for key in ("reset", "enter"):
        window.panel.press(key)
    window.show_job(three_samples_job())
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    window.set_sheet_geometry(120, 60, 300, 250)
    window.refresh()
    window.bed.zoom(2.5)
    window.bed.centerOn(220, 180)
    app.processEvents()
    path = target / "sheet-edge.png"
    window.grab().save(str(path))
    window.close()
    return [path]


def capture_themes(app: QApplication, target: Path) -> list[Path]:
    """The window with Windows in light theme, then in dark theme (simulated dark palette),
    after the simulator theme: both must be light and readable.
    Run it last: the theme stays applied to the application."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette

    from simbrm.ui.theme import apply_light_theme

    dark = QPalette()
    for role, value in {
        QPalette.ColorRole.Window: "#202020", QPalette.ColorRole.WindowText: "#ffffff",
        QPalette.ColorRole.Base: "#1c1c1c", QPalette.ColorRole.Text: "#ffffff",
        QPalette.ColorRole.Button: "#2d2d2d", QPalette.ColorRole.ButtonText: "#ffffff",
    }.items():  # fmt: skip
        dark.setColor(role, QColor(value))
    paths = []
    for name, scheme, palette in (
        ("themes-light.png", Qt.ColorScheme.Light, None),
        ("themes-dark.png", Qt.ColorScheme.Dark, dark),
    ):
        app.styleHints().setColorScheme(scheme)
        if palette is not None:
            app.setPalette(palette)
        apply_light_theme(app)
        window = MainWindow(
            load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials()
        )
        window.resize(1500, 950)
        window.show()
        app.processEvents()
        for key in ("reset", "enter"):
            window.panel.press(key)
        window.show_job(three_samples_job())
        box = window.results.material_box
        box.setCurrentIndex(box.findData("plywood_3_5"))
        window.refresh()
        path = target / name
        _grab(app, window, path)
        window.close()
        paths.append(path)
    return paths


def capture_window_sizes(app: QApplication, target: Path) -> list[Path]:
    """The whole window at the usable sizes of the target screens (1536 × 912,
    1920 × 1032) and of a small screen (1280 × 720), with the 50 mm square loaded."""
    from simbrm.__main__ import build_window

    paths = []
    for width, height in ((1536, 912), (1920, 1032), (1280, 720)):
        window = build_window(None)
        window.resize(width, height)
        window.show()
        app.processEvents()
        window.show_job(three_samples_job())
        app.processEvents()
        path = target / f"window-sizes-{width}.png"
        _grab(app, window, path)
        window.close()
        paths.append(path)
    return paths


def capture_english_window(app: QApplication, target: Path) -> list[Path]:
    """The window in English (menus, status bar, panel in English as always), the 50 mm
    square loaded, the "File" menu opened next to it as a separate image."""
    from simbrm.__main__ import build_window
    from simbrm.texts import set_language

    set_language("en")
    try:
        window = build_window(None)
        window.resize(1536, 912)
        window.show()
        app.processEvents()
        window.show_job(three_samples_job())
        _press(window, "reset", "enter")
        window.refresh()
        app.processEvents()
        path = target / "english-window-en.png"
        _grab(app, window, path)
        menu = window.menuBar().actions()[0].menu()
        menu.popup(window.mapToGlobal(window.menuBar().geometry().bottomLeft()))
        app.processEvents()
        menu_path = target / "english-window-en-menu.png"
        menu.grab().save(str(menu_path))
        menu.close()
        window.close()
    finally:
        set_language("fr")
    return [path, menu_path]


def capture_english_mission(app: QApplication, target: Path) -> list[Path]:
    """In English, mission 3 started (instructions), the error checker alerts and the
    "before sending" list; then the "Speed" card."""
    from simbrm.__main__ import build_window
    from simbrm.texts import set_language

    set_language("en")
    try:
        window = build_window(None)
        window.resize(1536, 912)
        window.show()
        missions = window.missions.mission_box
        missions.setCurrentIndex(missions.findData("square_cut"))
        window.missions.start()
        window.left_tabs.setCurrentIndex(0)
        _show_results(window)
        window.refresh()
        app.processEvents()
        path = target / "english-mission-en.png"
        _grab(app, window, path)
        window.left_tabs.setCurrentIndex(window._checklist_tab)
        app.processEvents()
        checklist = target / "english-mission-en-before-sending.png"
        _grab(app, window, checklist)
        window.show_cards()
        dialog = window._cards_dialog
        dialog.card_list.setCurrentRow(0)
        app.processEvents()
        card = target / "english-mission-en-card.png"
        dialog.grab().save(str(card))
        dialog.close()
        window.close()
    finally:
        set_language("fr")
    return [path, checklist, card]


def capture_english_review(app: QApplication, target: Path) -> list[Path]:
    """Every screen, tab and dialog in English, one by one (review of the whole English
    interface). Returns the screenshots; the texts shown are also written to
    ``english-review-texts.txt`` to read them all at once."""
    from PySide6.QtWidgets import QWidget

    from simbrm.__main__ import build_window
    from simbrm.calibration.focus_ramp import RampSpec
    from simbrm.calibration.kerf import KerfSpec
    from simbrm.texts import set_language
    from simbrm.ui.calibration import (
        CaliperDialog,
        GridDialog,
        KerfDialog,
        LoupeDialog,
        RampDialog,
        SheetDialog,
    )

    paths: list[Path] = []
    texts: list[str] = []

    def shot(widget: QWidget, name: str) -> None:
        app.processEvents()
        path = target / f"english-review-{name}.png"
        if widget.isWindow() and hasattr(widget, "statusBar"):
            _grab(app, widget, path)
        else:
            widget.grab().save(str(path))
        paths.append(path)

    def cut(window) -> None:
        _press(window, "z_minus")
        _finish(window, "JOGGING")
        _press(window, "focus", "enter", "start_pause")
        _finish(window, "RUNNING")
        window.refresh()

    set_language("en")
    try:
        window = build_window(None)
        window.resize(1536, 912)
        window.show()
        asked: list[str] = []
        window.confirm = lambda question: asked.append(question) or False
        window.inform = lambda title, text: asked.append(f"{title} : {text}")
        # Left tabs: training started, mission graded, exam, before sending.
        window.left_tabs.setCurrentIndex(1)
        window.guide.start()
        shot(window, "training")
        window.left_tabs.setCurrentIndex(0)
        missions = window.missions
        missions.mission_box.setCurrentIndex(missions.mission_box.findData("focus_frame"))
        missions.start()
        missions.finish_button.click()
        shot(window, "mission-graded")
        window.left_tabs.setCurrentIndex(window._checklist_tab)
        shot(window, "before-sending")
        window.left_tabs.setCurrentIndex(0)
        missions.start_exam()  # exam: the aids (training, before sending) are removed
        shot(window, "exam")
        window.close()

        window = build_window(None)  # emergency stop pressed: side panel, screen
        window.resize(1536, 912)
        window.show()
        window.panel.side.estop.click()
        shot(window, "emergency-stop")
        window.close()

        window = build_window(None)
        window.resize(1536, 912)
        window.show()
        window.confirm = lambda question: asked.append(question) or False
        _press(window, "reset", "enter")
        box = window.results.material_box
        box.setCurrentIndex(box.findData("plywood_3_5"))  # a sheet laid down
        area = (window.profile.area_x, window.profile.area_y)
        for dialog, name in (
            (GridDialog(area, window), "grid"), (KerfDialog(area, window), "comb"),
            (RampDialog(area, window), "ramp"),
            (SheetDialog(window.machine.sheet, area, window), "sheet"),
        ):  # fmt: skip
            dialog.show()
            shot(dialog, f"dialog-{name}")
            dialog.close()
        # Comb cut then measured (caliper), ramp engraved then read (loupe).
        window.make_kerf_comb(KerfSpec())
        cut(window)
        texts.append(window.measure_kerf_comb())
        shot(window._caliper, "caliper")
        window.fresh_sheet(ask=False)
        window.make_focus_ramp(RampSpec())
        box.setCurrentIndex(box.findData("plywood_3_5"))
        _press(window, "z_minus")
        _finish(window, "JOGGING")
        _press(window, "focus", "enter", "start_pause")
        _finish(window, "RUNNING")
        texts.append(window.read_focus_ramp())
        shot(window._loupe, "loupe")
        window.clear_bed_job()  # confirmation asked (text kept)
        # Panel: machine menu (English, like the real BRM).
        _press(window, "menu")
        shot(window.panel, "panel-menu")
        _press(window, "esc")
        for which in ("keys", "about"):
            widget = window.show_text_window(which)
            shot(widget, f"help-{which}")
        window.show_cards()
        window._cards_dialog.card_list.setCurrentRow(1)
        shot(window._cards_dialog, "cards")
        texts += asked
        window.close()
        for widget in (CaliperDialog(), LoupeDialog()):
            widget.close()
    finally:
        set_language("fr")
    (target / "english-review-texts.txt").write_text("\n".join(texts) + "\n", encoding="utf-8")
    return paths


def capture_clean_up(app: QApplication, target: Path) -> list[Path]:
    """The "Delete" screen of the File window (confirmation), then the bed emptied by
    « Fichier › Effacer le travail du plateau »."""
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.confirm = lambda question: True
    window.resize(1536, 912)
    window.show()
    app.processEvents()
    for key in ("reset", "enter"):
        window.panel.press(key)
    window.show_job(three_samples_job())
    for key in ("file", "cl"):
        window.panel.press(key)
    app.processEvents()
    delete = target / "clean-up-delete.png"
    _grab(app, window, delete)
    window.panel.press("esc")
    window.panel.press("esc")
    window.clear_bed_job()
    app.processEvents()
    cleared = target / "clean-up-empty-bed.png"
    _grab(app, window, cleared)
    window.close()
    return [delete, cleared]


def _finish(window, state: str) -> None:
    """Advances the clock until the given state ends (Frame, cut)."""
    from simbrm.core.machine import MachineState

    MachineState[state]  # unknown state name: KeyError rather than a loop that does nothing
    while window.machine.state.name == state:
        window.clock.advance(0.5)


def _press(window, *keys: str) -> None:
    """Presses the panel keys; a refusal stops the screenshot (it would silently show
    something other than the guide)."""
    for key in keys:
        refusal = window.panel.press(key)
        if refusal:
            raise RuntimeError(f"key {key} refused: {refusal}")


def _grab(app: QApplication, window, path: Path) -> None:
    """Screenshot of the window, without a stale message in the status bar (without an
    event loop, the message timeout never expires)."""
    window.statusBar().clearMessage()
    app.processEvents()
    window.grab().save(str(path))


def _show_results(window) -> None:
    """Scrolls the right column down to « Contrôle et matériau » (at 1700 × 950, it is
    below the side panel and the peripherals)."""
    from PySide6.QtCore import QPoint

    area = window.right.widget(1)
    top = window.results.mapTo(area.widget(), QPoint(0, 0)).y()
    area.verticalScrollBar().setValue(top - 24)  # « Contrôle et matériau » title at the top


def capture_guide(app: QApplication, target: Path) -> list[Path]:
    """Screenshots of the user guide (docs/GUIDE.md), in the student window: the Fab Lab
    procedure in free mode, then a mission. Checks every action (refusal, Frame run to the
    end, autofocus) and prints the result of the cut, which the guide quotes."""
    from simbrm.__main__ import build_window
    from simbrm.core.machine import FRAME_DONE

    window = build_window(None)  # the student window (training and cards included)
    window.resize(1700, 950)
    window.show()
    app.processEvents()
    paths = [target / f"guide-{n}.png" for n in range(1, 7)]
    window.grab().save(str(paths[0]))  # 1. at start-up

    _press(window, "reset", "enter")  # 2. homing (immediate in the simulator)
    app.processEvents()
    window.panel.grab().save(str(paths[1]))

    # 3. job, material, layer set on the panel: "Layer set" window still open.
    data = write_rd(square_50mm())
    window.show_job(job_from_ruida(parse_scrambled(data).commands, name="carré 50 mm"))
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    _press(window, "enter", "enter", "cl", "d4", "d0", "z_plus", "cl", "d9", "d5")
    window.refresh()
    window.bed.zoom(2)
    window.bed.centerOn(200, 150)
    _show_results(window)  # material visible (« Contrôle et matériau »)
    _grab(app, window, paths[2])
    _press(window, "enter", "esc")

    # 4. bed lowered, head over the sheet, autofocus, then Frame captured while running.
    _press(window, "z_minus")
    _finish(window, "JOGGING")
    x, y = window.machine.head
    window.machine.jog(120 - x, 120 - y)
    _finish(window, "JOGGING")
    _press(window, "focus", "enter")
    if not window.machine.focus_done:
        raise RuntimeError("autofocus not done")
    _press(window, "frame")
    window.clock.advance(1.0)
    if window.machine.state.name != "FRAMING":
        raise RuntimeError("the Frame has already finished: screenshot too late")
    window.refresh()
    _grab(app, window, paths[3])
    _finish(window, "FRAMING")
    if window.machine.actions[-1].name != FRAME_DONE:
        raise RuntimeError("Frame did not run to the end")

    _press(window, "start_pause")  # 5. cut and result
    _finish(window, "RUNNING")
    window.refresh()
    window.bed.zoom(2)
    window.bed.centerOn(125, 125)
    _show_results(window)  # "cut through" result visible
    _grab(app, window, paths[4])
    items = window.results.result_list
    print("results:", [items.item(i).text() for i in range(items.count())])
    window.close()

    window = build_window(None)  # 6. mission 3 started
    window.resize(1700, 950)
    window.show()
    missions = window.missions.mission_box
    missions.setCurrentIndex(missions.findData("square_cut"))
    window.missions.start()
    window.left_tabs.setCurrentIndex(0)  # « Missions » tab (the training tab is in front)
    app.processEvents()
    window.grab().save(str(paths[5]))
    window.close()
    return paths


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(
            "usage: python tools/screenshots.py <folder>   (or --guide: docs/guide; "
            "--guide-en: docs/en/guide)"
        )
        return 2
    sys.stdout.reconfigure(encoding="utf-8")  # "→" in the results, even with redirected output
    guide = argv[0] in ("--guide", "--guide-en")
    docs = Path(__file__).resolve().parents[1] / "docs"
    if guide:
        target = docs / "en" / "guide" if argv[0] == "--guide-en" else docs / "guide"
    else:
        target = Path(argv[0])
    target.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    app.setFont(QFont("Arial", 9))  # explicit font: the automatic headless choice is poor
    if guide:
        from simbrm.texts import set_language
        from simbrm.ui.theme import apply_light_theme

        apply_light_theme(app)  # as when the simulator starts
        set_language("en" if argv[0] == "--guide-en" else "fr")
        for path in capture_guide(app, target):
            print(f"screenshot: {path}")
        return 0
    paths = (
        capture_bed(app, target)
        + capture_cut_in_progress(app, target)
        + capture_panel_homing(app, target)
        + capture_rd_file_frame_start(app, target)
        + capture_speed_dialog(app, target)
        + capture_sys_info(app, target)
        + capture_three_samples(app, target)
        + capture_panel(app, target)
        + capture_graphic_screen(app, target)
        + capture_layer_select(app, target)
        + capture_emergency_stop(app, target)
        + capture_fill_engraving(app, target)
        + capture_current_position(app, target)
        + capture_mission_1(app, target)
        + capture_mission_2(app, target)
        + capture_mission_3(app, target)
        + capture_journal(app, target)
        + capture_test_grid(app, target)
        + capture_kerf_comb(app, target)
        + capture_focus_ramp(app, target)
        + capture_sheet_edge(app, target)
        + capture_window_sizes(app, target)
        + capture_clean_up(app, target)
        + capture_english_window(app, target)
        + capture_english_mission(app, target)
        + capture_english_review(app, target)
        + capture_themes(app, target)  # last: simulator theme applied
    )  # fmt: skip
    for path in paths:
        print(f"screenshot: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
