# INAV-FIT: INAV Fault Injection Testbed

An automated hardware-in-the-loop test rig that flies a real INAV flight controller inside X-Plane 12, injects scripted sensor and link faults, and grades the autopilot's failsafe response against written safety envelopes. Every result traces back to a requirement.

## Why this exists

In late 2026 one of my INAV fixed wings stopped answering the sticks in a turn and crashed. I never established the cause: the blackbox was already full before that flight. I no longer trusted the setup, and flying more and hoping was not going to change that. So I built a way to put a real flight controller through the failures I worry about, over and over, where a crash costs nothing.

Field-testing failsafes on a real aircraft is slow and risky. This rig tests the real firmware on real hardware against faults that are hard to create safely outdoors: GPS loss and jumps, pitot failure, gyro drift, RC link loss and a jammed control surface.

It is also where I practice systems engineering: requirements, traceable tests, and evidence instead of impressions. Problems it finds go back to INAV with a way to reproduce them and, where I can, a fix.

## Status

**1 Jan 2027:** Phase 2, working towards gate G2 (see the [roadmap](docs/requirements.md#features-and-phased-roadmap)).

- **The rig runs unattended.** Our own 50 Hz bridge flies INAV 10 in X-Plane 12 with no missed frames, and the ESP32-S3 receiver arms the aircraft and switches modes. Gate G1 was met on 21 Dec 2026: TC-000, TC-001, TC-002, TC-101, TC-201 and TC-302 each passed 5 of 5 with nobody at the PC.
- **Faults flown so far:** RC link loss, packet loss, bad CRCs and wrong channel values; GPS loss, drift, jumps and too few satellites; pitot failure; gyro drift; a jammed aileron; battery sag. 74 runs on 25 Dec alone, with no rig errors.
- **Seven [problem reports](docs/problem-reports/)** against INAV 10.0.0-rc2, each with evidence from logged flights and the INAV source. PR-002 (bank overshoot when a mission starts from a loiter) is a defect INAV fixed after rc2 in [#12271](https://github.com/iNavFlight/inav/pull/12271); its fix was flown here and passed 6 of 6. PR-004 (mission uploads over MSP wipe the autoland approaches) is reproduced on two boards, and INAV merged our fix in [#12415](https://github.com/iNavFlight/inav/pull/12415). PR-005 (autoland skips the base leg and lands beside the runway) is fixed in the simulator, offered in [#12416](https://github.com/iNavFlight/inav/pull/12416).

Session notes are in the [progress log](docs/progress-log.md).

## How it fits together

```mermaid
flowchart TB
  O["Test orchestrator (Python)"]
  E["ESP32-S3 fake ELRS receiver"]
  B["Bridge (sensor faults live here)"]
  X["X-Plane 12"]
  F["INAV flight controller"]
  O <-->|RC, faults, telemetry| E
  O <-->|fault plan, results| B
  O -->|Web API setup| X
  B <-->|UDP| X
  B <-->|USB: MSP_SIMULATOR| F
  E <-->|CRSF| F
```

## What it demonstrates

Verification and validation, systems engineering, DO-178C-style requirements traceability, automated regression testing and real-time inter-process communication.

## Hardware and software

| Item | Notes |
| --- | --- |
| INAV 10 flight controller | Developed on a Skystars F722 HD Pro; any INAV 10 board with a spare UART should work (see "Other hardware") |
| ESP32 dev board | Emulates an ELRS/CRSF receiver; developed on an ESP32-S3 SuperMini (native USB); other ESP32 boards work with pin and board changes |
| Windows 11 PC | Runs X-Plane 12 and the harness |
| X-Plane 12 | With the INAV Surfwing (NK FPV Surfwing V2 by NKDesign, modified) from [RomanLut/INAV-X-Plane-HITL](https://github.com/RomanLut/INAV-X-Plane-HITL) |
| INAV Configurator 10 | Flashing and CLI |
| [pixi](https://pixi.sh) | Manages the Python environment and the host compiler for firmware unit tests |
| [PlatformIO](https://platformio.org) | Builds and flashes the ESP32-S3 firmware; installed system-wide |

### Other hardware

The Skystars F722 HD Pro and the ESP32-S3 SuperMini are simply what this rig was built with; nothing depends on them in particular.

- **Flight controller:** any board that runs INAV 10 should work, as long as it has one free UART for the ESP32-S3 and USB for the bridge. Change the UART numbers in `configs/inav/rx/` (`serial <port id> ...`: port id 0 = UART1, 5 = UART6) and in `configs/inav/00-base-hitl.txt` (GPS and SmartAudio ports), and wire to your board's pads. Your board's INAV `target.h` lists its UART pins.
- **ESP32:** other ESP32 boards should work with small changes. Set the board in `esp32-rx/platformio.ini` and the two UART pins at the top of `esp32-rx/src/main.cpp`, and wire to them. Boards with native USB (ESP32-S2, -S3, -C3, -C6) use it as the harness port; boards with a USB-UART chip use that chip's COM port instead, and their `UART0` pins must then stay free. `esp32-rx/lib/rxcore` is plain C++ and does not change.

See [hardware/wiring.md](hardware/wiring.md) for what to check when you adapt the wiring.

## Getting set up

From PowerShell at the repository root:

```powershell
pixi global install platformio   # once per PC: puts `pio` on the PATH
pixi install                     # Python, test tools and the MinGW g++ for firmware unit tests
pixi run check                   # format, lint, type check, Python tests and firmware unit tests
```

If you prefer not to install PlatformIO system-wide, uncomment the `platformio` line in `pixi.toml` and run `pixi install` again.

| Command | Does |
| --- | --- |
| `pixi run bridge --port COM11` | Fly the FC in X-Plane over `MSP_SIMULATOR` |
| `pixi run set-rx esp32 --port COM11` | Switch the FC's receiver to the ESP32-S3 (`elrs` to switch back); asks before saving |
| `pixi run fw-test` | Build and run the ESP32-S3 firmware's unit tests on the PC |
| `pixi run fw-build` | Build the ESP32-S3 firmware |
| `pixi run fw-flash --upload-port COMx` | Build and flash the ESP32-S3 |

## Documentation

- [Requirements, fault catalog, test cases and roadmap](docs/requirements.md)
- [Interface control document](docs/interfaces.md): what crosses each boundary, with units, timing and hazards
- [First green run](docs/first-green-run.md): parts list and steps to rebuild the rig
- [Validation evidence](docs/validation.md): what others have confirmed, and how to report a rebuild
- [ESP32-S3 receiver test catalog](docs/esp32-rx-test-catalog.md)
- [INAV setup guide](docs/inav-setup-guide.md)
- [Bench wiring](hardware/wiring.md)
- [ESP32-S3 receiver firmware](esp32-rx/README.md)
- [Decision log](docs/decisions.md)
- [Progress log](docs/progress-log.md)
- [Set up your own rig with Claude Code](docs/getting-started-with-claude-code.md): a prompt to paste, and steps with checks for Claude to follow

## License

Apache-2.0. See [LICENSE](LICENSE).
