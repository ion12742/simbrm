"""Entry point: ``python -m simbrm``.

Without an option: opens the simulator window (BRM Pro 1300). ``--version`` prints the
version and exits.
"""

import argparse
import sys

from simbrm import __version__


def build_parser() -> argparse.ArgumentParser:
    """Builds the command-line parser."""
    parser = argparse.ArgumentParser(
        prog="simbrm",
        description="Simulateur de la découpeuse laser BRM Pro 1300.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"simbrm {__version__}",
        help="affiche la version et quitte",
    )
    return parser


def apply_number_locale() -> None:
    """Numbers of the input fields (QDoubleSpinBox…) according to the language: decimal
    point in English; in French, the system locale."""
    from PySide6.QtCore import QLocale

    from simbrm.texts import language

    if language() == "en":
        QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedStates))
    else:
        QLocale.setDefault(QLocale.system())


def build_window(journal):
    """Complete BRM Pro 1300 window (panel, materials, missions, ``journal`` or None);
    shared with the end-to-end test, so that it plays the same window as the student."""
    from simbrm.core.panel import load_panel
    from simbrm.core.profile import load_machine
    from simbrm.help.cards import machine_cards
    from simbrm.missions.guide import machine_guide
    from simbrm.missions.mission import machine_missions
    from simbrm.sim.material_model import load_materials
    from simbrm.ui.main_window import MainWindow

    apply_number_locale()
    return MainWindow(
        load_machine("brm_pro_1300"), load_panel("brm_pro_1300"), load_materials(),
        machine_missions("brm_pro_1300"), journal, machine_guide("brm_pro_1300"),
        machine_cards("brm_pro_1300"),
    )  # fmt: skip


def run_window() -> int:
    """Opens the window and waits until it is closed; returns Qt's exit code."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    from simbrm import __version__
    from simbrm.storage.journal import Journal, JournalError, default_path
    from simbrm.storage.techlog import close_logging, install_excepthook, log_path, setup_logging
    from simbrm.texts import set_language, tr
    from simbrm.ui.theme import apply_icon, apply_light_theme
    from simbrm.ui.window_settings import saved_language

    app = QApplication.instance() or QApplication(sys.argv[:1])
    # Language chosen last time, from the very start: error messages included.
    set_language(saved_language())
    # Technical log and unexpected errors: a clear message, nothing closes.
    log = setup_logging()
    log.info("lancement du simulateur %s", __version__)
    install_excepthook(lambda text: QMessageBox.warning(None, tr("Erreur inattendue"), text))
    # Light palette even if Windows is in dark mode, and BRM icon.
    apply_light_theme(app)
    apply_icon(app)
    try:
        journal: Journal | None = Journal(default_path())
    except JournalError as error:  # the simulator works without a log
        print(tr("journal désactivé : {error}", error=error), file=sys.stderr)
        log.warning("journal des scores désactivé : %s", error)
        journal = None
    try:
        window = build_window(journal)
    except ValueError as error:  # badly written profile, panel, materials, missions…
        log.error("lancement impossible : %s", error)
        QMessageBox.critical(
            None, tr("Lancement impossible"),
            tr(
                "Un fichier de description de la machine est illisible, le simulateur ne peut "
                "pas démarrer.\n\n{error}\n\nDétail : {log}",
                error=error, log=log_path(),
            ),
        )  # fmt: skip
        if journal is not None:
            journal.close()
        close_logging()
        sys.excepthook = sys.__excepthook__
        return 1
    # Settings from last time: size and place before showing (no jump), the rest after;
    # without settings, the available area of the screen.
    restored = window.restore_geometry()
    window.show()
    window.restore_settings(restored)
    try:
        return app.exec()
    finally:
        if journal is not None:
            journal.close()
        log.info("fermeture du simulateur")
        close_logging()
        sys.excepthook = sys.__excepthook__  # error hook restored (tests, relaunch)


def main(argv: list[str] | None = None) -> int:
    """Reads the command line and returns the exit code (0 = success)."""
    parser = build_parser()
    parser.parse_args(argv)
    return run_window()


if __name__ == "__main__":
    sys.exit(main())
