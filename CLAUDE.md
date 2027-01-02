# CLAUDE.md

Context for Claude Code working in this repository. Read this first, then `docs/requirements.md` and `docs/decisions.md`.

Helping someone set up their own copy of the rig? Follow `docs/getting-started-with-claude-code.md` instead: the ports, boards and bench state below are the developer's.

## What this project is

INAV-FIT (INAV Fault Injection Testbed). A headless hardware-in-the-loop (HITL) verification rig for INAV fixed-wing autopilots. A real flight controller flies inside X-Plane 12 through a bridge we write. A Python orchestrator runs scripted missions, injects faults (GPS loss and jumps, pitot failure, IMU drift, RC link loss, jammed elevon) and grades the failsafe response against pass/fail envelopes. Every test traces to a requirement, DO-178C style.

It is also a public portfolio project. Code, docs and commit history must be clean enough that a stranger with similar hardware can reproduce a green test run from the README.

## Decisions already made (do not reopen without asking)

| Topic | Decision |
| --- | --- |
| Bridge | Our own bridge process outside X-Plane, not an extension of the XITL plugin. XITL (MIT) is a reference for frame packing only. |
| Languages | Python everywhere, including the bridge (D-013: the timing spike showed the FC, not Python, limits the loop rate). The one exception is the ESP32-S3 firmware: C++17 on PlatformIO + Arduino, with all logic in `esp32-rx/lib/rxcore`, free of Arduino calls and unit-tested on the PC (D-018). |
| Firmware | Stock INAV 10. No firmware patches, except builds that prove a fix of our own (D-056). INAV 10 already has `MSP_SIMULATOR` sim protocol v3. |
| RC link | ESP32-S3 pretends to be an ELRS receiver: CRSF on FC UART6, drives arming, modes and RC link faults, and relays CRSF telemetry back to the harness. A real ELRS receiver on UART1 is for flying by hand; `configs/inav/rx/` files pick which one is active (D-012). |
| Platform | Everything runs on one Windows 11 PC. No WSL or Linux dependency. Use Windows paths and COM ports; scripts must work in PowerShell. |
| License | Apache-2.0. |
| DO-178C | Lightweight, verification-focused: requirements, requirements-based tests, traceability, configuration index, problem reports, and testing the test tool (DO-330 idea). No certification artefacts. |

## Hardware on the bench

- FC: Skystars F722 HD Pro, INAV target `SKYSTARSF722HDPRO` (STM32F722, 6 UARTs, SPI flash blackbox). Its 5 V regulator is dead: USB power only, no ESC or motor. Never assume motor outputs exist.
- ESP32-S3 SuperMini dev board (native USB-C, no USB-UART bridge chip; the harness link is its USB CDC port), powered from its own USB, wired to FC UART6 (TX to RX, RX to TX, shared ground).
- ELRS receiver on FC UART1, powered by the FC from USB, bound to a Radiomaster GX12 (EdgeTX). UART2 = GPS (nothing wired, needed for HITL GPS), UART3 = SmartAudio (nothing wired, makes XITL show the OSD).
- X-Plane 12 with the NK FPV Surfwing V2 model. The owner's existing HITL flights show no noticeable lag.

## Key interface facts (verified against INAV source, Dec 2026)

- `MSP_SIMULATOR`: host sends GPS (fix, sats, lat/lon/alt, speed, course, NED velocity), attitude, accel (/1000 g), gyro (/16 deg/s), baro (Pa), mag, battery, airspeed; v3 adds rangefinder, current, 8 RC channels and RSSI. FC replies with stabilized roll, pitch, yaw, throttle (mixer inputs, not servo outputs), attitude and one rotating `debug[]` slot. Source: `src/main/fc/fc_msp.c`, `mspProcessSimulatorCommand`.
- Simulator flags (`src/main/fc/runtime_config.h`): `HITL_ENABLE`, `HITL_USE_IMU` (FC runs its own AHRS from accel and gyro; required for any IMU fault to matter), `HITL_HAS_NEW_GPS_DATA`, `HITL_AIRSPEED`, `HITL_GPS_TIMEOUT`, `HITL_PITOT_FAILURE`, `HITL_FAILSAFE_TRIGGERED`, `HITL_SIM_RC_INPUT` (not used: RC comes from the ESP32-S3).
- `MSP_SIMULATOR` is 0x201F over MSP v2 (`$X`, CRC-8/DVB-S2 over header and payload). The FC drops requests with payloads over 192 bytes. Byte layout, units and flag values are documented in `bridge/msp_simulator.py` (checked against `maintenance-10.x`).
- The v3 request layout depends on the flags: the vbat byte is present only with `HITL_EXT_BATTERY_VOLTAGE`, the airspeed u16 only with `HITL_AIRSPEED` or `HITL_EXTENDED_FLAGS`. Every other block is always sent.
- Flags nonzero without `HITL_ENABLE` make INAV **reboot the FC**; flags of exactly 0 leave HITL mode and disarm. The encoder refuses the reboot case.
- After full sensor frames (GPS, airspeed, mag), the flags-0 stop frame **hangs the FC** until a USB replug (PR-001, `docs/problem-reports/`). The bridge therefore ends runs without it; the timing spike's attitude-only frames are not affected.
- HITL GPS needs a UART assigned to GPS (nothing wired): without one, `gpsInit()` clears `feature GPS` at boot and simulated GPS is ignored.
- In the HITL GPS path INAV hard-codes HDOP and EPH/EPV, so degraded-HDOP faults are not possible through `MSP_SIMULATOR`.
- Measured (docs/spikes/2026-12-14-loop-timing.md): the FC answers about 100 MSP commands per second on a ~10 ms cycle, with round trips of 0.5 to 10.8 ms. The simulator loop runs lock-step at 50 Hz (D-013), leaving ~50 commands/s. FC state is polled over MSP, 4 to 20 times per second (SYS-GRD-002, D-063); the relayed CRSF telemetry is only counted.
- X-Plane 12 truth comes from UDP RPOS (lat/lon/elevation as doubles, AGL, attitude, world velocity, body rates) plus RREF floats for airspeed, g-loads, pressure, sim time and pause (`bridge/xplane_truth.py`). Both arrive once per rendered frame: about 62 Hz on the bench, so truth rate equals X-Plane's frame rate. Never use RREF for lat/lon: float32 resolves only ~0.4 m. Formats: X-Plane 12 `Instructions/Exchanging Data with X-Plane.rtfd`; dataref names: `Resources/plugins/DataRefs.txt`.
- Truth-to-sensor conversion lives in `bridge/sensors.py` and follows XITL's conventions (D-014): pitch, gyro y/z and accel x negated; GPS refreshed at 5 Hz; magnetometer computed from attitude as XITL does. Exception (D-015): NED velocity is the real one by default, because XITL's zeros throw INAV's position estimate off by hundreds of metres in nav modes; `--vel-ned zero` reproduces XITL.
- X-Plane 12: UDP RREF/DREF for per-frame data and overrides, CMND for commands such as `sim/operation/reset_flight` (D-022); Web API on port 8086 (REST and WebSocket, 10 Hz subscriptions, flight init since 12.4.0) for test setup only.
- X-Plane 11 works too (D-059): same UDP protocol, a dataref it does not have reads 0. Pressure is `sim/weather/barometer_current_inhg`; wind goes through `sim/weather/wind_*[0..2]` in knots over DREF (no Web API); `sim/weather/wind_speed_kt` without an index is in m/s. An open menu pauses it. Its `reset_flight` may pick the other runway end, so the harness sends `PREL` (GE99, runway 05). It cannot be run beside X-Plane 12 (same UDP port).
- INAV RC signal timing (INAV 10 `rx/rx.c`, `flight/failsafe.c`): only RC_CHANNELS_PACKED frames count as signal; it goes stale 100 ms after the last frame; the failsafe link goes DOWN at 200 ms + `failsafe_delay` x 100 ms (about 800 ms at 5); LQ and RSSI never trigger failsafe.
- A real ELRS 4.1 receiver sends one CRSF RC frame per received RC packet only (telemetry, SYNC and lost slots leave gaps), quantises aux channels by switch mode, never sends CH13 in Hybrid/Wide (raw 2047), and puts the arm copy, LQ and RSSI in CH14-CH16. The ESP32-S3 firmware models this (`esp32-rx/lib/rxcore/src/elrs.*`, D-019).
- X-Plane does not run in lockstep with us. Determinism comes from fixed start state, seeded faults, timestamped logs and an N-of-M pass rule.

## Repository layout

| Path | Contents |
| --- | --- |
| `docs/requirements.md` | Stakeholder (STK) and system (SYS) requirements, fault catalog, test cases, roadmap, risks |
| `docs/interfaces.md` | Interface control document (SYS-DOC-002): bridge and FC, ESP32-S3 and FC, bridge/harness and X-Plane. Change it with the code; `tests/test_interfaces_doc.py` checks it |
| `docs/first-green-run.md` | Bill of materials and steps for someone rebuilding the rig (SYS-DOC-001) |
| `docs/validation.md` | What counts as validation evidence, its status and the record. Only outside evidence goes in the record |
| `docs/inav-setup-guide.md` | How to configure INAV identically on every rig |
| `docs/inav-issues.md` | Open INAV issues the rig can test, each with its suite (D-064) |
| `docs/decisions.md` | Decision log; add an entry for every new design decision |
| `docs/plans/` | Verification Plan and Configuration Management Plan (to write) |
| `configs/inav/` | CLI files: `00-base-hitl.txt`, `10-nav-default.txt`, `rx/rx-esp32.txt` or `rx/rx-elrs.txt`, `variants/*.txt` |
| `configs/reference/` | `diff all` of the owner's pre-baseline XITL setup, the source of the mixer and tune |
| `configs/applied/` | `diff all` snapshots taken from real boards |
| `requirements/` | Machine-readable requirements (YAML, planned) |
| `scenarios/` | Test scenario files: start state, mission, fault schedule, envelopes, requirement IDs |
| `suites/` | Unattended suites (TOML): which tests, how many runs, their arguments and graders (`pixi run suite`, D-024) |
| `missions/` | INAV waypoint missions (mwp/Configurator XML) flown from GE99 Heaven's Landing: the owner's, plus new ones written for specific tests. Altitudes in metres; `parameter3` bit 0 set = MSL, clear = relative to home |
| `sites/` | Real flying fields for test flights: `mam/` holds the FAA's FRIA boundary (GeoJSON) and a Google Earth file with runway, draft pattern and no-fly zones |
| `aircraft/` | X-Plane aircraft of our own: `simple-cub/` (generator scripts for the 3D object and the `.acf`; flown by hand only, D-045), `fpv31/` (the owner's flying wing, one `.acf` for X-Plane 11 and 12, flown in 11 by script only, D-060), `surfwing-copies/` (script that makes two test copies of the installed Surfwing, `docs/autoland.md` E10) |
| `bridge/` | X-Plane <-> FC bridge (Python first, Rust if needed) |
| `harness/` | Orchestrator, grader, report and trace-matrix generator |
| `esp32-rx/` | ESP32-S3 CRSF receiver emulator firmware |
| `hardware/` | 3D-printed parts: `bench-stand/` holds the FC, ESP32-S3, receiver and antenna (FreeCAD script, STEP, STL) |
| `tests/` | Unit tests and tool-qualification tests for the harness itself |

## Development commands

The environment is managed by pixi (decision D-010). From PowerShell at the repo root:

| Command | Does |
| --- | --- |
| `pixi run check` | Format check, lint, type check and tests; run before every commit |
| `pixi run test` | `pytest` (tests marked `hardware` need the bench attached) |
| `pixi run lint` / `pixi run fmt` | `ruff check` / `ruff format` |
| `pixi run typecheck` | `mypy --strict` over `bridge` and `harness` |
| `pixi run set-rx esp32 --port COM11` | Switch the receiver UART (`esp32` or `elrs`) through the CLI; asks before `save` (D-017) |
| `pixi run apply-config --port COM11 --rx esp32` | Wipe the FC and apply the baseline files in one CLI session; reads back before `save`, stores `diff all` in `configs/applied/` |
| `pixi run blackbox read --port COM11` | Copy the FC's blackbox log to `runs/blackbox/`; `info` shows how full the flash is, `check FILE...` says which flights in saved logs were cut short by a full flash (`read` does too), `erase` clears the logs (asks first; `--yes` needs the owner's word, like any FC write) |
| `pixi run sitl-check OLD.exe NEW.exe SCRIPT.py` | Run a reproduction script from `docs/problem-reports/repro/` on two SITL builds of INAV, without and with a fix; no board needed, evidence only (D-069) |
| `pixi run inav-watch` | List new INAV issues and pull requests the rig could test, sorted by words only; then follow "Finding new ones" in `docs/inav-issues.md` (D-070) |
| `pixi run pr-check --words "..." --file src/main/... --code name` | Look for existing INAV fixes: issues and pull requests by words, all open pull requests by file and function, recent commits (D-071). Needs the INAV clone (`--repo`, default `../inav`) |
| `pixi run takeoff --port COM11 --rx-port COM10` | Standard run sequence: X-Plane reset, runway takeoff through the ESP32-S3, handover, establish (TC-002, D-021, D-022). `--end land` lands with NAV RTH (TC-003, D-023); `--program slowflight` or `glide` flies E0/E0b; `--program link-loss` flies TC-101 |
| `pixi run grade-landing runs/<run>` | Grade a landing run against the TC-003 envelope from truth (SYS-GRD-005); writes `landing-grade.json` |
| `pixi run grade-link-loss runs/<run>` | Grade an RC link loss run (TC-101, `--program link-loss`); writes `link-loss-grade.json` |
| `pixi run grade-outage runs/<run>` | Grade a timed RC outage run (TC-102 to TC-106, `--program outage --outage-ms N`, D-025) |
| `pixi run grade-mission runs/<run>` | Grade a mission run (TC-001, TC-005, `--program mission --mission FILE --mission-start aligned`, D-026, D-040) |
| `pixi run grade-fault runs/<run>` | Grade a sensor or actuator fault run (TC-2xx, TC-3xx, TC-4xx, TC-501, TC-601; `--fault KIND@START+DURATION[:ARGS]`, `--actuator-fault`, D-027, D-030, D-032) |
| `pixi run grade-estimate runs/<run>` | Grade a flight home without GPS (TC-205, TC-206; `--fault gps-loss@40+end` lasts to the end of the run, `--wind 5,310` sets that wind above 140 m AGL, calm at the runway, and makes the run INVALID without it, D-044, D-047) |
| `pixi run grade-rig runs/<run>` | Grade a rig self-check run (TC-000, `--start-mode cruise --handover-agl 200 --test-seconds 60`, D-043) |
| `pixi run grade-modes runs/<run>` | Grade an arming or flight-mode run (TC-107 `--ground-checks`, TC-108 `--program modes`, D-031) |
| `pixi run surface-probe` | Measure the X-Plane aircraft's control surfaces for actuator faults (aircraft on the runway; X-Plane only); writes `configs/xplane/surfwing-surfaces.toml` (D-030) |
| `pixi run suite suites/first-hour.toml --port COM11 --rx-port COM10` | Run a suite unattended (SYS-SCN-008, D-024); writes `runs/suite-<name>-<timestamp>/summary.md` and `results.csv`. A new test case needs a plain sentence in `harness/suite_text.py`. `--check-config` compares `diff all` with the newest `configs/applied` snapshot first (reboots the FC, D-028). Suites: `first-green` (what a rebuilder flies), `g1`, `g1-refly`, `g1-regression`, `gps-loss-hold`, `first-hour`, `rc-outage-sweep`, `rc-link-settings`, `mission-sensors`, `gps-loss-calm`, `gps-loss-calm-refly`, `gps-loss-wind`, `gps-loss-headwind`, `arming-modes`, `actuator`, `imu`, `sensor-faults-2`, `degraded-link`, `imu-check`, `battery`, `pitot-fail`, `pitot-drain`, `baro-freeze` (TC-304, not flown yet), `bank-fix` (needs an INAV build with #12271), `landing-fix`, `landing-fix-calm` and `gps-loss-headwind-10` (for the PR-007 build), `pr005-west` and `pr005-northwest` (the autolands that lose their base leg, to compare INAV builds with and without #12416), `mission-accuracy` (TC-001 to compare builds), `nominal-flights` (12 flights, run several times over to measure scatter for the envelope limits), `xplane11-rig`, `xplane11-flights`, `xplane11-sensors` and `xplane11-drift` (X-Plane 11, variant `xplane11-surfwing`), `pitot-faults` (on hold), and `inav-<number>` for open INAV issues (`docs/inav-issues.md`, D-064). Every suite must set its wind (D-050) |

Firmware: `pixi run fw-test` (host unit tests, part of `check`), `pixi run fw-build`, `pixi run fw-flash --upload-port COMx`. PlatformIO is installed system-wide (`pixi global install platformio`); its line in `pixi.toml` is commented out.

There is no system Python: always go through `pixi run`. Add dependencies with `pixi add <pkg>` (conda-forge) and commit `pixi.lock`.

## ID conventions

- Stakeholder needs `STK-nnn`; system requirements `SYS-<AREA>-nnn` with areas BRG, FLT, SCN, GRD, LOG, TRC, RPT, SAF, DOC, ENV, CFG.
- Faults `F-<GPS|PIT|BAR|IMU|RC|ACT|PWR|ENV|MAG>-nn`; test cases `TC-nnn` (TC-0xx rig checks, 1xx RC, 2xx GPS, 3xx pitot and barometer, 4xx IMU, 5xx actuator, 6xx power).
- Every scenario file lists the SYS IDs it verifies. Never add a test without a requirement, or a requirement without a planned test.

## RC channel map (fixed, shared by ESP32 firmware and scenarios)

CH1-4 AETR sticks; CH5 ARM; CH6 low ANGLE / mid ACRO / high MANUAL; CH7 NAV RTH; CH8 NAV WP; CH9 NAV POSHOLD; CH10 NAV CRUISE; CH11 NAV ALTHOLD; CH12 FAILSAFE; CH13-16 spare. No NAV LAUNCH: every test takes off from the runway (D-020). Under ELRS Hybrid/Wide CH13 never arrives and CH14-16 carry the arm copy, LQ and RSSI, so keep modes on CH5-CH12. "On" is 1700-2100 us, "off" 1000 us.

## Working rules

- Never send `defaults`, `save` or any CLI write to the FC without the owner confirming in this session; it wipes or reboots the board.
- Keep docs in step with code: when behaviour changes, update `docs/requirements.md` or `docs/decisions.md` in the same commit.
- Fault injection lives in the bridge as pure, unit-tested transforms on the sensor stream. Never edit X-Plane truth to fake a sensor fault.
- Nothing is posted to INAV without a tested fix, an evidence pack and the owner's go-ahead (D-055).
- Before writing any fix for INAV, and again before it is posted, run `pixi run pr-check` and follow "Before writing a fix" in `docs/inav-issues.md` (D-071). If somebody is already on it, test theirs instead.
- Log every run: scenario, seed, INAV version and `diff all`, harness commit, per-frame bridge log, truth log, verdicts.
- Prefer small, reviewable commits with messages that reference requirement or test IDs.
- Python: type hints (mypy strict), `pytest`, `ruff`; keep the bridge free of X-Plane or hardware calls in its core so it can be tested offline with recorded data.

## Where we are

Session notes and next steps: `docs/progress-log.md` (newest first; add an entry each session).

Done: requirements draft, INAV setup guide, Python skeleton, MSP v2 / MSP_SIMULATOR v3 codec, serial link, timing spike (D-013), X-Plane UDP truth reader (`pixi run truth-log`), truth-to-sensor encoder, FC-output-to-X-Plane control mapping, and the 50 Hz bridge loop (`pixi run bridge --port COM11`) with FC status logging (`bridge/fc_status.py`). Flown in X-Plane on our own bridge (14 Dec 2026), 0 missing frames. A/B RTH flights showed XITL-style zero NED velocity broke INAV's position estimate, so true velocity is now the default (D-015).

Also done (17 Dec 2026): ESP32-S3 wired (GPIO5/6, 560 Ω) and flashed on COM3, link checked end to end; the INAV-FIT baseline applied with `apply-config` (`configs/applied/2026-12-17-skystarsf722hdpro.txt`; the old XITL config is in `...-before-baseline.txt`); ESP32-S3 driver and the standard run sequence (`pixi run takeoff`). The first scripted takeoff flew to a stable POSHOLD loiter. Later the same day: X-Plane reset before every run (D-022), INAV autoland runs and grader (TC-003, D-023, tuning in `docs/autoland.md`), TC-101 RC link loss, and the unattended suite runner (D-024). The second `first-hour` suite: TC-002 3 of 3 PASS, TC-101 5 of 5 on its own checks, landings fail the guessed centreline limits.

Bench state (23 Dec 2026): the FC is back on the test setup below, identical to the G1 snapshot (`configs/applied/2026-12-23-skystarsf722hdpro-5.txt`). To fly the Simple Cub by hand: `pixi run apply-config --port COM11 --rx elrs --variant airframe-simple-cub --variant radio-inav-fw`, then `pixi run bridge --port COM11 --seconds 600`. Harness runs do not work in that setup.

Test setup (G1): the FC runs the INAV-FIT baseline plus the `autoland-ge99` variant (every RTH, failsafe included, ends in a landing at GE99) and the `gps-fix-estimation` variant (failsafe RTH on an estimated position 7 s into a GPS loss, 30 s hold above home before a failsafe landing) (`configs/applied/2026-12-18-skystarsf722hdpro.txt`) with the ESP32-S3 receiver on UART6, so the GX12 does not reach it (`pixi run set-rx elrs` to fly by hand). The bridge leaves the FC in HITL mode at the end of a run (PR-001). `pixi run takeoff` disarms at the end of every run, in the air too, and starts every run with X-Plane's `reset_flight` (D-022): the flight loaded in X-Plane must start on the runway. `MSP_NAV_STATUS`'s desired heading is stale in fixed-wing RTH: do not analyse it.

Flown 25 Dec 2026 on the test setup above: TC-107, TC-108, TC-501, TC-204 and TC-109 to TC-112 pass (TC-112 with the 1.3 s limit of D-051). TC-203 fails on bank (55 deg when the drift ends: PR-002's defect, confirmed in a log; fixed upstream after rc2 in #12271; on a nightly with it TC-005 and TC-203 pass 3 of 3 each, 26 Dec). With `--use-imu` INAV filters each simulated gyro sample over and over (PR-006, confirmed), so IMU tests need the `gyro-filters-off` variant; on it TC-004 and TC-402 pass, and TC-401 fails (13 deg of attitude error at 5 deg/s of gyro drift, limit 5). TC-601 passes; it needs the `battery-sim` variant. TC-303 passes on both pitot setups (D-052): with `pitot_hardware = MSP` INAV rejects a drained pitot in about 0.2 s. `MSP` is now the baseline (D-053; every run before, G1 included, flew on `VIRTUAL`), and TC-302 passes 5 of 5 on it. TC-206 gets home and lands without GPS but fails on INAV's disarm (PR-007; our candidate fix passes 3 of 3, 28 Dec). The FC has the plain test setup, since 26 Dec with INAV's default 60 deg landing intercept instead of 30 (D-057, `configs/applied/2026-12-26-skystarsf722hdpro-23.txt`); TC-101 passes 5 of 5 on it, with its landings just beside the runway. `pitot-faults` (TC-301) is on hold: with `apa_pow = 0` INAV makes no use of airspeed on its straight climb, so it would pass without testing anything (in turns TURN ASSIST does use it). Never flip NAV POSHOLD on five times in a few seconds: it is INAV's manual emergency landing.

G1 met (21 Dec 2026): TC-000, TC-001, TC-002, TC-101, TC-201 and TC-302 each passed 5 of 5 unattended on the current FC configuration (suites `g1` and `g1-refly`). TC-101's bank check ends at the failsafe hold above home (D-042). Landing tuning is paused. Reflown on the current baseline on 27 Dec (suite `g1-regression`): TC-000, TC-001 and TC-002 5 of 5, TC-202 3 of 3; TC-201 4 of 5 as graded that day, 5 of 5 with the bank check ending at the hold (D-058).

Open items:
- Envelope numbers in `docs/requirements.md` that are still guesses: eight were set from measurements on 31 Dec (D-065, `docs/spikes/2026-12-31-nominal-scatter.md`). Every landing stops 9 to 13 m to the same side of the centreline: 6 to 11 m of it is there at touchdown, partly from INAV's turn onto final, partly because the aircraft model pulls right (`docs/autoland.md`, E9 and E10); do not raise that limit. TC-001 fails on builds with `apa_pow = 115`.
- Restart the FC at least once an hour in long runs: its CRSF telemetry floods after 71.6 min (PR-009), and the ESP32-S3 then loses replies. Restart it after TC-401 too.
