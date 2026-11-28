# Architecture of the BRM Pro 1300 simulator

## 1. Goal and scope

1. Goal: learn to use the real BRM Pro 1300 CO₂ laser cutter as faithfully as possible, then cut quickly and without mistakes on the real machine.
2. Everything runs on a Windows PC: LightBurn (official BRM profile) and the Python simulator with its PySide6 interface.
3. The simulator imitates the screen and keys of the RD320-N panel of the BRM manual (34 keys, including the numeric keypad and the Focus key, assumed), the head motion during the job, the result on the sheet, and it reports each parameter or procedure mistake.
4. It includes calibration tools (material test grid, focus ramp, kerf comb) and sheets of different thicknesses.
5. Extensible: a machine is an added profile (other lasers, later possibly a CNC).
6. Out of scope: driving a real machine, electronic hardware.

## 2. Processing chain (as coded)

```
LightBurn (BRM profile, Ruida device over Ethernet/UDP, address 127.0.0.1)
  │ scrambled UDP packets + checksum
  ▼
inputs/ruida_udp.py  RuidaUdpServer (ports 50200 data, 50207 "jog", 127.0.0.1 only)
  │   RuidaProtocol: ACK/NAK, scrambling key, replies to memory reads (DA 00),
  │   real-time commands (D8 pause/resume/stop, D9 10 moves of "Frame"),
  │   file bytes joined up to D7 (end of file)
  │                                 ┌── .rd file opened or dropped (input B, inputs/ruida_file.py)
  ▼                                 ▼
protocols/ruida  scramble → parser (bytes → typed commands of commands.py)
  ▼
inputs/ruida_job.py  commands → Job (core/job.py: Line/Fill layers, paths, speeds,
  │                  powers, passes, origin Absolute Coords / Current Position /
  │                  User Origin)
  ▼
ui/window_link.py  receive_job → MainWindow.load()   "Send": loaded; "Start": then Start
                   receive_controls → Machine.pause/resume/stop_from_lightburn   (D8 02/03/01)
                   receive_moves → Machine.frame_from_lightburn                  (D9 10, D9 60)
  ▼
core/machine.py  Machine: states (off, not homed, waiting for Enter, ready, framing,
  │              manual move, cutting, pause, finished, alarm), motion (core/motion.py),
  │              peripherals, sheet, file memory
  │              ◄── panel keys (core/panel*.py ← panel.yaml), side panel, menus
  ▼ clock ui/simulation.py (×1, ×10, step by step)
ui/bed.py (bed, head, paths)   ui/panel.py + ui/screen.py (screen and keys)
sim/material_model.py (through, not through, burnt)   checks/ (error checker, before sending)
  ▼
missions/ (instructions, grading, score)   storage/ (SQLite journal, HTML report, technical log)
```

The replies to LightBurn come from the same `RuidaProtocol`: state, head position and
number of files read from `Machine`; free memory, a fixed plausible value (`FLASH_BYTES`).
Input C (G-code, `inputs/gcode.py`) exists and is tested, but is not offered in the window.

The UDP server uses the Qt sockets (`QUdpSocket`) and runs in the Qt event loop: there is no
Python thread. A received job reaches the window through Qt signals.

## 3. Modules (package `simbrm`, folder `src/simbrm`)

| Module | Role |
| --- | --- |
| `__main__` | Entry point `simbrm` / `python -m simbrm`: technical log, language, theme, window construction (`build_window`), settings |
| `locale` | `en.yaml`: the English texts, indexed by the French text |
| `texts` | Language: `tr()` (French in the code, English in `locale/en.yaml`), `N_()`, `pick()` for the `{fr, en}` fields of the YAML files; decimal comma or point |
| `core.job` | Common job model: `Job`, `Layer` (Line/Fill, speed, powers, passes), paths and segments |
| `core.fill` | Fill engraving: scanning at the interval |
| `core.motion` | Motion: per-axis accelerations, speeds, estimated time |
| `core.machine` | State machine (with `machine_types`, `machine_power`, `machine_peripherals`, `machine_sheet`): power-on, emergency stop, homing, framing, cutting, pause, end, alarms, peripherals, sheet, file memory |
| `core.profile` | Machine profile (`machines/<machine>/profile.yaml`): work area, speeds, tube, side panel labels |
| `core.panel`, `panel_state`, `panel_menus` | Control panel described by `panel.yaml`: keys, screen, Speed/Power dialogs, Layer set, Menu and File menus |
| `core.sheet` | Sheet on the bed: material, size, position |
| `protocols.ruida` | Ruida protocol: scrambling (`scramble`), numbers (`codec`), commands (`commands`), reading (`parser`), writing of the sample files (`encoder`, `samples`) |
| `inputs.ruida_udp` | Virtual Ruida controller (input A, opens network ports, 127.0.0.1 only) |
| `inputs.ruida_file` | `.rd` file (input B) |
| `inputs.ruida_job` | Ruida commands → `Job` (the core does not depend on the protocol) |
| `inputs.gcode` | Simplified G-code (input C, fallback) |
| `inputs.rd_inspect` | Tool `python -m simbrm.inputs.rd_inspect file.rd` (the former command `simbrm.inspect` is kept) |
| `sim.material_model` | Material model: energy per millimetre, "through" and "burnt" thresholds, engraving, accumulated energy |
| `materials` | `materials.yaml`: materials (`{fr, en}` names), thresholds, sources |
| `machines.brm_pro_1300` | `profile.yaml`, `panel.yaml`, `cards.yaml`, `guide.yaml`, `missions/*.yaml`; optional real `.rd` projects in `projects/` |
| `checks` | Error checker (`rules`) and "before sending" list (`before_sending`) |
| `calibration` | Material test grid, kerf comb, focus ramp |
| `missions` | Missions (`mission`): setup, expected results, grading, score, exam; guided training (`guide`) |
| `help.cards` | Parameter cards (English and French name, place in LightBurn, effect, source) |
| `storage` | SQLite journal of tests and scores (`journal`), HTML session report (`report`), technical log and unexpected errors (`techlog`) |
| `ui.main_window` | Main window; methods grouped in the mixins `window_calibration`, `window_journal`, `window_link`, `window_settings`, `window_sheet` |
| `ui.bed` | Bed view (QGraphicsView): sheet, head, paths, frame |
| `ui.panel`, `ui.screen`, `ui.keys` | Machine panel: screen (manual p.34) and keys (p.32) |
| `ui.side_panel`, `ui.peripherals` | Side panel (emergency stop, keys, reset no. 2) and peripherals |
| `ui.results`, `ui.checklist` | "Check and material" (result, alerts) and "Before sending" |
| `ui.missions`, `ui.guide` | "Missions" (and exam) and "Training" tabs |
| `ui.calibration`, `ui.cards`, `ui.about` | Calibration and sheet dialogs, cards, shortcuts and about |
| `ui.simulation`, `ui.theme` | Simulation clock; forced light palette and icon |

Dependencies: `core` only imports `core` and `texts` (test `tests/test_brm_texts.py`);
`inputs` and `protocols` do not know the interface (no widgets; `ruida_udp` uses the Qt
sockets); everything specific to the BRM is in `machines/brm_pro_1300/` (YAML).

## 4. Course of a session

1. The user starts the simulator: the virtual BRM is already powered on (assumed); the LightBurn link is off, unless it was checked when the window was last closed ("Link › Receive from LightBurn").
2. The user homes the machine (Reset, then Enter). The complete power-on sequence (emergency stop, keys, reset no. 2) is the subject of mission 1 and of the guided training; a forgotten step is reported.
3. The user places a virtual sheet: material, real thickness, position on the bed.
4. In LightBurn, the user prepares the job and clicks Send (loaded) or Start (loaded, then started), or saves an `.rd` file and opens it.
5. The simulator decodes the job; the error checker runs the checks before cutting; the panel shows the file.
6. The user runs the autofocus, then Frame: the head draws the frame on the bed view; a drawing outside the sheet is reported.
7. The user presses Start: the head moves at real speed, the path appears, the time is shown; mistakes during the job are shown.
8. End: result on the sheet (through, not through, burnt), report, score for a mission, record in the journal.

## 5. Extensibility: adding a machine

1. Each machine is a folder in `machines/` with its YAML files (profile, panel, cards, training, missions). So far, no Python class specific to a machine has been needed.
2. The profile describes: work area, maximum speeds and accelerations, recommended cutting speed, tube power, lenses and focal distance, autofocus, peripherals, start-up order, controller type, panel layout and menus (`panel.yaml`). The error rules are in `checks/`, common to all machines.
3. Controller type: Ruida (BRM, then other Ruida machines); GRBL (diode lasers) later: only the G-code input exists, without a GRBL profile.
4. Rule: the core (job, motion, state machine, error checker) does not depend on any specific machine.

## 6. Input data

- BRM Pro 1300 data sheet, BRM knowledge base, official BRM LightBurn profile (`.lbvendor`) and material library (`.clb`, CC BY-NC 4.0, see `NOTICE`).
- BRM manual (RD320-N controller, panel, keys, screen, p.32 to 43); a user guide for the machine; study of the Ruida protocol based on MeerK40t (MIT license, see `docs/RUIDA_PROTOCOL.md`).
- Real cutting tests on the machine, used to calibrate the material model (sources in `materials/materials.yaml`).

## 7. Risks and limits

1. The Ruida protocol is not documented: it is rebuilt from MeerK40t and from real LightBurn captures; the `.rd` file (input B) and G-code (input C) are fallbacks.
2. The material model is never more accurate than the measurements behind it.
3. The panel and screen follow the BRM manual (RD320-N controller, p.32 to 43); the Focus key and several gestures are still to be confirmed on the real machine (marked "assumed" in the code).
