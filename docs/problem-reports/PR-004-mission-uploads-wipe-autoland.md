# PR-004: the ninth mission upload since boot wipes every autoland approach

| Field | Value |
| --- | --- |
| Status | Worked around in the harness (D-038); INAV bug, to report upstream |
| Found | 18 Dec 2026, `takeoff-20261218-171025` |
| Firmware | INAV 10.0.0 `f1cd5c6f`, baseline plus `autoland-ge99` (`configs/applied/2026-12-17-skystarsf722hdpro-7.txt`) |
| Host | Windows 11, harness at `2ddd871` with uncommitted changes |
| Affects | Every landing after the ninth mission upload since the FC booted (TC-001, TC-201 to TC-204, TC-003) |

## What happens

After a clean TC-001 mission, RTH circled down over the safehome and touched down at 29.4 m/s, heading 144 deg, 85 m off the centreline. The landing before it, same commands, flew the 40 deg approach. Read over MSP afterwards, `safehome 0` was intact and `fwapproach 0` was all zeros (configured: `5000 0 0 40 0 0`). Without an approach heading INAV uses its old circling landing.

## Cause

Read in `fc/fc_msp.c` and `navigation/navigation.c`, branch `maintenance-10.x` (not compared with the 10.0.0 tag):

1. `MSP_SET_WP` keeps a static `mmIdx`, adds 1 for each waypoint flagged last, and calls `resetFwAutolandApproach(8 + mmIdx)`. Only a waypoint numbered 0 sets `mmIdx` back to 0.
2. There are 17 approach records (8 safehomes + 9 missions). The ninth mission since boot gives index 17.
3. `resetFwAutolandApproach` clears **all** records when the index is out of range.

The flight above was the twelfth upload since the FC's last reboot. The wipe is in RAM; a save (`MSP_EEPROM_WRITE`, Configurator's Save) would make it permanent.

## Workaround

`harness.mission.upload` sends a waypoint 0 first, which INAV only uses as home while armed, and uploads only to a disarmed FC. It reads the safehome approach records before and after and fails if they changed. A run with `--end land` is refused if the FC has no approach.

## Next steps

1. Compare with the 10.0.0 tag and report upstream (STK-011): a ground station that uploads often without rebooting hits the same wipe.
