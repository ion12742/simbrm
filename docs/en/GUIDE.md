# User guide of the BRM simulator

This guide follows the Fab Lab ULB procedure for the **BRM Pro 1300** laser cutter, step by
step, in the simulator. To install and start it: [`README.md`](README.md), "For users".
French version: [`docs/GUIDE.md`](../GUIDE.md).

Sources: **[M p.N]** = BRM manual, page N; **[FL]** = Fab Lab ULB guide (details in
`docs/SOURCES_FABLAB.md` §4, in French). What is marked **assumed** has not been checked on the
real machine yet.

To show the simulator in English: menu **Langue / Language › English**, then start it again.
The machine panel and its screen are in English in both languages, as on the real BRM.

The captures are made again, from the root of the repository, by
`$env:PYTHONPATH="src"; .\.venv\Scripts\python.exe tools/screenshots.py --guide-en`
(folder `docs/en/guide/`).

## 1. The window

![Window at start](guide/guide-1.png)

- **On the left, three tabs**: "Missions" (guided exercises with instructions and a score,
  § 5), "Training" (guided training) and "Before sending" (checklist before sending a job).
  Drag the column separators to resize them; what does not fit in the window scrolls
  (nothing is cut off). Menu **Help**: parameter sheets, keyboard shortcuts, about
  (version, sources, licenses).
- **In the middle, the bed**, 1300 × 900 mm [FL], seen from above, rear at the top. The
  machine zero is **at the top right** (BRM profile in LightBurn): X grows to the left, Y
  downwards. Wheel: zoom; drag: pan; double-click: fit all.
- **On the right, "Machine panel"**: the screen and keys of the Ruida RD320-N controller
  according to the manual [M p.32], in a simplified grid (**assumed**). This panel is still to be
  confirmed on the Pro 1300; the **Focus** key comes from the Fab Lab guide [FL] and is not
  in the manual (to be confirmed). Below it, the **side panel** on the right side of the
  machine (emergency stop, key switches, reset button no. 2) and the peripherals.
- **Bottom right, "Checks and material"**: the material on the bed, the result of the cut
  and the alerts of the **error checker**.
- **Toolbar** (Frame, Start/Pause, Stop, Step, ×10): the commands started from the PC. The
  ×10 button speeds up the simulator clock.
- **Status bar**, at the very bottom: messages, progress, machine state.

A tooltip explains each key when the mouse is over it.

## 2. Power on and do the homing

On the real machine, according to the Fab Lab guide [FL]:

1. scan the box (not simulated);
2. check that the emergency stop is not pressed;
3. turn key switch no. 1;
4. set key switch no. 3 and switch no. 4 to "on" if they are "off";
5. press reset button no. 2.

In the simulator, the machine is already powered on at start (**assumed**). Mission 1 makes
you do the whole power-on, on the side panel.

The **homing** is required before moving the axes [FL]: key **Reset**, then **Enter**. As
long as it is not done, the error checker shows "[blocking] homing is not done".

![Panel after the homing](guide/guide-2.png)

## 3. Prepare the job

### In LightBurn

According to the Fab Lab guide [FL]:

- **Line** = vector cut or engraving; **Fill** = raster engraving;
- set **Speed**, **Max Power** and **Pass Count**; **do not change Min Power** (the Fab Lab
  guide says "Power Min");
- **Output** off = this color is not cut;
- **Start From = Absolute Coords**;
- **Preview** to know the time.

Then send the job to the simulator, in one of two ways:

- through the link: in LightBurn, create a Ruida device connected by Ethernet/UDP at address
  `127.0.0.1`; in the simulator, check "Link › Receive from LightBurn (127.0.0.1)" (the
  choice is kept for the next start); then click Send in LightBurn. Tested with LightBurn
  2.2.01 (captures of 11/11/2026): Send, Start and Frame work; Pause and Stop are handled,
  but not yet seen on a capture;
- or save a `.rd` file in LightBurn, then open it in the simulator: menu
  "File › Open .rd file…" (Ctrl+O), or drop the file on the bed.

To redo the example of this guide without LightBurn: open
`tests/fixtures/synthetic/square_50mm.rd` (a 50 mm square).

### Place the sheet

Choose the material in "Checks and material": a 600 × 400 mm sheet is placed in the corner
of the bed. The menu "Sheet › Size and position…" changes its size and place; you can also
move it with **Ctrl + drag**. A job that goes past the sheet is reported by the error
checker.

### Set a layer on the panel (optional)

At the Fab Lab, the settings are made in LightBurn. You can also change them on the panel
[M p.36]: **Enter** chooses the first layer, **Z±** changes the layer, **Enter** opens the
"Layer set" window; **Z±** goes from one setting to the next, **CL** then the digits change
the value, **Enter** confirms. **Esc** then leaves the layer choice (**assumed**: the manual
only mentions CL).

In the capture, the "Layer set" window sets the square to 40 mm/s and 95 %, on 3.5 mm
plywood. Outside this window, at rest, the `Spd:` and `Pow:` fields of the screen show the
settings of the manual keys, not those of the layer [M p.34].

![Job loaded, sheet placed, layer set in “Layer set”](guide/guide-3.png)

## 4. Cut

### Autofocus

In the order of the Fab Lab guide [FL]:

1. Lower the bed a little: **Z−** (Z+ and Z− raise and lower the bed).
2. Bring the head **over the material** with the arrows X± and Y± (left arrow = X+, the
   head moves away from the zero, to the left).
3. **Focus**, then **Enter**.

The autofocus is required before cutting [FL]. In the simulator:

- over an empty area, it is refused (**assumed**);
- the bed brings the surface of the sheet to the focal point (**assumed**: 195 mm above
  the bottom of the bed travel);
- without autofocus, Start is not refused, but nothing cuts through: the beam is out of
  focus (**assumed**).

### Frame

Key **Frame**: the head goes around the frame of the job [M p.32-33] (laser off in the
simulator). Check that the frame fits on the sheet, and let the Frame run to the end (the
missions only count a complete Frame). In the capture, framing is in progress: the head
follows the outline of the square, the status bar shows "Framing" and "Machine: framing".

![Frame in progress, after the autofocus](guide/guide-4.png)

### Start and result

Key **Start/Pause**. The head follows the job; the line appears on the sheet. At the end,
the screen shows "Finish" (**assumed** label) and "Checks and material" gives the result of
each layer:

- green, **cut through**;
- orange, **not cut through**;
- brown, **cut through, burnt edges**.

After the cut, the fume extractor keeps running for 20 s (**assumed**): do not open the lid
before the end (the status bar counts the seconds).

![Cut finished: the square cuts through](guide/guide-5.png)

Starting again **without changing the settings** cuts the same sheet again: the energy of
successive cuts at the same place adds up (**assumed**), and the result says so ("after 2
cuts on the sheet"). Changing a layer setting, moving the sheet or changing the material
counts as a new sheet: no adding up.

The results come from a simple model of the material: **assumed** thresholds, adjusted to
Ion's tests and to the settings of BRM's projects when there are some
(`src/simbrm/materials/materials.yaml`).

In "Peripherals", the box **upper extraction outlet (engraving)** chooses the outlet of the
fume extraction: lower for a cut (box unchecked, at start), upper for an engraving (BRM
installation manual). The error checker reports the wrong outlet.

### Stop

- **Stop** stops the job.
- **Emergency stop** (big red button): everything stops, an alarm is shown [M p.43]. To
  start again:
  1. click the button again (it is released by a quarter turn) [M p.43];
  2. **reset button no. 2** (the manual says "reset button on the right side": this button
     is a provisional choice, to be confirmed);
  3. **Enter** clears the message;
  4. **HOME**, then **Enter**: "XY Axis Reset" does the homing of X and Y again;
  5. the height of the bed is then unknown (Z− refused): **HOME**, choose "Z Axis Reset",
     **Enter**; or **Reset**, then **Enter**.

### Clean up

- **Sheet › New sheet** (Ctrl+Shift+N): same material, same size and place, but a new
  sheet: the cut line, the marks, the results and the cumulative energy are cleared.
- **File › Clear job from bed** (Ctrl+Shift+Del): no job loaded any more; the machine stays
  on and keeps its homing.
- On the panel: **File**, choose the file (Y±), **CL** ("Delete"), then **Enter** (Ok) or
  **Esc** (Exit). The CL key for "Delete" is **assumed**; a file that is running cannot be
  deleted.
- A new job (opened or sent by LightBurn) always replaces the display of the previous one.

## 5. Missions

![Mission 3 started](guide/guide-6.png)

1. Choose a mission in the list, then **Start**: the machine and the sheet are prepared,
   the instructions are shown.
2. Do the requested actions, on the panel or with the mouse.
3. **Finish and grade**: the score is shown, with what was right or wrong.

The current missions:

1. switch on the machine and do the homing;
2. autofocus and Frame before cutting;
3. cut a square in 3.5 mm plywood (find the speed and the power). Only the last cut that ran
   to the end is graded, on its own: the energy added up on the sheet is given for
   information (provisional);
4. engrave a square in Fill without burning;
5. react to a Water Error, then to an emergency stop (some actions are **assumed**, as the
   instructions say);
6. User Origin: cut in the right place;
7. cut BRM's **Tower Bridge** in 3 mm MDF (real project, settings of BRM's spec sheet);
8. engrave and cut **"BRM 15 ans"** on an ABS sheet (real project; the outline must be set
   as on the spec sheet).

Missions 7 and 8 take a long time (43 and 71 minutes of machine time): use the ×10 clock.
In the **exam** (missions 1 to 6, provisional), the titles are neutral: they do not give
away the steps.

The menu "Log › Scores and runs…" keeps the scores and each cutting run, on this PC
(`%LOCALAPPDATA%\simbrm\journal.sqlite`). A score or a message is kept in the language of
the session in which it was recorded.

## 6. Calibration

The menu "Calibration" loads test pieces:

- **material test grid**: squares, speed in columns, power in rows, like the material test
  of LightBurn;
- **kerf comb**, then "Measure the comb" (virtual caliper): the width of the cut;
- **focus ramp**, then "Read the ramp" (magnifier): where the line is thinnest.

To measure a piece, choose the material **before** cutting it, and cut it only once on the
sheet. After two cuts, the measurement is refused: "Only one cut per sheet: put a new sheet
(another material, or sheet moved), then cut the comb again."
