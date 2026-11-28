# Ruida protocol — what the simulator needs

Study of the Ruida driver of **MeerK40t** (MIT license), commit `d511944e08788e88077727f682957759884ff5ca`, folder `meerk40t/ruida/` (and `meerk40t/network/udp_server.py`). Each fact carries its `file:line` source; "assumed" otherwise. MeerK40t itself calls this driver "INCOMPLETE" and tested only on an RDC6442S (`README.md:6-8`, `README.md:294`): the real LightBurn captures take precedence (optional test files in `tests/fixtures/real/`, not distributed).

## 1. Network (UDP)

| Port | Role | Source |
|---|---|---|
| 50200 | data: the software sends commands and files to the controller | `udp_connection.py:23`, `control.py:36` |
| 40200 | listening port **of the software**, which also sends from this port; so the controller replies there | `udp_connection.py:24`, `61`; `udp_server.py:96-100` |
| 50207 | "jog": keys and real-time moves | `udp_connection.py:25`, `control.py:42` |
| 40207 | "jog" listening port of the software | `udp_connection.py:26` |

- The controller replies to the address and port of the last packet received (`udp_server.py:96-100`, `82`).
- Packet on 50200 = **checksum (2 bytes, big-endian)** + **scrambled** data. The checksum is the sum of the *scrambled* bytes, modulo 65536 (`udp_connection.py:145-147`; check in `emulator.py:112-114`).
- Size: the emulator reads at most 1470 data bytes per packet (`emulator.py:112`) but its server reads 1024-byte buffers (`udp_server.py:96`). The simulator reads each datagram whole (`QUdpSocket.receiveDatagram`).
- Port 50207: no checksum and no scrambling on the emulator side (`emulator.py:132-141`, `write(..., unswizzle=False)`).

## 2. Acknowledgements

| Byte (unscrambled) | Meaning | Source |
|---|---|---|
| `0xCC` | ACK: packet accepted (checksum right) | `rdjob.py:126`, `emulator.py:119-121` |
| `0xCF` | NAK: wrong checksum, the software sends the packet again | `rdjob.py:127`, `emulator.py:123`, `udp_connection.py:292-293` |
| `0xCD` | ERR | `rdjob.py:128` |
| `0xCE` | ENQ / "keep alive" | `rdjob.py:129`, `rdjob.py:1054-1055` |

- On 50200 the acknowledgement is sent back **scrambled** (`emulator.py:85-88`); on 50207 it is sent back plain (`emulator.py:89-91`, `139-140`).
- The software waits for the ACK before the next packet (`udp_connection.py:260-291`).
- Memory reads `DA 00 <address, 2 bytes>`: the ACK goes first (`emulator.py:119-121`, then `130`), then the reply `DA 01 <address> <value, 5 bytes>` (`emulator.py:666-685`), scrambled and **without** checksum (`emulator.py:181-183` → `85-88`); the software unscrambles it (`udp_connection.py:316`). The software only waits for a reply to a packet that starts with `DA` followed by something other than `01` (`udp_connection.py:253-255`).
- The address is read on 7 bits (`rdjob.py:395-396`, `emulator.py:664`): `05 7E` = cell 0x02FE card identifier, `04 00` = 0x0200 status, `04 21`/`04 31` X/Y position, `00 26`/`00 36` X/Y bed size (`rdjob.py:221-253`). The emulator replies card `0x65006500` "RDC6442G" and a 320000 µm bed in X (`emulator.py:1467-1468`, `874-875`). Values of the BRM: **assumed** (1300 × 900 mm).
- **Real captures** (LightBurn 2.2.01, BRM profile): LightBurn also reads `04 07` = 0x0207, free memory space, before each send (at 0, LightBurn in French shows "Mémoire du contrôleur faible : 0,0 Ko libres", i.e. low controller memory, 0.0 KB free), `04 05` = 0x0205 number of files (`emulator.py:1377-1397`), and other cells without effect here (`00 04`, `00 10`, `00 1E`, `00 21`, `00 31`, `02 26`, `0B 12`, `00 00`). The simulator replies 100 000 000 free bytes (**assumed**, the cap of the MeerK40t emulator) and the number of files in its memory.
- LightBurn "Send" (capture `capture_lightburn_20261111.txt`): `E8 02` (file transfer, `emulator.py:796-798`), `E7 01 <name>`, then the file: stored, not started. "Start" (capture `capture_start_pause_stop_frame_20261111.txt`): the file alone, without `E8 02` or name: loaded and started.
- "Pause", resume, "Stop": `D8 02`, `D8 03`, `D8 01`, real-time commands from MeerK40t (`rdjob.py:131-134`, `emulator.py:365-385`). In capture `capture_start_pause_stop_frame_20261111.txt`, LightBurn sent nothing for these buttons, probably because the machine replied "idle" (cell 0x0200 = 22, start refused because homing was not done). The simulator handles these codes (pause, resume, stop like the Stop key, head left in place: **assumed**); codes **to be confirmed** on a capture with the machine running.
- LightBurn "Frame" (capture `capture_lightburn_20261111.txt`): position read, `C9 02` speed and `C6 01/02/21/22` powers at 0 outside a file, then `D9 10 <options> x(5) y(5)` absolute real-time moves (`emulator.py:633-649`): first corner at speed 0, tour of the drawing at 100 mm/s, return to the position read ((0, 0) here: head unknown; MeerK40t reads (0, 0) as a return to the home position, `emulator.py:640-645`; the simulator, **assumed**, as a move).

## 3. Byte scrambling ("swizzle")

For each byte `b`, with a key `magic` (`rdjob.py:434-449`):
1. swap bit 7 and bit 0 (three successive XORs);
2. `b ^= magic`;
3. `b = (b + 1) mod 256`.

Unscrambling does the reverse: `-1`, `^ magic`, swap of bits 7 and 0. Common key `0x88` (`emulator.py:41`); `0x11` for the 634XG, `0x38` also exists (`README.md:250-253`). The emulator **detects the key** when a 4-byte packet equals `DA 00 05 7E` scrambled with one of the 256 keys (`rdjob.py:501-505`, `emulator.py:115-118`). For an `.rd` file, the key is guessed by histogram: the most frequent byte is `magic + 1` because 0 dominates (`rdjob.py:469-490`). In a dense file (many short relative moves), 0 no longer dominates and the histogram is wrong: the simulator then also tries the known keys (plain, `0x88`, `0x11`, `0x38`, `0x13`) and keeps the reading that leaves the fewest unknown commands (`parser.parse_scrambled`). **Real captures** (LightBurn 2.2.01, official BRM Pro 1300 profile): LightBurn starts with `0x88`, then sends the identification packet scrambled with `0x13` and keeps that key; its `.rd` files are also in `0x13`. Key of the real BRM: **assumed** `0x13` (the one of the LightBurn profile), not read on the machine.

Known test vectors: `DA 00 05 7E` scrambled gives `D4 89 0D F7` with key `0x88`, `4B 12 96 70` with `0x11`, and six other pairs (`test/test_ruida.py:11-18`).

## 4. Number coding

- A command byte always has bit 7 set; data bytes have it cleared. Splitting the stream = cutting before each byte ≥ `0x80` (`rdjob.py:419-431`, `emulator.py:193`). Possible exception: plain names, `E7 01 <name> 00` and `F2 02 <name, 10 bytes>` (`emulator.py:746-754`, `rdjob.py:1292-1294`), may contain accented letters ≥ `0x80` and would be split wrongly; to be checked on real captures.
- Integers on 5 bytes (35 bits) or 2 bytes (14 bits), 7 useful bits per byte, most significant first (`rdjob.py:271-291`, `365-384`). The sign depends on the field: absolute coordinate signed on 32 bits (`rdjob.py:387-388`, `343-349`); speed signed on 35 bits (`rdjob.py:403-404`, `334-340`); power, time, frequency, colour, checksum unsigned (`rdjob.py:365-366`, `377-384`, `407-416`); on 2 bytes, only the relative move and the memory address are signed (`rdjob.py:361-362`, `391-396`).
- Coordinates in **µm**: absolute on 5 bytes, relative on 2 bytes from −8192 to +8191 µm (`rdjob.py:294-299`, `352-358`, `783`, `791`). MeerK40t switches to absolute if |d| > 8192 (`rdjob.py:1557`, `1582`): +8192 would be read back as −8192 (a MeerK40t defect; the simulator switches to absolute as soon as |d| > 8191). The first move is always absolute (`rdjob.py:1506-1509`).
- Speed: 5 bytes in µm/s, so mm/s × 1000 (`rdjob.py:321-323`, `403-404`).
- Power: 2 bytes, 100 % = 16383 (`rdjob.py:316-318`); MeerK40t decodes with `/163.84` (`rdjob.py:411-412`).
- Layer colour: 5 bytes, `R | G<<8 | B<<16` (`rdjob.py:1018-1022`).

## 5. Commands used by the simulator

| Bytes | Parameters | Meaning | Source |
|---|---|---|---|
| `88` | x(5) y(5) | absolute move, laser off | `rdjob.py:52`, `779-783` |
| `89` | dx(2) dy(2) | relative move | `rdjob.py:53`, `784-791` |
| `8A` / `8B` | dx(2) / dy(2) | relative move X / Y | `rdjob.py:56-57`, `794-801` |
| `A8` | x(5) y(5) | absolute cut (laser on) | `rdjob.py:58`, `808-812` |
| `A9` | dx(2) dy(2) | relative cut | `rdjob.py:59`, `813-817` |
| `AA` / `AB` | dx(2) / dy(2) | relative cut X / Y | `rdjob.py:60-61`, `818-825` |
| `C6 01` / `C6 02` | p(2) | min / max power of laser 1, current layer | `rdjob.py:70-71`, `853-865` |
| `C6 31` / `C6 32` | layer(1) p(2) | min / max power of laser 1 for a layer | `rdjob.py:84-85` |
| `C9 02` | v(5) | speed of the current layer | `rdjob.py:97`, `956-961` |
| `C9 04` | layer(1) v(5) | speed of a layer | `rdjob.py:99`, `965-971` |
| `CA 01 00` | — | end of layer | `rdjob.py:102`, `980-981` |
| `CA 01 01` / `CA 01 03` | — | "Work Mode 1 / 3": written before the `CA 02` of a raster image layer (step in Y / in X). The simulator marks the next selected layer as Fill: **assumed** for LightBurn | `rdjob.py:103-105`, `1524-1531`; `driver.py:189-191` |
| `CA 02` | layer(1) | layer selection | `rdjob.py:116`, `1008-1010` |
| `CA 06` | layer(1) colour(5) | colour of a layer | `rdjob.py:120`, `1025-1033` |
| `CA 22` | n(1) | number of the last layer | `rdjob.py:122`, `1037-1039` |
| `CA 41` | layer(1) mode(1) | work mode of a layer | `rdjob.py:125`, `1046-1049` |
| `D8 00` | — | start of the job | `rdjob.py:131`, `1067-1068` |
| `D8 10/11/12` | — | origin: machine zero / anchor / current position. The simulator reads the anchor as LightBurn's "User Origin": **assumed** (deduction), to be checked on an `.rd` file from LightBurn in each mode | `rdjob.py:135-137`, `1069-1074` |
| `E6 01` | — | absolute coordinates | `rdjob.py:174`, `1128-1131` |
| `E7 03` / `E7 07` | x(5) y(5) | "top-left" / "bottom-right" corner of the job; MeerK40t writes (max x, min y) / (min x, max y) there, related to "Flip X" | `rdjob.py:177`, `181`, `1419-1420`; `README.md:9-10` |
| `E7 52` / `E7 53` | layer(1) x(5) y(5) | min / max bounds of a layer | `rdjob.py:198-199` |
| `E5 05` | sum(5) | file checksum | `rdjob.py:173`, `1124-1126` |
| `D7` | — | end of file | `rdjob.py:130`, `1059-1065` |
| `D8 01` / `D8 02` / `D8 03` | — | real time: stop / pause / resume of the job (sending by LightBurn **to be confirmed**) | `rdjob.py:131-134`, `emulator.py:365-385` |

Work mode: codes `CA 01 01`, `02`, `03`, `04`, `55`, `05` (`rdjob.py:103-108`). For a raster layer, MeerK40t writes `CA 01 03` if the X step is not zero, otherwise `CA 01 01` (`rdjob.py:1524-1530`); it always writes `CA 41 <layer> 00` (`rdjob.py:1468`). Mapping to LightBurn's Line/Fill, read on the real files: `CA 41 n 00` = Line, `CA 41 n 02` = Fill.

Commands **without effect** in the simulator: LightBurn also writes the settings of laser 2 (`C6 21/22/41/42`), delays (`C6 12/13`), through powers (`C6 50/51`), tables of copies and elements (`E7 04…62`, `EA`, `EB`, `F1 00-03`, `F2 00-07`), air assist, a layer setting (`CA 01 12` off, `CA 01 13` on; in the three real files: off for Fill, on for Line) and a memory write (`DA 01`). They are recognised (`commands.IGNORED_COMMANDS`, length and meaning from MeerK40t), kept, and no longer give a warning, except copies (`E7 04`, `E7 08`, `F2 05` other than 1 × 1) or a non-zero offset (`E7 54/55`, `F1 03`), which the simulator does not perform; air assist per layer is not simulated yet.

## 6. Structure of an `.rd` file (as written by MeerK40t)

File = sequence of **scrambled** commands, without a checksum per packet (deduced from `rdjob.py:610-625`, which unscrambles the whole file without removing a header). Order written by MeerK40t, **extract** of the commands used by the simulator (full list: `rdjob.py:1401-1554`):
1. header: `D8 10`, `E6 01`, `F0`, `D8 00`, job bounds `E7 03`/`E7 07`, `E7 50`/`E7 51`;
2. layer table, for each layer: `C9 04` speed, `C6 31/32` powers, `CA 06` colour, `CA 41` mode, `E7 52/53` bounds; then `CA 22` last layer;
3. for each layer: (raster layer only: `CA 01 03` or `CA 01 01`), `CA 02` layer, `C9 02` speed, `C6 01/02` powers, then the moves (`88`, `89`, `8A`, `8B`) and cuts (`A8`…`AB`); end of layer `E7 00`, `CA 01 00`;
4. end: `E5 05` + checksum (5 unsigned bytes) then `D7`. The checksum is the sum of the **unscrambled** bytes of all commands before `E5 05` (`E5 05` and its value excluded), plus `0xD7` for the final byte (`rdjob.py:631-632`, `1553-1554`, `2041-2042`, `312-313`).

Sending over UDP: the same stream is cut into packets of about 1000 bytes, cut **between two commands**, never in the middle (`controller.py:83-94`), sent on port 50200.

Code based on MeerK40t is rewritten only, with the mention "based on MeerK40t (MIT)" and the source.
