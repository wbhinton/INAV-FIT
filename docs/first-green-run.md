# First green run

From parts on the desk to a passing three-flight suite. This page only gives the order; each step links to the page with the details. To be guided through it, [use Claude Code](getting-started-with-claude-code.md).

**Status:** written from the developer's own rig. Nobody else has followed it yet. If you do, please [tell us how it went](validation.md#val-1-how-to-report-a-rebuild), also if it failed.

## Bill of materials

| Item | Qty | Notes |
| --- | --- | --- |
| Flight controller that runs INAV 10 | 1 | Developed on a Skystars F722 HD Pro. Needs USB and one free UART. **No motor, ESC or battery** |
| ESP32-S3 SuperMini | 1 | Native USB-C. [Other ESP32 boards](../hardware/wiring.md#other-boards) need small changes |
| Resistor, 220 Ω to 1 kΩ | 2 | One in each signal line |
| Thin wire, 3 colours; heat shrink | 10 cm | TX, RX and ground |
| USB data cables | 2 | One per board |
| Windows 11 PC that runs X-Plane 12 | 1 | X-Plane at 60 frames per second or so: the bridge reads one truth sample per frame |
| X-Plane 12 | 1 | 12.1.4 or later: the harness uses version 2 of its Web API |
| INAV Surfwing (NK FPV Surfwing V2, modified) | 1 | X-Plane aircraft: `Aircraft.zip` of release 1.5.0 of [RomanLut/INAV-X-Plane-HITL](https://github.com/RomanLut/INAV-X-Plane-HITL/releases). Do not connect the HITL plugin that comes with it |
| Bench stand | optional | [Printable parts](../hardware/bench-stand/) |

An ELRS receiver and a transmitter are only needed to fly by hand.

## Steps

1. **PC.** Install [pixi](https://pixi.sh), clone the repository, then run `pixi global install platformio`, `pixi install` and `pixi run check`. The check must pass before you go on; it needs no hardware.
2. **Wiring.** Three wires, as in [hardware/wiring.md](../hardware/wiring.md). On another FC, change the UART numbers first ([README](../README.md#other-hardware)).
3. **ESP32-S3.** `pixi run fw-flash --upload-port COMx`, then tap RESET.
4. **Flight controller.** Flash INAV 10 with INAV Configurator, save your old `diff all`, close Configurator. The next command **erases all settings on the board**; it shows what it will do and asks first:

   ```powershell
   pixi run apply-config --port COMx --rx esp32 --variant autoland-ge99 --variant gps-fix-estimation
   ```

5. **X-Plane.** Load the Surfwing on runway 05 of GE99 (Heaven's Landing), starting on the runway. Then reboot the FC, because INAV sets its home on the first arming after a boot.
6. **Fly.** Use your own two ports, the FC first. Leave the X-Plane window alone until it ends:

   ```powershell
   pixi run suite suites/first-green.toml --port COMx --rx-port COMy
   ```

## What a green run is

`runs/suite-first-green-<timestamp>/summary.md` shows PASS for all three:

| Test | Flight | Shows |
| --- | --- | --- |
| TC-000 | 60 s level at 200 m | The loop keeps 50 Hz and INAV's attitude agrees with X-Plane |
| TC-302 | Pitot failure in a loiter | A sensor fault reaches INAV, INAV reports it and flies on |
| TC-101 | RC link cut in cruise | INAV fails safe, turns home and lands by itself |

The landing after TC-101 is reported but does not count. INVALID or ERROR means the rig failed, not INAV: the run's own log in the same folder says why.

## When it does not work

| What you see | Likely cause |
| --- | --- |
| The FC does not answer MSP | Configurator or the XITL plugin holds the port, or it is the wrong port |
| "aircraft ... from the start spot" | X-Plane's loaded flight does not start on GE99 runway 05 |
| Opening the port hangs | The FC's USB is stuck ([PR-001](problem-reports/PR-001-fc-hangs-after-hitl-stop.md)): unplug it and plug it in again |
| No reply from the ESP32 | Wrong port, or it needs a RESET after flashing |
| No GPS fix in INAV | No UART is assigned to GPS (`configs/inav/00-base-hitl.txt`) |

## Known gaps

- Only the Skystars F722 HD Pro and the ESP32-S3 SuperMini have been flown.
