"""Virtual Ruida controller: receives the jobs sent by LightBurn over the network (UDP).

**Security-sensitive** (opens network ports): the server listens **only on 127.0.0.1**, the
address of the computer itself; no other machine on the network can talk to it. Any other
address is rejected.

Rewritten from MeerK40t (MIT license, Copyright (c) 2021 meerk40t), commit d511944,
files meerk40t/ruida/emulator.py and udp_connection.py; study: docs/RUIDA_PROTOCOL.md.

How it works:

- port 50200 (data): each packet = checksum (2 bytes, most significant first) + scrambled
  bytes (udp_connection.py:145-147). Correct checksum → ACK (0xCC), wrong checksum → NAK
  (0xCF), scrambled and sent back to the source address and port
  (emulator.py:85-88, 110-123);
- a 4-byte packet equal to scrambled ``DA 00 05 7E`` makes the key known; the key changes
  before the acknowledgement is sent (emulator.py:115-121);
- the packet is split into commands (emulator.py:153-163). "Real-time" commands are not
  part of the file (``_process_realtime``, emulator.py:185-819): acknowledgements
  CC/CD/CE, keys A5, D8 except 00 (start) and 10-12 (origins), D9 moves, DA except
  ``DA 01`` (memory write, kept in the file), E5 alone and E5 00/02/03/04,
  file name E7 01 (kept as the job name), E8 files;
- replies, sent after the ACK, scrambled and without checksum: ``DA 00`` (memory read) →
  ``DA 01 <address> <value>`` (emulator.py:666-685); ``DA 05``/``DA 54`` → ``DA 05`` +
  20 zeros; ``DA 30``/``DA 31`` → same code + 20 zeros; ``E5 00`` → ``E5 00`` + 20 zeros
  (emulator.py:705-740, replies marked "not verified" by MeerK40t);
- the other commands are joined end to end up to the end-of-file command ``D7``; the
  complete job becomes a ``Job``;
- port 50207 ("jog"): plain acknowledgement (emulator.py:132-141), content not simulated.

Real captures (LightBurn 2.2.01, BRM profile, 11/11/2026, tests/fixtures/real):

- free memory (address 0x0207): LightBurn reads it before each send; at 0, it shows
  "Mémoire du contrôleur faible : 0,0 Ko libres" (controller memory low: 0.0 KB free).
  The controller now answers a plausible value (``FLASH_BYTES``); number of files
  (0x0205): those in the memory;
- LightBurn "Send": ``E8 02`` (file transfer, emulator.py:796-798) then ``E7 01`` (name)
  then the file; the job is stored and loaded, not started.
  "Start": the file alone, without ``E8 02`` or name (capture of 11/11/2026, 13:53); the
  job is loaded then started (Start). An "E8 02" without a file (cancelled send) is
  forgotten at the next memory read (LightBurn reads the memory before each send);
- "Pause", resume and "Stop": ``D8 02`` (pause), ``D8 03`` (resume) and ``D8 01`` (stop),
  real-time commands based on MeerK40t (rdjob.py:131-134, emulator.py:365-385). On the
  13:53 capture, LightBurn sent nothing for these three buttons, probably because the
  machine answered "idle" (address 0x0200 = 22), the start having been refused (homing not
  done). Codes to be confirmed on a capture with the machine running;
- LightBurn "Frame": read of the head position, settings at zero (``C9 02`` speed,
  ``C6 01/02/21/22`` powers), then absolute moves ``D9 10`` (real time,
  emulator.py:581-649); these settings are not put in the next file. The last move goes
  to (0, 0), the head position read (unknown head); MeerK40t treats "D9 10" to (0, 0) as a
  return to the reference (emulator.py:640-645): here, assumed, it is a plain move.

Assumed, to be confirmed: a packet received twice in a row is a resend (reported, but
kept, for lack of a better choice).

The logic (``RuidaProtocol``) is separate from the network (``RuidaUdpServer``) so it can
be tested without a socket. ``RuidaUdpServer`` can also record each raw packet in a text
file: these are the captures.
"""

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QAbstractSocket, QHostAddress, QUdpSocket

from simbrm.core.job import Job
from simbrm.core.machine import ADVANCING_STATES, MachineState
from simbrm.core.profile import MachineProfile
from simbrm.inputs.ruida_file import MAX_JOB_BYTES, MAX_JOB_TEXT
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.codec import decode_s32, decode_s35, encode_u35
from simbrm.protocols.ruida.parser import parse_plain, split_commands
from simbrm.protocols.ruida.scramble import (
    DEFAULT_MAGIC,
    scramble,
    scramble_byte,
    split_checksum,
    unscramble,
)
from simbrm.texts import tr

# Controller ports (docs/RUIDA_PROTOCOL.md §1).
DATA_PORT = 50200
JOG_PORT = 50207
LOCALHOST = "127.0.0.1"

ACK, NAK = 0xCC, 0xCF
END_OF_FILE = b"\xd7"
# Packet used to recognise the key: "DA 00 05 7E" in plain form (read of address 0x02FE).
_MAGIC_PROBE = bytes([0xDA, 0x00, 0x05, 0x7E])
# Number of warnings kept in memory (the most recent ones).
MAX_WARNINGS = 100
# Datagrams handled per call: beyond that, Qt calls again (the interface stays responsive).
MAX_DATAGRAMS_PER_CALL = 1000

# Memory addresses (on 2 × 7 bits, docs/RUIDA_PROTOCOL.md §2).
ADDR_CARD_ID = 0x02FE
ADDR_STATUS = 0x0200
ADDR_POS_X, ADDR_POS_Y = 0x0221, 0x0231  # "04 21", "04 31" in 7 bits
ADDR_BED_X, ADDR_BED_Y = 0x0026, 0x0036
# Card value of the MeerK40t emulator ("RDC6442G", emulator.py:1467). With it, LightBurn
# 2.2.01 shows "RDC6445G found" (capture of 11/11/2026). The BRM value is still to be read.
CARD_ID = 0x65006500
# Controller memory (bytes, assumed): number of files (0x0205), total size (0x0206) and
# free space (0x0207), based on MeerK40t emulator.py:1377-1397, which caps these sizes at
# 100 000 000; the real memory of the RDC6445G is not known. Always free: the simulator
# does not count the space taken by the files.
ADDR_DOC_COUNT, ADDR_FLASH_TOTAL, ADDR_FLASH_FREE = 0x0205, 0x0206, 0x0207
FLASH_BYTES = 100_000_000
# Machine state (address 0x0200): 22 idle, 21 running, 23 paused
# (emulator.py:1361-1370).
STATUS_IDLE, STATUS_BUSY, STATUS_PAUSED = 22, 21, 23

# Absolute move in X and Y, real time ("D9 10", or "D9 60"; emulator.py:633-649):
# header, one option byte, x (5 bytes), y (5 bytes).
_MOVE_XY = {0x10, 0x60}
_MOVE_XY_SIZE = 13
# Settings sent just before D9 moves, outside any file (capture of 11/11/2026, "Frame"):
# speed C9 02 and powers C6 01/02/21/22.
_MOVE_SETTINGS = (b"\xc9\x02", b"\xc6\x01", b"\xc6\x02", b"\xc6\x21", b"\xc6\x22")

# Real-time run commands (MeerK40t rdjob.py:131-134): code → action.
_CONTROLS = {0x01: "stop", 0x02: "pause", 0x03: "resume"}

# D8 commands that are part of the file: job start (00) and origins (10-12).
_D8_IN_FILE = {0x00, 0x10, 0x11, 0x12}
# "20 zeros" replies of MeerK40t (emulator.py:705-740).
_ZERO_REPLIES = {
    (0xDA, 0x05): b"\xda\x05",
    (0xDA, 0x54): b"\xda\x05",
    (0xDA, 0x30): b"\xda\x30",
    (0xDA, 0x31): b"\xda\x31",
    (0xE5, 0x00): b"\xe5\x00",
}


def _address(high: int, low: int) -> int:
    """Memory address: two 7-bit bytes, most significant first."""
    return (high << 7) | low


def is_realtime(command: bytes) -> bool:
    """True if the command is not part of the job file (emulator.py:185-819)."""
    first = command[0]
    second = command[1] if len(command) > 1 else None
    if first in (0xCC, 0xCD, 0xCE, 0xA5, 0xD9, 0xE8):
        return True
    if first == 0xD8:
        return second not in _D8_IN_FILE
    if first == 0xDA:
        return second != 0x01  # DA 01 = memory write, kept in the file
    if first == 0xE5:
        return second in (None, 0x00, 0x02, 0x03, 0x04)
    if first == 0xE7:
        return second == 0x01  # file name
    return False


@cache
def _probes() -> dict[bytes, int]:
    """Scrambled probe packet → key, computed once (rdjob.py:501-505)."""
    return {scramble(_MAGIC_PROBE, magic): magic for magic in range(256)}


@dataclass
class ReceivedJob:
    """A complete received job: the model, the warnings, the plain bytes."""

    job: Job
    warnings: list[str] = field(default_factory=list)
    plain: bytes = b""
    name: str = ""  # name of the sent file (E7 01), if any
    # True if LightBurn sent the job without "E8 02" (file transfer): this is "Start", the
    # job must be started (capture of 11/11/2026, 13:53).
    start: bool = False


# A move received from LightBurn (Frame): x, y in mm, speed in mm/s (None: unknown).
Move = tuple[float, float, float | None]


class RuidaProtocol:
    """Logic of the virtual controller, without network: a packet goes in, replies come out.

    ``head``: head position (mm); ``state``: machine state; both for memory reads.
    """

    def __init__(
        self,
        profile: MachineProfile,
        head: Callable[[], tuple[float, float] | None] = lambda: None,
        state: Callable[[], MachineState | None] = lambda: None,
        documents: Callable[[], int] = lambda: 0,
    ) -> None:
        self.profile = profile
        self.head = head
        self.state = state
        self.documents = documents  # number of files in the machine memory
        self.magic = DEFAULT_MAGIC  # assumed 0x88 until the probe packet
        self._buffer = bytearray()
        self._name = ""
        self._transfer = False  # "E8 02" received: the next file is stored, not started
        self._move_settings = bytearray()  # C9 02 / C6 outside a file, before D9 moves
        self._move_speed: float | None = None
        self.moves: list[Move] = []  # D9 moves received, not yet handed over
        self.controls: list[str] = []  # "stop", "pause", "resume" received
        self._last_payload = b""
        self.jobs: list[ReceivedJob] = []  # complete jobs not yet handed to the interface
        # Reception incidents, the most recent only; ``new_warnings`` hands them over.
        self.warnings: deque[str] = deque(maxlen=MAX_WARNINGS)
        self._unread: list[str] = []

    def _warn(self, text: str) -> None:
        self.warnings.append(text)
        if len(self._unread) < MAX_WARNINGS:
            self._unread.append(text)

    def new_warnings(self) -> list[str]:
        """Warnings raised since the last call (100 at most)."""
        unread, self._unread = self._unread, []
        return unread

    # --- Port 50200 ---------------------------------------------------------------------------

    def handle_data(self, packet: bytes) -> list[bytes]:
        """Handle a packet of port 50200; return the replies to send, in order."""
        parts = split_checksum(packet)
        if parts is None:
            return []  # fewer than 2 bytes: nothing to do (emulator.py:110-111)
        valid, payload = parts
        if not valid:
            self._warn(tr("paquet refusé : somme de contrôle fausse (NAK)"))
            return [bytes([scramble_byte(NAK, self.magic)])]
        if payload in _probes():
            self.magic = _probes()[payload]
        replies = [bytes([scramble_byte(ACK, self.magic)])]
        plain = unscramble(payload, self.magic)
        job_part = bytearray()
        for command in split_commands(plain):
            if is_realtime(command):
                if command[0] == 0xD9:
                    self._move(command)
                    continue
                reply = self._realtime_reply(command)
                if reply is not None:
                    replies.append(scramble(reply, self.magic))
            elif not self._buffer and not job_part and command[:2] in _MOVE_SETTINGS:
                # Outside any file: setting for the D9 moves that follow.
                self._move_settings += command
                if command[:2] == b"\xc9\x02" and len(command) == 7:
                    self._move_speed = decode_s35(command[2:7]) / 1000
            else:
                if not self._buffer and not job_part:
                    self._move_speed = None  # a file starts: D9 speed forgotten
                if self._move_settings:  # it was the start of a file after all
                    job_part += self._move_settings
                    self._move_settings.clear()
                job_part += command
        if job_part:
            if payload == self._last_payload:
                self._warn(tr("paquet identique au précédent : peut-être renvoyé deux fois"))
            self._last_payload = payload
            self._add_to_job(bytes(job_part))
        return replies

    def _move(self, command: bytes) -> None:
        """D9 move from LightBurn: added to the frame being received."""
        self._move_settings.clear()  # settings of the move, not of a file
        if len(command) == _MOVE_XY_SIZE and command[1] in _MOVE_XY:
            x, y = decode_s32(command[3:8]) / 1000, decode_s32(command[8:13]) / 1000
            self.moves.append((x, y, self._move_speed))
        else:
            self._warn(tr("déplacement non simulé : {raw}", raw=command.hex(" ")))

    def take_moves(self) -> list[Move]:
        """Hand over the moves received since the last call."""
        moves, self.moves = self.moves, []
        return moves

    def take_controls(self) -> list[str]:
        """Hand over the received run commands ("stop", "pause", "resume")."""
        controls, self.controls = self.controls, []
        return controls

    def _realtime_reply(self, command: bytes) -> bytes | None:
        """Plain reply to a real-time command, or None if there is none."""
        if command[0] == 0xD8 and len(command) == 2 and command[1] in _CONTROLS:
            self.controls.append(_CONTROLS[command[1]])
            return None
        if command[:2] == b"\xe8\x02":
            self._transfer = True
            return None
        if command[:2] == b"\xe7\x01":
            self._name = command[2:].split(b"\x00")[0].decode("latin-1")
            return None
        if command[:2] == b"\xda\x00" and len(command) >= 4:
            if not self._buffer:  # between two files: an "E8 02" without a file is forgotten
                self._transfer = False
                self._name = ""
            high, low = command[2], command[3]
            value = self._memory_value(_address(high, low))
            return bytes([0xDA, 0x01, high, low]) + encode_u35(max(0, value))
        prefix = _ZERO_REPLIES.get(tuple(command[:2]))
        if prefix is not None:
            return prefix + bytes(20)
        return None

    def _memory_value(self, address: int) -> int:
        head = self.head()
        state = self.state()
        if state in ADVANCING_STATES:
            status = STATUS_BUSY
        elif state is MachineState.PAUSED:
            status = STATUS_PAUSED
        else:
            status = STATUS_IDLE
        values = {
            ADDR_CARD_ID: CARD_ID,
            ADDR_STATUS: status,
            ADDR_BED_X: round(self.profile.area_x * 1000),  # µm
            ADDR_BED_Y: round(self.profile.area_y * 1000),
            ADDR_DOC_COUNT: self.documents(),
            ADDR_FLASH_TOTAL: FLASH_BYTES,
            ADDR_FLASH_FREE: FLASH_BYTES,
        }
        if head is not None:
            values[ADDR_POS_X] = round(head[0] * 1000)
            values[ADDR_POS_Y] = round(head[1] * 1000)
        return values.get(address, 0)  # assumed: 0 for an unknown address

    def _add_to_job(self, commands: bytes) -> None:
        """Add file commands; at the D7 command, the complete job is ready.

        Assumed: D7 is always a command; a plain name containing the byte 0xD7 would be
        split wrongly (docs/RUIDA_PROTOCOL.md §4, to be confirmed).
        """
        for command in split_commands(commands):
            self._buffer += command
            if command == END_OF_FILE:
                self._finish_job(bytes(self._buffer))
                self._buffer.clear()
        if len(self._buffer) > MAX_JOB_BYTES:
            self._buffer.clear()
            self._warn(
                tr("travail trop gros ({limit}) : réception abandonnée", limit=tr(MAX_JOB_TEXT))
            )

    def _finish_job(self, plain: bytes) -> None:
        parsed = parse_plain(plain)
        name = self._name
        start = not self._transfer
        self._name = ""
        self._transfer = False
        job = job_from_ruida(
            parsed.commands, name=name or tr("envoi de LightBurn"), report_unknown=False
        )
        warnings = list(parsed.warnings) + list(job.warnings)
        self.jobs.append(ReceivedJob(job, warnings, plain, name, start))

    def take_jobs(self) -> list[ReceivedJob]:
        """Hand over the complete jobs received since the last call."""
        jobs, self.jobs = self.jobs, []
        return jobs

    # --- Port 50207 ---------------------------------------------------------------------------

    @staticmethod
    def handle_jog(packet: bytes) -> list[bytes]:
        """Jog port: plain acknowledgement; the content is not simulated for now."""
        return [bytes([ACK])] if packet else []


class RuidaUdpServer(QObject):
    """Listen on the Ruida ports on 127.0.0.1 and signal each received job.

    The Qt sockets are served by the interface event loop: no separate thread, the received
    job arrives directly in the window thread.
    ``data_port`` and ``jog_port`` at 0: ports chosen by the system (useful for tests).
    ``record_to``: text file where each raw packet is appended (captures), one line per
    packet: "seconds  direction  port  bytes in hexadecimal".
    """

    job_received = Signal(object)  # ReceivedJob
    moves_received = Signal(object)  # list[Move] (LightBurn Frame)
    controls_received = Signal(object)  # list[str]: stop, pause, resume
    notice = Signal(str)  # reception warning, for the status bar
    port_in_use = False  # true if start() failed because the port is already taken

    def __init__(
        self,
        protocol: RuidaProtocol,
        host: str = LOCALHOST,
        data_port: int = DATA_PORT,
        jog_port: int = JOG_PORT,
        parent: QObject | None = None,
        record_to: Path | None = None,
    ) -> None:
        super().__init__(parent)
        if host != LOCALHOST:
            raise ValueError(
                f"adresse {host} refusée : le contrôleur virtuel n'écoute que sur 127.0.0.1 "
                "(une autre adresse n'est pas prise en charge)"
            )
        self.protocol = protocol
        self.record_to = record_to
        self._requested = {"data": data_port, "jog": jog_port}
        self.data_socket = QUdpSocket(self)
        self.jog_socket = QUdpSocket(self)
        self.data_socket.readyRead.connect(self._read_data)
        self.jog_socket.readyRead.connect(self._read_jog)

    @property
    def listening(self) -> bool:
        return self.data_socket.state() == QUdpSocket.SocketState.BoundState

    @property
    def data_port(self) -> int:
        return self.data_socket.localPort()

    @property
    def jog_port(self) -> int:
        return self.jog_socket.localPort()

    def start(self) -> str:
        """Open both ports; return "" if all is well, otherwise the error message."""
        if self.listening:
            return ""
        self.port_in_use = False
        # Always the local address, whatever happens: no other path to the network.
        address = QHostAddress(QHostAddress.SpecialAddress.LocalHost)
        # Port reserved to this program only: on Windows, Qt would otherwise share it by
        # default, and two open simulators would steal each other's packets silently.
        exclusive = QUdpSocket.BindFlag.DontShareAddress
        for name, sock in (("data", self.data_socket), ("jog", self.jog_socket)):
            if not sock.bind(address, self._requested[name], exclusive):
                error = sock.errorString()
                in_use = sock.error() == QAbstractSocket.SocketError.AddressInUseError
                self.stop()
                self.port_in_use = in_use  # the window chooses its message (not the text)
                if in_use:
                    return tr(
                        "port {port} déjà utilisé : {error}",
                        port=self._requested[name], error=error,
                    )  # fmt: skip
                return tr(
                    "port {port} indisponible : {error}", port=self._requested[name], error=error
                )
        return ""

    def stop(self) -> None:
        """Close the ports."""
        self.data_socket.close()
        self.jog_socket.close()

    def _record(self, direction: str, port: int, data: bytes) -> None:
        if self.record_to is None:
            return
        with self.record_to.open("a", encoding="ascii") as handle:
            handle.write(f"{time.monotonic():.6f} {direction} {port} {data.hex()}\n")

    def _read(self, sock: QUdpSocket, handler: Callable[[bytes], list[bytes]]) -> None:
        port = sock.localPort()
        for _ in range(MAX_DATAGRAMS_PER_CALL):
            if not sock.hasPendingDatagrams():
                return
            datagram = sock.receiveDatagram()
            sender, sender_port = datagram.senderAddress(), datagram.senderPort()
            data = bytes(datagram.data())
            self._record("recu", port, data)
            for reply in handler(data):
                sock.writeDatagram(reply, sender, sender_port)
                self._record("envoye", port, reply)

    def _read_data(self) -> None:
        try:
            self._read(self.data_socket, self.protocol.handle_data)
            if self.data_socket.hasPendingDatagrams():
                # Cap reached: the rest later, after the other events.
                QTimer.singleShot(0, self._read_data)
            # Known limit: jobs, then moves, then run commands, each as a batch; a stop and a
            # new file received in the same burst do not keep their arrival order (rare case).
            for received in self.protocol.take_jobs():
                self.job_received.emit(received)
            moves = self.protocol.take_moves()
            if moves:
                self.moves_received.emit(moves)
            controls = self.protocol.take_controls()
            if controls:
                self.controls_received.emit(controls)
        except Exception as error:  # noqa: BLE001 (a packet must not bring down the interface)
            self.notice.emit(tr("liaison LightBurn : erreur de réception ({error})", error=error))
        for text in self.protocol.new_warnings():
            self.notice.emit(tr("liaison LightBurn : {text}", text=text))

    def _read_jog(self) -> None:
        try:
            self._read(self.jog_socket, self.protocol.handle_jog)
        except Exception as error:  # noqa: BLE001
            self.notice.emit(tr("liaison LightBurn : erreur de réception ({error})", error=error))
