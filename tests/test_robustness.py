"""Tests of clear error messages and of the size-limited technical log."""

import logging
import sys

import pytest

from simbrm.storage.techlog import (
    BACKUPS,
    MAX_BYTES,
    close_logging,
    install_excepthook,
    log_path,
    setup_logging,
    unexpected_error_text,
)


@pytest.fixture
def techlog():
    """Technical log in the test's temporary folder; everything is restored afterwards."""
    previous_hook = sys.excepthook
    logger = setup_logging()
    yield logger
    close_logging()
    sys.excepthook = previous_hook


def test_technical_log_is_next_to_the_journal(techlog):
    from simbrm.storage.journal import default_path

    assert log_path().parent == default_path().parent and log_path().name == "simulator.log"
    techlog.info("essai")
    for handler in techlog.handlers:
        handler.flush()
    assert "essai" in log_path().read_text(encoding="utf-8")


def test_technical_log_size_is_limited(techlog):
    """1 MB per file, two old ones kept: 3 MB at most, whatever happens."""
    line = "x" * 1000
    for _ in range(4 * MAX_BYTES // 1000):
        techlog.info(line)
    files = sorted(log_path().parent.glob("simulator.log*"))
    assert len(files) == 1 + BACKUPS
    assert all(f.stat().st_size <= MAX_BYTES + 2000 for f in files)


def test_setup_twice_keeps_one_handler(techlog):
    again = setup_logging()
    assert again is techlog and len(techlog.handlers) == 1


def test_unexpected_error_is_logged_and_explained(techlog):
    shown = []
    install_excepthook(shown.append)
    try:
        raise ValueError("valeur impossible")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    assert len(shown) == 1
    assert shown[0].startswith("Une erreur inattendue s'est produite.")
    assert "ValueError : valeur impossible" in shown[0] and str(log_path()) in shown[0]
    for handler in techlog.handlers:
        handler.flush()
    text = log_path().read_text(encoding="utf-8")
    assert "erreur inattendue" in text and "Traceback" in text


def test_a_failing_message_does_not_loop(techlog):
    def broken(_text):
        raise RuntimeError("fenêtre impossible")

    install_excepthook(broken)
    try:
        raise KeyError("x")
    except KeyError:
        sys.excepthook(*sys.exc_info())  # raises nothing again
    for handler in techlog.handlers:
        handler.flush()
    assert "message d'erreur impossible à afficher" in log_path().read_text(encoding="utf-8")


def test_error_in_an_interface_slot_reaches_the_hook(app, techlog):
    """PySide6 passes an error raised in an interface function to the hook: the program
    goes on."""
    from PySide6.QtCore import QTimer

    shown = []
    install_excepthook(shown.append)

    def failing():
        raise ZeroDivisionError("division par zéro")

    QTimer.singleShot(0, failing)
    for _ in range(5):
        app.processEvents()
    assert shown and "ZeroDivisionError" in shown[0]


def test_unexpected_error_text_is_plain_french():
    text = unexpected_error_text(OSError("disque plein"))
    assert "Le simulateur continue" in text and "journal technique" in text


def test_busy_port_message_is_clear(app):
    from PySide6.QtNetwork import QHostAddress, QUdpSocket

    from simbrm.__main__ import build_window

    blocker = QUdpSocket()
    assert blocker.bind(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0)
    window = build_window(None)
    try:
        message = window.start_link(blocker.localPort(), 0)
        assert message.startswith(
            f"Liaison LightBurn impossible : le port {blocker.localPort()}"
        )
        assert "autre simulateur" in message and "Recevoir de LightBurn" in message
    finally:
        window.close()
        blocker.close()


def test_unreadable_file_message_and_log(app, tmp_path, techlog):
    from simbrm.__main__ import build_window

    window = build_window(None)
    message = window.open_file(tmp_path / "absent.rd")
    assert message == "impossible d'ouvrir absent.rd : fichier introuvable"
    message = window.open_file(tmp_path)  # a folder
    assert "c'est un dossier" in message
    for handler in techlog.handlers:
        handler.flush()
    assert "lecture impossible" in log_path().read_text(encoding="utf-8")
    window.close()


def test_logging_never_fails_when_the_folder_cannot_be_made(tmp_path):
    blocked = tmp_path / "fichier"
    blocked.write_text("pas un dossier", encoding="utf-8")
    logger = setup_logging(blocked / "sous" / "simulator.log")  # folder cannot be made
    try:
        logger.info("rien ne plante")
        assert not any(isinstance(h, logging.FileHandler) for h in logger.handlers)
    finally:
        close_logging()


def test_errors_while_a_message_is_open_do_not_stack(techlog):
    """An error at each simulation step: a single message box, the others logged."""
    shown = []

    def show(text):
        shown.append(text)
        try:  # while the "box" is open, another error arrives
            raise RuntimeError("encore")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())

    install_excepthook(show)
    try:
        raise RuntimeError("première")
    except RuntimeError:
        sys.excepthook(*sys.exc_info())
    assert len(shown) == 1
    for handler in techlog.handlers:
        handler.flush()
    assert log_path().read_text(encoding="utf-8").count("erreur inattendue") == 2


def test_log_hides_the_user_folder(techlog):
    from pathlib import Path

    techlog.warning("lecture impossible de %s", Path.home() / "Documents" / "x.rd")
    for handler in techlog.handlers:
        handler.flush()
    text = log_path().read_text(encoding="utf-8")
    assert str(Path.home()) not in text and "~" in text


def test_bad_machine_file_at_launch_gives_a_clean_message(app, monkeypatch):
    """Unreadable profile or mission at launch: clean message, exit code 1, nothing left."""
    from PySide6.QtWidgets import QMessageBox

    from simbrm import __main__ as main
    from simbrm.core.profile import ProfileError

    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: shown.append(args[2]))

    def broken(_journal):
        raise ProfileError("profile.yaml : champ inconnu « vitesse »")

    monkeypatch.setattr(main, "build_window", broken)
    previous = sys.excepthook
    assert main.run_window() == 1
    assert shown and "illisible" in shown[0] and "champ inconnu" in shown[0]
    assert sys.excepthook is sys.__excepthook__ or sys.excepthook is previous
