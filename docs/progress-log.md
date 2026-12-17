# Progress log

Newest first. One entry per working session: what was done, what was learned, what comes next. Decisions themselves go in [decisions.md](decisions.md), defects in [problem-reports/](problem-reports/).

## 2026-12-16: Bench stand, ESP32-S3 groundwork

### Done

- **ESP32-S3 test catalog** ([esp32-rx-test-catalog.md](esp32-rx-test-catalog.md)): an exhaustive list of about 70 candidate tests in eight groups (rig checks, arming, modes, link loss, degraded link, corrupt frames, wrong channel values, telemetry). Each has a priority and a mapping to requirements, plus proposed faults F-RC-04 to F-RC-12 and the minimum firmware feature set.
- **Wiring** ([hardware/wiring.md](../hardware/wiring.md), D-016): GPIO5/GPIO6 to UART6 (PC7/PC6 per INAV's target file), 470 Ω series resistors, a ground wire, no power wire.
- **`pixi run set-rx esp32|elrs --port COM11`** (`harness/set_rx.py`, `harness/fc_cli.py`, D-017): switches the receiver UART from the `configs/inav/rx/` files through the CLI, with a read-back and the owner's confirmation before `save`. Tested offline against a fake CLI; not yet run on the FC.
- **ESP32-S3 firmware, first draft** (`esp32-rx/`, D-018): C++17 on PlatformIO + Arduino. The pure core `lib/rxcore` covers CRSF encoding (checked against INAV's `crsfReadRawRC` for every µs value), the seeded fault engine (outage, drop, burst, corrupt), the harness watchdog, the telemetry relay and a text command protocol. 48 host unit tests (`pixi run fw-test`, now part of `check`). Not yet flashed.
- **ELRS receiver model** (firmware 0.2.0, D-019): the ESP32-S3 now behaves like an ExpressLRS 4.1 receiver at any of 24 packet rates (2.4 GHz, 900 MHz, dual band), with telemetry ratio (Std, Off, Race, 1:2 to 1:128) and switch mode (Hybrid, Wide, 8ch, 16ch, 12ch). Faults act on the air link. 66 host tests; builds for the board (25 % flash). New catalog group P (packet-rate tests) and RX-A12 (model against the real receiver).
- **Found and settled:** under ELRS Hybrid/Wide, CH13 is never sent (INAV reads 2159 µs) and CH14 to CH16 carry the arm copy, LQ and RSSI. X-Plane has no catapult or hand launch anyway, so NAV LAUNCH is dropped and every test takes off from the runway under a scripted sequence (D-020): new SYS-SCN-005 and SYS-SCN-006, TC-002, and a standard run sequence in `requirements.md`. The baseline config loses its LAUNCH `aux` line.
- **Docs:** the README, the wiring doc and the firmware README now say that any INAV 10 FC and any ESP32 board should work, and what to change.
- **Checked in INAV source:** on a full-duplex link the FC keeps sending CRSF telemetry when RC frames stop (`rx/crsf.c`). The grader can use telemetry during RC-loss tests.

- **Bench stand** (`hardware/bench-stand/`): a parametric FreeCAD script (`bench_stand.py`, also writes STEP, STL and an `.FCStd`) for a compact 68 x 47 mm stand. The FC sits on standoffs (30.5 x 30.5 mm pattern) with the ELRS receiver (23 x 13 mm) under it, the ESP32-S3 SuperMini sits beside it with its USB-C off the plate edge, and the 53 mm u.FL dipole snaps into clips along the front edge. Both USB-C ports stay reachable. Zip ties run through tunnels in the plate top, so nothing passes underneath and the stand sits flat.

### Next

- Print it and check the ESP32-S3 fit, the receiver pocket size and the FC USB-C clearance; update the defaults in the README to measured values.
- Run `pixi run set-rx` on the FC (the owner confirms the save), and record whether INAV's CLI accepts the commands exactly as the fake does.
- Choose which catalog candidates become test cases, then write their requirements.
- Wire and flash the ESP32-S3; check frames and channel values on the FC (RX-A1, RX-A6) and compare the ELRS model with the real receiver (RX-A12).
- Python driver for the ESP32-S3 protocol in `harness/`, then the standard run sequence (SYS-SCN-005, SYS-SCN-006): reset on the runway, arm, ANGLE takeoff, handover, established gate. Tune takeoff throttle, rotation speed and climb angle for the Surfwing on the first flights (TC-002).
- Owner to give the GX12 link settings (packet rate, telemetry ratio, switch mode, ELRS version) to make them the firmware default.

## 2026-12-14: Phase 0, first flights on our own bridge

### Done

- **Bridge loop** (`pixi run bridge --port COM11`): lock-step 50 Hz loop, X-Plane truth in, `MSP_SIMULATOR` frames out, FC outputs written to X-Plane controls. Watchdogs abort on missing truth or FC replies, and controls always go back to X-Plane on exit. The parking brake is released on arming, as XITL does.
- **First flight** (300 s, hand-flown with the GX12): 15000/15000 frames, FC round trip 5.8 ms median and 11.0 ms max, truth 0.3 ms old when sent.
- **PR-001: the FC hangs after the HITL stop frame.** Ending a run with the stop frame (flags 0) after full sensor frames hung the FC until a USB replug. The bridge now leaves the FC in HITL mode (`--stop-hitl` opts back in). Disarm from the transmitter after each run.
- **FC status logging** (`bridge/fc_status.py`): flight modes, arming flags and nav state at 4 Hz, plus every sensor value sent in each frame row. Mode and nav changes print live.
- **D-015: true GPS NED velocity by default.** The hands-off RTH A/B flights:

  | Run | Velocity | Result |
  | --- | --- | --- |
  | `bridge-20261214-114220` (A) | zero (XITL) | RTH landing began 522 m from home, drifted away and flew into the ground |
  | `bridge-20261214-115210` (B) | true | RTH turned home; landing loiter centred 22 m from home, radius 239 m |

  So XITL-style zero velocity throws off INAV's position estimate. That, not our bridge, caused the poor nav in the first flight.

### Learned

- `MSP_NAV_STATUS`'s desired heading does not update in fixed-wing RTH. It held the same values in two different flights, so do not analyse it.
- The owner's XITL config has `nav_fw_allow_manual_thr_increase = ON`. With the throttle stick high, nav modes fly at full throttle, about 40 m/s, and turns cannot get tighter than about 170 m radius at the 45° bank limit. Keep the stick at or below mid in nav modes.
- The same config lets RTH land. The INAV-FIT baseline sets `nav_rth_allow_landing = NEVER` (D-009).
- The FC is still on the owner's XITL config. The INAV-FIT baseline has not been applied.
- Run logs in `runs/` are gitignored, so the A/B evidence above exists only on the bench PC. A policy for archiving evidence runs belongs in the Configuration Management Plan.

### Next steps

1. **Nominal flights with true velocity:** takeoff, RTH and loiter, repeated. Measure loiter radius and centre, altitude hold and RTH time, and replace the guessed limits in `docs/requirements.md`.
2. **Apply the INAV-FIT baseline config.** It needs the owner's go-ahead, because it wipes the XITL setup. Take a `diff all` first, then save a snapshot in `configs/applied/`.
3. **Isolate PR-001:** repeat a 5 s run with `--stop-hitl`, adding GPS, airspeed and magnetometer one at a time (one replug each). Then read INAV's HITL exit path. Report upstream if it reproduces on stock INAV.
4. **ESP32-S3 receiver firmware** (CRSF on UART6), so the harness can arm and switch modes without the transmitter.
5. **Optional:** one XITL RTH flight with the same profile, to confirm XITL shows the zero-velocity drift.
6. **Smaller items:**
   - add X-Plane frame rates under 50 Hz to the SYS-BRG-003 invalid-run checks;
   - consider turning off the OSD bytes in simulator replies;
   - grader analysis scripts (the circle-fit and RTH tables used today were one-off scripts).
