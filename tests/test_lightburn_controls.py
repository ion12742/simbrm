"""Tests of Start, Pause, Resume, Stop and Frame sent by LightBurn (capture of 11/11/2026,
13:53, tests/fixtures/real/README.md)."""

from pathlib import Path

import pytest

from helpers import BRM, needs_brm_projects, needs_real_files
from simbrm.core.machine import Machine, MachineState, TransitionError
from simbrm.inputs.ruida_udp import RuidaProtocol
from simbrm.protocols.ruida.encoder import build_job, encode_commands
from simbrm.protocols.ruida.samples import square_50mm
from simbrm.protocols.ruida.scramble import DEFAULT_MAGIC, add_checksum, scramble

CAPTURE = Path(__file__).parent / "fixtures" / "real" / (
    "capture_start_pause_stop_frame_20261111.txt"
)
# The real capture is optional (not in every copy): its tests are skipped when it is absent.
needs_capture = needs_real_files(CAPTURE)


def _replay():
    protocol = RuidaProtocol(BRM)
    jobs, moves, controls, replies, recorded = [], [], [], [], []
    for line in CAPTURE.read_text(encoding="ascii").splitlines():
        _, direction, _, hexa = line.split()
        if direction == "recu":
            replies += protocol.handle_data(bytes.fromhex(hexa))
            jobs += protocol.take_jobs()
            moves += protocol.take_moves()
            controls += protocol.take_controls()
        else:
            recorded.append(bytes.fromhex(hexa))
    return protocol, jobs, moves, controls, replies, recorded


@needs_capture
def test_start_from_lightburn_is_the_file_alone():
    """« Démarrer » (Start): the Spinning top file alone, without E8 02 nor name: to run."""
    protocol, jobs, *_ = _replay()
    assert len(jobs) == 1
    job = jobs[0]
    assert (job.start, job.name, job.warnings) == (True, "", [])
    assert job.plain.startswith(b"\xd8\x10")
    assert len(job.job.layers) == 1 and round(job.job.layers[0].speed) == 20
    assert protocol.magic == DEFAULT_MAGIC  # this time, LightBurn stayed on 0x88


@needs_capture
def test_pause_resume_stop_sent_nothing_while_the_machine_was_idle():
    """Pause, Resume, Stop: nothing sent, the machine answered "idle"."""
    *_, controls, _, _ = _replay()
    assert controls == []


@needs_capture
def test_frame_of_the_second_capture():
    _, _, moves, *_ = _replay()
    assert len(moves) == 6
    assert [speed for *_, speed in moves] == [0.0, 100.0, 100.0, 100.0, 100.0, 0.0]
    assert moves[0][:2] == pytest.approx((1056.793, 228.787))


@needs_capture
def test_replay_answers_like_the_capture():
    """Same acknowledgements and same reads (addresses); free memory already answered 10⁸."""
    *_, replies, recorded = _replay()
    assert [r[:4] for r in replies] == [r[:4] for r in recorded]


def _send(protocol, plain):
    return protocol.handle_data(add_checksum(scramble(plain, DEFAULT_MAGIC)))


@pytest.mark.parametrize(
    ("code", "control"), [(0x01, "stop"), (0x02, "pause"), (0x03, "resume")]
)
def test_d8_codes_are_the_controls_of_meerk40t(code, control):
    """MeerK40t (rdjob.py:131-134): D8 01 stop, D8 02 pause, D8 03 resume."""
    protocol = RuidaProtocol(BRM)
    _send(protocol, bytes([0xD8, code]))
    assert protocol.take_controls() == [control]
    assert protocol.take_jobs() == [] and protocol.take_controls() == []


def test_controls_do_not_enter_the_job():
    protocol = RuidaProtocol(BRM)
    plain = encode_commands(build_job(square_50mm()))
    from simbrm.protocols.ruida.parser import split_commands

    cut = sum(len(c) for c in split_commands(plain)[:5])  # between two commands
    _send(protocol, plain[:cut] + b"\xd8\x02" + plain[cut:])
    job = protocol.take_jobs()[0]
    assert job.plain == plain and protocol.take_controls() == ["pause"]


def _running() -> Machine:
    from simbrm.core.job import StartFrom
    from simbrm.inputs.ruida_file import load_rd

    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    while machine.state is not MachineState.READY:
        machine.tick(0.5)
    job = load_rd(Path(__file__).parent / "fixtures" / "synthetic" / "square_50mm.rd").job
    job.start_from = StartFrom.ABSOLUTE
    machine.load_job(job)
    machine.press_focus()
    machine.press_enter()
    machine.start_from_lightburn()
    machine.tick(0.5)
    return machine


def test_pause_resume_stop_on_a_running_cut():
    machine = _running()
    machine.pause_from_lightburn()
    assert machine.state is MachineState.PAUSED and not machine.laser_on
    machine.resume_from_lightburn()
    assert machine.state is MachineState.RUNNING
    machine.stop_from_lightburn()
    assert machine.state is MachineState.READY and machine.activity is None
    names = [a.name for a in machine.actions]
    assert {"pause_from_lightburn", "resume_from_lightburn", "stop_from_lightburn"} <= set(names)
    assert "start" not in names and "stop" not in names  # logged apart (missions)


def test_controls_are_refused_when_nothing_runs():
    machine = _running()
    machine.stop_from_lightburn()
    for action in (machine.pause_from_lightburn, machine.resume_from_lightburn,
                   machine.stop_from_lightburn):  # fmt: skip
        with pytest.raises(TransitionError, match="LightBurn"):
            action()


def test_window_shows_a_refused_control(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    message = window.receive_controls(["pause"])
    assert message.startswith("« Suspendre » de LightBurn refusé")
    assert message in window.statusBar().currentMessage()
    window.close()


@needs_brm_projects
def test_exam_keeps_missions_1_to_6():
    """Missions 7 and 8 are not in the exam (provisional)."""
    from simbrm.missions.mission import machine_missions

    missions = machine_missions("brm_pro_1300")
    assert [m.id for m in missions if not m.in_exam] == ["tower_bridge", "brm_15_years"]


def test_window_exam_runs_six_missions(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    panel = window.missions
    panel.start_exam()
    assert "Examen, mission 1 / 6" in panel.instructions.text()
    window.close()
