"""Tests of the graphic screen of the panel, faithful to p.34 of the manual."""


from helpers import BRM, FIXTURES, PANEL
from simbrm.core.machine import Machine
from simbrm.core.panel_state import PanelState
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.ui.main_window import MainWindow
from simbrm.ui.panel import ScreenData, screen_data
from simbrm.ui.screen import PanelScreen


def _job(name="square_50mm.rd"):
    commands = parse_scrambled((FIXTURES / name).read_bytes()).commands
    return job_from_ruida(commands, name=name)


def _ready(job=None):
    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    machine.load_job(job or _job())
    return machine


def test_column_fields_like_page_34():
    """p.34: File 001, Spd in mm/s, Pow max %/min %, X Y Z in boxes."""
    data = screen_data(PANEL, _ready())
    assert data.fields == {
        "File": "001", "Spd": "100mm/s", "Pow": "10.0%/10.0%",
        "X": "0.0", "Y": "0.0", "Z": "200.0",
    }  # fmt: skip
    assert data.status == "Idle  Count:0"
    assert data.overlay == []


def test_menu_window_goes_over_the_screen():
    machine = _ready()
    state = PanelState(PANEL, machine)
    state.menus.open_menu()
    data = screen_data(PANEL, machine, state)
    assert data.lines[0] == "Menu"
    assert data.overlay == data.lines


def test_home_menu_and_alarm_are_in_the_overlay():
    machine = _ready()
    machine.press_home()
    assert screen_data(PANEL, machine).overlay[0].startswith("Axis reset")
    machine.press_esc()
    machine.jog(-5, 0)  # out of work area alarm
    overlay = screen_data(PANEL, machine).overlay
    assert overlay[-2:] == ["RDLaser", "Out of work area"]


def test_screen_off_when_the_machine_is_off(app):
    machine = Machine(BRM)
    assert screen_data(PANEL, machine).lines == []
    screen = PanelScreen()
    screen.set_content(ScreenData(), None, None, (1300, 900))
    assert screen.text() == ""
    screen.resize(200, 150)
    image = screen.grab().toImage()
    assert image.pixelColor(100, 75).name() == "#222222"  # screen off


def test_screen_draws_and_keeps_its_text(app):
    window = MainWindow(BRM, PANEL)
    window.show_job(_job("text_brm.rd"))
    window.panel.press("reset")
    window.panel.press("enter")
    screen = window.panel.screen
    assert isinstance(screen, PanelScreen)
    assert screen.text().startswith("File: 001 text_brm.rd")
    screen.resize(400, 300)
    assert not screen.grab().isNull()


def test_screen_grows_with_a_long_window(app):
    screen = PanelScreen()
    screen.set_content(ScreenData(["x"], {}, "", ["ligne"] * 30), None, None, (1300, 900))
    assert screen.sizeHint().height() >= 30 * 15


def test_fields_before_homing_and_during_a_cut():
    machine = Machine(BRM)
    machine.power_on()
    data = screen_data(PANEL, machine)
    assert (data.fields["X"], data.fields["Y"], data.fields["Z"]) == ("", "", "")
    machine = _ready()
    machine.start()
    machine.tick(machine.activity.plan.motions[0].duration + 0.5)
    data = screen_data(PANEL, machine)
    assert data.fields["Spd"] == "20mm/s"
    assert data.fields["Pow"] == "60.0%/60.0%"


def test_water_error_stays_visible_under_a_menu():
    machine = _ready()
    machine.start()
    state = PanelState(PANEL, machine)
    state.menus.open_menu()
    machine.set_peripheral("chiller", False)
    data = screen_data(PANEL, machine, state)
    assert data.lines[0] == "Menu"
    assert data.overlay[-3:-1] == ["Water Error", "Work Paused"]  # two lines (p.43)


def test_colors_of_page_34(app):
    """Pixels: cyan column, light blue status bar, white preview."""
    screen = PanelScreen()
    screen.resize(400, 300)
    screen.set_content(screen_data(PANEL, _ready()), _job(), (0, 0), (1300, 900))
    image = screen.grab().toImage()
    assert image.pixelColor(258, 3).name() == "#8ff0f7"  # top of the column (outside the boxes)
    assert image.pixelColor(200, 290).name() == "#63a5fc"  # status bar
    assert image.pixelColor(100, 200).name() == "#ffffff"  # preview


def test_preview_is_cached_between_frames(app):
    screen = PanelScreen()
    screen.resize(400, 300)
    data = screen_data(PANEL, _ready())
    screen.set_content(data, _job(), (0, 0), (1300, 900))
    screen.grab()
    first = screen._preview
    screen.set_content(data, screen._job, (10, 10), (1300, 900))  # only the head moves
    screen.grab()
    assert screen._preview is first


def test_empty_and_single_point_jobs_draw(app):
    from simbrm.core.job import Job

    screen = PanelScreen()
    screen.resize(400, 300)
    data = screen_data(PANEL, _ready())
    for job in (Job(), _one_point()):
        screen.set_content(data, job, None, (1300, 900))
        assert not screen.grab().isNull()


def _one_point():
    from simbrm.core.job import Job, Segment

    job = Job()
    job.add_segment(0, Segment(10, 10, 10, 10, laser_on=True))
    return job
