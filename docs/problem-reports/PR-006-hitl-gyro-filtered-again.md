# PR-006: with `HITL_USE_IMU`, INAV's attitude lags and misses part of the motion

| Field | Value |
| --- | --- |
| Status | Open; probable cause read in the INAV source, not yet confirmed by a flight with the gyro filters off. Not reported upstream |
| Found | 25 Dec 2026, first TC-004 flights (suite `imu-20261225-060949`) |
| Firmware | INAV 10.0.0-rc2 (`f1cd5c6f`), SKYSTARSF722HDPRO, `configs/applied/2026-12-24-skystarsf722hdpro-7.txt` |
| Host | Windows 11, harness at `4557ebf` |
| Affects | TC-004, TC-401, TC-402: no valid result until this is solved. Runs without `--use-imu` take their attitude from X-Plane, but the gyro in INAV's rate control goes through the same filter |

## What happens

INAV's own attitude estimate falls behind the aircraft whenever it rotates quickly. In the takeoff climb X-Plane's pitch was 57.7 deg when the FC reported 36.9 (`takeoff-20261225-061015`). Four of six takeoffs ended INVALID at 30 to 31 deg of bank. Of the two flights that got away, both had a sudden roll 20 to 40 s after T0 with 14 and 19 deg of attitude error.

## Evidence

Attitude change over 0.2 s against the change the sent gyro implies, over the first 30 s, where that is over 3 deg. 1.00 is perfect.

| Run | Truth, roll / pitch | FC, roll / pitch | FC lag, roll / pitch (s) |
| --- | --- | --- | --- |
| `takeoff-20261225-061015` | 1.02 / 1.15 | 0.22 / 0.70 | 0.88 / 0.28 |
| `takeoff-20261225-061043` | 0.99 / 1.00 | 0.18 / 0.79 | 0.88 / 0.30 |
| `takeoff-20261225-061711` | 1.00 / 1.00 | 0.44 / 0.67 | 0.28 / 0.32 |
| `takeoff-20261225-061957` | 1.00 / 1.04 | 0.43 / 0.56 | 0.30 / 0.30 |
| `takeoff-20261225-060230`, no `--use-imu` | 0.99 / 1.07 | 0.99 / 1.07 | 0 / 0 |

The 0.88 s is the end of the search range, so that lag is at least that long. The sent gyro agrees with X-Plane's motion, so the bridge's signs and scale are right.

## Probable cause

- `mspProcessSimulatorCommand` writes `gyro.gyroADCf` once per frame, every 20 ms.
- In HITL `gyroUpdate()` returns early, so nothing refreshes that value in between.
- `gyroFilter()` still runs in every loop. It reads `gyro.gyroADCf`, filters it and writes the result back to the same place. On hardware each loop starts from a new sample; in HITL each loop filters its own last output.

The low-pass (`gyro_main_lpf_hz = 25`) is thus applied many times to each sample.

## Not explained

- How much each filter contributes. Three run on our setup: the low-pass, the dynamic notch and the Kalman filter (`setpoint_kalman_enabled`, on by default).
- What starts the sudden roll 20 to 40 s after T0.

## Next

- Fly TC-004 with the gyro filters off, in the `gyro-filters-off` variant, for IMU tests only (suite `imu-check`). If the lag goes, the cause is confirmed.
- Then TC-401 and TC-402 again.
