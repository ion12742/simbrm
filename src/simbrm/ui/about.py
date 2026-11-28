"""The "Raccourcis clavier" (keyboard shortcuts) and "À propos" (about) windows of the Help menu.

Both windows are modeless (like the parameter sheets): they can stay open next to the
machine. Their text is built by separate functions, tested without a window.
"""

from html import escape

from PySide6.QtWidgets import QDialog, QTextBrowser, QVBoxLayout, QWidget

from simbrm import __version__
from simbrm.texts import N_, tr
from simbrm.ui.panel import _french

# What the simulator uses and under which license (sources: the project pages; keep in sync
# with requirements.txt). The simulator itself is under the Apache License 2.0 (pyproject.toml).
# French texts are marked N_ (translated when displayed); product names, licenses and
# addresses stay as they are.
LICENCES = (
    (N_("PySide6 et shiboken6 (Qt pour Python)"), N_("LGPL v3, GPL ou licence commerciale"),
     "https://pypi.org/project/PySide6/"),
    (N_("Qt 6 (fourni avec PySide6)"), "LGPL v3", "https://doc.qt.io/qt-6/licensing.html"),
    ("PyYAML", "MIT", "https://pypi.org/project/PyYAML/"),
    ("MeerK40t", N_("MIT, Copyright (c) 2021 meerk40t : étude du protocole Ruida, code réécrit "
     "avec mention de la source"), "https://github.com/meerk40t/meerk40t"),
)
SOURCES = (
    N_("Manuel BRM de la gamme standard et manuel d'installation de la BRM Pro 1300 "
       "(documents de BRM, non copiés ici)"),
    N_("Guide de formation du fab lab pour la BRM"),
    N_("Profil officiel BRM de LightBurn et essais réels avec LightBurn 2.2.01"),
    N_("Protocole Ruida : étude du logiciel libre MeerK40t"),
)


def shortcut_rows(window: QWidget) -> list[tuple[str, str]]:
    """(shortcut, command) pairs: the window menus, then the panel keys."""
    rows = []
    for action in window.actions_by_name.values():
        sequence = action.shortcut().toString()
        if sequence:
            rows.append((_french(sequence), action.text().replace("&", "")))
    panel = getattr(window, "panel", None)
    if panel is not None:
        for key in panel.state.panel.keys:
            if key.shortcuts:
                keys = tr(" ou ").join(_french(s) for s in key.shortcuts)
                rows.append((keys, tr("touche {key} du panneau", key=key.label)))
    return rows


def shortcuts_html(window: QWidget) -> str:
    """The shortcut table, in plain HTML."""
    lines = "".join(
        f"<tr><td><b>{escape(seq)}</b></td><td>{escape(what)}</td></tr>"
        for seq, what in shortcut_rows(window)
    )
    mouse = "".join(
        f"<li>{text}</li>"
        for text in (
            tr("Plateau : molette = zoom ; glisser = déplacer la vue ; double-clic = tout voir"),
            tr("Plaque : Ctrl + glisser = la déplacer sur le plateau"),
            tr("Touche du panneau ou champ de l'écran : clic droit = sa fiche"),
            tr("Barre d'outils : Frame, Start/Pause, Stop, comme les touches du panneau"),
        )
    )
    intro = tr(
        "Les raccourcis des touches du panneau marchent dans toute la fenêtre, sauf quand une "
        "liste déroulante (le matériau) a le focus."
    )
    return (
        f"<h3>{tr('Raccourcis clavier')}</h3><p>{intro}</p>"
        f"<table cellspacing='6'>{lines}</table>"
        f"<h3>{tr('Souris')}</h3><ul>{mouse}</ul>"
    )


def about_html() -> str:
    """The text of the "À propos" (about) window."""
    # The license of the simulator, the same as in pyproject.toml and the LICENSE file.
    own_licence = tr("Licence du simulateur : Apache License 2.0.")
    licences = "".join(
        "<li>"
        + tr(
            "{name} : {licence} ({url})",
            name=escape(tr(n)), licence=escape(tr(lic)), url=escape(url),
        )
        + "</li>"
        for n, lic, url in LICENCES
    )
    sources = "".join(f"<li>{escape(tr(s))}</li>" for s in SOURCES)
    intro = tr(
        "Simulateur, sur PC, de la découpeuse laser BRM Pro 1300 d'un fab lab, alimenté par "
        "LightBurn, pour apprendre à utiliser la vraie machine. Ce n'est pas un produit de BRM "
        "ni de LightBurn ; ce qui est marqué « supposé » reste à vérifier sur la machine."
    )
    return (
        f"<h3>{tr('Simulateur BRM Pro 1300')}</h3>"
        f"<p>{tr('Version {version}', version=escape(__version__))}</p>"
        f"<p>{intro}</p>"
        f"<p><b>{tr('Sources')}</b></p><ul>{sources}</ul>"
        f"<p><b>{tr('Logiciels utilisés et licences')}</b></p><ul>{licences}</ul>"
        f"<p>{own_licence}</p>"
    )


def _text_dialog(parent: QWidget, title: str, html: str) -> QDialog:
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    view = QTextBrowser(dialog)
    view.setHtml(html)
    view.setOpenExternalLinks(False)
    QVBoxLayout(dialog).addWidget(view)
    dialog.resize(560, 520)
    return dialog


def shortcuts_dialog(window: QWidget) -> QDialog:
    return _text_dialog(window, tr("Raccourcis clavier"), shortcuts_html(window))


def about_dialog(parent: QWidget) -> QDialog:
    return _text_dialog(parent, tr("À propos du simulateur"), about_html())
