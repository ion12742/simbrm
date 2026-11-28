"""Tests of the panel menus and counters: Menu, Sys info, File, Udisk."""

import shutil

import pytest

from helpers import BRM, FIXTURES, PANEL, S
from helpers import panel_screen as _screen
from simbrm.core.machine import Machine, TransitionError
from simbrm.core.panel_menus import MENU_IDS, PanelMenus, hms
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled


def _job(name="square_50mm.rd"):
    commands = parse_scrambled((FIXTURES / name).read_bytes()).commands
    return job_from_ruida(commands, name=name)


def _ready():
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    return machine


def _exact(job, profile=BRM):
    """Exact X, Y distances and laser time of a job started from (0, 0), from the plan."""
    from simbrm.core.motion import plan_job

    plan = plan_job(job, profile, start=(0.0, 0.0))
    dx = sum(abs(m.segment.x1 - m.segment.x0) for m in plan.motions)
    dy = sum(abs(m.segment.y1 - m.segment.y0) for m in plan.motions)
    laser = sum(m.duration for m in plan.motions if m.segment.laser_on)
    return dx, dy, laser


# --- Counters and memory (machine) -------------------------------------------------------------


@pytest.mark.parametrize("name", ["square_50mm.rd", "circle_30mm.rd", "text_brm.rd"])
@pytest.mark.parametrize("mode", ["petits pas", "x10", "un seul pas", "pas à pas"])
def test_counters_are_exact_whatever_the_clock(name, mode):
    """Counters are exact in step-by-step mode and at ×10, not only with small steps."""
    machine = _ready()
    job = _job(name)
    machine.load_job(job)
    machine.start()
    while machine.state is S.RUNNING:
        if mode == "petits pas":
            machine.tick(0.02)
        elif mode == "x10":
            machine.set_clock_speed(10)
            machine.tick(0.02)
        elif mode == "un seul pas":
            machine.tick(10_000)
        else:
            machine.step()
    dx, dy, laser = _exact(job)
    assert machine.distance_x == pytest.approx(dx, rel=1e-6)
    assert machine.distance_y == pytest.approx(dy, rel=1e-6)
    assert machine.laser_time == pytest.approx(laser, rel=1e-6)
    assert machine.work_time == pytest.approx(machine.last_activity.plan.total_time)


def test_framing_counts_distance_but_not_laser_or_work():
    machine = _ready()
    machine.load_job(_job())
    machine.frame()
    machine.tick(1000)
    assert machine.distance_x > 0
    assert machine.laser_time == 0
    assert machine.work_time == 0


def test_jog_counts_distance():
    machine = _ready()
    machine.jog(30, 0)
    machine.jog(-10, 20)
    assert (machine.distance_x, machine.distance_y) == (40, 20)


def test_total_runs_survive_a_power_cut_but_count_does_not():
    machine = _ready()
    machine.load_job(_job())
    machine.start()
    machine.tick(1000)
    machine.power_off()
    machine.power_on()
    assert machine.total_runs == 1
    assert machine.count == 0


def test_count_restarts_when_another_job_is_loaded():
    machine = _ready()
    machine.load_job(_job())
    machine.start()
    machine.tick(1000)
    assert machine.count == 1
    machine.load_job(machine.job)  # the same one: counting goes on
    assert machine.count == 1
    machine.load_job(_job("circle_30mm.rd"))
    assert machine.count == 0


def test_memory_replaces_a_job_of_the_same_name():
    """Assumed: a file with the same name replaces the old one, in its place."""
    machine = _ready()
    first, circle, again = _job(), _job("circle_30mm.rd"), _job()
    machine.load_job(first)
    machine.load_job(circle)
    machine.load_job(again)
    assert machine.memory == [again, circle]
    assert machine.memory_number() == 1
    machine.load_from_memory(2)
    assert machine.job is circle
    with pytest.raises(TransitionError, match="absent"):
        machine.load_from_memory(3)


def test_hms_format_of_the_manual():
    assert hms(10.7) == "00:00:10"
    assert hms(3725) == "01:02:05"


# --- Menu et Sys info ----------------------------------------------------------------------------


def test_menu_lists_the_manual_items():
    menus = PanelMenus(PANEL, _ready())
    menus.open_menu()
    assert MENU_IDS == ("sys_info", "sys_config", "func", "userpara", "machpara")
    assert menus.lines() == [
        "Menu", "> Sys info", "  Sys config", "  Func", "  Userpara", "  Machpara",
    ]  # fmt: skip


def test_sys_info_uses_the_labels_of_page_37():
    machine = _ready()
    machine.jog(100, 0)
    menus = PanelMenus(PANEL, machine)
    menus.open_menu()
    menus.enter()
    lines = menus.lines()
    assert lines[0] == "System info"
    assert "Total laser:(H:M:S) 00:00:00" in lines
    assert "X Total traval:(m) 0.100" in lines
    assert "Total work times: 0" in lines
    assert "Total on time:(H:M:S) (non simulé)" in lines
    menus.back()
    assert menus.lines()[0] == "Menu"
    menus.back()
    assert not menus.is_open


@pytest.mark.parametrize("step", [1, 2, 3, 4])
def test_other_menu_items_are_not_simulated(step):
    menus = PanelMenus(PANEL, _ready())
    menus.open_menu()
    menus.move(step)
    with pytest.raises(TransitionError, match="non simulé"):
        menus.enter()


def test_cursor_stops_at_the_ends():
    menus = PanelMenus(PANEL, _ready())
    menus.open_menu()
    menus.move(-1)
    assert menus.lines()[1] == "> Sys info"
    menus.move(10)
    assert menus.lines()[-1] == "> Machpara"


@pytest.mark.parametrize("setup", ["off", "alarm"])
def test_menu_refused_when_off_or_in_alarm(setup):
    machine = Machine(BRM)
    if setup == "alarm":
        machine = _ready()
        machine.jog(-5, 0)
    with pytest.raises(TransitionError, match="Menu"):
        PanelMenus(PANEL, machine).open_menu()


# --- File (memory) and Udisk (USB key) -----------------------------------------------------------


def test_file_opens_the_memory_list_and_reads_a_file():
    """[M p.41]: File shows the memory; Enter = "Read mem file"."""
    machine = _ready()
    square, circle = _job(), _job("circle_30mm.rd")
    machine.load_job(square)
    machine.load_job(circle)
    menus = PanelMenus(PANEL, machine)
    menus.open_file()
    assert menus.lines() == ["File  (Z± : Udisk)", "> 001 square_50mm.rd", "  002 circle_30mm.rd"]
    menus.enter()
    assert machine.job is square
    assert not menus.is_open


def test_file_refused_while_cutting():
    machine = _ready()
    machine.load_job(_job())
    machine.start()
    with pytest.raises(TransitionError, match="seulement au repos"):
        PanelMenus(PANEL, machine).open_file()


def test_udisk_copies_to_memory(tmp_path):
    """[M p.42]: Udisk → "Copy to mem"; subfolders and other files are ignored."""
    machine = _ready()
    read = []

    def read_usb(path):
        read.append(path)
        return _job("text_brm.rd"), ""

    menus = PanelMenus(PANEL, machine, read_usb_file=read_usb)
    menus.open_file()
    menus.switch_window()
    assert menus.lines() == ["Udisk  (Z± : File)", "(aucune clé USB)"]
    key = tmp_path / "clé"
    (key / "sous_dossier").mkdir(parents=True)
    shutil.copy(FIXTURES / "text_brm.rd", key / "texte.rd")
    shutil.copy(FIXTURES / "square_50mm.rd", key / "sous_dossier" / "cache.rd")
    (key / "notes.txt").write_text("x", encoding="utf-8")
    menus.usb_dir = key
    assert menus.lines() == ["Udisk  (Z± : File)", "> texte.rd"]
    assert menus.enter() == "texte.rd copié en mémoire"
    assert read == [key / "texte.rd"]
    assert machine.job is None  # copied, not loaded
    menus.switch_window()
    assert menus.lines()[1] == "> 001 text_brm.rd"


def test_udisk_refusal_and_removed_key(tmp_path):
    key = tmp_path / "clé"
    key.mkdir()
    shutil.copy(FIXTURES / "text_brm.rd", key / "texte.rd")
    menus = PanelMenus(PANEL, _ready(), read_usb_file=lambda path: (None, "refusé"))
    menus.usb_dir = key
    menus.open_file()
    menus.switch_window()
    assert menus.enter() == "refusé"
    assert menus.is_open
    shutil.rmtree(key)
    assert menus.lines() == ["Udisk  (Z± : File)", "(aucune clé USB)"]


def test_z_outside_file_is_refused():
    menus = PanelMenus(PANEL, _ready())
    menus.open_menu()
    with pytest.raises(TransitionError):
        menus.switch_window()


# --- On the panel (Menu and File keys; USB key of the window) ------------------------------------


def _window():
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, PANEL)
    window.open_file(FIXTURES / "square_50mm.rd")
    window.panel.press("reset")
    window.panel.press("enter")
    return window


def test_menu_window_replaces_the_main_screen(app):
    window = _window()
    window.panel.press("menu")
    assert _screen(window).startswith("Menu\n> Sys info")
    assert "Spd:" not in _screen(window)
    window.panel.press("y_plus")
    assert "non simulé" in window.panel.press("enter")
    window.panel.press("y_minus")
    window.panel.press("enter")
    assert "Total work times: 0" in _screen(window)
    window.panel.press("esc")
    window.panel.press("esc")
    assert _screen(window).startswith("File: 001")


def test_other_keys_refused_in_a_menu_but_stop_passes(app):
    window = _window()
    window.panel.press("menu")
    assert "menu ouvert" in window.panel.press("x_plus")
    window.panel.press("esc")
    window.panel.press("start_pause")
    window.panel.press("menu")
    assert window.panel.press("stop") == ""
    assert window.machine.state is S.READY
    assert not window.panel.state.menus.is_open


def test_reload_from_memory_redraws_the_bed(app):
    """The bed and the title follow the reloaded job."""
    window = _window()
    window.open_file(FIXTURES / "circle_30mm.rd")
    assert "File: 002 circle_30mm.rd" in _screen(window)
    window.panel.press("file")
    window.panel.press("enter")  # 001 = the square
    assert window.machine.job.name == "square_50mm.rd"
    assert window.windowTitle().endswith("— square_50mm.rd")
    rect = window.bed.job_items[-1].path().boundingRect()
    assert (rect.left(), rect.top(), rect.right(), rect.bottom()) == (100, 100, 150, 150)


def test_usb_from_the_window_copy_then_read(app, tmp_path):
    key = tmp_path / "clé"
    key.mkdir()
    shutil.copy(FIXTURES / "text_brm.rd", key / "texte.rd")
    window = _window()
    assert window.insert_usb(key).startswith("clé USB")
    window.panel.press("file")
    window.panel.press("z_plus")  # Udisk
    window.panel.press("enter")  # Copy to mem
    assert window.statusBar().currentMessage() == "texte.rd copié en mémoire"
    window.panel.press("z_minus")  # back to the memory
    window.panel.press("y_plus")
    window.panel.press("enter")  # 002 = texte.rd
    assert window.machine.job.layers[0].index == 2
    assert window.windowTitle().endswith("— texte.rd")


def test_foreign_file_on_the_usb_key_is_refused(app, tmp_path):
    key = tmp_path / "clé"
    key.mkdir()
    (key / "faux.rd").write_bytes(b"pas du tout un fichier de decoupe " * 10)
    window = _window()
    window.insert_usb(key)
    window.panel.press("file")
    window.panel.press("z_plus")
    message = window.panel.press("enter")
    assert "refusé" in message
    assert len(window.machine.memory) == 1


def test_file_closes_when_a_cut_starts_from_the_toolbar(app):
    window = _window()
    window.panel.press("file")
    window.run(window.machine.start)
    window.panel.refresh()
    assert not window.panel.state.menus.is_open


def test_menu_closes_on_power_cut(app):
    window = _window()
    window.panel.press("menu")
    window.machine.power_off()
    window.machine.power_on()
    window.panel.refresh()
    assert not window.panel.state.menus.is_open
