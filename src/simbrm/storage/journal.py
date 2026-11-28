"""Log of attempts and scores, in an SQLite database.

Six tables:

- ``mission_runs``: a scored mission (identifier, title, start, end, points, total,
  corrections in JSON);
- ``mission_actions``: the action log of that mission (``Machine.actions``), in order; the
  parameters are kept in JSON (a file name may contain a space); repeated presses of an arrow
  key (same moves, successful, in a row) are grouped into one row, with their count as the
  last parameter ("×12");
- ``cuts``: a cut attempt that ran to the end, per cut layer: job, material, settings,
  autofocus and air assist at start, result of this cut alone
  (``sim/material_model.run_outcome``; the panel shows the sheet instead); number of the
  mission during which it was made (``run_id``), or nothing; an engraving (Fill layer) has
  its interval (``interval``, mm) and an engraving result (``EngraveOutcome``: barely marked,
  engraved, burnt); a cut has none;
- ``refusals``: the actions refused by the machine outside a mission (those of a mission are
  in ``mission_actions``);
- ``ramp_reads``: a reading of the focus ramp: shim, setting, autofocus at start, focus
  offset;
- ``kerf_measures``: a caliper measurement of the kerf comb: strips, setting, result,
  measured length and kerf (empty if the strips do not come off).

The database is a local file, outside the repository and outside synced cloud folders: by default
``%LOCALAPPDATA%\\simbrm\\journal.sqlite`` on Windows (``default_path``). Times are local,
with their offset ("2026-11-11T05:40:00+01:00"). Provisional, to be confirmed: location, table
contents, no automatic deletion.

Any database error (unreadable or locked file, full disk…) becomes a ``JournalError`` in
French: the window shows it and the simulator goes on without a log. ``sqlite3`` is part of
Python: no package added.
"""

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from simbrm.core.job import Layer
from simbrm.core.machine import Action
from simbrm.missions.mission import Mission, Score
from simbrm.sim.material_model import EngraveOutcome, Outcome, load_materials, settings_text
from simbrm.texts import tr

SCHEMA_VERSION = 1
# Mission ids written by older versions, read under their current name.
LEGACY_MISSION_IDS = {
    "allumage": "power_on",
    "decoupe_carre": "square_cut",
    "gravure_carre": "square_engraving",
    "alarmes": "alarms",
    "brm_15_ans": "brm_15_years",
    "examen": "exam",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS mission_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_id TEXT NOT NULL,
    title TEXT NOT NULL,
    started TEXT NOT NULL,
    finished TEXT NOT NULL,
    points INTEGER NOT NULL,
    total INTEGER NOT NULL,
    corrections TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mission_actions (
    run_id INTEGER NOT NULL REFERENCES mission_runs(id),
    seq INTEGER NOT NULL,
    name TEXT NOT NULL,
    args TEXT NOT NULL,
    ok INTEGER NOT NULL,
    message TEXT NOT NULL,
    state TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS kerf_measures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    job TEXT NOT NULL,
    material TEXT NOT NULL,
    pieces INTEGER NOT NULL,
    piece_mm REAL NOT NULL,
    speed REAL NOT NULL,
    power_max REAL NOT NULL,
    focus INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    measured_mm REAL,
    kerf_mm REAL
);
CREATE TABLE IF NOT EXISTS ramp_reads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    job TEXT NOT NULL,
    material TEXT NOT NULL,
    length_mm REAL NOT NULL,
    rise_mm REAL NOT NULL,
    speed REAL NOT NULL,
    power_max REAL NOT NULL,
    focus INTEGER NOT NULL,
    focus_offset_mm REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS cuts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    job TEXT NOT NULL,
    material TEXT NOT NULL,
    layer INTEGER NOT NULL,
    speed REAL NOT NULL,
    power_max REAL NOT NULL,
    power_min REAL NOT NULL,
    passes INTEGER NOT NULL,
    focus INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    air INTEGER NOT NULL DEFAULT 1,
    run_id INTEGER,
    interval REAL
);
CREATE TABLE IF NOT EXISTS refusals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    name TEXT NOT NULL,
    args TEXT NOT NULL,
    message TEXT NOT NULL,
    state TEXT NOT NULL
);
"""


GROUPED = ("jog", "jog_z")  # actions whose repeated presses are grouped


def group_repeats(actions: list[Action]) -> list[Action]:
    """Group the repeated presses of an arrow key: successful ``GROUPED`` actions, identical
    (same parameters) and in a row, become a single one, with "×n" as the last parameter. A
    single action stays as it is; ``Action.matches`` (start of the parameters) still works on
    a grouped action."""
    grouped: list[Action] = []
    count = 0
    for action in actions:
        last = grouped[-1] if grouped else None
        if (
            last is not None and count > 0 and action.name in GROUPED and action.ok
            and (action.name, action.args) == (last.name, last.args)
        ):  # fmt: skip
            count += 1
            grouped[-1] = action  # the "after" state is the one of the last press
            continue
        if count > 1:
            grouped[-1] = _with_count(grouped[-1], count)
        grouped.append(action)
        count = 1 if action.name in GROUPED and action.ok else 0
    if count > 1:
        grouped[-1] = _with_count(grouped[-1], count)
    return grouped


def _with_count(action: Action, count: int) -> Action:
    return Action(action.name, (*action.args, f"×{count}"), action.ok, action.message,
                  action.state)  # fmt: skip


class JournalError(RuntimeError):
    """Log that cannot be opened or written (message in French)."""


@dataclass(frozen=True)
class MissionRow:
    """A scored mission, read from the log."""

    id: int
    mission_id: str
    title: str
    started: str
    finished: str
    points: int
    total: int
    corrections: list[str]


@dataclass(frozen=True)
class CutRow:
    """A cut attempt, read from the log."""

    id: int
    at: str
    job: str
    material: str
    layer: int
    speed: float
    power_max: float
    power_min: float
    passes: int
    focus: bool
    outcome: str  # name of an ``Outcome`` (THROUGH, NOT_THROUGH, BURNT)
    air: bool = True  # air assist at start
    run_id: int | None = None  # mission during which the attempt was made
    interval: float | None = None  # Fill engraving: interval (mm); cut: None

    @property
    def outcome_text(self) -> str:
        """Readable result: an engraving result for an engraving attempt, a cut result otherwise."""
        kind = EngraveOutcome if self.interval is not None else Outcome
        member = kind.__members__.get(self.outcome)
        return tr(member.value) if member is not None else self.outcome


def default_path() -> Path:
    """Default location: local user folder, never synchronised."""
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / "simbrm" / "journal.sqlite"


def _stamp(moment: datetime | None = None) -> str:
    """Local time with its offset (no ambiguity when the clocks change)."""
    return (moment or datetime.now()).astimezone().isoformat(timespec="seconds")


class Journal:
    """The open log (the database is created on first use)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            folder = self.path.parent
            raise JournalError(
                tr("{folder} : dossier impossible à créer ({error})", folder=folder, error=error)
            ) from error
        db = None
        try:
            db = sqlite3.connect(self.path)
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, SCHEMA_VERSION):
                raise JournalError(
                    tr(
                        "{path} : journal de version {version}, version {expected} attendue",
                        path=self.path, version=version, expected=SCHEMA_VERSION,
                    )
                )  # fmt: skip
            db.executescript(SCHEMA)
            columns = {row[1] for row in db.execute("PRAGMA table_info(cuts)")}
            if "air" not in columns:  # database from an older version: column added
                db.execute("ALTER TABLE cuts ADD COLUMN air INTEGER NOT NULL DEFAULT 1")
            if "run_id" not in columns:  # database from an older version: column added
                db.execute("ALTER TABLE cuts ADD COLUMN run_id INTEGER")
            if "interval" not in columns:  # database from an older version: column added
                db.execute("ALTER TABLE cuts ADD COLUMN interval REAL")
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            db.commit()
        except (sqlite3.Error, JournalError) as error:
            if db is not None:
                db.close()  # on Windows, otherwise the file stays locked
            if isinstance(error, JournalError):
                raise
            raise JournalError(
                tr("{path} : journal illisible ({error})", path=self.path, error=error)
            ) from error
        self._db = db

    def close(self) -> None:
        self._db.close()

    def _write(self, sql: str, rows: list[tuple]) -> list[int]:
        """Run a write (several rows) in a transaction; JournalError if the database refuses.
        Return the number of each added row."""
        try:
            with self._db:
                return [self._db.execute(sql, row).lastrowid for row in rows]
        except sqlite3.Error as error:
            raise JournalError(
                tr("{path} : journal non écrit ({error})", path=self.path, error=error)
            ) from error

    # --- Writing ------------------------------------------------------------------------------

    def record_mission(
        self, mission: Mission, score: Score, actions: list[Action], started: datetime,
        cut_ids: list[int] | None = None,
    ) -> int:
        """Record a scored mission, its action log and the link to its cut attempts
        (``cut_ids``), in a single transaction; return its number."""
        try:
            with self._db:
                run_id = self._db.execute(
                    "INSERT INTO mission_runs (mission_id, title, started, finished, points, "
                    "total, corrections) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        mission.id, mission.title, _stamp(started), _stamp(), score.points,
                        score.total, json.dumps(score.corrections, ensure_ascii=False),
                    ),
                ).lastrowid  # fmt: skip
                self._db.executemany(
                    "INSERT INTO mission_actions (run_id, seq, name, args, ok, message, state) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            run_id,
                            seq,
                            a.name,
                            json.dumps(list(a.args), ensure_ascii=False),
                            int(a.ok),
                            a.message,
                            a.state,
                        )  # fmt: skip
                        for seq, a in enumerate(group_repeats(actions))
                    ],
                )
                self._db.executemany(
                    "UPDATE cuts SET run_id = ? WHERE id = ?",
                    [(run_id, cut) for cut in cut_ids or []],
                )
        except sqlite3.Error as error:
            raise JournalError(
                tr("{path} : journal non écrit ({error})", path=self.path, error=error)
            ) from error
        return run_id

    def record_cuts(self, job: str, material: str, layers: list[Layer], focus: bool,
                    outcomes: list[Outcome | EngraveOutcome], air: bool = True,
                    intervals: list[float | None] | None = None) -> list[int]:  # fmt: skip
        """Record the layers of a cut or engraving attempt (a single transaction);
        ``intervals``: interval of each engraved layer, None for a cut layer.
        Return their numbers."""
        stamp = _stamp()
        intervals = intervals or [None] * len(layers)
        return self._write(
            "INSERT INTO cuts (at, job, material, layer, speed, power_max, power_min, passes, "
            "focus, outcome, air, interval) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    stamp,
                    job,
                    material,
                    layer.index,
                    layer.speed,
                    layer.power_max,
                    layer.power_min,
                    layer.passes,
                    int(focus),
                    outcome.name,
                    int(air),
                    interval,
                )  # fmt: skip
                for layer, outcome, interval in zip(layers, outcomes, intervals, strict=True)
            ],
        )

    def record_cut(
        self, job: str, material: str, layer: Layer, focus: bool, outcome: Outcome,
        air: bool = True,
    ) -> int:
        """Record a cut attempt of one layer (air assist on unless stated otherwise);
        return its number."""
        return self.record_cuts(job, material, [layer], focus, [outcome], air=air)[0]

    def record_refusal(self, action: Action) -> int:
        """Record an action refused by the machine outside a mission."""
        return self._write(
            "INSERT INTO refusals (at, name, args, message, state) VALUES (?, ?, ?, ?, ?)",
            [(_stamp(), action.name, json.dumps(list(action.args), ensure_ascii=False),
              action.message, action.state)],  # fmt: skip
        )[0]

    def refusals(self, limit: int = 20) -> list[tuple[str, Action]]:
        """Last refusals outside a mission, most recent first: (time, action)."""
        rows = self._db.execute(
            "SELECT at, name, args, message, state FROM refusals ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            (at, Action(name, tuple(json.loads(args)), False, message, state))
            for at, name, args, message, state in rows
        ]

    def record_kerf(
        self, job: str, material: str, pieces: int, piece_mm: float, layer: Layer, focus: bool,
        outcome: Outcome, measured_mm: float | None, kerf_mm: float | None,
    ) -> int:  # fmt: skip
        """Record a kerf comb measurement; return its number."""
        return self._write(
            "INSERT INTO kerf_measures (at, job, material, pieces, piece_mm, speed, power_max, "
            "focus, outcome, measured_mm, kerf_mm) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    _stamp(), job, material, pieces, piece_mm, layer.speed, layer.power_max,
                    int(focus), outcome.name, measured_mm, kerf_mm,
                )
            ],
        )[0]  # fmt: skip

    def record_ramp(
        self, job: str, material: str, length_mm: float, rise_mm: float, layer: Layer,
        focus: bool, focus_offset_mm: float,
    ) -> int:  # fmt: skip
        """Record a focus ramp reading; return its number."""
        return self._write(
            "INSERT INTO ramp_reads (at, job, material, length_mm, rise_mm, speed, power_max, "
            "focus, focus_offset_mm) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    _stamp(), job, material, length_mm, rise_mm, layer.speed, layer.power_max,
                    int(focus), focus_offset_mm,
                )
            ],
        )[0]  # fmt: skip

    # --- Reading ------------------------------------------------------------------------------

    def ramp_reads(self, limit: int = 20) -> list[tuple]:
        """Last ramp readings, most recent first: (time, material, length, shim, autofocus,
        offset)."""
        return self._db.execute(
            "SELECT at, material, length_mm, rise_mm, focus, focus_offset_mm FROM ramp_reads "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def kerf_measures(self, limit: int = 20) -> list[tuple]:
        """Last kerf measurements, most recent first: (time, material, strips, width, speed,
        power, autofocus, result, measured, kerf)."""
        return self._db.execute(
            "SELECT at, material, pieces, piece_mm, speed, power_max, focus, outcome, "
            "measured_mm, kerf_mm FROM kerf_measures ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def missions(self, limit: int = 20) -> list[MissionRow]:
        """Last scored missions, most recent first."""
        rows = self._db.execute(
            "SELECT id, mission_id, title, started, finished, points, total, corrections "
            "FROM mission_runs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            MissionRow(row[0], LEGACY_MISSION_IDS.get(row[1], row[1]), *row[2:7],
                       json.loads(row[7]))
            for row in rows
        ]  # fmt: skip

    def actions(self, run_id: int) -> list[Action]:
        """Action log of a scored mission, in order, read back as recorded (repeated presses of
        an arrow key grouped, "×n")."""
        rows = self._db.execute(
            "SELECT name, args, ok, message, state FROM mission_actions WHERE run_id = ? "
            "ORDER BY seq",
            (run_id,),
        ).fetchall()
        return [
            Action(name, tuple(json.loads(args)), bool(ok), message, state)
            for name, args, ok, message, state in rows
        ]

    def cuts(self, limit: int = 20) -> list[CutRow]:
        """Last cut attempts, most recent first."""
        rows = self._db.execute(
            "SELECT id, at, job, material, layer, speed, power_max, power_min, passes, focus, "
            "outcome, air, run_id, interval FROM cuts ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            CutRow(*row[:9], bool(row[9]), row[10], bool(row[11]), row[12], row[13])
            for row in rows
        ]


def _when(stamp: str) -> str:
    """"2026-11-11T05:40:00+01:00" → "2026-11-11 05:40:00" (local time)."""
    return stamp.replace("T", " ")[:19]


def journal_text(journal: Journal, limit: int = 20) -> str:
    """The log as plain text, for the « Journal » window (most recent first): each mission
    with its corrections, each attempt with its settings and its result."""
    lines = [tr("Missions corrigées :")]
    for m in journal.missions(limit):
        lines.append(
            "  "
            + tr(
                "{when} — {title} : {points} / {total}",
                when=_when(m.finished), title=m.title, points=m.points, total=m.total,
            )
        )  # fmt: skip
        lines += [f"      • {text}" for text in m.corrections]
    if len(lines) == 1:
        lines.append("  " + tr("(aucune)"))
    lines += ["", tr("Essais de découpe :")]
    labels = {m.id: m.label for m in load_materials().values()}  # readable name of the material
    groups = _cut_groups(journal.cuts(limit * GROUP_ROWS))[:limit]
    for group in groups:
        first = group[0]
        material = labels.get(first.material, first.material)
        if len(group) > GROUP_DETAIL:  # a test grid: one summary block
            # Counted by readable text: a burnt engraving is not a burnt cut.
            counts: dict[str, int] = {}
            for c in group:
                counts[c.outcome_text] = counts.get(c.outcome_text, 0) + 1
            summary = ", ".join(f"{n} {text}" for text, n in counts.items())
            lines.append(
                "  "
                + tr(
                    "{when} — {job}, {material} : {count} calques : {summary}",
                    when=_when(first.at), job=first.job, material=material, count=len(group),
                    summary=summary,
                )
            )  # fmt: skip
            continue
        for c in group:
            layer = Layer(c.layer, speed=c.speed, power_max=c.power_max, passes=c.passes)
            lines.append(
                "  "
                + tr(
                    "{when} — {job}, calque {layer}, {material} : {settings}",
                    when=_when(c.at), job=c.job, layer=c.layer, material=material,
                    settings=settings_text(layer),
                )
                + ("" if c.focus else tr(", sans autofocus"))
                + ("" if c.air else tr(", sans air assisté"))
                + (
                    tr(", intervalle {interval:g} mm", interval=c.interval)
                    if c.interval is not None else ""
                )
                + f" → {c.outcome_text}"
            )  # fmt: skip
    if not groups:
        lines.append("  " + tr("(aucun)"))
    lines += ["", tr("Rampes de focale :")]
    ramps = journal.ramp_reads(limit)
    for at, material_id, length, rise, focus, offset in ramps:
        lines.append(
            "  "
            + tr(
                "{when} — {material}, ligne de {length:g} mm, cale de {rise:g} mm",
                when=_when(at), material=labels.get(material_id, material_id), length=length,
                rise=rise,
            )
            + ("" if focus else tr(", sans autofocus"))
            + tr(" : écart de mise au point {offset:+.1f} mm", offset=offset)
        )  # fmt: skip
    if not ramps:
        lines.append("  " + tr("(aucune)"))
    lines += ["", tr("Mesures de kerf :")]
    measures = journal.kerf_measures(limit)
    for at, material_id, pieces, piece, speed, power, _focus, outcome, measured, kerf in measures:
        material = labels.get(material_id, material_id)
        head = "  " + tr(
            "{when} — {material}, {pieces} bandes de {piece:g} mm, {speed:g} mm/s, {power:.0f} %",
            when=_when(at), material=material, pieces=pieces, piece=piece, speed=speed,
            power=power,
        )  # fmt: skip
        if measured is None:
            lines.append(
                head
                + tr(" : bandes non détachées ({outcome})", outcome=tr(Outcome[outcome].value))
            )
        else:
            lines.append(
                head
                + tr(
                    " : {measured:.2f} mm mesurés, kerf {kerf:.3f} mm",
                    measured=measured, kerf=kerf,
                )
            )  # fmt: skip
    if not measures:
        lines.append("  " + tr("(aucune)"))
    return "\n".join(lines)


# Attempts of the same cut (same time, same job): beyond GROUP_DETAIL layers, a single
# summary block; at most GROUP_ROWS rows read per cut (10 × 10 grid).
GROUP_DETAIL = 3
GROUP_ROWS = 100


def _cut_groups(cuts: list[CutRow]) -> list[list[CutRow]]:
    """Group the attempts of the same cut, in order (most recent first)."""
    groups: list[list[CutRow]] = []
    for cut in cuts:
        if groups and (groups[-1][0].at, groups[-1][0].job) == (cut.at, cut.job):
            groups[-1].append(cut)
        else:
            groups.append([cut])
    for group in groups:
        group.sort(key=lambda c: c.layer)
    return groups
