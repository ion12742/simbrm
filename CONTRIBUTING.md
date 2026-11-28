# Contributing

## Set up

Windows, Python 3.12, from the repository root:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install ".[dev]"
```

## Check

```powershell
powershell -ExecutionPolicy Bypass -File tools/check.ps1
```

The script runs `ruff check src tests`, then `pytest` without a screen
(`QT_QPA_PLATFORM=offscreen`). Both must pass before a pull request.

## Rules

- Style: `ruff check` with the settings of `pyproject.toml` (line length 100).
- Tests: every module has its tests in `tests/`; a bug fix comes with a test that fails
  without it.
- A fact about the machine or the Ruida protocol carries its source, or the word "assumed".
- The core (`core/`) does not depend on a specific machine: machine data goes in
  `machines/<machine>/`.
- The UDP server listens on `127.0.0.1` only.
- One pull request per topic.
