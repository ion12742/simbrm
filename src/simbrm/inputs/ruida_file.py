"""Input B: reading of a .rd file saved by LightBurn (or RDWorks).

The file is unscrambled (key guessed by histogram, or a known key such as 0x88 if it reads
better), read command by command, then converted into a job (core/job.py). Nothing crashes
on a damaged file: the problems are gathered in ``RdFile.warnings``, each one only once.
"""

from dataclasses import dataclass, field
from pathlib import Path

from simbrm.core.job import Job
from simbrm.inputs.ruida_job import job_from_ruida
from simbrm.protocols.ruida.commands import Command, Unknown
from simbrm.protocols.ruida.parser import parse_scrambled
from simbrm.texts import N_, tr

# Beyond this share of unknown commands, the file does not look like a .rd file.
# Assumed: a real LightBurn file contains a few commands we do not know yet, but not a
# majority.
UNKNOWN_SHARE_LIMIT = 0.5
# Maximum size of a job, opened file or received over the link (bytes): beyond it, rejected
# (a real cutting file is much smaller; the window must not freeze).
MAX_JOB_BYTES = 64 * 1024 * 1024
MAX_JOB_TEXT = N_("plus de 64 Mo")  # MAX_JOB_BYTES as text, translated by tr() at display


@dataclass
class RdFile:
    """A .rd file that has been read."""

    path: Path
    magic: int | None
    magic_guessed: bool
    commands: list[Command]
    job: Job
    warnings: list[str] = field(default_factory=list)
    looks_like_ruida: bool = True

    @property
    def unknown_count(self) -> int:
        """Number of unrecognised commands."""
        return sum(isinstance(c, Unknown) for c in self.commands)


def load_rd_bytes(data: bytes, path: Path = Path("")) -> RdFile:
    """Bytes of a .rd file → ``RdFile`` (no exception on the content)."""
    parsed = parse_scrambled(data)
    # The parser reports the guessed key as the first warning (if it found one): here it is
    # information, shown with the key, not a problem.
    warnings = parsed.warnings[1:] if parsed.magic is not None else list(parsed.warnings)
    job = job_from_ruida(parsed.commands, name=path.name, report_unknown=False)
    warnings += job.warnings
    rd = RdFile(path, parsed.magic, True, parsed.commands, job, warnings)

    if not parsed.commands:
        rd.warnings.append(tr("fichier vide"))
        rd.looks_like_ruida = False
    elif rd.unknown_count > UNKNOWN_SHARE_LIMIT * len(parsed.commands):
        rd.looks_like_ruida = False
    if path.suffix and path.suffix.lower() != ".rd":
        rd.looks_like_ruida = False
    if not rd.looks_like_ruida and parsed.commands:
        rd.warnings.insert(
            0,
            tr(
                "ce fichier ne ressemble pas à un fichier Ruida (.rd) : {unknown} commandes "
                "inconnues sur {total}",
                unknown=rd.unknown_count, total=len(parsed.commands),
            ),
        )  # fmt: skip
    return rd


def load_rd(path: str | Path) -> RdFile:
    """Read a .rd file from disk.

    Raises ``FileNotFoundError`` (file not found), ``IsADirectoryError`` (it is a folder) or
    another ``OSError`` (permissions…): the caller shows a message. The content itself never
    makes the reading crash.
    """
    path = Path(path)
    if path.is_dir():
        raise IsADirectoryError(tr("{path} est un dossier, pas un fichier", path=path))
    if not path.exists():
        raise FileNotFoundError(tr("{path} : fichier introuvable", path=path))
    return load_rd_bytes(path.read_bytes(), path)
