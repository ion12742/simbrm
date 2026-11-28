"""Tests of the virtual Ruida controller: logic alone, then a real local UDP client."""

import socket
import time

import pytest

from helpers import BRM, FIXTURES
from simbrm.inputs.ruida_udp import (
    ACK,
    NAK,
    RuidaProtocol,
    RuidaUdpServer,
)
from simbrm.protocols.ruida.codec import decode_u35
from simbrm.protocols.ruida.parser import split_commands
from simbrm.protocols.ruida.scramble import (
    DEFAULT_MAGIC,
    add_checksum,
    scramble,
    unscramble,
    unscramble_byte,
)


def _packets(rd_bytes: bytes, magic: int = DEFAULT_MAGIC, size: int = 1000) -> list[bytes]:
    """Split a .rd file into UDP packets like LightBurn/MeerK40t: about ``size`` bytes,
    cut between two commands, each packet preceded by its checksum."""
    plain = unscramble(rd_bytes, magic)
    packets, current = [], b""
    for command in split_commands(plain):
        if current and len(current) + len(command) > size:
            packets.append(add_checksum(scramble(current, magic)))
            current = b""
        current += command
    if current:
        packets.append(add_checksum(scramble(current, magic)))
    return packets


# --- Logic alone -------------------------------------------------------------------------------


def test_whole_file_in_packets_gives_one_job():
    rd = (FIXTURES / "circle_30mm.rd").read_bytes()
    protocol = RuidaProtocol(BRM)
    packets = _packets(rd, size=200)
    assert len(packets) >= 3  # the file does arrive in several pieces
    for packet in packets[:-1]:
        assert protocol.handle_data(packet) == [protocol_ack(protocol)]
        assert protocol.take_jobs() == []
    protocol.handle_data(packets[-1])
    (received,) = protocol.take_jobs()
    assert received.job.layer(1).speed == pytest.approx(20)
    assert received.plain == unscramble(rd, DEFAULT_MAGIC)


def protocol_ack(protocol):
    return bytes([scramble(bytes([ACK]), protocol.magic)[0]])


def test_ack_is_scrambled():
    protocol = RuidaProtocol(BRM)
    (reply,) = protocol.handle_data(add_checksum(scramble(b"\xd8\x00", DEFAULT_MAGIC)))
    assert unscramble_byte(reply[0], DEFAULT_MAGIC) == ACK


def test_wrong_checksum_gives_nak_and_is_not_kept():
    protocol = RuidaProtocol(BRM)
    packet = bytearray(add_checksum(scramble(b"\xd8\x00\xd7", DEFAULT_MAGIC)))
    packet[0] ^= 0xFF
    (reply,) = protocol.handle_data(bytes(packet))
    assert unscramble_byte(reply[0], DEFAULT_MAGIC) == NAK
    assert protocol.take_jobs() == []
    assert "somme de contrôle fausse" in protocol.warnings[0]


def test_too_short_packet_is_ignored():
    assert RuidaProtocol(BRM).handle_data(b"\x01") == []


@pytest.mark.parametrize("magic", [0x88, 0x11, 0x38])
def test_magic_is_detected_from_the_probe(magic):
    """"DA 00 05 7E" scrambled with the machine key: the key is recognised."""
    protocol = RuidaProtocol(BRM)
    probe = add_checksum(scramble(bytes([0xDA, 0x00, 0x05, 0x7E]), magic))
    ack, answer = protocol.handle_data(probe)
    assert protocol.magic == magic
    assert unscramble_byte(ack[0], magic) == ACK
    plain = unscramble(answer, magic)
    assert plain[:4] == bytes([0xDA, 0x01, 0x05, 0x7E])
    assert decode_u35(plain[4:]) == 0x65006500


def test_memory_reads_give_bed_size_and_head_position():
    protocol = RuidaProtocol(BRM, head=lambda: (12.5, 40.0))

    def read(high, low):
        _, answer = protocol.handle_data(
            add_checksum(scramble(bytes([0xDA, 0x00, high, low]), DEFAULT_MAGIC))
        )
        return decode_u35(unscramble(answer, DEFAULT_MAGIC)[4:])

    assert read(0x00, 0x26) == 1_300_000  # bed X in µm
    assert read(0x00, 0x36) == 900_000
    assert read(0x04, 0x21) == 12_500  # head X in µm
    assert read(0x04, 0x31) == 40_000
    assert read(0x01, 0x01) == 0  # unknown address


def test_two_jobs_in_a_row():
    protocol = RuidaProtocol(BRM)
    for name in ("square_50mm.rd", "text_brm.rd"):
        for packet in _packets((FIXTURES / name).read_bytes()):
            protocol.handle_data(packet)
    jobs = protocol.take_jobs()
    assert [len(j.job.layers) for j in jobs] == [1, 1]
    assert jobs[0].job.layers[0].index == 0
    assert jobs[1].job.layers[0].index == 2


def test_jog_port_answers_in_plain():
    assert RuidaProtocol.handle_jog(b"\xa5\x50\x02") == [bytes([ACK])]
    assert RuidaProtocol.handle_jog(b"") == []


def test_other_address_than_localhost_is_refused(app):
    with pytest.raises(ValueError, match="127.0.0.1"):
        RuidaUdpServer(RuidaProtocol(BRM), host="0.0.0.0")


# --- Real UDP client on 127.0.0.1 ----------------------------------------------------------------


def _wait(app, condition, timeout=5.0):
    end = time.monotonic() + timeout
    while not condition():
        app.processEvents()
        if time.monotonic() > end:
            raise TimeoutError("rien reçu à temps")
        time.sleep(0.001)


def test_python_client_sends_a_sample_job(app):
    """A Python client sends a synthetic sample like LightBurn: one ACK per packet, then
    the complete job arrives in the ``job_received`` signal."""
    server = RuidaUdpServer(RuidaProtocol(BRM), data_port=0, jog_port=0)
    assert server.start() == ""
    assert server.listening
    received = []
    server.job_received.connect(received.append)
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.bind(("127.0.0.1", 0))
    client.setblocking(False)
    replies = []

    def reply_arrived():
        try:
            replies.append(client.recv(2048))
        except BlockingIOError:
            return False
        return True

    try:
        rd = (FIXTURES / "square_50mm.rd").read_bytes()
        for packet in _packets(rd, size=40):
            client.sendto(packet, ("127.0.0.1", server.data_port))
            _wait(app, reply_arrived)  # LightBurn waits for the ACK before the next packet
            assert unscramble_byte(replies[-1][0], DEFAULT_MAGIC) == ACK
        _wait(app, lambda: bool(received))
    finally:
        client.close()
        server.stop()
    (job,) = received
    assert job.job.bounds() == (100.0, 100.0, 150.0, 150.0)
    assert not server.listening


def test_busy_port_gives_a_message(app):
    first = RuidaUdpServer(RuidaProtocol(BRM), data_port=0, jog_port=0)
    assert first.start() == ""
    second = RuidaUdpServer(RuidaProtocol(BRM), data_port=first.data_port, jog_port=0)
    try:
        message = second.start()
        assert "déjà utilisé" in message  # the exact cause
        assert not second.listening
    finally:
        first.stop()


# --- Window -------------------------------------------------------------------------------------


def test_window_receives_a_job_from_the_link(app):
    """Complete file received → Job → shown in the interface."""
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM)
    assert window.start_link(data_port=0, jog_port=0) == ""
    port = window.link.data_port
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.bind(("127.0.0.1", 0))
    try:
        for packet in _packets((FIXTURES / "text_brm.rd").read_bytes()):
            client.sendto(packet, ("127.0.0.1", port))
        _wait(app, lambda: window.machine.job is not None)
    finally:
        client.close()
    assert window.machine.job.layers[0].index == 2
    assert "envoi de LightBurn" in window.windowTitle()
    assert len(window.bed.job_items) > 0
    window.close()  # releases the ports
    assert window.link is None


def test_link_menu_on_off(app):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM)
    window.link_ports = (0, 0)  # free ports chosen by the system, not 50200
    action = window.actions_by_name["link"]
    action.setChecked(True)
    assert window.link is not None and window.link.listening
    assert "à l'écoute sur 127.0.0.1" in window.statusBar().currentMessage()
    action.setChecked(False)
    assert window.link is None


def test_busy_port_unchecks_the_menu(app):
    from simbrm.ui.main_window import MainWindow

    blocker = RuidaUdpServer(RuidaProtocol(BRM), data_port=0, jog_port=0)
    assert blocker.start() == ""
    try:
        window = MainWindow(BRM)
        window.link_ports = (blocker.data_port, 0)  # port already taken
        action = window.actions_by_name["link"]
        action.setChecked(True)
        assert not action.isChecked()  # port taken: unchecked
        assert "Liaison LightBurn impossible : le port" in window.statusBar().currentMessage()
        assert window.link is None
    finally:
        blocker.stop()


# --- Real-time commands, answers, resent packets, recording --------------------------------------


def _send(protocol, plain, magic=DEFAULT_MAGIC):
    return protocol.handle_data(add_checksum(scramble(plain, magic)))


def test_realtime_commands_stay_out_of_the_job():
    """CE, DA 54, D8 01, D9…, A5… sent before the file do not pollute the job."""
    protocol = RuidaProtocol(BRM)
    noise = bytes([0xCE, 0xDA, 0x54, 0xD8, 0x01, 0xD9, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00,
                   0x00, 0xA5, 0x50, 0x02])
    _send(protocol, noise)
    plain = unscramble((FIXTURES / "square_50mm.rd").read_bytes(), DEFAULT_MAGIC)
    _send(protocol, plain)
    (received,) = protocol.take_jobs()
    assert received.plain == plain
    assert not [w for w in received.warnings if "ignorée" in w]


def test_every_memory_read_of_a_packet_gets_an_answer():
    protocol = RuidaProtocol(BRM)
    replies = _send(protocol, bytes([0xDA, 0x00, 0x00, 0x26, 0xDA, 0x00, 0x00, 0x36]))
    assert len(replies) == 3  # ACK + two answers
    values = [decode_u35(unscramble(r, DEFAULT_MAGIC)[4:]) for r in replies[1:]]
    assert values == [1_300_000, 900_000]


@pytest.mark.parametrize(("code", "prefix"), [(0x05, b"\xda\x05"), (0x54, b"\xda\x05"),
                                              (0x30, b"\xda\x30"), (0x31, b"\xda\x31")])
def test_other_reads_get_twenty_zeros(code, prefix):
    """Like the MeerK40t emulator (emulator.py:705-726): the client expects an answer."""
    _, reply = _send(RuidaProtocol(BRM), bytes([0xDA, code, 0x00, 0x00]))
    assert unscramble(reply, DEFAULT_MAGIC) == prefix + bytes(20)


def test_status_follows_the_machine_state():
    from simbrm.core.machine import MachineState as S
    from simbrm.inputs.ruida_udp import STATUS_BUSY, STATUS_IDLE, STATUS_PAUSED

    state = [S.READY]
    protocol = RuidaProtocol(BRM, state=lambda: state[0])

    def status():
        _, reply = _send(protocol, bytes([0xDA, 0x00, 0x04, 0x00]))
        return decode_u35(unscramble(reply, DEFAULT_MAGIC)[4:])

    assert status() == STATUS_IDLE == 22
    state[0] = S.RUNNING
    assert status() == STATUS_BUSY == 21
    state[0] = S.PAUSED
    assert status() == STATUS_PAUSED == 23
    state[0] = S.JOGGING  # moving with the arrow keys: busy
    assert status() == STATUS_BUSY


def test_file_name_is_kept_and_not_in_the_job():
    protocol = RuidaProtocol(BRM)
    _send(protocol, b"\xe7\x01carre\x00")
    plain = unscramble((FIXTURES / "square_50mm.rd").read_bytes(), DEFAULT_MAGIC)
    _send(protocol, plain)
    (received,) = protocol.take_jobs()
    assert received.name == "carre"
    assert received.job.name == "carre"
    assert received.plain == plain


def test_same_packet_twice_is_reported():
    protocol = RuidaProtocol(BRM)
    packet = add_checksum(scramble(bytes([0x88, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]), DEFAULT_MAGIC))
    protocol.handle_data(packet)
    protocol.handle_data(packet)
    assert "renvoyé deux fois" in protocol.new_warnings()[0]


def test_warnings_are_bounded():
    from simbrm.inputs.ruida_udp import MAX_WARNINGS

    protocol = RuidaProtocol(BRM)
    for _ in range(MAX_WARNINGS * 3):
        protocol.handle_data(b"\x00\x00\x01")  # wrong checksum
    assert len(protocol.warnings) == MAX_WARNINGS
    assert len(protocol.new_warnings()) == MAX_WARNINGS
    assert protocol.new_warnings() == []


def test_server_always_binds_localhost_and_starts_once(app):
    server = RuidaUdpServer(RuidaProtocol(BRM), data_port=0, jog_port=0)
    server.host = "127.0.0.2"  # no effect: start() always binds 127.0.0.1
    assert server.start() == ""
    try:
        assert server.data_socket.localAddress().toString() == "127.0.0.1"
        assert server.jog_socket.localAddress().toString() == "127.0.0.1"
        port = server.data_port
        assert server.start() == ""  # already listening: nothing changes
        assert server.data_port == port
    finally:
        server.stop()


def test_memory_read_and_jog_on_real_sockets(app, tmp_path):
    """On real sockets: ACK then memory answer (50200), plain ACK (50207); every packet
    is written to the capture file."""
    capture = tmp_path / "capture.txt"
    server = RuidaUdpServer(RuidaProtocol(BRM), data_port=0, jog_port=0, record_to=capture)
    assert server.start() == ""
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.bind(("127.0.0.1", 0))
    client.setblocking(False)
    got = []

    def arrived():
        try:
            got.append(client.recv(2048))
        except BlockingIOError:
            return False
        return True

    try:
        probe = add_checksum(scramble(bytes([0xDA, 0x00, 0x05, 0x7E]), DEFAULT_MAGIC))
        client.sendto(probe, ("127.0.0.1", server.data_port))
        _wait(app, arrived)
        _wait(app, arrived)
        client.sendto(b"\xa5\x50\x02", ("127.0.0.1", server.jog_port))
        _wait(app, arrived)
    finally:
        client.close()
        server.stop()
    assert unscramble_byte(got[0][0], DEFAULT_MAGIC) == ACK
    assert unscramble(got[1], DEFAULT_MAGIC)[:4] == bytes([0xDA, 0x01, 0x05, 0x7E])
    assert got[2] == bytes([ACK])
    lines = capture.read_text(encoding="ascii").splitlines()
    assert [line.split()[1] for line in lines] == ["recu", "envoye", "envoye", "recu", "envoye"]
    assert lines[0].split()[3] == probe.hex()


def test_wrong_checksum_shows_a_notice(app):
    server = RuidaUdpServer(RuidaProtocol(BRM), data_port=0, jog_port=0)
    assert server.start() == ""
    notices = []
    server.notice.connect(notices.append)
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        client.sendto(b"\x00\x00\x01", ("127.0.0.1", server.data_port))
        _wait(app, lambda: bool(notices))
    finally:
        client.close()
        server.stop()
    assert "somme de contrôle fausse" in notices[0]


def test_job_received_during_a_cut_is_refused_loudly(app):
    from simbrm.core.panel import load_panel
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM, load_panel("brm_pro_1300"))
    window.open_file(FIXTURES / "square_50mm.rd")
    for key in ("reset", "enter", "start_pause"):
        window.panel.press(key)
    protocol = RuidaProtocol(BRM)
    for packet in _packets((FIXTURES / "text_brm.rd").read_bytes()):
        protocol.handle_data(packet)
    (received,) = protocol.take_jobs()
    message = window.receive_job(received)
    assert message.startswith("travail reçu de LightBurn refusé")
    assert window.statusBar().currentMessage() == message
    assert window.machine.job.layers[0].index == 0  # the square stays


def test_record_menu_writes_into_the_captures_folder(app, tmp_path):
    from simbrm.ui.main_window import MainWindow

    window = MainWindow(BRM)
    window.captures_dir = tmp_path / "real"
    window.link_ports = (0, 0)
    window.actions_by_name["record"].setChecked(True)
    window.actions_by_name["link"].setChecked(True)
    try:
        assert window.link.record_to == window.record_to
        assert window.record_to.parent == tmp_path / "real"
        assert window.record_to.name.startswith("capture_")
    finally:
        window.close()
