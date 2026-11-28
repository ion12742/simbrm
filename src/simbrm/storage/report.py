"""Session report in HTML: missions, attempts, settings, errors.

A single HTML page (styles in the page, no extra file or package: Python's ``html`` is
enough), readable in any browser. It takes the SQLite log (``storage/journal.py``) since the
start of the session (opening of the window):

- **Missions**: title, time, score, corrections; the cut attempts made during the mission
  are linked to it (``cuts.run_id``);
- **Errors**: actions refused by the machine, during each mission and outside a mission,
  with their reason;
- **Cut and engraving attempts**: settings (speed, power, passes, interval of a Fill
  engraving), autofocus, air, result (engravings included);
- **Calibration**: kerf comb measurements, focus ramp readings.

Any text from the log is escaped (a file name may contain "<").
"""

import re
from datetime import datetime
from html import escape

from simbrm.sim.material_model import EngraveOutcome, Outcome, load_materials
from simbrm.storage.journal import Journal, _when
from simbrm.texts import N_, language, tr

_STYLE = """
body { font-family: Segoe UI, Arial, sans-serif; margin: 2em; color: #222; }
h1 { font-size: 1.5em; } h2 { font-size: 1.2em; margin-top: 1.6em; }
table { border-collapse: collapse; margin: 0.5em 0; }
th, td { border: 1px solid #bbb; padding: 0.25em 0.6em; text-align: left; }
th { background: #eef; } .ok { color: #2e7d32; } .ko { color: #c62828; }
.small { color: #666; font-size: 0.9em; }
"""
_OUTCOMES = {o.name: o.value for o in Outcome}
_BAD = {Outcome.NOT_THROUGH.name, Outcome.BURNT.name}  # failed cuts, in red
_BAD_ENGRAVING = {EngraveOutcome.LIGHT.name, EngraveOutcome.BURNT.name}  # failed engravings
_LIMIT = 10000  # at most this many rows read per table (a session has far fewer)


def _since(stamp: str, start: datetime) -> bool:
    """Is the log row from this session? (local times with offset; the log keeps them to the
    second, the session start is also taken to the second)"""
    try:
        return datetime.fromisoformat(stamp) >= start.astimezone().replace(microsecond=0)
    except ValueError:
        return False


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return f"<p class='small'>{tr('(aucun)')}</p>"
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def _failed(cut) -> bool:
    """Failed attempt (in red): a cut that does not go through or burns, an engraving that is
    barely marked or burnt."""
    return cut.outcome in (_BAD if cut.interval is None else _BAD_ENGRAVING)


def _yes(value: bool) -> str:
    return tr("oui") if value else f"<span class='ko'>{tr('non')}</span>"


_COUNTED = re.compile(r"^(\d+) (élément|déplacement)\(s\)$")


def _shown_args(args: tuple) -> str:
    """Parameters of an action for the report. The log keeps them in French (the missions
    compare them): « travail », « N élément(s) », « N déplacement(s) » are translated here;
    the others (names, numbers, on/off) stay as they are."""
    shown = []
    for arg in args:
        found = _COUNTED.match(str(arg))
        if arg == "travail":
            shown.append(tr("travail"))
        elif found and found.group(2) == "élément":
            shown.append(tr("{n} élément(s)", n=found.group(1)))
        elif found:
            shown.append(tr("{n} déplacement(s)", n=found.group(1)))
        else:
            shown.append(str(arg))
    return " ".join(shown)


def session_report(journal: Journal, start: datetime, title: str = N_("Simulateur BRM")) -> str:
    """The HTML page of the session started at ``start``."""
    labels = {m.id: m.label for m in load_materials().values()}
    missions = [m for m in journal.missions(_LIMIT) if _since(m.started, start)]
    missions.reverse()  # in session order
    cuts = [c for c in journal.cuts(_LIMIT) if _since(c.at, start)]
    cuts.reverse()
    parts = [
        f"<h1>{tr('Rapport de séance — {title}', title=escape(tr(title)))}</h1>",
        "<p class='small'>"
        + tr(
            "Séance commencée le {start} ; rapport du {now}.",
            start=escape(_when(start.astimezone().isoformat())),
            now=escape(_when(datetime.now().astimezone().isoformat())),
        )
        + "</p>",
        f"<h2>{tr('Missions')}</h2>",
    ]
    rows = []
    for m in missions:
        css = "ok" if m.points == m.total else "ko"
        corrections = "<br>".join(escape(c) for c in m.corrections) or tr("tout est juste")
        rows.append([
            escape(_when(m.finished)), escape(m.title),
            f"<span class='{css}'>{m.points} / {m.total}</span>", corrections,
        ])  # fmt: skip
    parts.append(_table([tr("Fin"), tr("Mission"), tr("Score"), tr("Corrections")], rows))

    parts.append(f"<h2>{tr('Erreurs (actions refusées par la machine)')}</h2>")
    rows = []
    for m in missions:
        for action in journal.actions(m.id):
            if not action.ok:
                args = _shown_args(action.args)
                rows.append([escape(m.title), escape(f"{action.name} {args}".strip()),
                             escape(action.message)])  # fmt: skip
    free = [(at, a) for at, a in journal.refusals(_LIMIT) if _since(at, start)]
    for at, action in reversed(free):
        args = _shown_args(action.args)
        rows.append([tr("hors mission ({time})", time=escape(_when(at)[11:])),
                     escape(f"{action.name} {args}".strip()), escape(action.message)])  # fmt: skip
    parts.append(_table([tr("Mission"), tr("Action"), tr("Motif")], rows))

    parts.append(f"<h2>{tr('Essais de découpe et de gravure, réglages')}</h2>")
    titles = {m.id: m.title for m in missions}
    rows = [
        [
            escape(_when(c.at)), escape(c.job), escape(labels.get(c.material, c.material)),
            str(c.layer), f"{c.speed:g} mm/s", f"{c.power_max:g} %", f"{c.power_min:g} %",
            str(c.passes), "—" if c.interval is None else f"{c.interval:g} mm",
            _yes(c.focus), _yes(c.air),
            f"<span class='{'ko' if _failed(c) else 'ok'}'>{escape(c.outcome_text)}</span>",
            escape(titles.get(c.run_id, "")) if c.run_id is not None else "",
        ]
        for c in cuts
    ]  # fmt: skip
    parts.append(_table(
        [tr("Heure"), tr("Travail"), tr("Matériau"), tr("Calque"), tr("Vitesse"), tr("Power Max"),
         tr("Power Min"), tr("Passages"), tr("Intervalle"), "Autofocus", "Air", tr("Résultat"),
         tr("Mission")], rows,
    ))  # fmt: skip

    parts.append(f"<h2>{tr('Calibration')}</h2>")
    kerf = [k for k in journal.kerf_measures(_LIMIT) if _since(k[0], start)]
    rows = [
        [escape(_when(at)), escape(labels.get(mat, mat)), str(pieces), f"{speed:g} mm/s",
         f"{power:g} %", _yes(focus), escape(tr(_OUTCOMES.get(outcome, outcome))),
         "—" if kerf_mm is None else f"{kerf_mm:.3f} mm"]
        for at, mat, pieces, _piece, speed, power, focus, outcome, _measured, kerf_mm
        in reversed(kerf)
    ]  # fmt: skip
    parts.append(f"<p>{tr('Peigne de kerf :')}</p>")
    parts.append(_table([tr("Heure"), tr("Matériau"), tr("Bandes"), tr("Vitesse"), tr("Power Max"),
                         "Autofocus", tr("Résultat"), "Kerf"], rows))  # fmt: skip
    ramp = [r for r in journal.ramp_reads(_LIMIT) if _since(r[0], start)]
    rows = [
        [escape(_when(at)), escape(labels.get(mat, mat)), f"{length:g} mm", f"{rise:g} mm",
         _yes(focus), f"{offset:+.2f} mm"]
        for at, mat, length, rise, focus, offset in reversed(ramp)
    ]  # fmt: skip
    parts.append(f"<p>{tr('Rampe de focale :')}</p>")
    parts.append(_table([tr("Heure"), tr("Matériau"), tr("Longueur"), tr("Cale"), "Autofocus",
                         tr("Écart")], rows))  # fmt: skip
    body = "\n".join(parts)
    return (
        f"<!DOCTYPE html>\n<html lang='{language()}'><head><meta charset='utf-8'>"
        f"<title>{tr('Rapport de séance')}</title><style>{_STYLE}</style></head>\n<body>\n"
        f"{body}\n"
        "</body></html>\n"
    )
