"""Common test settings.

The interface tests always run headless (``QT_QPA_PLATFORM=offscreen``), even if the console
has another value: no window opens during the tests.

In headless mode, Qt finds no font and the texts become small squares in the screenshots.
On Windows, it is given the system fonts folder.
"""

import os
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
_WINDOWS_FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
if "QT_QPA_FONTDIR" not in os.environ and _WINDOWS_FONTS.is_dir():
    os.environ["QT_QPA_FONTDIR"] = str(_WINDOWS_FONTS)


@pytest.fixture(autouse=True)
def _local_data_in_a_temporary_folder(monkeypatch, tmp_path):
    """No test writes to the real %LOCALAPPDATA% (SQLite journal)."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))


@pytest.fixture(autouse=True)
def _excepthook_restored():
    """The unexpected-error hook never outlives a test: it would open a modal box that would
    block the following tests."""
    import sys

    previous = sys.excepthook
    yield
    sys.excepthook = previous


@pytest.fixture(autouse=True)
def _french_by_default():
    """Each test starts in French and comes back to it (language)."""
    from simbrm.texts import set_language

    set_language("fr")
    yield
    set_language("fr")
    try:  # number locale: the system one after a test in English
        from PySide6.QtCore import QLocale

        QLocale.setDefault(QLocale.system())
    except ImportError:
        pass


@pytest.fixture(scope="session")
def app():
    """The Qt application, a single one for the whole test session."""
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
