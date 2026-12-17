# Progress log

Newest first. One entry per working session: what was done, what was learned, what comes next. Decisions themselves go in [decisions.md](decisions.md), defects in [problem-reports/](problem-reports/).

## 2026-12-16: Bench stand

### Done

- **Bench stand** (`hardware/bench-stand/`): a parametric FreeCAD script (`bench_stand.py`, also writes STEP, STL and an `.FCStd`) for a compact 68 x 47 mm stand. The FC sits on standoffs (30.5 x 30.5 mm pattern) with the ELRS receiver (23 x 13 mm) under it, the ESP32-S3 SuperMini sits beside it with its USB-C off the plate edge, and the 53 mm u.FL dipole snaps into clips along the front edge. Both USB-C ports stay reachable. Zip ties run through tunnels in the plate top, so nothing passes underneath and the stand sits flat.

### Next

- Print it and check the ESP32-S3 fit, the receiver pocket size and the FC USB-C clearance; update the defaults in the README to measured values.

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
