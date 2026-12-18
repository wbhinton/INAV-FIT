# PR-002: bank reaches 55 deg when NAV WP takes over from a loiter

| Field | Value |
| --- | --- |
| Status | Open; cause not traced |
| Found | 18 Dec 2026, first TC-001 flights |
| Firmware | INAV 10.0.0 `f1cd5c6f`, SKYSTARSF722HDPRO, baseline plus `autoland-ge99` (`configs/applied/2026-12-17-skystarsf722hdpro-7.txt`) |
| Host | Windows 11, harness at `4dfd4a0` and `ce87966`, each with uncommitted changes |
| Affects | TC-001 (bank under 45 deg in the mission) |

## What happens

The aircraft circles in NAV POSHOLD at 35 deg of bank (`nav_fw_bank_angle = 35`), 31.7 m/s and 200 m above ground. At T0 the harness switches NAV WP on with the sticks centred. About 1 s later the bank grows in the same direction as the loiter to 55.6 deg, then the aircraft rolls out towards WP1. The peak is at `max_angle_inclination_rll` (55 deg), 20 deg over the navigation bank limit.

## Evidence

| Run | Peak bank | Time after T0 | Heading to WP1 to turn through |
| --- | --- | --- | --- |
| `takeoff-20261218-160751` (parking spot start) | 55.6 deg | 2.8 s | about 90 deg right |
| `takeoff-20261218-161914` | 55.7 deg | 2.8 s | about 85 deg right |
| `takeoff-20261218-162622` (reversed box) | 55.6 deg | 2.8 s | about 85 deg right |

The FC's own roll estimate matches truth to 0.1 deg, so this is the bank INAV flies, not a sensor or bridge error. Later turns in the same missions peak at 35.3 deg.

## Suspected cause

Not traced. Both the coordinated-turn bank and the heading controller could be adding to the roll target as the mission starts (`navigation_fixedwing.c`, turn feed-forward), limited only by the ANGLE mode maximum. Not confirmed in the INAV source.

## Workaround

None. The TC-001 bank check stays at 45 deg and fails. The fault tests on the same mission judge bank from the fault start, 40 s after T0, so they are not affected.

## Next steps

1. Log INAV's `DEBUG_FW_TURN` values through the switch to see which term asks for the bank.
2. Switch to NAV WP from level flight (NAV CRUISE) and compare.
3. Repeat with `nav_fw_turn_ff_gain = 0` (a CLI write: needs the owner's confirmation).
4. If it reproduces on stock settings, report it upstream (STK-011).
