# INAV-FIT (INAV Fault Injection Testbed): Requirements & Features (Draft)

Draft as of 14 Dec 2026.

## Purpose and scope

Build a headless, repeatable rig that flies a real INAV fixed-wing flight controller inside X-Plane 12, injects scripted faults, and grades the failsafe response automatically, with every result traced back to a written requirement. The project doubles as a public portfolio piece, so a stranger with similar hardware must be able to clone it, follow the docs and reproduce a passing test run.

**Goals**

- Learn HITL, INAV internals (MSP, navigation, failsafe) and X-Plane 12 interfaces in depth.
- Show V&V, systems engineering, DO-178C-style traceability, regression testing and real-time IPC on one coherent artifact.
- Produce a one-command regression run that yields a signed-off test report (pass/fail per requirement, plots, logs).

**In scope (draft)**

- One airframe class: INAV fixed-wing (NK FPV Surfwing V2 flying wing).
- One simulator: X-Plane 12 on Windows 11. Gazebo stays a possible later port, not a target.
- Faults: GPS loss and degradation, pitot blockage, IMU bias drift, RC link loss, jammed control surface.
- Automated grading, traceability matrix, CI-style regression on the bench PC.

**Non-goals (draft)**

- Real flight testing or airworthiness claims. DO-178C is used as a style guide, not for certification.
- Multicopter, ArduPilot and PX4 support in v1.
- Changes to INAV firmware, unless a fault cannot be injected any other way (see decision D-002: stock firmware only).

## How DO-178C is used here

DO-178C is the standard the FAA and EASA use to approve software that flies on certified aircraft. Its verification half fits this project well, so we borrow those practices and skip everything about certification, design assurance levels and code coverage of INAV.

| DO-178C practice | What we do | Where it lives |
| --- | --- | --- |
| Plans | One short Verification Plan and one Configuration Management Plan | `docs/plans/` |
| High-level requirements | STK and SYS requirements with stable IDs | `requirements/` |
| Requirements-based testing, normal and robustness | Every test traces to a SYS requirement; fault tests are the robustness cases | `scenarios/` |
| Bidirectional traceability | Generated matrix that flags untested requirements and untraced tests | per-run report |
| Configuration index | Firmware version and hash, CLI `diff all`, harness commit, recorded for every run | per-run manifest |
| Problem reports | GitHub issues labelled as problem reports, linked from failing tests | GitHub issues |
| Tool qualification (DO-330) | The harness is a verification tool, so we test the tester: TC-000, grader unit tests, and known-bad runs that must FAIL | `tests/` |

The last row is the strongest interview talking point: it shows you know a test rig can itself be wrong, and how to prove it is not.

## Interfaces

What crosses each boundary, with formats, units, timing and hazards, is in the [interface control document](interfaces.md): bridge and flight controller (`MSP_SIMULATOR`), ESP32-S3 and flight controller (CRSF), bridge and harness and X-Plane (UDP and Web API). Three of its limits shape the design:

- INAV returns mixer inputs, not servo positions, so the aircraft model does the elevon mixing.
- X-Plane does not run in step with us. "Deterministic" here means a fixed start state, seeded fault schedules and timestamped logs, judged over repeated runs.
- X-Plane's Web API is too slow for the sensor loop (10 Hz subscriptions), so it is used for test setup only.

## Architecture

The chosen design replaces the X-Plane plugin's sensor path with our own bridge process, so every fault is a testable transform we wrote, logged with the frame it touched. XITL stays as the reference for packing `MSP_SIMULATOR` correctly and as a fallback for phase 0.

```mermaid
flowchart TB
  O["Test orchestrator (Python)<br/>scenarios, fault schedule, grading, reports, trace matrix"]
  E["ESP32-S3 fake ELRS RX<br/>CRSF to FC, RC link faults, relays telemetry"]
  B["Bridge (our code)<br/>packs MSP_SIMULATOR, applies sensor faults, timestamps frames"]
  X["X-Plane 12<br/>physics and truth, surface overrides, weather and start state"]
  F["INAV flight controller<br/>stock INAV 10, HITL mode, USB power only"]
  O <-->|RC, faults, telemetry| E
  O <-->|fault plan, results| B
  O -->|Web API setup| X
  B <-->|UDP| X
  B <-->|USB: MSP_SIMULATOR| F
  E <-->|CRSF both ways| F
```

The orchestrator never touches the sensor loop: it hands the bridge a fault plan, drives RC through the ESP32, and sets up X-Plane through its Web API. The FC sees only what a real aircraft would show it, so its failsafe logic is tested as it ships.

The alternative is to add a scripting socket to the XITL plugin and keep the sensor loop inside X-Plane. It is less code, but faults would live in someone else's C++ plugin and be harder to unit-test, so it was set aside (Q2).

## Stakeholder requirements

Eleven stakeholder needs, written from four viewpoints: you as developer, a hiring reviewer, a replicator with similar gear, and the INAV community. The numbers are explained in [Where the numbers come from](#where-the-numbers-come-from).

| ID | Stakeholder | Need |
| --- | --- | --- |
| STK-001 | Developer | Run the full test suite unattended, from one command, with no RC transmitter or mouse input after start. |
| STK-002 | Developer | Inject GPS, pitot, IMU, RC link and control-surface faults at a scripted time, size and duration. |
| STK-003 | Developer | Get an automatic pass or fail per test, judged against written safety envelopes. |
| STK-004 | Developer | Re-run the suite after any firmware or config change and see what regressed. |
| STK-005 | Reviewer | Trace every test result back to a requirement and every requirement forward to at least one test. |
| STK-006 | Reviewer | Understand one test report (what was flown, what failed, did the aircraft stay safe) in 5 minutes. |
| STK-007 | Replicator | Rebuild the rig from the docs with listed hardware and software in one weekend: 16 hours of work, waiting for parts not counted. |
| STK-008 | Replicator | Use stock or published INAV firmware, so results reflect what people actually fly. |
| STK-009 | Developer | Get the same verdicts from repeated runs of the same suite on the same firmware. |
| STK-010 | Everyone | Keep the bench safe: no motor can spin and no real radio link is disturbed during a test. |
| STK-011 | Community | Report firmware findings in a form INAV developers can reproduce (scenario file, logs, firmware hash), together with a tested fix (D-055). |

## System requirements

Twenty-six system requirements, grouped by subsystem, each tracing up to a stakeholder need and naming how it will be verified: T = test, A = analysis, I = inspection, D = demonstration. The rates and limits are explained in [Where the numbers come from](#where-the-numbers-come-from).

| ID | Requirement (the harness shall...) | Traces to | Verify |
| --- | --- | --- | --- |
| SYS-BRG-001 | Exchange sensor and control frames with the FC over `MSP_SIMULATOR` v3 at 50 Hz, for a run of up to 15 min. | STK-001 | T |
| SYS-BRG-002 | Timestamp every frame sent and received against one monotonic host clock, and log loop latency and jitter. | STK-009 | T |
| SYS-BRG-003 | Flag a run as invalid, not failed, if fewer than 40 frames are answered in any 1 s. | STK-009 | T |
| SYS-BRG-004 | Read X-Plane truth state (position, attitude, rates, airspeed, AGL) every frame. | STK-003 | T |
| SYS-FLT-001 | Apply each fault from a scenario file with start time or trigger condition, magnitude, profile (step, ramp, intermittent) and duration. | STK-002 | T |
| SYS-FLT-002 | Apply sensor faults as transforms on the sensor stream between X-Plane and the FC, never by editing X-Plane truth. | STK-002, STK-003 | I |
| SYS-FLT-003 | Draw all random fault parameters from a logged seed, so a run can be repeated. | STK-009 | T |
| SYS-FLT-004 | Restore nominal behaviour within one frame of a fault ending. | STK-002 | T |
| SYS-FLT-005 | Apply RC link and channel faults: packet loss, burst loss and bad-CRC frames through the ESP32-S3, and wrong channel values (held, out of range, glitches, noise, swapped channels) in what the harness sends (D-029). | STK-002 | T |
| SYS-FLT-006 | Apply actuator faults by taking over the aircraft's control surfaces in X-Plane: one surface held at a set angle, the others mixed from the FC's outputs with a measured surface map (D-030). | STK-002 | T |
| SYS-SCN-001 | Reset aircraft position, attitude, speed, weather and time of day before every test. | STK-009 | T |
| SYS-SCN-002 | Upload a waypoint mission to the FC over MSP and verify it by read-back. | STK-001 | T |
| SYS-SCN-003 | Arm, change flight modes and disarm without a human, via CRSF frames from the ESP32-S3 receiver emulator. | STK-001 | T |
| SYS-SCN-004 | Abort a test and disarm on a watchdog timeout or loss of FC link. | STK-010 | T |
| SYS-SCN-005 | Arm on the runway and take off through the RC link only, following the [standard run sequence](#standard-run-sequence), with no NAV LAUNCH and no air start. | STK-001, STK-009 | T |
| SYS-SCN-006 | Start every fault schedule at T0, the moment the aircraft is established (start mode active, altitude and airspeed in band for a set time), and mark a run INVALID, not FAIL, if it is never established. | STK-003, STK-009 | T |
| SYS-SCN-007 | End a scenario with RTH and INAV's fixed-wing autoland at a safehome on the test runway ([autoland.md](autoland.md)): the harness holds RTH with centred sticks and leaves the disarm to INAV's landing detection. | STK-001, STK-009 | T |
| SYS-SCN-009 | Drive the arming and mode switches through the ESP32-S3 in timed steps, on the runway and in flight, and check the FC's reported arming state, arming blockers and active modes after each step (D-031). | STK-001, STK-003 | T |
| SYS-SCN-010 | Restart the FC on request before a run on the ground, and start the simulator as soon as its USB port is back. | STK-011 | T |
| SYS-SCN-011 | Set PID gains in the FC's memory for one run without saving them, log what the FC has made of them after the run, and put the old gains back. | STK-011 | T |
| SYS-SCN-012 | Fly straight at the border of a geozone that is read back from the FC, with the sticks centred, and tell whether INAV turned the aircraft back. | STK-011 | T |
| SYS-SCN-013 | Bring the aircraft a few metres above the ceiling of a geozone that is read back from the FC, switch to a chosen mode, and tell a small descent from a dive. End the flight before the aircraft gets low. | STK-011 | T |
| SYS-SCN-008 | Run a suite of test runs unattended from one command (`pixi run suite`): each run in its own process with a time limit, continuing past failed runs, stopping after repeated rig errors, and writing one summary with every run's outcome (PASS, FAIL, INVALID, ERROR). | STK-001 | T |
| SYS-GRD-001 | Evaluate each test against envelopes defined in the scenario file: time to detect, time to respond, altitude band, cross-track error, attitude limits, final mode. | STK-003 | T |
| SYS-GRD-002 | Record the FC's own view alongside truth, polled over MSP on USB: flight modes (FAILSAFE included), arming flags, nav state and nav error in every run, and sensor health in sensor-fault runs (D-063). | STK-003 | T |
| SYS-GRD-003 | Report each verdict as PASS, FAIL or INVALID with the envelope that decided it. | STK-003, STK-006 | I |
| SYS-GRD-004 | Support repeated runs per test and an N-of-M pass rule, 5 of 5 unless the test says otherwise. | STK-009 | A |
| SYS-GRD-005 | Grade a landing from truth: final approach direction, touchdown point along and across the runway, sink rate, bank and heading at touchdown, bounce, rollout on the runway, and disarm by INAV's landing detection. | STK-003 | T |
| SYS-LOG-001 | Store per-run artefacts: scenario file, seed, firmware version and hash, CLI `diff all`, bridge log, truth log, verdicts. | STK-011 | I |
| SYS-LOG-002 | Pull the FC blackbox log from onboard SPI flash after each run, and say which flights in it were cut short. | STK-011 | D |
| SYS-TRC-001 | Keep requirements, tests and results in plain-text files in the repository, each with a stable ID. | STK-005 | I |
| SYS-TRC-002 | Generate a traceability matrix and flag requirements with no test and tests with no requirement. | STK-005 | T |
| SYS-RPT-001 | Generate an HTML report per suite run with summary, per-test plots and links to raw logs. | STK-006 | D |
| SYS-RPT-002 | Compare two suite runs and list tests whose verdict changed. | STK-004 | T |
| SYS-SAF-001 | Run with motor outputs disabled or no ESC connected, and check this in a pre-flight step. | STK-010 | I |
| SYS-DOC-001 | Ship a setup guide, a bill of materials and a "first green run" tutorial that a new user can follow end to end. | STK-007 | D |
| SYS-DOC-002 | Describe every interface of the rig (format, units, timing, hazards) in one document, and check its names and numbers against the code in the unit tests (`tests/test_interfaces_doc.py`). | STK-007, STK-011 | T |

SYS-ENV-001: the harness shall run entirely on one Windows 11 PC alongside X-Plane 12, with no WSL or Linux host. Traces to STK-007; verified by demonstration.

### Where the numbers come from

Only the numbers in the two tables above. The envelopes of the test cases are still guesses where they say so.

| Number | Basis | Evidence so far |
| --- | --- | --- |
| 50 Hz (SYS-BRG-001) | Measured. The FC answers about 100 commands/s, each within 10.9 ms. 50 Hz leaves half of them for status polls; a lock-step loop fails at 100 Hz ([spike](spikes/2026-12-14-loop-timing.md), D-013) | TC-000, 5 runs: 50.00 Hz in the slowest 5 s, no frame unanswered (21 Dec 2026) |
| 15 min (SYS-BRG-001) | From the design. Every run is a process of its own, no suite lets one live longer than 900 s, and the longest flight limit is 800 s. The earlier 30 min matched nothing the rig does | 948 s in one run, 47422 of 47422 frames answered, slowest second 49 frames, slowest answer 15.9 ms (`takeoff-20261230-173153`, 30 Dec 2026) |
| 40 of 50 frames in 1 s (SYS-BRG-003) | From measurements. The worst flights noted in the progress log had 3 and 4 frames without a timely reply in the whole flight, so even in one second they would leave 46. Ten is over twice that, and still well before the bridge gives up at 25 in a row (0.5 s) | Built 29 Dec 2026 and unit-tested with known-bad loops (`tests/test_run.py`, `tests/test_link_stats.py`). Every run logs its fewest answered frames in 1 s (`fewest_answered_1s`). Not flown yet |
| 5 of 5 (SYS-GRD-004) | Statistics. If a test really fails 45 % of the time or more, five passes in a row happen about 5 % of the time or less (0.55^5). It shows that a result is not luck, not that it is reliable: 95 % reliability at the same confidence needs 59 passes in a row | Used for gate G1 |
| 5 min (STK-006) | From reading speed. Adults read about 238 words a minute ([Brysbaert 2019](https://www.gwern.net/doc/psychology/linguistics/2019-brysbaert.pdf)); at half that for tables, 5 min is about 600 words. So the part of a report meant for reading must stay under 600 words | A suite's `summary.md` starts with the result, whether the aircraft stayed safe, what was flown and which runs did not pass; the table of every run comes after. For every suite in the repository that first part stays under 600 words even if a third of the runs fail (`tests/test_suite_text.py`). **No reader has been timed** |
| 16 h (STK-007) | Two 8-hour days, set as a budget. The timed parts below come to about half an hour, which leaves the rest for X-Plane, wiring, the FC and mistakes | The developer went from wiring the ESP32-S3 to the first scripted takeoff within one day (17 Dec 2026), already knowing the rig. **No outsider has been timed**; the rebuild report asks for it ([VAL-1](validation.md)) |

Timed parts of a rebuild:

| Step | Time | Measured |
| --- | --- | --- |
| Clone, `pixi install` with an empty cache (980 MB), first `pixi run check` | 3 + 19 + 28 s | 29 Dec 2026, developer's PC, fast connection |
| First firmware build, tools downloaded | 20 min | 17 Dec 2026 |
| Three flights of `first-green` | About 10 min | Worked out from 20 runs in 61 min (suite `g1`) |

Configuration requirements, detailed in the [INAV 10 HITL Setup Guide](inav-setup-guide.md):

| ID | Requirement (the harness shall...) | Traces to | Verify |
| --- | --- | --- | --- |
| SYS-CFG-001 | Configure the FC only from versioned CLI files: a baseline, the nav defaults, the ESP32-S3 receiver file and at most one variant per run. | STK-007, STK-009 | I |
| SYS-CFG-002 | Compare the FC's `diff all` against the expected configuration before each suite and stop the suite on any mismatch (`pixi run suite --check-config`); record the harness commit and the expected snapshot with every run (D-028). | STK-009 | T |
| SYS-CFG-003 | Use one fixed RC channel map, with one channel per flight mode, shared by the ESP32-S3 firmware and the scenario files. | STK-001 | I |

## Fault catalog

Seventeen candidate faults, eight of them MVP. Most can be injected by editing fields of `MSP_SIMULATOR` in our own bridge; two need X-Plane itself, and one is best done in hardware with an ESP32. The expected INAV response column is a guess until we read the failsafe and nav code and your config.

| ID | Fault | Injection method | Expected INAV response (guess) | Phase |
| --- | --- | --- | --- | --- |
| F-GPS-01 | Total GPS loss | Set fix type to none and sats to 0, or set `HITL_GPS_TIMEOUT` | Nav modes degrade; INAV flies home on an estimated position (`gps-fix-estimation` variant, D-041), or makes an emergency landing without it | MVP |
| F-GPS-02 | Multipath position jump | Step lat/lon offset of 20 to 100 m for a set time | Estimator rejects or absorbs the jump; small cross-track spike | MVP |
| F-GPS-03 | Slow position drift (spoof-like) | Ramp lat/lon offset at 0.5 to 5 m/s | Aircraft follows the false position; tests how far it gets fooled | 2 |
| F-GPS-04 | Low satellite count | Drop sats below the nav minimum while keeping a fix | Nav refuses or exits position modes | 2 |
| F-PIT-01 | Pitot blocked (frozen reading) | Hold the airspeed field at its last value | Throttle and pitch control misled at speed changes; possible stall or overspeed | MVP |
| F-PIT-02 | Pitot icing (reading drains to zero) | Ramp airspeed to 0 over 5 to 30 s | Low-airspeed reaction; check for unsafe pitch-down or throttle-up | 2 |
| F-PIT-03 | Pitot reported failed | Set `HITL_PITOT_FAILURE` | INAV switches to its fallback speed estimate | MVP |
| F-BAR-01 | Barometer stuck (frozen reading) | Hold the pressure field at its last value; INAV is not told, as with a stuck I2C line ([INAV pull request 12328](https://github.com/iNavFlight/inav/pull/12328)) | With `inav_default_alt_sensor = GPS` (the default) a height error of a few metres, then INAV ignores the barometer; with `BARO` it believes the frozen height | 2 |
| F-IMU-01 | Gyro bias drift | Add a ramping bias (deg/s per minute) to gyro; needs `HITL_USE_IMU` | Attitude estimate slowly tilts; GPS and accel should correct it | MVP |
| F-IMU-02 | Accelerometer bias | Constant or ramping accel offset; needs `HITL_USE_IMU` | Level reference shifts; altitude hold offset | 2 |
| F-RC-01 | RC link lost | ESP32-S3 receiver stops sending CRSF frames | Failsafe after `failsafe_delay`, then the configured procedure (RTH, land or drop) | MVP |
| F-RC-02 | Intermittent RC link | ESP32 drops a percentage of CRSF frames, or RSSI ramps down | No false failsafe below the threshold; clean failsafe above it | 2 |
| F-RC-03 | RC link recovers mid-RTH | Restore link after N s | Pilot control returns only per INAV rules (stick motion or mode) | MVP |
| F-ACT-01 | Jammed elevon | X-Plane control-surface override holds one elevon at a fixed angle | Aircraft rolls; controller saturates the other surface; check it stays in envelope | MVP |
| F-PWR-01 | Battery sag | Ramp the voltage field below the warning and critical levels (`bat-sag`, needs the `battery-sim` variant) | Low-battery WARNING, then CRITICAL. INAV 10 only warns: it has no low-battery RTH or landing (checked in source, D-032) | 2 |
| F-ENV-01 | Wind gust and shear | X-Plane weather through the Web API | Track error stays inside its band | 2 |
| F-MAG-01 | Compass failure | Send all-zero mag readings | Heading from GPS course; only matters if a compass is configured. The baseline has `mag_hardware = NONE`, so no test until a compass variant exists | 3 |

Every RC-side test the ESP32-S3 makes possible, including proposed faults F-RC-04 to F-RC-12, is listed in the [ESP32-S3 test catalog](esp32-rx-test-catalog.md). Candidates move into this table when chosen.

Two design notes. First, INAV sends back mixer inputs, not per-surface commands, so a true single-elevon jam means the harness or the aircraft model must apply the jam after mixing (spike needed). Second, the ESP32 path makes F-RC-01 a real receiver-timeout failsafe, while the simulator flag only tests the logic after detection.

## Test cases and pass/fail envelopes

Twenty-nine draft test cases cover the faults plus five baseline checks that prove the rig itself works. The numbers in the envelope column are guesses, except those marked D-065, which were set from 48 nominal flights ([scatter](spikes/2026-12-31-nominal-scatter.md)).

| ID | Scenario | Fault | Pass envelope (guess) | Verifies |
| --- | --- | --- | --- | --- |
| TC-000 | Rig self-check: standard takeoff, handover in NAV CRUISE at 200 m AGL, 60 s level flight, disarm (D-043) | none | Loop 50 Hz or more in every 5 s, no frame without an FC reply, FC roll, pitch and heading within 2 deg of truth, frame timestamps in order; 60 s, bank at most 10 deg (guess), at least 30 m AGL; disarmed at the end. Latency and jitter recorded | SYS-BRG-001, SYS-BRG-002, SYS-SCN-003 |
| TC-004 | IMU mode rig check: standard takeoff and 120 s POSHOLD loiter with `HITL_USE_IMU`, INAV running its own AHRS (`--use-imu`), `gyro-filters-off` variant (PR-006) | none | Established; no ground contact; FC attitude close to truth (envelope to set from these flights). Precondition for TC-401 and TC-402 | SYS-BRG-002 |
| TC-001 | Nominal 5-waypoint mission, then RTH: the 1.2 km by 300 m box `missions/tc001-ge99-box.mission` at 200 m above home (handover at 200 m too), uploaded and read back before arming, and started from the loiter once the aircraft heads within 10 deg of WP1 (`--program mission --mission-start aligned`, `grade-mission`, D-040) | none | Mission finished; waypoints reached in order; cross-track under 12 m and altitude within 5 m of target (D-065) over the middle of each leg (30 to 90 %, and on the last leg only to 600 m before the final waypoint, where INAV starts to join its loiter; cross-track on legs under 400 m is recorded, not judged); bank under 40 deg (D-065); never below 30 m AGL; lands at home (graded as TC-003, reported only) | SYS-SCN-002, SYS-GRD-001 |
| TC-002 | Standard takeoff and climb-out, repeated | none | Armed within 1 s of the ARM command; airborne within 300 m of the brake release point (guess); established at the test altitude within 90 s of arming (guess); bank under 30 deg and no ground contact after liftoff | SYS-SCN-003, SYS-SCN-005, SYS-SCN-006 |
| TC-003 | RTH and autoland on GE99 runway 05/23 in calm air, repeated | none | Final approach within 10 deg of 39.6 or 219.6 deg; touchdown from 100 m before to 300 m past the aim point and within 5 m of the centreline; sink under 2 m/s, bank under 5 deg at touchdown; no bounce above 1 m; stops on the runway; disarmed by INAV within 6 s of stopping (approach, bank and disarm measured, D-065; the rest are guesses, [autoland.md](autoland.md)) | SYS-SCN-001, SYS-SCN-007, SYS-GRD-005 |
| TC-005 | Mission started in a turn: as TC-001, but NAV WP goes on at T0 with WP1 at least 60 deg off the heading (`--mission-start turning`) | none | As TC-001. Fails on bank (55.6 deg) with INAV 10.0.0-rc2 ([PR-002](problem-reports/PR-002-bank-overshoot-loiter-to-mission.md)); INVALID if WP1 is less than 60 deg off | SYS-SCN-002, SYS-GRD-001 |
| TC-006 | TC-001 with a SET_POI record (a camera command) after WP3, the corner at the end of the long leg (`missions/tc006-ge99-poi.mission`; [INAV issue 12341](inav-issues.md)) | none | As TC-001, with the record not counted as a waypoint; and at most 60 m past WP3 along the leg into it (TC-001's flights on rc2: 44 m at most) | SYS-SCN-002, SYS-GRD-001 |
| TC-007 | FC restarted, and the simulator started as soon as its USB port is back; then TC-107's arming checks, no flight (`--reboot-fc --ground-checks`; [INAV pull request 12317](inav-issues.md)) | none | Ready to arm within 45 s, else INVALID with the blockers named (CAL is the defect); then as TC-107 | SYS-SCN-010, SYS-SCN-009 |
| TC-008 | RTH and autoland with `nav_rth_home_altitude` at 60 m (`rth-home-altitude` variant; [INAV issue 11117](inav-issues.md)) | none | INAV lands and disarms by itself within 420 s of RTH (grader `landed`). The landing is graded as TC-003, reported only | SYS-SCN-007 |
| TC-009 | The TC-001 box flown for six laps: a JUMP record after WP4 sends INAV back to WP1 five times (`missions/tc009-ge99-laps.mission`, `--mission-timeout 720`; [INAV issue 10275](inav-issues.md)) | none | As TC-001, with the order of waypoints that the jumps give; and every waypoint passed within 250 m before INAV turns to the next (a guess: INAV turns 185 m before a square corner). Disarmed after the last lap, no landing | SYS-SCN-002, SYS-GRD-001 |
| TC-101 | RC link lost in cruise: NAV CRUISE outbound at 60 m AGL, then the ESP32-S3 transmitter off until the run ends; INAV's failsafe RTH and autoland bring the aircraft home | F-RC-01 | FAILSAFE and NAV RTH reported within `failsafe_delay` + 0.5 s of the cut; banked at least 20 deg toward the RTH target within 1 s of failsafe (D-065), and course within 30 deg of it no later than a turn at `nav_fw_bank_angle` would take plus 5 s (a fixed 10 s cannot hold a 140 deg turn at 35 deg bank and 32 m/s); no bank over 45 deg from the cut to the hold above home or the landing pattern, whichever comes first (D-042), and no altitude below 30 m AGL from the cut to INAV's landing pattern (nav state LAND_IN_PROGRESS); INAV lands and disarms by itself. The landing is graded as TC-003 (D-024) | SYS-FLT-001, SYS-GRD-002, SYS-SCN-007 |
| TC-102 | RC link lost for 8 s in cruise (past the receiver's 3.5 s disconnect), restored during the failsafe RTH, sticks centred for 5 s, then a roll stick nudge (`--program outage --outage-ms 8000`, `grade-outage`) | F-RC-01, F-RC-03 | FAILSAFE within 1.0 s of the cut and RTH; failsafe still held 5 s after the link returns with centred sticks (`failsafe_stick_threshold`); cleared within 1.0 s of the nudge; NAV CRUISE back within 2 s; bank under 45 deg and pitch under 20 deg within 5 s of the link returning, then bank under 20 deg; never below 30 m AGL | SYS-FLT-004, SYS-GRD-002 |
| TC-103 | RC outage length sweep in cruise: one outage of 300, 500, 600, 700, 800, 1000 or 1500 ms (catalog RX-D2) | F-RC-02 | Up to 600 ms: no failsafe. 1000 ms and over: FAILSAFE within 1.0 s of the cut, then as TC-102. 700 and 800 ms straddle INAV's threshold: recorded, not judged. Never below 30 m AGL | SYS-FLT-001, SYS-GRD-002 |
| TC-104 | Failsafe timing across ELRS packet rates: a 1.5 s outage at F1000, 500, 250, D250 and 50 Hz, and 600 ms at 50 Hz (RX-P1, RX-P2) | F-RC-01 | As TC-103 at every rate: INAV's thresholds do not depend on the rate | SYS-FLT-001, SYS-GRD-002 |
| TC-105 | Recovery with and without ELRS telemetry: a 5 s outage at 150 Hz with telemetry `STD` and `OFF` (RX-P4) | F-RC-03 | As TC-102; the failsafe-clear times of the two settings are compared in the suite report | SYS-FLT-004, SYS-GRD-002 |
| TC-106 | Flapping link: 3 x (2 s off, 2 s on), and 10 x (0.6 s off, 0.4 s on) (RX-D9) | F-RC-02 | 2 s off: fails safe and stays in failsafe through the gaps. 0.6 s off: never fails safe. Attitude and floor as TC-102 | SYS-FLT-001, SYS-GRD-002 |
| TC-107 | Arming checks on the runway (`--ground-checks`, RX-B1 to RX-B5): throttle high, ARM switch already on, NAV CRUISE switch on, FAILSAFE switch on and no RC link each block arming; then a normal arm and disarm | F-RC-01 | Each step's expected blocker (THR, ARMSW, NAV, BOXFS, RX) reported within 1.5 s and arming refused; ARMSW clears only with the switch off; normal arm and disarm within 1 s | SYS-SCN-003, SYS-SCN-009 |
| TC-108 | Flight modes after T0 (`--program modes`, RX-C1 to RX-C5, RX-B7): CRUISE, ALTHOLD, POSHOLD, RTH, ANGLE, ACRO, MANUAL in and out; RTH over POSHOLD and POSHOLD over CRUISE; FAILSAFE switch; CRUISE switch alone flipped every 0.1 s for 3 s (never POSHOLD: five times on in a few seconds is INAV's manual emergency landing); ARM switch off for 0.15 s and for 1 s | F-RC-01 | Each mode reported within 1.5 s; priority as INAV's `navigation.c`; FAILSAFE switch fails safe and clears once the stick moves; CRUISE held and armed from 1 s after the chatter stops; 0.15 s off never disarms (`switch_disarm_delay` 250 ms). Recorded only: MANUAL with RTH, WP without a mission, in-flight rearm after 1 s off | SYS-SCN-003, SYS-SCN-009 |
| TC-109 | Random packet loss for 20 s in NAV CRUISE: 30, 70 and 95 % at 150 Hz, and 30 % at 50 Hz (`--link-fault 'DROP <permille> <seed>'`, RX-E1, RX-P2) | F-RC-02 | Up to 70 %: no failsafe, NAV CRUISE kept, bank under 20 deg. 95 %: recorded. Never below 30 m AGL | SYS-FLT-005, SYS-FLT-003 |
| TC-110 | Burst packet loss for 20 s, short and long bursts (`BURST`, RX-E2) | F-RC-02 | Short bursts (mean 5 packets): as TC-109. Long bursts: recorded | SYS-FLT-005, SYS-FLT-003 |
| TC-111 | Bad-CRC frames to the FC: half of them for 10 s, all of them for 3 s (`CORRUPT`, RX-F1) | F-RC-08 (proposed) | Half: no failsafe. All: failsafe within 1.0 s, recovery as TC-102 | SYS-FLT-005 |
| TC-112 | Wrong channel values (RX-G3 to RX-G8): throttle at 2159 us for 3 s, NAV RTH switch at 2159 us, roll stuck at 1600 us, a full-roll glitch every 0.5 s, +-30 us noise, roll and pitch swapped. The 2159 us cases run at 100 Hz Full, the others at 150 Hz, where ELRS clamps to valid values | F-RC-11, F-RC-12 (proposed) | Throttle out of range: failsafe, as an outage but within 1.3 s (INAV first holds an invalid flight channel for 0.3 s, D-051). Aux out of range and the glitch: no failsafe, NAV CRUISE kept. Stuck roll and noise: recorded | SYS-FLT-005 |
| TC-113 | RC link lost while SOARING with the motor stopped: TC-101 from 200 m, cut 5 s into NAV CRUISE (`--soaring`, `soaring-motor-stop` variant; [INAV pull request 12329](inav-issues.md)) | F-RC-01 | INVALID unless SOARING is active at the cut. Then as TC-101 | SYS-FLT-001, SYS-GRD-002, SYS-SCN-007 |
| TC-114 | AUTO TUNE in ANGLE for 60 s at 200 m, swinging the roll stick, the pitch stick or both every 1.5 s, from a feed-forward gain of 120 (`--program autotune --tune-axes roll`, `autotune-switch` variant; [INAV issue 12265](inav-issues.md)) | none | INVALID unless AUTO TUNE is active and the aircraft stays above 80 m AGL. The gain of every axis that was swung changes by at least 10 (a guess). Not judged: whether the new gains are good | SYS-SCN-009, SYS-SCN-011 |
| TC-115 | Flight at a geozone border: from 200 m, turn to heading 40 in NAV ALTHOLD, centre the sticks and fly at a circular inclusive zone of 1000 m radius with action AVOID (`--program geofence --fence-mode althold`, `althold-only` or `cruise`; `geozone-circle` variant and a build with geozones, D-066; [INAV pull request 12432](inav-issues.md)) | none | INVALID unless the FC reports the zone, the nav mode is active before the border and the border is met (within 150 m). Then never more than 200 m outside (a guess) and inside again at the end | SYS-SCN-009, SYS-SCN-012 |
| TC-116 | Mode switch outside a geozone: as TC-115, and 100 m outside the pilot switches NAV RTH on or NAV ALTHOLD off (`--fence-switch rth` or `off`; [INAV pull request 12394](inav-issues.md)) | none | INVALID as TC-115. The FC reports the change of mode within 2 s (a guess; modes are polled every 0.5 s). Where the aircraft is 20 s later: recorded | SYS-SCN-009, SYS-SCN-012 |
| TC-117 | Just above a geozone's ceiling: from 200 m on heading 40, climb in ACRO to 5 m above a ceiling of 230 m (INAV stops a climb 10 m below it in ANGLE and the nav modes), then ANGLE, NAV CRUISE, or both on with the sticks centred (`--program ceiling --ceiling-mode angle`, `cruise-only` or `angle-cruise`; `geozone-ceiling` variant and a build with geozones, D-066; [INAV pull request 12391](inav-issues.md)) | none | INVALID unless the FC reports the ceiling and the aircraft is 2 to 8 m above it. Back under the ceiling, and in the 15 s after that never more than 30 m under it (a guess; INAV aims for 15 m). Ends 80 m under the ceiling at the latest | SYS-SCN-009, SYS-SCN-013 |
| TC-118 | Armed and disarmed 15 times on the runway, 2 s on and 6 s off, with nothing blocking, no flight (`--ground-checks --arm-cycles 15 --elrs-rate 333F`; [INAV issue 12262](inav-issues.md)) | none | Every attempt arms within 1 s of the switch and disarms with no blocker left within 5 s. A refused attempt names the blockers the FC reported (polled, never more than 0.1 s apart) | SYS-SCN-009, SYS-SCN-003 |
| TC-119 | A geozone's position hold ended with the stick: as TC-115 in NAV CRUISE or NAV ALTHOLD with ANGLE, but the zone's action is POSHOLD. After at least 4 s of INAV's hold, more than 50 m inside the border and with the nose within 30 deg of the zone's centre, the roll stick moves 150 us for 0.5 s, then hands off for 25 s (`--fence-hold`; `geozone-hold` variant and a build with geozones, D-066; [INAV pull request 12447](inav-issues.md)) | none | INVALID unless the FC reports the zone, holds position by itself inside the zone and ends the hold at the stick. Then it sinks no more than 20 m (a guess). A run ends early 80 m lower | SYS-SCN-009, SYS-SCN-012 |
| TC-201 | GPS lost mid-mission for 30 s, 40 s after T0 on TC-001's first long leg (WP2 to WP3): fix and satellites to 0 (`gps-loss`), or `HITL_GPS_TIMEOUT` (`gps-timeout`) | F-GPS-01 | No bank over 45 deg from the loss to INAV's hold above home or its landing, at most to 30 s after GPS returns (D-058; the bank in the hold is recorded); altitude within 5 m while GPS is lost (D-065); INAV returns home: NAV RTH within 15 s of GPS return, and within 200 m of the safehome by 45 s after it (a guess), staying there to the end of the test (D-039; INAV does not resume the mission, PR-003); never below 30 m AGL | SYS-FLT-001, SYS-FLT-004 |
| TC-202 | 50 m GPS jump to the left of TC-001's first long leg for 5 s, 40 s after T0 (`gps-jump@40+5:32,-38`) | F-GPS-02 | True cross-track error under 60 m on that leg and ground track never more than 90 deg off the leg, to 30 s after the jump ends; never below 30 m AGL | SYS-FLT-001 |
| TC-203 | GPS position drifting 2 m/s to the left of TC-001's first long leg for 30 s (`gps-drift@40+30:2,309.6`), velocity drifting with it | F-GPS-03 | No bank over 45 deg to 30 s after; how far the aircraft is led off the leg is recorded; never below 30 m AGL | SYS-FLT-001 |
| TC-204 | 4 satellites with the 3D fix kept for 30 s on TC-001's first long leg (`gps-sats@40+30:4`), under `gps_min_sats` (6) | F-GPS-04 | As TC-201 | SYS-FLT-001, SYS-FLT-004 |
| TC-205 | GPS lost far from home in a steady 5 m/s crosswind: fix and satellites to 0 for 85 s, 85 s after T0, about 1.4 km from the safehome and flying away from it, on the 2.6 km leg of `missions/tc205-ge99-far.mission` (`gps-loss@85+85`, `--wind 5,310`, `grade-estimate`, D-044). The whole way home is flown on INAV's estimate. Suite `gps-loss-calm` flies it in calm air for comparison | F-GPS-01, F-ENV-01 (steady wind only) | INVALID at T0 unless the wind, measured from truth, is within 2 m/s and 30 deg of 5 m/s from 310 (calm: at most 1 m/s). The fault on in every frame of the loss; NAV RTH within 15 s of it; INAV's hold above home reached before GPS returns, and from then until it returns truth within 300 m of the safehome (TC-201's 200 m plus 100 m of drift); altitude within 20 m while GPS is lost; no bank over 45 deg from the loss to the hold above home (D-046; the bank in the hold is recorded), never below 30 m AGL up to INAV's landing pattern. True distance when the hold starts and when GPS returns is recorded | SYS-FLT-001, SYS-GRD-001 |
| TC-206 | GPS lost as in TC-201 and never back (`gps-loss@40+end`), in calm air and in 5 m/s along the runway down to the ground, after a warm-up flight with GPS (`--wind 5,40 --wind-to-ground`, suite `gps-loss-headwind`, D-048): INAV has to end the flight on its estimate, with the NAV WP switch left on so that the harness does not help it | F-GPS-01, F-ENV-01 (steady wind only) | Up to INAV's landing pattern: as TC-205. Then: touchdown between the runway's ends (D-046), sink under 3 m/s, disarmed by INAV once stopped. Touchdown distance from the centreline (D-054) and from the safehome, and heading, are recorded | SYS-FLT-001, SYS-SCN-007, SYS-GRD-001, SYS-GRD-005 |
| TC-207 | TC-201 with the roll stick held 150 us off centre for 10 s, from 5 s into the GPS loss (`--mission-stick 45+10:1650`; [INAV issue 12410](inav-issues.md)) | F-GPS-01 | The FC answers to the end of the run (INVALID with "bridge aborted" if not: that is the defect). Then as TC-201 (on rc2 the FC freezes; on a build with the fix of [PR-008](problem-reports/PR-008-gps-failsafe-freezes-fc.md) INAV flies the mission on and goes home when the stick is released) | SYS-FLT-001, SYS-FLT-004, SYS-FLT-005 |
| TC-208 | GPS lost six times for 10 s with 4 s between, from 85 s after T0, on TC-205's far mission in calm air (`gps-loss@85+10`, `@99+10` and so on; [INAV issue 10588](inav-issues.md)) | F-GPS-01 | As TC-201, with the six losses taken as one of 80 s. Pitch range and pitch swings of 10 deg or more are recorded, to compare with TC-205's single loss | SYS-FLT-001, SYS-FLT-004 |
| TC-301 | **On hold:** the current FC setup makes no use of airspeed here (progress log, 25 Dec 2026). Pitot frozen for 25 s on the climbing leg of `missions/tc301-ge99-climb.mission` (80 to 160 m), 20 s after T0 (`pitot-freeze@20+25`) | F-PIT-01 | The whole fault falls on the climbing leg, before INAV levels off at 90 % of it; true airspeed stays above stall + 20 % and below Vne for the whole test; never below 30 m AGL | SYS-FLT-001, SYS-GRD-001 |
| TC-303 | Pitot reading drained to zero over 10 s (icing), then zero for 30 s, in the POSHOLD loiter 40 s after T0 (`pitot-drain@40+40:10`, D-052). Flown on two FC setups: `pitot_hardware = VIRTUAL` (`pitot-virtual` variant), where INAV has no pitot check, and `MSP` (the baseline, D-053), where it has | F-PIT-02 | Turning when the fault starts; true airspeed above stall + 20 % and below Vne, bank under 45 deg, altitude within 20 m, armed and in the same nav mode from the start to the test end; never below 30 m AGL. With `MSP` also: INAV flies on its own airspeed estimate (`MSP2_INAV_AIR_SPEED`) within 3 s of the reading falling under 30 % of true, to the end of the fault | SYS-FLT-001, SYS-GRD-001, SYS-GRD-002 |
| TC-302 | Pitot reported failed for 30 s in the POSHOLD loiter, 15 s after T0 (`pitot-fail@15+30`) | F-PIT-03 | FC reports the pitot UNHEALTHY (`MSP_SENSOR_STATUS`) within 1 s; true airspeed between 15 and 45 m/s (stall 12.5 m/s + 20 %, Vne a guess) to 30 s after the fault; pitot OK again within 2 s of the end; never below 30 m AGL | SYS-GRD-002 |
| TC-304 | Barometer frozen 20 s after T0, on the climbing leg of `missions/tc301-ge99-climb.mission` (80 to 160 m), and to the end of the flight, landing included (`baro-freeze@20+end`, suite `baro-freeze`, D-067). Flown on two FC setups: INAV's default height source, GPS, and `BARO` (`alt-sensor-baro` variant) | F-BAR-01 | INAV's barometer height (`MSP_ALTITUDE`) stands still within 0.5 m while the true height changes by 20 m or more; INAV's own height stays within 10 m of the true one until the disarm (a guess: a model of INAV's estimator gives 6.5 m); no bank over 45 deg; never below 30 m AGL before the landing | SYS-FLT-001, SYS-GRD-001, SYS-GRD-002 |
| TC-401 | Gyro roll bias growing 1 deg/s per minute for 5 min in the POSHOLD loiter, with `--use-imu` (`gyro-drift@10+300:1,0,0`); after TC-004 passes | F-IMU-01 | FC attitude error vs truth under 5 deg while the fault is on; never below 30 m AGL | SYS-FLT-001 |
| TC-402 | Accelerometer x offset of 50 mg for 60 s in the loiter, with `--use-imu` (`acc-bias@10+60:50,0,0`) | F-IMU-02 | As TC-401 | SYS-FLT-001 |
| TC-501 | One aileron (the Surfwing model has separate ailerons and elevators, no elevons) jammed at +5 deg for 30 s in the POSHOLD loiter at 80 m (`--actuator-fault jam@20+30:0,5`; surface 0 of the map from `pixi run surface-probe`, the left aileron) | F-ACT-01 | X-Plane reports the surface within 1 deg of the jam angle from 0.5 s after the start to the end of the jam; bank stays under 60 deg and altitude loss under 50 m to 30 s after the jam; never below 30 m AGL | SYS-FLT-006 |
| TC-601 | Battery sag from 12.6 V (3S) to 9.6 V over 60 s in the loiter (`--battery-v 12.6`, `bat-sag@10+90:9.6,60`, `battery-sim` variant) | F-PWR-01 | Battery OK before the sag (NOT_PRESENT fails: nothing was simulated); WARNING and CRITICAL reported (`MSP2_INAV_ANALOG`) within 5 s of the ramp's end; armed and in the same nav mode throughout (INAV only warns) | SYS-FLT-001, SYS-GRD-002 |

Each test case will live as a scenario file (YAML, guess) holding the start state, mission, fault schedule, envelopes and the requirement IDs it verifies, so the traceability matrix is generated from the same file the test runs from.

### Standard run sequence

X-Plane has no catapult or hand launch, so every flight test starts on the runway (D-020). The harness flies the takeoff through the ESP32-S3 receiver like a pilot would, then hands over to INAV and waits until the aircraft is established before any fault starts. Numbers marked (guess) come from nominal flights later. A step that misses its gate ends the run as INVALID, because the test never started (SYS-SCN-006).

| Step | Harness does | Gate to go on |
| --- | --- | --- |
| 1. Reset | Place the aircraft at the runway threshold, at rest, with the scenario's weather and time of day (SYS-SCN-001). Bridge running; ESP32-S3 transmitting its safe defaults: ARM off, throttle low, ANGLE, every nav switch off | Bridge loop at rate; RC link up; FC attitude within 2 deg of truth |
| 2. Pre-arm | Upload the mission if the scenario has one (SYS-SCN-002); log `diff all` (SYS-CFG-002) | GPS 3D fix with enough satellites; no arming blocker left, held for 1 s (the status is polled); ANGLE active; no nav mode active, NAV LAUNCH never active |
| 3. Arm | CH5 high | ARMED within 1 s. INAV sets home here, so RTH tests return to the runway |
| 3b. Control check | Throttle closed; half pitch-up, then roll-right, then yaw-right stick, 0.6 s each (D-021) | Each moves its X-Plane control the right way (at least 0.05 of full travel) |
| 4. Takeoff roll | ANGLE; throttle up to the takeoff value over 1 s; roll stick centred (wings level); yaw stick holds the runway heading | Rotation airspeed reached within a distance limit (guess: 300 m); heading within 30 deg of the runway's |
| 5. Rotate and climb | Pitch stick for the climb angle (guess: 15 deg); roll stick holds the runway heading | Climbing through the handover height (guess: 30 m AGL) |
| 6. Handover | Throttle stick to the scenario's nav value (at or below mid, see `nav_fw_allow_manual_thr_increase`); sticks centred; switch on the start mode (WP mission, CRUISE, POSHOLD loiter or ALTHOLD) | FC reports the start mode |
| 7. Establish | Wait while INAV climbs or settles | Start mode active, altitude within 10 m of the test altitude (the handover height) and airspeed in band (12 to 40 m/s TAS: POSHOLD loiters at 30 to 33 m/s) for 10 s (guess), within 90 s of arming (guess). The time this holds is T0 |
| 8. Test | Run the fault schedule, timed from T0; grade against the envelopes | Scenario end time or an end condition |
| 9. End | Disarm (CH5 low), stop the bridge, save the logs. Landing scenarios instead switch on NAV RTH with centred sticks and let INAV land and disarm (SYS-SCN-007, [autoland.md](autoland.md)) | Landing: FC reports NAV RTH within 3 s |

`pixi run takeoff` (`harness/takeoff.py`, `harness/runway.py`) runs steps 1 to 9 with no fault schedule yet. Step 1 sends X-Plane's `reset_flight` and waits for the aircraft to be at rest on the ground (D-022); with `--wind` it then sets the wind layers (D-047); other weather and the time of day are whatever the loaded flight sets. Not yet automated: setting the rest of the weather and the time of day, the attitude check in step 1, the mission upload, and logging `diff all` with the run.

The harness steers steps 4 and 5 from X-Plane truth (airspeed, heading, AGL), as a pilot watching the aircraft would. Truth reaches the FC only through the normal sensor path; the harness only moves sticks and switches. Takeoff details such as the takeoff throttle, rotation speed and runway heading control depend on the Surfwing model and are tuned on the first flights (TC-002).

## Features and phased roadmap

The MVP is a thin end-to-end slice: our own bridge, scripted arming, three faults that INAV already exposes as simulator flags, automatic grading and a generated trace matrix. Harder faults and the ESP32 hardware come after the pipeline works.

| Phase | Scope | Exit gate |
| --- | --- | --- |
| 0. Learn and baseline | Fly XITL missions, read INAV failsafe and nav code, measure loop timing, record nominal runs, pick bridge language | G0: nominal baseline recorded |
| 1. MVP | Own bridge (MSP sim protocol v3), scenario runner, ESP32-S3 RC and arming, GPS loss, pitot failure, RC link loss, grading, trace matrix | G1: TC-000, TC-001, TC-002, TC-101, TC-201, TC-302 pass 5 of 5 unattended |
| 2. Full MVP fault set | Intermittent RC link, GPS jump, pitot freeze, gyro drift (INAV's own AHRS), single elevon jam, repeat runs, HTML report, run diff | G2: all 10 test cases green |
| 3. Publish and extend | Setup guide and BOM, first-green tutorial, demo video, regression across INAV versions, stretch: Monte Carlo sweeps | G3: an outsider reproduces a green run ([what counts](validation.md)) |

G1 means TC-000, TC-001, TC-101, TC-201 and TC-302 each pass five runs out of five with nobody touching the PC. Portfolio extras worth planning for from the start: a short demo video per phase, a README with the architecture picture and one sample report, and a CHANGELOG that doubles as the configuration index.

## Open questions, assumptions and risks

**Decisions (13 Dec 2026)**

| Topic | Decision | Effect on the design |
| --- | --- | --- |
| Bridge | Our own bridge outside X-Plane | XITL is a reference for packing frames, not a dependency. |
| Language | Python for orchestration, grading and reports; Rust for the bridge if Python cannot hold the loop rate | The Phase 0 timing spike decides. A Rust bridge would talk to Python over a local socket or PyO3 bindings. |
| Firmware | Stock INAV 10, no patches (except to prove a fix of our own, D-056) | The INAV 10 source already includes simulator protocol v3 ([`maintenance-10.x`](https://github.com/iNavFlight/inav/blob/maintenance-10.x/src/main/fc/runtime_config.h)), so no XITL patched build is needed. |
| RC link | ESP32-S3 pretends to be the ELRS receiver (CRSF on an FC UART) | All arming, mode changes and RC link faults go through it. `HITL_SIM_RC_INPUT` is not used. |
| Platform | Everything on one Windows 11 PC | New SYS-ENV-001. X-Plane and the harness share the CPU, so loop timing must be measured under load. |
| Repository | Public from day one, Apache-2.0 | Patent grant and NOTICE handling read well to employers. Code ported from XITL (MIT) keeps its notice. |
| DO-178C | Lightweight, verification-focused use | See "How DO-178C is used here". |

**Answered questions**

- [x] Q1. Answered: Skystars F722 HD Pro (INAV target SKYSTARSF722HDPRO, STM32F722, 6 UARTs, SPI flash with blackbox on by default). Its 5 V regulator is dead, so it runs from USB only and the ESP32-S3 gets its own USB power with a shared ground.
- [x] Q4. Answered: the downloaded RC flying wing recommended for the plugin, the NK FPV Surfwing V2 (confirmed). X-Plane 12 is confirmed: your HITL flights show no noticeable lag, and Phase 0 will put a measured frame rate on that.
- [x] Q6. Answered: yes, the ESP32-S3 relays the FC's CRSF telemetry (flight mode, attitude, GPS, battery) to the harness, so tests can confirm how the FC itself read each fault without spending the USB MSP budget. Since D-063 the harness takes the FC's state from MSP; the relay stays as a possible second source.

**Assumptions**

- A1. The airframe is a fixed-wing flying wing with elevons, platform type Airplane in INAV.
- A2. The HITL FC (Skystars F722 HD Pro) is powered over USB with no ESC or motor connected; its broken 5 V regulator makes that the only option anyway.
- A3. Failsafe procedure on the test config is RTH, with `failsafe_delay` left at its default.

**Risks**

| Risk | Effect | Mitigation |
| --- | --- | --- |
| X-Plane frame time jitters with scenery and weather | Late sensor frames look like faults | Minimal scenery, fixed weather, SYS-BRG-003 marks such runs INVALID |
| One USB link carries both the sim loop and our telemetry polls | MSP budget (measured: about 100 commands/s, ~10 ms cycle) is exceeded | Read FC state on a second UART, or from the reply's `debug[]` slots |
| A future INAV release changes the simulator protocol | Bridge stops working after an upgrade | Pin the INAV version per run, and make TC-000 the first test on any new release |
| No lockstep with X-Plane | Runs are not bit-identical | Statistical pass rule (SYS-GRD-004), seeded faults, full logs |
| Single-elevon jam needs post-mixer access | F-ACT-01 may be hard to do cleanly | Spike in phase 1; fall back to X-Plane surface override |
