"""End-to-end test: the Fab Lab procedure played in the window, like a student, from
power-on to the score, with the journal.

power-on → homing → sheet → autofocus → Frame → Start → result → score.

Every action goes through what the student touches: power-on panel, keys of the machine
panel (arrows included), list of materials, Sheet menu, mission buttons. The window is the
start-up one (``simbrm.__main__.build_window``). Time only advances through
``clock.advance``: no real waiting, except the network link (127.0.0.1).
"""

import socket
import time
from pathlib import Path

import pytest

from simbrm.__main__ import build_window
from simbrm.core.machine import FRAME_DONE, JOB_DONE, MachineState
from simbrm.protocols.ruida.parser import split_commands
from simbrm.protocols.ruida.scramble import DEFAULT_MAGIC, add_checksum, scramble, unscramble
from simbrm.storage.journal import Journal

SQUARE = Path(__file__).parent / "fixtures" / "synthetic" / "square_50mm.rd"
WAIT_STEPS = 5000  # steps of 0.5 s at most for a move: the suite never runs forever


@pytest.fixture
def session(app, tmp_path):
    """Simulator windows with a temporary journal; everything is cleaned up even if the test
    fails (extraction finished, timer stopped, ports released, journal closed)."""
    journal = Journal(tmp_path / "journal.sqlite")
    windows = []

    def open_window():
        window = build_window(journal)
        windows.append(window)
        return window

    try:
        yield open_window, journal
    finally:
        for window in windows:
            window.clock.advance(window.machine.extraction_left + 1)
            window.close()
            window.deleteLater()
        journal.close()


def _press(window, *keys: str) -> None:
    """Keys of the machine panel; none must be refused."""
    for key in keys:
        assert window.panel.press(key) == "", key


def _wait(window, state: MachineState) -> None:
    """Lets time pass while the machine is in ``state`` (it must be in it)."""
    assert window.machine.state is state
    for _ in range(WAIT_STEPS):
        if window.machine.state is not state:
            return
        window.clock.advance(0.5)
    raise AssertionError(f"machine still in {state.name}")


def _lines(widget) -> list[str]:
    return [widget.item(i).text() for i in range(widget.count())]


def _alerts(window) -> list[str]:
    return _lines(window.results.alert_list)


def _choose_mission(window, mission_id: str) -> None:
    box = window.missions.mission_box
    box.setCurrentIndex(box.findData(mission_id))
    window.missions.start_button.click()
    assert window.missions.finish_button.isEnabled()


def _finish_mission(window) -> list[str]:
    """« Terminer et corriger » button; returns the lines shown to the student."""
    window.missions.finish_button.click()
    return _lines(window.missions.result_list)


def _arrows_to(window, x: float, y: float) -> None:
    """X+ and Y+ arrows of the panel (one step per press) up to (x; y)."""
    for key, axis, target in (("x_plus", 0, x), ("y_plus", 1, y)):
        for _ in range(200):
            if window.machine.head[axis] >= target:
                break
            _press(window, key)
            _wait(window, MachineState.JOGGING)
    assert window.machine.head == (x, y)


def _focus_frame_start(window) -> None:
    """Autofocus in the Fab Lab order (Z−, head over the sheet, Focus, Enter), Frame run to
    the end, Start run to the end."""
    bed_before = window.machine.bed_z
    _press(window, "z_minus")
    assert window.machine.bed_z < bed_before  # the bed went down
    _arrows_to(window, 120, 120)  # over the 50 mm square (100 to 150 mm)
    assert "[bloquante] l'autofocus n'est pas fait" in _alerts(window)
    _press(window, "focus", "enter")
    assert window.machine.focus_done
    assert _alerts(window) == ["Aucune alerte."]
    _press(window, "frame")
    _wait(window, MachineState.FRAMING)
    assert window.machine.actions[-1].name == FRAME_DONE
    _press(window, "start_pause")
    _wait(window, MachineState.RUNNING)
    assert window.machine.actions[-1].name == JOB_DONE


def _switch_on(window) -> None:
    """Fab Lab power-on at the power-on panel, then homing (Reset, Enter)."""
    assert window.machine.state is MachineState.OFF
    side = window.panel.side
    side.estop.click()  # unlocked by a quarter turn
    for switch in ("key_1", "key_3", "switch_4"):
        side.switches[switch].setChecked(True)
    side.reset2.click()
    _press(window, "reset", "enter")
    assert window.machine.state is MachineState.READY and window.machine.head is not None


def test_fab_lab_procedure_from_switch_on_to_score(session):
    open_window, journal = session
    window = open_window()

    _choose_mission(window, "power_on")
    _switch_on(window)
    assert _finish_mission(window) == ["Score : 15 / 15", "Tout est juste."]

    # Sheet: laid next to the square, the error checker reports it; moved back under it.
    _choose_mission(window, "square_cut")
    assert window.results.material_box.currentData() == "plywood_3_5"
    assert window.actions_by_name["sheet"].isEnabled()
    assert window.set_sheet_geometry(400, 300, 300, 200) == ""
    assert any(a.startswith("[attention] travail hors de la plaque") for a in _alerts(window))
    assert window.set_sheet_geometry(80, 80, 300, 200) == ""
    assert not any("hors de la plaque" in a for a in _alerts(window))

    # Settings on the panel (« Layer set »: 40 mm/s, 95 %), autofocus, Frame, Start.
    _press(window, "enter", "enter", "cl", "d4", "d0", "z_plus", "cl", "d9", "d5", "enter")
    _press(window, "esc")
    _focus_frame_start(window)

    # Result on the panel, score shown, journal.
    assert _lines(window.results.result_list) == ["calque 0 : 40 mm/s, 95 % → traversé"]
    assert _finish_mission(window) == ["Score : 15 / 15", "Tout est juste."]
    runs = journal.missions()
    assert [(r.mission_id, r.points == r.total) for r in runs] == [
        ("square_cut", True),
        ("power_on", True),
    ]
    cuts = journal.cuts()
    assert len(cuts) == 1
    assert (cuts[0].speed, cuts[0].power_max, cuts[0].focus) == (40.0, 95.0, True)
    assert cuts[0].outcome == "THROUGH"


def test_mission_with_mistakes_is_corrected(session):
    """Mission 3 without autofocus, Frame or setting: the blocking alert is visible before
    Start, the cut does not go through, the score is partial with its corrections."""
    open_window, journal = session
    window = open_window()
    _choose_mission(window, "square_cut")
    _arrows_to(window, 120, 120)
    assert "[bloquante] l'autofocus n'est pas fait" in _alerts(window)
    _press(window, "start_pause")
    _wait(window, MachineState.RUNNING)
    assert _lines(window.results.result_list)[0].startswith("calque 0 : 60 mm/s, 85 % → pas")
    lines = _finish_mission(window)
    score = window.missions.score
    assert 0 < score.points < score.total
    assert lines[0] == f"Score : {score.points} / {score.total}"
    assert len(lines) > 1 and "Tout est juste." not in lines
    assert journal.missions()[0].corrections == score.corrections
    assert journal.cuts()[0].outcome == "NOT_THROUGH"


def test_free_mode_from_a_lightburn_file_to_the_result(session):
    """Without a mission: .rd file opened (as saved by LightBurn), material, homing,
    autofocus, Frame, Start; the panel gives the result, without a score."""
    open_window, journal = session
    window = open_window()
    assert window.open_file(SQUARE) == "square_50mm.rd : 1 calque(s)"  # summary, without error
    box = window.results.material_box
    assert box.isEnabled()
    box.setCurrentIndex(box.findData("plywood_3_5"))
    _press(window, "reset", "enter")
    _focus_frame_start(window)
    assert _lines(window.results.result_list) == ["calque 0 : 20 mm/s, 60 % → traversé"]
    assert [c.outcome for c in journal.cuts()] == ["THROUGH"]
    assert journal.missions() == []  # free mode: no score


def _packets(rd_bytes: bytes) -> list[bytes]:
    """.rd file split into UDP packets like LightBurn (same rule as test_ruida_udp)."""
    plain = unscramble(rd_bytes, DEFAULT_MAGIC)
    packets, current = [], b""
    for command in split_commands(plain):
        if current and len(current) + len(command) > 1000:
            packets.append(add_checksum(scramble(current, DEFAULT_MAGIC)))
            current = b""
        current += command
    if current:
        packets.append(add_checksum(scramble(current, DEFAULT_MAGIC)))
    return packets


def test_job_sent_over_the_link_is_cut(app, session):
    """LightBurn link (127.0.0.1, free ports chosen by the system): job received, then the
    procedure up to the result; the journal keeps the name of the send."""
    open_window, journal = session
    window = open_window()
    assert window.start_link(data_port=0, jog_port=0) == ""
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.bind(("127.0.0.1", 0))
    try:
        for packet in _packets(SQUARE.read_bytes()):
            client.sendto(packet, ("127.0.0.1", window.link.data_port))
        end = time.monotonic() + 5.0
        while window.machine.job is None and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.001)
    finally:
        client.close()
    assert window.machine.job is not None, "nothing received from the link"
    box = window.results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    _press(window, "reset", "enter")
    _focus_frame_start(window)
    assert _lines(window.results.result_list) == ["calque 0 : 20 mm/s, 60 % → traversé"]
    assert "envoi de LightBurn" in journal.cuts()[0].job
