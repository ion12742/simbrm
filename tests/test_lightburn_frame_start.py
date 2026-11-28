"""Tests of free memory, « Cadrer » (Frame) and « Démarrer » (Start) sent by LightBurn.

The replayed Frame is the one of the real capture of 11/11/2026 (tests/fixtures/real):
settings at zero, then six "D9 10" moves.
"""

from pathlib import Path

import pytest

from helpers import BRM, needs_real_files
from simbrm.core.machine import FRAME_DONE, MachineState
from simbrm.inputs.ruida_udp import (
    ADDR_FLASH_FREE,
    FLASH_BYTES,
    RuidaProtocol,
)
from simbrm.protocols.ruida.codec import decode_u35, encode_s32
from simbrm.protocols.ruida.encoder import build_job, encode_commands
from simbrm.protocols.ruida.samples import square_50mm
from simbrm.protocols.ruida.scramble import (
    DEFAULT_MAGIC,
    add_checksum,
    scramble,
    unscramble,
)

CAPTURE = Path(__file__).parent / "fixtures" / "real" / "capture_lightburn_20261111.txt"
# The real capture is optional (not in every copy): its tests are skipped when it is absent.
needs_capture = needs_real_files(CAPTURE)


def _send(protocol, plain, magic=DEFAULT_MAGIC):
    return protocol.handle_data(add_checksum(scramble(plain, magic)))


def _read(protocol, address):
    high, low = address >> 7, address & 0x7F
    reply = _send(protocol, bytes([0xDA, 0x00, high, low]))[1]
    plain = unscramble(reply, protocol.magic)
    assert plain[:4] == bytes([0xDA, 0x01, high, low])
    return decode_u35(plain[4:9])


def _replay():
    protocol = RuidaProtocol(BRM)
    jobs = []
    for line in CAPTURE.read_text(encoding="ascii").splitlines():
        _, direction, _, hexa = line.split()
        if direction == "recu":
            protocol.handle_data(bytes.fromhex(hexa))
            jobs += protocol.take_jobs()
    return protocol, jobs


def _square_plain() -> bytes:
    return encode_commands(build_job(square_50mm()))


# --- Memory -----------------------------------------------------------------------------------


def test_free_memory_is_no_longer_zero():
    """LightBurn reads address 0x0207 before each send: "0,0 Ko libres" came from the 0."""
    assert _read(RuidaProtocol(BRM), ADDR_FLASH_FREE) == FLASH_BYTES
    assert _read(RuidaProtocol(BRM), 0x0206) == FLASH_BYTES


def test_document_count_comes_from_the_machine_memory():
    assert _read(RuidaProtocol(BRM, documents=lambda: 3), 0x0205) == 3
    assert _read(RuidaProtocol(BRM), 0x0205) == 0


# --- Send / Start -----------------------------------------------------------------------------


@needs_capture
def test_lightburn_send_is_a_file_transfer_not_a_start():
    """The four « Envoyer » (Send) of the capture start with E8 02: stored, not started."""
    _, jobs = _replay()
    assert len(jobs) == 4 and not any(job.start for job in jobs)


def test_job_without_file_transfer_is_started():
    protocol = RuidaProtocol(BRM)
    _send(protocol, _square_plain())
    assert protocol.take_jobs()[0].start


def test_file_transfer_flag_lasts_one_job():
    protocol = RuidaProtocol(BRM)
    _send(protocol, b"\xe8\x02" + b"\xe7\x01NOM\x00" + _square_plain())
    _send(protocol, _square_plain())
    first, second = protocol.take_jobs()
    assert (first.name, first.start) == ("NOM", False)
    assert (second.name, second.start) == ("", True)


# --- Frame ------------------------------------------------------------------------------------


@needs_capture
def test_frame_of_the_capture_gives_six_moves():
    """Capture: to the first corner at speed 0, four corners at 100 mm/s, back to (0, 0)."""
    protocol, _ = _replay()
    moves = protocol.take_moves()
    assert len(moves) == 6
    assert moves[0] == pytest.approx((571.837, 392.114, 0.0))
    assert [speed for *_, speed in moves] == [0.0, 100.0, 100.0, 100.0, 100.0, 0.0]
    assert moves[-1] == (0.0, 0.0, 0.0)
    # The corners are those of the "BRM 15 years" drawing (bounds 571.84-733.84 × 392.11-536.11).
    xs = sorted({round(x, 2) for x, *_ in moves[:-1]})
    ys = sorted({round(y, 2) for _, y, _ in moves[:-1]})
    assert (xs, ys) == ([571.84, 733.84], [392.11, 536.11])
    assert not protocol.warnings or all("déplacement" not in w for w in protocol.warnings)


@needs_capture
def test_move_settings_do_not_leak_into_the_next_job():
    """The C9 02 / C6 of the Frame must not stay at the start of the next file."""
    protocol, _ = _replay()
    protocol.take_moves()
    _send(protocol, _square_plain(), protocol.magic)
    job = protocol.take_jobs()[0]
    assert job.plain == _square_plain() and job.warnings == []


def test_settings_followed_by_a_file_stay_in_the_file():
    """A C9 02 at the very start of a file (with no D9 after it) stays in the file."""
    protocol = RuidaProtocol(BRM)
    speed = b"\xc9\x02" + bytes([0, 0, 1, 0x1C, 0x20])
    _send(protocol, speed)
    _send(protocol, _square_plain())
    assert protocol.take_jobs()[0].plain == speed + _square_plain()


def test_other_d9_moves_are_reported():
    protocol = RuidaProtocol(BRM)
    _send(protocol, bytes([0xD9, 0x00, 0x02]) + encode_s32(1000))
    assert protocol.take_moves() == []
    assert any("déplacement non simulé" in w for w in protocol.warnings)


def _homed_machine():
    from simbrm.core.machine import Machine

    machine = Machine(BRM)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    while machine.state is not MachineState.READY:
        machine.tick(0.5)
    return machine


def test_machine_frame_from_lightburn_before_homing_is_refused():
    from simbrm.core.machine import Machine, TransitionError

    machine = Machine(BRM)
    machine.power_on()
    with pytest.raises(TransitionError, match="Cadrer \\(LightBurn\\).*référence non faite"):
        machine.frame_from_lightburn([(10.0, 10.0, 100.0)])
    assert not machine.actions[-1].ok


def test_machine_frame_from_lightburn_moves_the_head_without_frame_done():
    machine = _homed_machine()
    moves = [(100.0, 100.0, 0.0), (200.0, 100.0, 100.0), (200.0, 150.0, 100.0)]
    machine.frame_from_lightburn(moves)
    assert machine.state is MachineState.FRAMING and not machine.laser_on
    while machine.state is MachineState.FRAMING:
        machine.tick(0.5)
    assert machine.head == pytest.approx((200.0, 150.0))
    assert machine.state is MachineState.READY
    assert FRAME_DONE not in [action.name for action in machine.actions]


def test_machine_frame_from_lightburn_outside_the_bed_is_an_alarm():
    machine = _homed_machine()
    machine.frame_from_lightburn([(5000.0, 10.0, 100.0)])
    assert machine.state is MachineState.ALARM


# --- Window -------------------------------------------------------------------------------------


def _window():
    from simbrm.__main__ import build_window

    return build_window(None)


def test_window_explains_a_refused_frame(app):
    window = _window()
    window.receive_moves([(10.0, 10.0, 100.0)])
    message = window.frame_from_lightburn()
    assert "« Cadrer » de LightBurn refusé" in message and "référence non faite" in message
    assert message in window.statusBar().currentMessage()
    window.close()


def test_window_gathers_moves_then_frames(app):
    window = _window()
    for key in ("reset", "enter"):  # power-on and homing on the panel
        window.panel.press(key)
    while window.machine.state is not MachineState.READY:
        window.clock.advance(0.5)
    window.receive_moves([(100.0, 100.0, 0.0)])
    window.receive_moves([(150.0, 100.0, 100.0)])
    assert window.frame_from_lightburn() == ""
    assert window.machine.state is MachineState.FRAMING
    assert window.frame_from_lightburn() == ""  # nothing left waiting
    window.close()


def test_window_starts_a_job_sent_with_start(app):
    from simbrm.inputs.ruida_job import job_from_ruida
    from simbrm.inputs.ruida_udp import ReceivedJob
    from simbrm.protocols.ruida.parser import parse_plain

    window = _window()
    job = job_from_ruida(parse_plain(_square_plain()).commands)
    message = window.receive_job(ReceivedJob(job, start=True))
    assert "« Démarrer » de LightBurn : travail chargé, mais refusé" in message
    assert window.machine.job is job  # loaded anyway
    window.close()


# --- Edge cases -------------------------------------------------------------------------------


def test_cancelled_send_is_forgotten_at_the_next_memory_read():
    """E8 02 + name without a file (cancelled send), then a memory read and « Démarrer »."""
    protocol = RuidaProtocol(BRM)
    _send(protocol, b"\xe8\x02" + b"\xe7\x01ABC\x00")
    _read(protocol, ADDR_FLASH_FREE)
    _send(protocol, _square_plain())
    job = protocol.take_jobs()[0]
    assert (job.name, job.start) == ("", True)


def _ready_window():
    window = _window()
    for key in ("reset", "enter"):
        window.panel.press(key)
    while window.machine.state is not MachineState.READY:
        window.clock.advance(0.5)
    return window


def test_start_from_lightburn_runs_and_is_logged_apart(app):
    from simbrm.inputs.ruida_job import job_from_ruida
    from simbrm.inputs.ruida_udp import ReceivedJob
    from simbrm.protocols.ruida.parser import parse_plain

    window = _ready_window()
    job = job_from_ruida(parse_plain(_square_plain()).commands)
    assert window.receive_job(ReceivedJob(job, start=True)) == ""
    assert window.machine.state is MachineState.RUNNING
    names = [action.name for action in window.machine.actions]
    assert "start_from_lightburn" in names and "start" not in names
    window.machine.stop()
    window.close()


def test_frame_from_lightburn_is_logged_briefly_and_keeps_the_offset(app):
    window = _ready_window()
    window.receive_moves([(100.0, 100.0, 0.0), (150.0, 100.0, 100.0)])
    window.frame_from_lightburn()
    action = window.machine.actions[-1]
    assert action.name == "frame_from_lightburn" and action.args == ("2 déplacement(s)",)
    window.close()


def test_frame_from_lightburn_out_of_area_says_alarm(app):
    window = _ready_window()
    window.receive_moves([(5000.0, 10.0, 100.0)])
    message = window.frame_from_lightburn()
    assert message.startswith("« Cadrer » de LightBurn : alarme")
    assert window.machine.state is MachineState.ALARM
    window.close()


def test_refused_frame_from_lightburn_is_logged_briefly():
    from simbrm.core.machine import Machine, TransitionError

    machine = Machine(BRM)
    machine.power_on()
    with pytest.raises(TransitionError):
        machine.frame_from_lightburn([(10.0, 10.0, 100.0)] * 50)
    assert machine.actions[-1].args == ("50 élément(s)",)
