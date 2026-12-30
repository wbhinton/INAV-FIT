# INAV 10 HITL Setup Guide

Draft as of 14 Dec 2026.

Every test rig gets the same INAV configuration from three CLI files pasted in order: a baseline that sets the board, receiver protocol and mode switches, the default failsafe and navigation parameters, and a receiver file that picks which UART the receiver is on. Small variant files change one behaviour at a time for later tests. All setting names, mode IDs and allowed values were checked against the INAV 10 source (`maintenance-10.x`).

## What you need

| Item | Used for |
| --- | --- |
| Skystars F722 HD Pro, INAV 10 (target `SKYSTARSF722HDPRO`) | Flight controller under test, USB-powered, no ESC or motor |
| ESP32-S3 dev board (SuperMini) on UART6 | Pretends to be the ELRS receiver for automated tests: sends CRSF channels, returns FC telemetry |
| ELRS receiver on UART1, with an EdgeTX transmitter (Radiomaster GX12) | Flying by hand with the same channel map |
| Windows 11 PC with X-Plane 12 and the NK FPV Surfwing V2 | Physics simulator and aircraft model |
| INAV Configurator 10 | Flashing and the CLI tab |
| `configs/inav/00-base-hitl.txt` | Baseline: platform, receiver, sensors, blackbox, mode switches |
| `configs/inav/10-nav-default.txt` | Default failsafe, RTH and fixed-wing navigation values |
| `configs/inav/rx/rx-esp32.txt`, `rx-elrs.txt` | Receiver on the ESP32-S3 (UART6, automated tests) or the ELRS receiver (UART1, flying by hand) |
| `configs/inav/variants/*.txt` | One-change files for later configuration tests |

## Setup steps

1. Back up the current config: in the CLI tab run `diff all` and save the output as `backup-<date>.txt`.
2. Paste `configs/inav/00-base-hitl.txt` into the CLI and press Enter. It starts with `defaults noreboot`, which wipes all settings, and ends with `save`, which reboots the FC. Reconnect after the reboot.
3. Nothing to do for the mixer: `00-base-hitl.txt` already holds the Flying Wing `mmix`/`smix` lines. The bridge does not use these outputs (INAV returns mixer inputs to the simulator), but committing them keeps every rig identical.
4. Paste `configs/inav/10-nav-default.txt`. It also ends with `save`; reconnect after the reboot.
5. Wiring: the ELRS receiver sits on UART1, powered by the FC from USB. The ESP32-S3 goes to UART6: ESP32 TX to FC RX6, ESP32 RX to FC TX6, ground to ground, powered from its own USB cable. Both stay wired; only one is active at a time. If you use other UARTs, change the port IDs in both receiver files (UART1 = 0, UART2 = 1, and so on).
6. Paste `configs/inav/rx/rx-esp32.txt` for automated testing, or `configs/inav/rx/rx-elrs.txt` to fly by hand. Each ends with `save`. Switch between them at any time by pasting the other file; nothing else changes. Or run `pixi run set-rx esp32 --port COM11` (or `elrs`): it applies the same file through the CLI, reads the settings back, asks before saving and checks them again after the reboot.
7. Run the checks in "Verification checklist" below.
8. Run `diff all` again and commit the output to the repository as `configs/applied/<date>-<board>.txt`. This is the configuration index entry each test run points to.

Or let the harness do steps 2, 4, 6 and 8 in one go: `pixi run apply-config --port COM11 --rx esp32` (add `--variant <name>` for variant files). It joins the files into one CLI session with a single `save`, so manual and automated setups match line for line. It asks before sending anything, reads every `set`, `aux`, `serial`, `feature`, `map`, `mmix` and `smix` line back before saving (and leaves without saving if any differs), and after the reboot stores `diff all` as `configs/applied/<date>-<target>.txt`. Take the step 1 backup first.

No accelerometer calibration is needed after `defaults`: INAV marks the accelerometer calibrated when HITL starts (`fc_msp.c`, `readMspSimulatorValues`).

## RC channel map

Each flight mode has its own channel, so the harness can switch any mode on or off without changing the others. A channel counts as "on" between 1700 and 2100 µs and "off" at 1000 µs. Sticks follow the default `map AETR` order.

| Channel | Function | On range (µs) | INAV mode ID | `aux` line |
| --- | --- | --- | --- | --- |
| CH1 | Roll (aileron) | 1000 to 2000 | - | - |
| CH2 | Pitch (elevator) | 1000 to 2000 | - | - |
| CH3 | Throttle | 1000 to 2000 | - | - |
| CH4 | Yaw (rudder) | 1000 to 2000 | - | - |
| CH5 | ARM | 1700 to 2100 | 0 | `aux 0 0 0 1700 2100` |
| CH6 | ANGLE (low), ACRO (middle, no mode), MANUAL (high) | 900 to 1300 / 1700 to 2100 | 1 / 12 | `aux 1 1 1 900 1300`, `aux 2 12 1 1700 2100` |
| CH7 | NAV RTH | 1700 to 2100 | 10 | `aux 3 10 2 1700 2100` |
| CH8 | NAV WP (mission) | 1700 to 2100 | 28 | `aux 4 28 3 1700 2100` |
| CH9 | NAV POSHOLD (loiter on fixed wing) | 1700 to 2100 | 11 | `aux 5 11 4 1700 2100` |
| CH10 | NAV CRUISE | 1700 to 2100 | 53 | `aux 6 53 5 1700 2100` |
| CH11 | NAV ALTHOLD | 1700 to 2100 | 3 | `aux 7 3 6 1700 2100` |
| CH12 | FAILSAFE (switch-triggered failsafe) | 1700 to 2100 | 27 | `aux 8 27 7 1700 2100` |
| CH13 to CH16 | Spare | - | - | - |

The `aux` fields are slot, mode ID, aux channel (0 = CH5), range start and range end. When several nav modes are on at once, INAV picks one by its own priority (RTH first), so tests should switch only one nav channel at a time. There is no NAV LAUNCH: every test takes off from the runway under a scripted sequence (D-020, [requirements](requirements.md#standard-run-sequence)). Keeping every mode on CH5 to CH12 means any ELRS switch mode carries them, so you can fly this setup by hand with your ELRS transmitter in Hybrid or Wide (a switch at its high end sends 2000 µs). ELRS never sends CH13 in those modes and uses CH14 to CH16 for its arm copy, LQ and RSSI.

To fly by hand with the GX12's INAV-FW model, whose switches sit on other channels, apply `--rx elrs --variant radio-inav-fw`. Go back to `--rx esp32` without it before any harness run.

## Default failsafe and navigation parameters

The baseline changes five values from INAV's own defaults, chosen so a failsafe always ends in a predictable loiter over home that the grader can measure. Throttle values come from the owner's working XITL setup for the Surfwing.

| Setting | Baseline | INAV 10 default | Why |
| --- | --- | --- | --- |
| `failsafe_procedure` | RTH | LAND | RTH is the behaviour most tests grade |
| `failsafe_delay` (0.1 s) | 5 | 5 | 0.5 s from link loss to failsafe; the timing envelope builds on it |
| `failsafe_recovery_delay` (0.1 s) | 5 | 5 | Kept at default |
| `failsafe_off_delay` (0.1 s) | 200 | 200 | Kept at default |
| `failsafe_gps_fix_estimation_delay` (s) | 7 | 7 | Kept at default; varied in GPS-loss tests |
| `nav_rth_altitude` (cm) | 5000 | 1000 | 50 m clears X-Plane terrain and gives room to recover |
| `nav_rth_alt_mode` | AT\_LEAST | AT\_LEAST | Climb to RTH altitude only if below it |
| `nav_rth_climb_first` | ON | ON | Kept at default |
| `nav_rth_allow_landing` | NEVER | ALWAYS | Loiter over home, so every RTH test ends in the same state |
| `nav_rth_trackback_mode` | OFF | OFF | Varied in a later test |
| `inav_allow_dead_reckoning` | OFF | OFF | Does not help in a GPS loss: it only lets INAV use an unaligned heading when it has no GPS sensor |
| `inav_allow_gps_fix_estimation` | OFF | OFF | Varied in GPS-loss tests (`gps-fix-estimation`) |
| `nav_position_timeout` (s) | 5 | 5 | How long INAV flies without a usable position before an emergency landing |
| `nav_fw_bank_angle` (deg) | 35 | 35 | Bank envelopes are set relative to this |
| `nav_fw_climb_angle` / `nav_fw_dive_angle` (deg) | 20 / 15 | 20 / 15 | Kept at default |
| `nav_fw_loiter_radius` (cm) | 5000 | 7500 | 50 m loiter suits a small wing |
| `nav_wp_radius` (cm) | 1500 | 100 | A 1 m radius is too tight for a fixed wing to hit reliably |
| `nav_fw_cruise_thr` / `min_thr` / `max_thr` | 1600 / 1200 / 2000 | 1400 / 1200 / 1700 | Values the Surfwing already flies well with in XITL |

Sensor settings in the baseline: GPS feature on, barometer on AUTO (the board's own baro, overwritten by the simulator), compass off, pitot `MSP` so INAV has an airspeed sensor that the simulator can feed and fail. It needs no real sensor, and unlike `VIRTUAL` it keeps INAV's blocked-pitot check on (D-053).

## Config variants

A variant file changes one behaviour on top of the baseline, so a test can compare the same fault under two configurations. Apply the baseline, nav defaults and a receiver file first, then one variant. Each test's scenario file will name the variant it needs, and the run's report records it.

| File | Change | Tests it supports |
| --- | --- | --- |
| `variants/fs-procedure-land.txt` | `failsafe_procedure = LAND` | RC loss with land-in-place instead of RTH |
| `variants/dead-reckoning-on.txt` | `inav_allow_dead_reckoning = ON` | None so far: no effect on a GPS loss in flight |
| `variants/gps-fix-estimation.txt` | `inav_allow_gps_fix_estimation = ON`, `nav_rth_fs_landing_delay = 30` | TC-201: return home on an estimated position, and hold above home for 30 s before a failsafe landing |
| `variants/pitot-virtual.txt` | `pitot_hardware = VIRTUAL` | TC-303 without INAV's blocked-pitot check |
| `variants/gyro-filters-off.txt` | gyro low-pass, dynamic notch and Kalman filter off | IMU tests only (TC-004, TC-401, TC-402): in HITL INAV filters each simulated gyro sample many times (PR-006) |
| `variants/blackbox-log.txt` | `blackbox_rate_denom = 16`, `debug_mode = FW_TURN` | Single logged flights (TC-203, TC-206): a whole flight fits in the flash. Copy and erase logs with `pixi run blackbox` |
| `variants/rth-trackback-fs.txt` | `nav_rth_trackback_mode = FS` | RC loss: retrace the flown path before heading home |
| `variants/track-angle-30.txt` | `nav_fw_wp_tracking_max_angle = 30` | Reproducing PR-005's large misses; apply after `autoland-ge99` (D-057) |
| `variants/apa-115.txt` | `apa_pow = 115`, INAV's default after rc2 | Shown on rc2, 30 Dec 2026: it widens the swing after mission turns. Not part of the test setup |
| `variants/soaring-motor-stop.txt`, `rth-home-altitude.txt`, `pitot-none.txt`, `autotune-switch.txt` | One change each for an open INAV issue ([inav-issues.md](inav-issues.md)) | Only the suite that names it |
| `variants/land-right-pattern.txt` | `fwapproach` 0 and 8 with a right-hand pattern | PR-005 regression flights; apply after `autoland-ge99` |
| `variants/rth-land-on-failsafe.txt` | `nav_rth_allow_landing = FS_ONLY` | Failsafe RTH ending in an autoland |

To add a variant, copy one of these files, change one `set` line, and give it a name that says what it changes.

## Verification checklist

Run these before the first harness test and after any config change. Until the ESP32-S3 firmware exists, check the mode switches with the ELRS receiver (`rx-elrs.txt`), then switch to `rx-esp32.txt`.

- [ ] `get platform_type` returns AIRPLANE and `get serialrx_provider` returns CRSF.
- [ ] `aux` prints exactly the nine lines in the channel map, with no others.
- [ ] Receiver tab: all 16 channels move, and sticks follow roll, pitch, throttle, yaw on CH1 to CH4.
- [ ] Modes tab: each of CH5 and CH7 to CH12 lights only its own mode; NAV LAUNCH never lights; CH6 low lights ANGLE and high lights MANUAL.
- [ ] Stopping the receiver's frames shows FAILSAFE in the Setup tab after about 0.5 s.
- [ ] With X-Plane and the HITL link running, the GPS tab shows a 3D fix at the aircraft's position and the Sensors tab shows baro and airspeed changing.
- [ ] `diff all` is saved under `configs/applied/` and matches the files with nothing extra.

## Sources

All checked on the INAV `maintenance-10.x` branch (version 10.0.0).

- [Mode names and permanent IDs](https://github.com/iNavFlight/inav/blob/maintenance-10.x/src/main/fc/fc_msp_box.c)
- [Setting names, defaults and allowed values](https://github.com/iNavFlight/inav/blob/maintenance-10.x/src/main/fc/settings.yaml)
- [CLI commands (`aux`, `serial`, `defaults noreboot`, `batch`, comment handling)](https://github.com/iNavFlight/inav/blob/maintenance-10.x/src/main/fc/cli.c)
- [Serial port function masks](https://github.com/iNavFlight/inav/blob/maintenance-10.x/src/main/io/serial.h)
- [Skystars F722 HD Pro target](https://github.com/iNavFlight/inav/blob/maintenance-10.x/src/main/target/SKYSTARSF722HD/target.h)
- [INAV-X-Plane-XITL setup notes on GPS and virtual pitot](https://github.com/Scavanger/INAV-X-Plane-XITL)
