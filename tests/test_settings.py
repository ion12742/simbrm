"""Tests of the settings kept from one launch to the next.

``LOCALAPPDATA`` points to a temporary folder for each test (tests/conftest.py): the real
settings file is never touched.
"""

from simbrm.ui.window_settings import open_settings, settings_path


def _window(app, tmp_path):
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.link_ports = (0, 0)  # free ports chosen by the system
    window.captures_dir = tmp_path / "captures"
    window.show()
    app.processEvents()
    return window


def test_settings_file_is_next_to_the_journal(tmp_path):
    from simbrm.storage.journal import default_path

    assert settings_path().parent == default_path().parent
    assert settings_path().name == "settings.ini"


def test_window_size_splitters_and_link_are_kept(app, tmp_path, monkeypatch):
    first = _window(app, tmp_path)
    first.resize(1300, 800)
    app.processEvents()
    first.columns.setSizes([240, 500, first.columns.sizes()[2]])
    sizes = first.columns.sizes()
    geometry = first.saveGeometry()
    first.actions_by_name["record"].setChecked(True)
    first.actions_by_name["link"].setChecked(True)
    assert first.link is not None
    first.close()  # saves the settings
    assert settings_path().is_file()

    second = _window(app, tmp_path)
    second.resize(1300, 800)
    app.processEvents()
    # Off screen, the virtual screen is smaller than the window: Qt would shrink the restored
    # size. So the test checks that the saved geometry is passed back to the window.
    given = []
    monkeypatch.setattr(second, "restoreGeometry", lambda g: given.append(g) or True)
    assert second.restore_geometry()
    message = second.restore_settings(True)
    app.processEvents()
    assert given == [geometry]
    assert message.startswith("liaison LightBurn rallumée (127.0.0.1, port")
    assert "paquets enregistrés" in message
    assert second.columns.sizes() == sizes
    assert second.actions_by_name["record"].isChecked()
    assert second.actions_by_name["link"].isChecked() and second.link is not None
    second.close()


def test_without_settings_the_window_fills_the_screen(app, tmp_path, monkeypatch):
    window = _window(app, tmp_path)
    called = []
    monkeypatch.setattr(window, "fit_to_screen", lambda: called.append(True))
    window.restore_settings()
    assert called == [True]
    assert not window.actions_by_name["link"].isChecked()
    assert window.link is None
    window.close()


def test_link_switched_off_stays_off(app, tmp_path):
    first = _window(app, tmp_path)
    first.close()
    second = _window(app, tmp_path)
    second.restore_settings()
    assert second.link is None and not second.actions_by_name["record"].isChecked()
    second.close()


def test_damaged_settings_file_changes_nothing(app, tmp_path, monkeypatch):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00\xff[fenetre]\ngeometrie=pas une geometrie\n")
    window = _window(app, tmp_path)
    called = []
    monkeypatch.setattr(window, "fit_to_screen", lambda: called.append(True))
    window.restore_settings()  # does not crash
    assert called == [True]
    window.close()


def test_busy_port_unchecks_the_link_on_restore(app, tmp_path):
    from PySide6.QtNetwork import QHostAddress, QUdpSocket

    blocker = QUdpSocket()
    assert blocker.bind(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0)
    settings = open_settings()
    settings.setValue("link/receive", True)
    settings.sync()
    window = _window(app, tmp_path)
    window.link_ports = (blocker.localPort(), 0)
    window.restore_settings()
    assert window.link is None and not window.actions_by_name["link"].isChecked()
    window.close()  # the "receive" wish is kept for the next time
    blocker.close()
    assert open_settings().value("link/receive") in (True, "true")


def test_tools_never_write_the_real_settings():
    """The off-screen tools redirect LOCALAPPDATA to a temporary folder."""
    from pathlib import Path

    root = Path(__file__).parents[1] / "tools"
    for name in ("screenshots.py", "measure_performance.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert 'os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(' in text, name


def test_recorded_packets_go_to_the_local_folder_not_the_repository(app):
    r"""« Enregistrer les échanges » writes into %LOCALAPPDATA%\simbrm\captures, no longer
    into tests/fixtures/real of the repository."""
    from simbrm.__main__ import build_window
    from simbrm.storage.journal import default_path

    window = build_window(None)
    assert window.captures_dir == default_path().parent / "captures"
    assert "tests" not in window.captures_dir.parts
    window.close()


def test_settings_of_an_older_version_are_carried_over():
    """Settings written by an older version (``reglages.ini``, French keys) are copied once
    under the new keys; the old file is left in place."""
    from PySide6.QtCore import QSettings

    from simbrm.ui.window_settings import LANGUAGE_KEY, LEGACY_SETTINGS_FILE

    path = settings_path()
    legacy_path = path.with_name(LEGACY_SETTINGS_FILE)
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy = QSettings(str(legacy_path), QSettings.Format.IniFormat)
    legacy.setValue("langue", "en")
    legacy.setValue("liaison/enregistrer", True)
    legacy.sync()
    assert not path.exists()

    settings = open_settings()
    assert settings.value(LANGUAGE_KEY) == "en"
    assert settings.value("link/record") in (True, "true")
    assert path.is_file() and legacy_path.is_file()
