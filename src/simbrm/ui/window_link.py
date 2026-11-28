"""LightBurn link of the window (sensitive: 127.0.0.1 only): listening, received jobs,
packet recording (captures); "Start" and "Frame" sent by LightBurn; "Pause", resume and
"Stop".

Methods of ``MainWindow`` (ui/main_window.py), moved as they are into a mixin: they use
the attributes of the window (``self``)."""

import logging
import re
import time

from PySide6.QtCore import QTimer

from simbrm.core.machine import MachineState
from simbrm.inputs.ruida_udp import (
    DATA_PORT,
    JOG_PORT,
    Move,
    ReceivedJob,
    RuidaProtocol,
    RuidaUdpServer,
)
from simbrm.texts import N_, tr

# Wait before running the received "Frame" moves: LightBurn sends them one per packet, all
# within about 15 ms (capture of 11/11/2026); they are gathered into a single framing.
MOVES_GATHER_MS = 150


class LinkMixin:
    """Methods of the main window (see the module text)."""

    def _toggle_link(self, on: bool) -> None:
        self._link_wish_kept = False  # the user chooses (settings)
        if on:
            message = self.start_link(*self.link_ports)
            if message:  # port taken: uncheck without restarting
                self.actions_by_name["link"].blockSignals(True)
                self.actions_by_name["link"].setChecked(False)
                self.actions_by_name["link"].blockSignals(False)
        else:
            self.stop_link()

    def start_link(self, data_port: int = DATA_PORT, jog_port: int = JOG_PORT) -> str:
        """Turns on the virtual controller (127.0.0.1); returns "" or the error message."""
        if self.link is not None:
            return ""
        protocol = RuidaProtocol(
            self.profile, head=lambda: self.machine.head, state=lambda: self.machine.state,
            documents=lambda: len(self.machine.memory),
        )  # fmt: skip
        link = RuidaUdpServer(
            protocol, data_port=data_port, jog_port=jog_port, parent=self,
            record_to=self.record_to,
        )  # fmt: skip
        error = link.start()
        if error:
            logging.getLogger("simbrm").warning("liaison LightBurn impossible : %s", error)
            # The server says which port is taken ("port 50200 indisponible : …").
            found = re.search(r"port (\d+)", error)
            port = found.group(1) if found else str(data_port)
            # Port already taken: reported by the server (flag), whatever the language.
            if link.port_in_use:
                message = tr(
                    "Liaison LightBurn impossible : le port {port} est déjà utilisé, sans "
                    "doute par un autre simulateur ouvert. Fermez-le, puis cochez de nouveau "
                    "« Liaison › Recevoir de LightBurn ».",
                    port=port,
                )
            else:
                message = tr(
                    "Liaison LightBurn impossible : le port {port} ne peut pas être ouvert "
                    "sur cet ordinateur. Le détail est noté dans le journal technique.",
                    port=port,
                )
            self._show_message(message)
            link.deleteLater()
            return message
        link.job_received.connect(self.receive_job)
        link.moves_received.connect(self.receive_moves)
        link.controls_received.connect(self.receive_controls)
        link.notice.connect(self._show_message)
        self.link = link
        self._show_message(
            tr("liaison LightBurn : à l'écoute sur 127.0.0.1, port {port}", port=link.data_port)
        )
        logging.getLogger("simbrm").info("liaison LightBurn allumée, port %s", link.data_port)
        return ""

    def stop_link(self) -> None:
        """Turns off the virtual controller."""
        if self.link is not None:
            self.link.stop()
            self.link.deleteLater()
            self.link = None
            self._show_message(tr("liaison LightBurn arrêtée"))

    def receive_job(self, received: ReceivedJob) -> str:
        """Complete job received from LightBurn: loaded like an opened file.

        LightBurn's "Send": the job is loaded, and started from the panel. "Start"
        (``received.start``): loaded then started at once, with the same checks as the
        Start/Pause key (assumed: as on the real machine).

        Refused during a cut, a framing or an alarm: the message stays displayed, because
        LightBurn believes the transfer succeeded (it received all its acknowledgements).
        """
        name = tr("« {name} »", name=received.name) if received.name else ""
        source = tr(
            "envoi de LightBurn {name} ({time})", name=name, time=time.strftime("%H:%M:%S")
        ).replace("  ", " ")
        received.job.name = source
        refusal = self.load(received.job, source, received.warnings)
        if refusal:
            message = tr("travail reçu de LightBurn refusé : {refusal}", refusal=refusal)
            self.statusBar().showMessage(message)  # no timeout: so it is not missed
            return message
        if received.start:
            refusal = self.run(self.machine.start_from_lightburn)
            if refusal:
                message = tr(
                    "« Démarrer » de LightBurn : travail chargé, mais refusé : {refusal}",
                    refusal=refusal,
                )
                self.statusBar().showMessage(message)
                return message
        return ""

    def receive_controls(self, controls: list[str]) -> str:
        """LightBurn's "Pause", resume and "Stop"; returns the last refusal (displayed),
        or ""."""
        actions = {
            "pause": (N_("Suspendre"), self.machine.pause_from_lightburn),
            "resume": (N_("Reprendre"), self.machine.resume_from_lightburn),
            "stop": (N_("Arrêter"), self.machine.stop_from_lightburn),
        }
        message = ""
        for control in controls:
            label, action = actions[control]
            refusal = self.run(action)
            if refusal:
                message = tr(
                    "« {label} » de LightBurn refusé : {refusal}", label=tr(label), refusal=refusal
                )
                self.statusBar().showMessage(message)  # no timeout: so it is not missed
        return message

    def receive_moves(self, moves: list[Move]) -> None:
        """Received "Frame" moves: kept, then run together a little later."""
        if not self._lightburn_moves:
            # Bound to the window: nothing fires if it has disappeared in the meantime.
            QTimer.singleShot(MOVES_GATHER_MS, self, self.frame_from_lightburn)
        self._lightburn_moves += moves

    def frame_from_lightburn(self) -> str:
        """Runs the framing received from LightBurn; returns the refusal, if any (displayed).

        Example: before homing, the head does not move and the message says so (on the
        capture of 11/11/2026, "nothing visible" with no explanation).
        """
        moves, self._lightburn_moves = self._lightburn_moves, []
        if not moves:
            return ""
        refusal = self.run(lambda: self.machine.frame_from_lightburn(moves))
        if refusal:
            message = tr("« Cadrer » de LightBurn refusé : {refusal}", refusal=refusal)
        elif self.machine.state is MachineState.ALARM:
            message = tr(
                "« Cadrer » de LightBurn : alarme, {alarm}", alarm=self.machine.alarm_message
            )
        else:
            return ""
        self.statusBar().showMessage(message)  # no timeout: so it is not missed
        return message

    def _toggle_record(self, on: bool) -> None:
        """Record the exchanges: a new capture file at each activation."""
        if on:
            self.captures_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            self.record_to = self.captures_dir / f"capture_{stamp}.txt"
            self._show_message(tr("paquets enregistrés dans {path}", path=self.record_to))
        else:
            self.record_to = None
        if self.link is not None:
            self.link.record_to = self.record_to
