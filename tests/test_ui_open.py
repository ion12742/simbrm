"""Tests of opening an .rd file and of the full path, offscreen."""

import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QFileDialog

from helpers import BRM, FIXTURES, PANEL, S
from simbrm.ui.main_window import MAX_TOOLTIP_WARNINGS, MainWindow, _read_error, warnings_tooltip

SQUARE = FIXTURES / "square_50mm.rd"


def _mime(*paths):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return data


_BUTTONS = (Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)


def _drag(window, mime):
    """Enter, move and drop sent to the viewport, as Qt does under the pointer.

    Returns (enter accepted?, drop accepted?). The data is kept alive by ``mime``: the event
    does not hold it, and Python would free it too early.
    """
    port = window.bed.viewport()
    action = Qt.DropAction.CopyAction
    enter = QDragEnterEvent(QPoint(10, 10), action, mime, *_BUTTONS)
    QApplication.sendEvent(port, enter)
    move = QDragMoveEvent(QPoint(12, 12), action, mime, *_BUTTONS)
    QApplication.sendEvent(port, move)
    drop = QDropEvent(QPointF(12, 12), action, mime, *_BUTTONS)
    QApplication.sendEvent(port, drop)
    return enter.isAccepted(), drop.isAccepted()


# PySide6 marks these constructors (QPoint) as deprecated, without offering another one.
pytestmark = pytest.mark.filterwarnings("ignore:Function.*QDrag:DeprecationWarning")


def test_full_path_open_frame_start_finish(app):
    """Open → Frame → Start → Finish, through the panel as at the Fab Lab."""
    window = MainWindow(BRM, PANEL)
    message = window.open_file(SQUARE)
    assert message.startswith("square_50mm.rd : 1 calque(s)")
    assert window.windowTitle().endswith("— square_50mm.rd")
    assert len(window.bed.job_items) > 0
    window.panel.press("reset")
    window.panel.press("enter")
    window.panel.press("frame")
    assert window.machine.state is S.FRAMING
    window.clock.advance(1000.0)
    assert window.machine.state is S.READY
    window.panel.press("start_pause")
    assert window.machine.state is S.RUNNING
    window.clock.advance(1000.0)
    assert window.machine.state is S.FINISHED
    assert "Finish  Count:1" in window.panel.screen.text()
    rect = window.bed.trace_rect(0)
    assert (rect.left(), rect.top(), rect.right(), rect.bottom()) == (100, 100, 150, 150)
    assert window.progress_label.text().startswith("Fin : durée ")


def test_menu_open_uses_the_file_dialog(app, monkeypatch):
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(SQUARE), ""))
    )
    window = MainWindow(BRM)
    window.actions_by_name["open"].trigger()
    assert window.rd_file is not None
    assert window.rd_file.path == SQUARE
    assert window.machine.job is window.rd_file.job


def test_menu_open_cancelled_changes_nothing(app, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", "")))
    window = MainWindow(BRM)
    assert window.choose_file() == ""
    assert window.machine.job is None


def test_open_shortcut_is_ctrl_o(app):
    window = MainWindow(BRM)
    assert window.actions_by_name["open"].shortcut().toString() == "Ctrl+O"


def test_drop_a_file_on_the_bed(app):
    window = MainWindow(BRM)
    mime = _mime(SQUARE)
    assert _drag(window, mime) == (True, True)
    assert window.rd_file is not None
    assert window.rd_file.path.name == "square_50mm.rd"


@pytest.mark.parametrize(
    "make",
    [
        lambda tmp: _mime(SQUARE, SQUARE),  # two files
        lambda tmp: _mime(tmp / "notes.txt"),  # not an .rd
        lambda tmp: _mime(tmp),  # a folder
    ],
    ids=["two_files", "not_rd", "folder"],
)
def test_drag_is_refused_for_wrong_content(app, tmp_path, make):
    window = MainWindow(BRM)
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    mime = make(tmp_path)
    entered, dropped = _drag(window, mime)
    assert not entered
    assert not dropped
    assert window.rd_file is None


def test_drag_of_text_or_web_link_is_refused(app):
    window = MainWindow(BRM)
    text = QMimeData()
    text.setText("du texte")
    assert _drag(window, text) == (False, False)
    web = QMimeData()
    web.setUrls([QUrl("https://example.org/carre.rd")])
    assert _drag(window, web) == (False, False)


def test_missing_file_gives_a_clear_message(app, tmp_path):
    window = MainWindow(BRM)
    message = window.open_file(tmp_path / "absent.rd")
    assert message == "impossible d'ouvrir absent.rd : fichier introuvable"
    assert window.statusBar().currentMessage() == message
    assert window.machine.job is None


def test_directory_gives_a_clear_message(app, tmp_path):
    window = MainWindow(BRM)
    message = window.open_file(tmp_path)
    assert message.endswith("c'est un dossier, pas un fichier")


def test_foreign_file_is_refused_and_the_current_job_stays(app, tmp_path):
    """A file that is not Ruida is refused; the loaded job stays."""
    foreign = tmp_path / "notes.txt"
    foreign.write_text("bonjour, ceci n'est pas un fichier de découpe", encoding="utf-8")
    window = MainWindow(BRM)
    window.open_file(SQUARE)
    job = window.machine.job
    message = window.open_file(foreign)
    assert message.startswith("notes.txt refusé : ce fichier ne ressemble pas")
    assert message.endswith("le travail en cours reste chargé")
    assert window.machine.job is job
    assert window.windowTitle().endswith("— square_50mm.rd")


def test_empty_file_is_refused(app, tmp_path):
    empty = tmp_path / "vide.rd"
    empty.write_bytes(b"")
    window = MainWindow(BRM)
    assert "vide.rd refusé" in window.open_file(empty)
    assert window.machine.job is None


def test_too_big_file_is_refused_without_reading_it(app, tmp_path):
    big = tmp_path / "gros.rd"
    with big.open("wb") as handle:
        handle.truncate(65 * 1024 * 1024)  # sparse file: nothing is written to disk
    window = MainWindow(BRM)
    assert window.open_file(big).endswith("fichier trop gros (plus de 64 Mo)")


def test_read_errors_are_in_french():
    path = Path("verrou.rd")
    assert _read_error(path, PermissionError(13, "Permission denied")).endswith(
        "accès refusé (droits de lecture)"
    )
    assert "erreur de lecture" in _read_error(path, OSError(5, "I/O error"))


def test_tooltip_is_limited():
    warnings = [f"avertissement {i}" for i in range(1000)]
    lines = warnings_tooltip(warnings).split("\n")
    assert len(lines) == MAX_TOOLTIP_WARNINGS + 1
    assert lines[-1] == f"… et {1000 - MAX_TOOLTIP_WARNINGS} autre(s)"
    assert warnings_tooltip([]) == ""


def test_show_job_updates_title_and_clears_old_warnings(app, tmp_path):
    """A received job replaces the title, the file and the warnings."""
    window = MainWindow(BRM)
    window.open_file(SQUARE)
    window.statusBar().setToolTip("ancien avertissement")
    job = window.rd_file.job
    job.name = "envoi de LightBurn"
    window.show_job(job)
    assert window.windowTitle().endswith("— envoi de LightBurn")
    assert window.rd_file is None
    assert window.statusBar().toolTip() == ""


def test_opening_during_a_cut_is_refused(app, tmp_path):
    window = MainWindow(BRM, PANEL)
    window.open_file(SQUARE)
    window.panel.press("reset")
    window.panel.press("enter")
    window.panel.press("start_pause")
    other = tmp_path / "autre.rd"
    shutil.copy(FIXTURES / "circle_30mm.rd", other)
    message = window.open_file(other)
    assert "impossible" in message
    assert window.rd_file.path == SQUARE  # nothing changed
    assert window.machine.state is S.RUNNING


@pytest.mark.parametrize("state", ["framing", "paused", "alarm"])
def test_opening_is_refused_while_busy(app, state):
    window = MainWindow(BRM, PANEL)
    window.open_file(SQUARE)
    window.panel.press("reset")
    window.panel.press("enter")
    if state == "framing":
        window.panel.press("frame")
    elif state == "paused":
        window.panel.press("start_pause")
        window.panel.press("start_pause")
    else:
        window.panel.press("x_minus")  # out of the work area from (0, 0)
    message = window.open_file(FIXTURES / "circle_30mm.rd")
    assert "impossible" in message
    assert window.rd_file.path == SQUARE


def test_reopening_clears_the_previous_trace(app):
    window = MainWindow(BRM, PANEL)
    window.open_file(SQUARE)
    window.panel.press("reset")
    window.panel.press("enter")
    window.panel.press("start_pause")
    window.clock.advance(1000.0)
    window.open_file(FIXTURES / "circle_30mm.rd")
    assert not window.bed.trace_items
    assert window.machine.state is S.READY
    assert window.progress_bar.value() == 0
    # Only the timed extraction of the previous cut remains.
    assert window.progress_label.text() in ("", "Extraction encore 20 s")
    assert window.statusBar().toolTip() == ""


@pytest.mark.parametrize("name", ["square_50mm.rd", "circle_30mm.rd", "text_brm.rd"])
def test_each_sample_runs_to_finish(app, name):
    window = MainWindow(BRM, PANEL)
    window.open_file(FIXTURES / name)
    window.panel.press("reset")
    window.panel.press("enter")
    window.panel.press("start_pause")
    window.clock.advance(1000.0)
    assert window.machine.state is S.FINISHED
