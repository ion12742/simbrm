# Known pitfalls

Things that did not work, or would not have worked, and what the code does instead.
Version française : [PITFALLS.fr.md](PITFALLS.fr.md).

## 1. YAML reads `010` as 8

- What was tried: panel key positions (row, column) written with a leading zero, to align them.
- What happened: the key landed in the wrong place, without any error.
- Why: YAML 1.1 (PyYAML `safe_load`) reads `010` as an octal number, so 8, a valid integer.
- Do instead: write numbers without a leading zero.
- See: `src/simbrm/machines/brm_pro_1300/panel.yaml` (header comment).

## 2. Cutting time overestimated on curves

- What was tried: one trapezoidal speed profile per segment, starting and ending at the start speed `v0` of the profile.
- What happened: the computed time is too long on curves made of short segments: 30 mm circle ×1.76 at 60 mm/s, ×8.8 at 300 mm/s.
- Why: the head slows down to `v0` at every segment end; the real controller most likely chains the segments of a curve without stopping.
- Do instead: a junction speed between segments, depending on the angle. Not implemented yet: this is still a known limit.
- See: `src/simbrm/core/motion.py` (module docstring), `tests/test_motion.py::test_square_total_time` (pins the per-segment model).

## 3. Scrambling key 0x13 instead of 0x88

- What was tried: the common key 0x88 by default, and a key guessed from a byte histogram for `.rd` files.
- What happened: with the official BRM profile, LightBurn 2.2.01 starts with 0x88, then sends the identification packet scrambled with 0x13 and keeps that key; its `.rd` files are also in 0x13. On one real file the histogram guessed 0x11 and every command came out unknown.
- Why: the key depends on the LightBurn device profile, not only on the controller.
- Do instead: detect the key from the `DA 00 05 7E` packet; for files, also try the known keys, 0x13 included.
- See: `src/simbrm/protocols/ruida/parser.py` (`KNOWN_KEYS`), `tests/test_real_captures.py::test_lightburn_switches_to_key_0x13_with_the_probe` (needs the optional capture files).

## 4. No thread for the UDP server

- What was tried: running the UDP controller next to the Qt window.
- What happened: a receiving thread with blocking sockets would deliver jobs outside the window thread, where Qt objects must not be used.
- Why: Qt objects belong to the thread that created them.
- Do instead: `QUdpSocket` served by the Qt event loop; datagrams read in batches (`MAX_DATAGRAMS_PER_CALL`) so the window stays responsive; jobs passed on by Qt signals.
- See: `src/simbrm/inputs/ruida_udp.py` (`RuidaUdpServer`).

## 5. Port 50200 already taken by another program

- What was tried: turning the LightBurn link on while another program (often a second simulator) already listens on port 50200 or 50207.
- What happened: `bind` fails.
- Why: the port is opened exclusively (see 6).
- Do instead: check `AddressInUseError`, set the `port_in_use` flag and choose the message from the flag, not from the error text, which depends on the language; uncheck the menu.
- See: `tests/test_ruida_udp.py::test_busy_port_gives_a_message`, `tests/test_ruida_udp.py::test_busy_port_unchecks_the_menu`, `tests/test_robustness.py::test_busy_port_message_is_clear`.

## 6. UDP port shared by default on Windows

- What was tried: `bind` without flags.
- What happened: two open simulators could bind the same port and silently take each other's packets.
- Why: on Windows, Qt shares the address by default.
- Do instead: bind with `QUdpSocket.BindFlag.DontShareAddress`.
- See: `src/simbrm/inputs/ruida_udp.py` (`RuidaUdpServer.start`), `tests/test_ruida_udp.py::test_busy_port_gives_a_message`.

## 7. Relative moves beyond +8191 µm

- What was tried: the MeerK40t rule, absolute coordinates only when |d| > 8192.
- What happened: a relative move of +8192 µm is read back as −8192.
- Why: relative values are signed 14-bit integers, from −8192 to +8191.
- Do instead: switch to an absolute move as soon as d is outside −8192..+8191.
- See: `src/simbrm/protocols/ruida/encoder.py`, `tests/test_codec.py::test_s14_round_trip`.

## 8. Dense `.rd` files fool the key guess

- What was tried: guessing the key from the most frequent byte (`magic + 1`, because 0 usually dominates).
- What happened: a file of 20,000 short segments was misread (wrong key).
- Why: with many small relative moves, 0 no longer dominates.
- Do instead: when unknown commands remain, also try the known keys and keep the reading with the fewest unknown commands.
- See: `src/simbrm/protocols/ruida/parser.py` (`parse_scrambled`), `tests/test_performance.py::test_dense_file_is_read_with_the_usual_key`.

## 9. Launcher marker compared by date

- What was tried: "ready" when the marker `.venv\simbrm_ready.txt` is newer than `requirements.txt`.
- What happened: after a `git checkout`, `requirements.txt` is newer without having changed; the launcher said "not ready" and installed the packages again, and the test of the real environment failed on a development machine.
- Why: git rewrites the file, and its date, on checkout.
- Do instead: store the SHA-256 of `requirements.txt` in the marker and compare it; skip the real-environment test when `.venv` was not prepared by the launcher (fresh clone, continuous integration).
- See: `tools/run_simulator.ps1` (`Test-Ready`), `tests/test_launcher.py::test_new_file_date_with_the_same_content_stays_ready`.

## 10. `Get-FileHash` not found in Windows PowerShell 5.1

- What was tried: `Get-FileHash` in the launcher.
- What happened: "not recognized as the name of a cmdlet" when `powershell` is started from PowerShell 7 (for example by the tests run from a PowerShell 7 console).
- Why: Windows PowerShell 5.1 inherits `PSModulePath`, which then lists the PowerShell 7 modules first.
- Do instead: compute the SHA-256 with .NET (`System.Security.Cryptography.SHA256`).
- See: `tools/run_simulator.ps1` (`Get-RequirementsHash`), `tests/test_launcher.py`.

## 11. Accents in PowerShell scripts

- What was tried: PowerShell scripts with accented messages.
- What happened: the accents came out garbled.
- Why: Windows PowerShell 5.1 reads a script without BOM as ANSI.
- Do instead: plain ASCII messages in the scripts.
- See: `tools/run_simulator.ps1` (header comment), `tests/test_launcher.py::test_launcher_messages_are_plain_ascii`.

## 12. Decimal comma in the English interface

- What was tried: `QDoubleSpinBox` fields with the English language selected.
- What happened: "600,0 mm" was shown in English.
- Why: the fields follow the Windows regional settings, not the language of the simulator.
- Do instead: set `QLocale.setDefault` from the chosen language at start-up.
- See: `src/simbrm/__main__.py` (`apply_number_locale`), `tests/test_english_window.py::test_number_fields_use_a_decimal_point_in_english`.

## 13. Tests writing the real `%LOCALAPPDATA%`

- What was tried: running the tests and the headless tools as they are.
- What happened: entries were written to the real SQLite journal, and closing a headless window would overwrite the user's settings.
- Why: the data paths come from `LOCALAPPDATA`.
- Do instead: an autouse fixture that points `LOCALAPPDATA` to a temporary folder; tools that work in a temporary folder.
- See: `tests/conftest.py`, `tests/test_settings.py::test_tools_never_write_the_real_settings`.

## 14. Headless Qt without fonts

- What was tried: `QT_QPA_PLATFORM=offscreen` for the tests and the screenshots.
- What happened: texts were drawn as small squares.
- Why: the offscreen platform finds no font on its own.
- Do instead: set `QT_QPA_FONTDIR` to `%WINDIR%\Fonts`.
- See: `tests/conftest.py`.
