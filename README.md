# INAV-FIT: INAV Fault Injection Testbed

An automated hardware-in-the-loop test rig that flies a real INAV flight controller inside X-Plane 12, injects scripted sensor and link faults, and grades the autopilot's failsafe response against written safety envelopes. Every result traces back to a requirement.

**Status:** requirements and setup guide drafted; Phase 0 (baseline and timing spike) next.

## Why

Field-testing failsafes on a real aircraft is slow and risky. This rig tests the real firmware on real hardware against faults that are hard to create safely outdoors: GPS loss and jumps, pitot failure, gyro drift, RC link loss and a jammed control surface.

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
| INAV 10 flight controller | Developed on a Skystars F722 HD Pro; any INAV 10 board with a spare UART should work |
| ESP32-S3 dev board | Emulates an ELRS/CRSF receiver; developed on an ESP32-S3 SuperMini (native USB) |
| Windows 11 PC | Runs X-Plane 12 and the harness |
| X-Plane 12 | With the NK FPV Surfwing V2 model |
| INAV Configurator 10 | Flashing and CLI |

## Documentation

- [Requirements, fault catalog, test cases and roadmap](docs/requirements.md)
- [INAV setup guide](docs/inav-setup-guide.md)
- [Decision log](docs/decisions.md)
- [Getting started with Claude Code](docs/getting-started-with-claude-code.md)

## License

Apache-2.0. See [LICENSE](LICENSE).
