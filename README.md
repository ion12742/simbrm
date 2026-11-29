# simbrm

A PC simulator of the BRM Pro 1300 CO₂ laser cutter, for learning to use the real machine.
It receives jobs from LightBurn like the real controller does.

Version française : [README.fr.md](README.fr.md).

## What it does

- Emulates a Ruida controller over UDP on `127.0.0.1` (ports 50200 and 50207). LightBurn
  detects it as an RDC6445G; Send, Start and Frame work. Pause, resume and stop codes are
  handled but not yet confirmed on a capture.
- Reads `.rd` files saved by LightBurn (open or drag and drop).
- Shows the RD320-N control panel of the machine: screen and keys, with the English texts of
  the real panel.
- Animates the bed: head motion at the real speed, paths, frame, sheet on the bed.
- Estimates the result on the sheet with a simple material model (cut through, not through,
  burnt, engraved) and checks the settings and the procedure before and during the job.
- Offers training missions with a score, an exam, guided training, calibration tools
  (material test grid, kerf comb, focus ramp) and a session log.
- Interface in English or French (menu "Langue / Language").

## Requirements

- Windows and Python 3.12 (from python.org, with the `py` launcher). Other systems are not
  tested.
- LightBurn is optional: `.rd` files can be opened without it.

## Install and run

In PowerShell, from the repository root:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install .
.venv\Scripts\simbrm
```

`simbrm` is also available on the `PATH` once the environment is activated
(`.venv\Scripts\Activate.ps1`).

Or use the launcher script, which creates `.venv` and installs the packages the first time:

```powershell
powershell -ExecutionPolicy Bypass -File tools/run_simulator.ps1
```

Add `-DryRun` to check the environment without opening the window. `-ExecutionPolicy Bypass`
applies to this run only.

The journal, the settings and the technical log are written to `%LOCALAPPDATA%\simbrm`.

## Connect LightBurn

1. In the simulator, check "Link › Receive from LightBurn (127.0.0.1)".
2. In LightBurn, create a device: Ruida, connection Ethernet/UDP, address `127.0.0.1`.
3. Home the virtual machine (Reset key, then Enter), then use Send or Start in LightBurn.

Only one program can listen on port 50200. If the port is already in use, close the other
program (often a second simulator), then check the menu again.

## Development

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install ".[dev]"
.venv\Scripts\python -m ruff check src tests
$env:QT_QPA_PLATFORM = "offscreen"; .venv\Scripts\python -m pytest -q
```

The check script runs both steps (style, then tests without a screen):

```powershell
powershell -ExecutionPolicy Bypass -File tools/check.ps1
```

Code layout and data flow: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Ruida protocol
notes: [docs/RUIDA_PROTOCOL.md](docs/RUIDA_PROTOCOL.md). How to contribute:
[CONTRIBUTING.md](CONTRIBUTING.md).

## Known limits

- Many machine values are assumed (marked "assumed" in the code and the data files) and still
  have to be confirmed on the real machine: accelerations, scrambling key of the real BRM,
  some panel gestures, material thresholds.
- The material model is simple and only as accurate as the measurements behind it.
- Missions 7 and 8 need two real BRM project files that are not provided; without them, these
  missions are left out.
- The simulator does not replace the hands-on training on the real machine.
- Things that did not work, and what to do instead: [docs/PITFALLS.md](docs/PITFALLS.md).
- Step-by-step user guide with screenshots: [docs/en/GUIDE.md](docs/en/GUIDE.md) (French: [docs/GUIDE.md](docs/GUIDE.md)).

## License

Apache License 2.0: see [LICENSE](LICENSE). Third-party material (MeerK40t, MIT; values of the
BRM material library, CC BY-NC 4.0) and trademarks: see [NOTICE](NOTICE).
