# PR-004: mission uploads over MSP wipe autoland approaches

| Field | Value |
| --- | --- |
| Status | Worked around in the harness (D-038). Reproduced on the bench without a simulator, and a patch passes its unit tests (26 Dec 2026); the patch has not run on an FC yet. Not reported upstream (D-055) |
| Found | 18 Dec 2026, `takeoff-20261218-171025` |
| Firmware | INAV 10.0.0-rc2 (`f1cd5c6f`), baseline plus `autoland-ge99` (`configs/applied/2026-12-17-skystarsf722hdpro-7.txt`) |
| Host | Windows 11, harness at `2ddd871` with uncommitted changes |
| Affects | Every landing after the ninth mission upload since the FC booted (TC-001, TC-201 to TC-204, TC-003) |

## What happens

After a clean TC-001 mission, RTH circled down over the safehome and touched down at 29.4 m/s, heading 144 deg, 85 m off the centreline. The landing before it, same commands, flew the 40 deg approach. Read over MSP afterwards, `safehome 0` was intact and `fwapproach 0` was all zeros (configured: `5000 0 0 40 0 0`). Without an approach heading INAV uses its old circling landing.

## Cause

Read in `fc/fc_msp.c` and `navigation/navigation.c`, branch `maintenance-10.x`; the same code is in `f1cd5c6f`, the firmware on the FC:

1. `MSP_SET_WP` keeps a static `mmIdx`, adds 1 for each waypoint flagged last, and calls `resetFwAutolandApproach(8 + mmIdx)`. Only a waypoint numbered 0 sets `mmIdx` back to 0.
2. There are 17 approach records (8 safehomes + 9 missions). The ninth mission since boot gives index 17.
3. `resetFwAutolandApproach` clears **all** records when the index is out of range.

The flight above was the twelfth upload since the FC's last reboot. The wipe is in RAM; a save (`MSP_EEPROM_WRITE`, Configurator's Save) would make it permanent.

There is a second defect in the same lines: the count goes up **before** the record is cleared, so the last waypoint of a mission clears the next mission's record. The very first upload clears records 8 and 9, though only 8 belongs to it. A waypoint 0 does not prevent that.

## Reproduced on the bench

[`repro/pr004_approach_wipe.py`](repro/pr004_approach_wipe.py) needs an FC on USB, Python and pyserial, and takes 30 s. It works in the FC's memory only and reboots to undo it. On rc2 (`f1cd5c6f`), 26 Dec 2026, a two-waypoint mission uploaded ten times:

| Uploads since boot | Records lost, waypoints 1 and 2 sent (two rounds, the same) | Records lost, waypoint 0 sent first |
| --- | --- | --- |
| 1 | 8, 9 | 8, 9 |
| 2 | 8 to 10 | 8, 9 |
| 8 | 8 to 16: every mission record | 8, 9 |
| 9 | **0 to 16: the safehomes' as well** | 8, 9 |

Only record 8 should go.

## Who is affected

Tools that send waypoints and nothing else, as our harness did. INAV Configurator hides the defect: it starts at waypoint 1 too, but sends all 17 approach records again after every mission upload (`saveWaypoints`, then `saveFwApproach` in `mission_control.js`, read on 26 Dec 2026). Other ground stations were not checked.

## Workaround

`harness.mission.upload` sends a waypoint 0 first, which INAV only uses as home while armed, and uploads only to a disarmed FC. It reads the safehome approach records before and after and fails if they changed. A run with `--end land` is refused if the FC has no approach.

## Fix

[`repro/pr004-fix.patch`](repro/pr004-fix.patch), against `maintenance-10.x` at `3b49f08`, where the defect is unchanged. Waypoint 1 starts the count again, the record is chosen before the count goes up, and special waypoints (0 and 255) and missions beyond the ninth clear nothing. The choice is a small function in `navigation_waypoint_logic.h` with three unit tests.

- The three new tests pass with the fix and fail with the old logic put back.
- INAV's other unit tests still pass: 531 tests in 44 of its 49 test programs. The other five, all DroneCAN, do not compile with the MinGW compiler used here, in files the patch does not touch.

## Next steps

1. Build the patched firmware, flash it, and run the reproduction script on it: only record 8 may go (D-056).
2. Fly a mission with a landing on the patched build as a regression check.
3. Report upstream with the patch, once the owner has reviewed it (D-055). No existing report was found on 26 Dec 2026.
