"""Tests of the Windows launcher ``tools/run_simulator.ps1``.

The launcher is run with ``-DryRun``: it checks the environment without opening the window,
creating anything or waiting for Enter.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "tools" / "run_simulator.ps1"
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
READY = ROOT / ".venv" / "simbrm_ready.txt"  # written by the launcher after a successful pip
REQUIREMENTS = "PyYAML\n"  # requirements.txt of the copies made in a temporary folder

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("powershell") is None,
    reason="Windows launcher: PowerShell needed",
)


def _fingerprint(data: bytes) -> str:
    """SHA-256 fingerprint, as the launcher writes it in its marker."""
    return hashlib.sha256(data).hexdigest()


def _real_state_skip_reason() -> str | None:
    """Why the test of the real .venv cannot run, or None when the launcher prepared it for
    the current requirements.txt."""
    if not READY.exists():
        return ".venv not prepared by the launcher (fresh clone, continuous integration)"
    match = re.search(r"sha256=([0-9A-Fa-f]{64})", READY.read_text(encoding="utf-8"))
    if match is None:
        return ".venv prepared by an older launcher (marker without fingerprint)"
    if match.group(1).lower() != _fingerprint((ROOT / "requirements.txt").read_bytes()):
        return "requirements.txt changed since the launcher prepared .venv"
    return None


def _run(script: Path) -> subprocess.CompletedProcess:
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    return subprocess.run(
        [*command, "-DryRun"], capture_output=True, text=True, timeout=120, check=False
    )


def _copy_launcher(root: Path) -> Path:
    copy = root / "tools" / "run_simulator.ps1"
    copy.parent.mkdir()
    shutil.copy(LAUNCHER, copy)
    (root / "requirements.txt").write_bytes(REQUIREMENTS.encode("utf-8"))
    return copy


def _copy_venv_python(root: Path) -> None:
    """.venv Python copied without pyvenv.cfg: it does not start (the launcher says code 3)."""
    scripts = root / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    shutil.copy(VENV_PYTHON, scripts / "python.exe")


@pytest.mark.skipif(_real_state_skip_reason() is not None, reason=str(_real_state_skip_reason()))
def test_launcher_is_ready_with_the_repository_environment():
    result = _run(LAUNCHER)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK: ready to launch (simbrm " in result.stdout


def test_launcher_without_environment_says_what_to_do(tmp_path):
    """Repository without .venv: it says whether Python 3.12 is found, code 2, nothing created,
    no wait."""
    result = _run(_copy_launcher(tmp_path))
    assert result.returncode == 2
    assert "Python 3.12 found" in result.stdout or "Python 3.12 not found" in result.stdout
    assert not (tmp_path / ".venv").exists()


def test_launcher_reinstalls_after_a_failed_install(tmp_path):
    """.venv present but without a marker (pip interrupted): not ready yet."""
    copy = _copy_launcher(tmp_path)
    scripts = tmp_path / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "python.exe").write_bytes(b"")
    result = _run(copy)
    assert result.returncode == 2
    assert "OK" not in result.stdout


@pytest.mark.skipif(not VENV_PYTHON.exists(), reason="repository .venv needed")
@pytest.mark.parametrize("case", ["lower", "upper"])
def test_broken_environment_asks_to_delete_it(tmp_path, case):
    """Marker holding the fingerprint of requirements.txt (either case): ready, so the
    launcher tries the .venv Python, which does not start (code 3)."""
    copy = _copy_launcher(tmp_path)
    _copy_venv_python(tmp_path)
    fingerprint = _fingerprint(REQUIREMENTS.encode("utf-8"))
    fingerprint = fingerprint.upper() if case == "upper" else fingerprint
    (tmp_path / ".venv" / "simbrm_ready.txt").write_text(
        f"packages installed\nsha256={fingerprint}\n", encoding="utf-8"
    )
    result = _run(copy)
    assert result.returncode == 3, result.stdout + result.stderr
    assert "Delete the .venv folder" in result.stdout


@pytest.mark.skipif(not VENV_PYTHON.exists(), reason="repository .venv needed")
@pytest.mark.parametrize(
    ("marker", "content"),
    [
        ("simbrm_ready.txt", "packages installed\n"),  # older version, without fingerprint
        ("simbrm_pret.txt", "packages installed\n"),  # marker name of older versions
        ("simbrm_ready.txt", f"sha256={'0' * 64}\n"),  # requirements.txt changed since
    ],
)
def test_marker_without_the_current_fingerprint_is_not_ready(tmp_path, marker, content):
    """Marker without fingerprint, or with the one of another requirements.txt: not ready
    (code 2), the launcher would install the packages again."""
    copy = _copy_launcher(tmp_path)
    _copy_venv_python(tmp_path)
    (tmp_path / ".venv" / marker).write_text(content, encoding="utf-8")
    result = _run(copy)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "OK" not in result.stdout


@pytest.mark.skipif(not VENV_PYTHON.exists(), reason="repository .venv needed")
def test_new_file_date_with_the_same_content_stays_ready(tmp_path):
    """A "git checkout" gives requirements.txt a new date, not a new content: still ready
    (code 3 here, because the copied Python does not start)."""
    copy = _copy_launcher(tmp_path)
    _copy_venv_python(tmp_path)
    fingerprint = _fingerprint(REQUIREMENTS.encode("utf-8"))
    (tmp_path / ".venv" / "simbrm_ready.txt").write_text(
        f"sha256={fingerprint}\n", encoding="utf-8"
    )
    requirements = tmp_path / "requirements.txt"
    later = (tmp_path / ".venv" / "simbrm_ready.txt").stat().st_mtime + 3600
    os.utime(requirements, (later, later))  # one hour newer than the marker
    result = _run(copy)
    assert result.returncode == 3, result.stdout + result.stderr


def test_launcher_messages_are_plain_ascii():
    """Windows PowerShell 5.1 reads the script as ANSI: the shown messages have no accents."""
    for line in LAUNCHER.read_text(encoding="utf-8").splitlines():
        if "Write-Host" in line or "Read-Host" in line:
            assert line.isascii(), line


def test_old_option_name_still_works(tmp_path):
    """``-Essai``, the option name of older versions, is an alias of ``-DryRun``."""
    copy = _copy_launcher(tmp_path)
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(copy)]
    result = subprocess.run(
        [*command, "-Essai"], capture_output=True, text=True, timeout=120, check=False
    )
    assert result.returncode == 2
    assert "Python 3.12 found" in result.stdout or "Python 3.12 not found" in result.stdout
