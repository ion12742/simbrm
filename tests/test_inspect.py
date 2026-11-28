"""Tests of reading a .rd file and of the inspection tool."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import FIXTURES
from simbrm.inputs.rd_inspect import MAX_WARNINGS_SHOWN, main, report
from simbrm.inputs.ruida_file import load_rd

SRC = Path(__file__).resolve().parent.parent / "src"
WITNESSES = ["square_50mm.rd", "circle_30mm.rd", "text_brm.rd"]


@pytest.mark.parametrize("name", WITNESSES)
def test_load_witness_without_warnings(name):
    rd = load_rd(FIXTURES / name)
    assert rd.magic == 0x88
    assert rd.magic_guessed
    assert rd.looks_like_ruida
    assert rd.job.layers
    assert rd.warnings == []


def test_square_report_is_readable_french():
    text = report(load_rd(FIXTURES / "square_50mm.rd"))
    assert "Fichier : square_50mm.rd" in text
    assert "Clé d'embrouillage : 0x88 (devinée)" in text
    assert "Calque 0 (Line, couleur #000000)" in text
    assert "vitesse 20,0 mm/s ; puissance max 60,0 % ; min 60,0 %" in text
    assert "passages 1 (supposé)" in text
    assert "4 segments allumés, 200,00 mm" in text
    assert "Longueur laser allumé : 200,00 mm" in text
    assert "Longueur laser éteint : 0,00 mm (sans le trajet" in text
    assert "Bornes : X de 100,00 mm à 150,00 mm, Y de 100,00 mm à 150,00 mm" in text
    assert "(largeur 50,00 mm, hauteur 50,00 mm)" in text
    assert "Avertissements : aucun" in text


def test_circle_and_text_reports():
    circle = report(load_rd(FIXTURES / "circle_30mm.rd"))
    assert "Calque 1 (Line, couleur #0000FF)" in circle
    assert "72 segments allumés, 94,22 mm" in circle
    assert "(largeur 30,00 mm, hauteur 30,00 mm)" in circle
    text = report(load_rd(FIXTURES / "text_brm.rd"))
    assert "Calque 2 (Line, couleur #FF0000)" in text
    assert "21 segments allumés, 186,48 mm" in text
    assert "Longueur laser éteint : 49,00 mm" in text


@pytest.mark.parametrize("module", ["simbrm.inputs.rd_inspect", "simbrm.inspect"])
@pytest.mark.parametrize("name", WITNESSES)
def test_command_line_on_witnesses(name, module):
    """``python -m simbrm.inputs.rd_inspect file.rd`` returns 0 and prints the report
    (redirected output); so does the old command ``python -m simbrm.inspect``."""
    env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", module, str(FIXTURES / name)],
        capture_output=True,
        env=env,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    out = result.stdout.decode("utf-8")
    assert f"Fichier : {name}" in out
    assert "Longueur laser allumé" in out


def test_missing_argument_gives_exit_code_2():
    with pytest.raises(SystemExit) as exit_info:
        main([])
    assert exit_info.value.code == 2


def test_missing_file_gives_exit_code_1(tmp_path, capsys):
    assert main([str(tmp_path / "absent.rd")]) == 1
    assert "fichier introuvable" in capsys.readouterr().err


def test_directory_gives_exit_code_1(tmp_path, capsys):
    assert main([str(tmp_path)]) == 1
    assert "est un dossier" in capsys.readouterr().err


def test_empty_file(tmp_path):
    empty = tmp_path / "vide.rd"
    empty.write_bytes(b"")
    rd = load_rd(empty)
    assert "fichier vide" in rd.warnings
    assert not rd.looks_like_ruida
    assert "aucun tracé allumé" in report(rd)


def test_damaged_file_is_read_with_single_warnings(tmp_path):
    """A damaged square is read; each unknown command is reported only once."""
    data = bytearray((FIXTURES / "square_50mm.rd").read_bytes())
    data[40:60] = b"\xff" * 20
    damaged = tmp_path / "abime.rd"
    damaged.write_bytes(bytes(data))
    rd = load_rd(damaged)
    assert rd.unknown_count >= 1
    assert len(rd.warnings) == rd.unknown_count
    assert main([str(damaged)]) == 0


def test_foreign_file_is_flagged(tmp_path):
    """A text file is not a .rd: warning first, list shortened when displayed."""
    foreign = tmp_path / "notes.txt"
    foreign.write_text("Bonjour " * 2000, encoding="utf-8")
    rd = load_rd(foreign)
    assert not rd.looks_like_ruida
    assert rd.warnings[0].startswith("ce fichier ne ressemble pas à un fichier Ruida")


def test_long_warning_list_is_shortened():
    rd = load_rd(FIXTURES / "square_50mm.rd")
    rd.warnings = [f"avertissement {i}" for i in range(MAX_WARNINGS_SHOWN + 5)]
    text = report(rd)
    assert f"Avertissements ({MAX_WARNINGS_SHOWN + 5})" in text
    assert "… et 5 autres" in text
    assert f"avertissement {MAX_WARNINGS_SHOWN}" not in text
