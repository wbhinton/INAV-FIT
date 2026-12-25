# harness

Test orchestrator: loads scenarios, configures X-Plane through its Web API, drives the ESP32-S3, hands fault plans to the bridge, grades envelopes, writes reports and the traceability matrix.

| Module | Does |
| --- | --- |
| `fc_cli.py` | A session with the INAV CLI over the FC's USB port (enter, run, save, exit) |
| `set_rx.py` | `pixi run set-rx esp32 --port COM11`: applies a `configs/inav/rx/` file, reads it back, asks before `save`, verifies after the reboot |
| `apply_config.py` | `pixi run apply-config`: wipes the FC, applies the baseline files in one CLI session, reads back before `save`, stores `diff all` in `configs/applied/`; `read_diff_all` for the suite's config check |
| `blackbox.py` | `pixi run blackbox info\|read\|erase`: copies the FC's blackbox log to `runs/blackbox/`, or erases it (SYS-LOG-002) |
| `provenance.py` | Harness commit, newest `configs/applied` snapshot, `diff all` comparison (D-028) |
| `rx_link.py` | Driver for the ESP32-S3 receiver emulator over its USB port |
| `rc_map.py` | The fixed RC channel map (CH5 ARM to CH12 FAILSAFE) |
| `xplane_reset.py` | X-Plane `reset_flight` and the wait for the aircraft at rest (D-022) |
| `xplane_weather.py` | The wind a test needs (`--wind`), as X-Plane wind layers through the Web API: calm near the ground, full wind above 140 m (D-047) |
| `runway.py` | The standard run sequence as a pure state machine, and the `TestProgram` hook for step 8 (D-021) |
| `takeoff.py` | `pixi run takeoff`: one run end to end (reset, mission upload, takeoff, program, faults, end, logs) |
| `slowflight.py` | Test programs E0 (slow flight) and E0b (glide sweep) |
| `link_loss.py`, `link_loss_grade.py` | TC-101 program and grader |
| `rc_outage.py`, `outage_grade.py` | Timed RC outages in cruise and their grader: TC-102 to TC-106 (D-025) |
| `mission.py` | Mission files (mwp XML), `MSP_SET_WP` upload and read-back (D-026) |
| `mission_flight.py`, `mission_grade.py` | TC-001 and TC-005 program (fly the mission in NAV WP) and grader |
| `fault_grade.py` | Sensor- and actuator-fault grader: TC-201 to TC-204, TC-301 to TC-303, TC-401, TC-402, TC-501, TC-601 (D-027, D-030, D-032) |
| `estimate_grade.py` | Grader for flying home without GPS, on INAV's position estimate: TC-205, TC-206 (D-044) |
| `rc_faults.py` | Channel faults in what the pilot sends: out of range, stuck, glitch, noise, swapped (TC-112, D-029) |
| `mode_tests.py`, `mode_grade.py` | Arming checks on the runway and flight-mode steps after T0, and their grader (TC-107, TC-108, D-031) |
| `surface_probe.py` | `pixi run surface-probe`: measures the aircraft's control surfaces for actuator faults (D-030) |
| `landing_grade.py` | TC-003 landing grader from truth (SYS-GRD-005) |
| `suite.py` | `pixi run suite`: unattended suites with counted and report-only graders (D-024) |
