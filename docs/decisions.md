# Decision log

One entry per design decision, newest first. Each entry says what was decided, why, and what it rules out.

| Date | ID | Decision | Why | Rules out |
| --- | --- | --- | --- | --- |
| 2026-12-14 | D-013 | Bridge stays in Python; simulator loop runs lock-step at 50 Hz | Timing spike, with and without X-Plane 12 running: Python sends within 0.4 ms of schedule (one 1.1 ms outlier in 7500); the FC's ~10 ms MSP cycle, not the host, limits the rate; 50 Hz leaves ~50 MSP/s for other commands ([spike report](spikes/2026-12-14-loop-timing.md)) | Rust bridge (resolves D-001); 100 Hz simulator loop |
| 2026-12-14 | D-012 | Real ELRS receiver stays on UART1 for flying by hand; ESP32-S3 on UART6 for tests. Both stay wired; a receiver CLI file (`configs/inav/rx/`) selects which UART has serial RX | Same FC config for manual and automated flying apart from two `serial` lines; the config check catches a rig left on the manual receiver | ESP32 passthrough of the ELRS receiver (possible later), separate full configs per mode |
| 2026-12-14 | D-011 | The baseline config carries the owner's XITL-proven Surfwing mixer, PID/filter tune and throttle values; nav and failsafe settings stay as designed | The airframe already flies well in X-Plane with these; `defaults` would otherwise wipe them | Default INAV PIDs and guessed throttle values |
| 2026-12-14 | D-010 | pixi (conda-forge) manages the environment; `pyproject.toml` holds package metadata and ruff, pytest and mypy config; `bridge` and `harness` are top-level packages of one `inav-fit` distribution | One command (`pixi run check`) sets up and verifies a fresh Windows clone; the lock file pins every version for the configuration index | Bare venv/pip setups, per-package pyproject files |
| 2026-12-13 | D-009 | Baseline failsafe is RTH, then loiter over home at 50 m (`nav_rth_allow_landing = NEVER`) | Every RTH test ends in the same measurable state | Autoland in baseline tests (kept as a variant) |
| 2026-12-13 | D-008 | One RC channel per flight mode (CH5-CH13) | The harness can switch any mode without touching others | Multi-position mode switches beyond CH6 |
| 2026-12-13 | D-007 | ESP32-S3 relays FC CRSF telemetry to the harness | Shows how the FC itself read each fault without using the USB MSP budget | MSP polling as the main FC-state source |
| 2026-12-13 | D-006 | Apache-2.0 license, public repository from day one | Permissive, includes a patent grant, familiar to employers | GPL for harness code |
| 2026-12-13 | D-005 | Lightweight DO-178C: verification practices only | Fits a test rig; teaches requirements-based testing and traceability | Certification artefacts, DALs, MC/DC coverage of INAV |
| 2026-12-13 | D-004 | Everything on one Windows 11 PC | Easiest for others to replicate | WSL or Linux-only tooling |
| 2026-12-13 | D-003 | ESP32-S3 emulates the ELRS receiver (CRSF on an FC UART; UART6 per D-012) | Real receiver-timeout failsafe path; programmatic arming and modes | `HITL_SIM_RC_INPUT`, `MSP_SET_RAW_RC` for RC |
| 2026-12-13 | D-002 | Stock INAV 10 firmware, no patches | Results reflect what people fly; INAV 10 already has sim protocol v3 | Patched XITL firmware builds |
| 2026-12-13 | D-001 | Own bridge outside X-Plane; Python first, Rust if Python cannot hold the loop rate | Owns the real-time IPC and fault layer; faults are unit-testable | Extending the XITL plugin; C++ |
