"""Technical log and unexpected errors.

- **Technical log**: ``%LOCALAPPDATA%\\simbrm\\simulator.log``, next to the score log.
  Limited size: 1 MB per file, two old ones kept (``simulator.log.1`` and ``.2``), so 3 MB at
  most. It records the start, the LightBurn link, reading errors and unexpected errors with
  their detail (call stack), for whoever has to fix them. The student only sees a clear
  message in French.
- **Unexpected error**: ``install_excepthook`` replaces ``sys.excepthook``. PySide6 passes
  through it the errors raised in the functions called by the interface: the simulator does
  not close, the error is recorded in the technical log and a message is shown.

Only the Python standard library (``logging``): no new package.
"""

import logging
import os
import sys
import traceback
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path

from simbrm.storage.journal import default_path
from simbrm.texts import tr

LOG_FILE = "simulator.log"
MAX_BYTES = 1_000_000  # 1 MB per file
BACKUPS = 2  # old files kept
LOGGER = "simbrm"


def log_path() -> Path:
    """Location of the technical log: the local folder of the score log."""
    return default_path().parent / LOG_FILE


class _HomeHidingFormatter(logging.Formatter):
    """Replace the user's home folder (which contains their name) with "~": the log can be
    attached to a help request without personal data."""

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        home = str(Path.home())
        return text.replace(home, "~").replace(home.replace("\\", "/"), "~")


def setup_logging(path: Path | None = None) -> logging.Logger:
    """Open the technical log (only once); return the "simbrm" logger.

    Folder that cannot be created or file that cannot be opened: the simulator still works,
    without a technical log (nothing is raised)."""
    logger = logging.getLogger(LOGGER)
    logger.setLevel(logging.INFO)
    target = path or log_path()
    for handler in list(logger.handlers):
        if isinstance(handler, RotatingFileHandler):
            if handler.baseFilename == os.path.abspath(target):
                return logger  # already open
            logger.removeHandler(handler)
            handler.close()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            target, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8"
        )
    except OSError:
        return logger
    handler.setFormatter(
        _HomeHidingFormatter("%(asctime)s [%(process)d] %(levelname)s %(message)s")
    )
    logger.addHandler(handler)
    return logger


def close_logging() -> None:
    """Close the technical log (end of the program, tests)."""
    logger = logging.getLogger(LOGGER)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


def unexpected_error_text(error: BaseException) -> str:
    """The message shown to the student for an unexpected error."""
    return tr(
        "Une erreur inattendue s'est produite. Le simulateur continue, mais la dernière "
        "action n'a peut-être pas abouti.\n\n"
        "Cause : {kind} : {error}\n\n"
        "Le détail est noté dans le journal technique :\n{path}",
        kind=type(error).__name__, error=error, path=log_path(),
    )


def install_excepthook(show: Callable[[str], None]) -> None:
    """Unexpected errors: recorded in the technical log, then ``show(message)``.

    An error in ``show`` itself triggers nothing more (no loop); while a message is open,
    the following errors are only recorded. Ctrl+C keeps its usual effect."""
    logger = logging.getLogger(LOGGER)
    showing = []  # not empty while a message is open

    def hook(kind, error, trace) -> None:
        if issubclass(kind, KeyboardInterrupt):
            sys.__excepthook__(kind, error, trace)
            return
        detail = "".join(traceback.format_exception(kind, error, trace))
        logger.error("erreur inattendue\n%s", detail)
        if showing:
            # A message is already open (the simulation keeps running behind a modal box):
            # the error is only recorded, no stacked boxes.
            return
        showing.append(True)
        try:
            show(unexpected_error_text(error))
        except Exception:  # noqa: BLE001 (the message must not crash the program)
            logger.exception("message d'erreur impossible à afficher")
        finally:
            showing.clear()

    sys.excepthook = hook
