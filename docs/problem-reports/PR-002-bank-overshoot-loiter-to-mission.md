# PR-002: bank reaches 55 deg when NAV WP takes over from a loiter

| Field | Value |
| --- | --- |
| Status | Open; cause found in the INAV source and confirmed by a replay on the logs and in flight. Fixed upstream in [#12271](https://github.com/iNavFlight/inav/pull/12271) (merged 23 Dec 2026, after rc2). Flown here on 26 Dec 2026 on a nightly that has the fix: gone in 6 of 6 flights. Still present in rc2, our normal firmware |
| Found | 18 Dec 2026, first TC-001 flights |
| Firmware | INAV 10.0.0-rc2 (`f1cd5c6f`), SKYSTARSF722HDPRO, baseline plus `autoland-ge99` (`configs/applied/2026-12-17-skystarsf722hdpro-7.txt`) |
| Host | Windows 11, harness at `4dfd4a0` and `ce87966`, each with uncommitted changes |
| Affects | TC-005 (mission started in a turn); TC-001 until D-040; TC-203 (a position jump during a turn) |

## What happens

The aircraft circles in NAV POSHOLD at 35 deg of bank (`nav_fw_bank_angle = 35`), 31.7 m/s and 200 m above ground. At T0 the harness switches NAV WP on with the sticks centred. About 1 s later the bank grows in the same direction as the loiter to 55.6 deg, then the aircraft rolls out towards WP1. The peak is at `max_angle_inclination_rll` (55 deg), 20 deg over the navigation bank limit.

## Evidence

| Run | Peak bank | Time after T0 | Heading to WP1 to turn through |
| --- | --- | --- | --- |
| `takeoff-20261218-160751` (parking spot start) | 55.6 deg | 2.8 s | about 90 deg right |
| `takeoff-20261218-161914` | 55.7 deg | 2.8 s | about 85 deg right |
| `takeoff-20261218-162622` (reversed box) | 55.6 deg | 2.8 s | about 85 deg right |

The FC's own roll estimate matches truth to 0.1 deg, so this is the bank INAV flies, not a sensor or bridge error. Later turns in the same missions peak at 35.3 deg. Four more flights the same day (`takeoff-20261218-164025`, `-171025`, `-172037`, `-172544`) peaked at 55.6 deg, 2.8 s after T0.

## Cause

Read in `navigation/navigation_fixedwing.c` and `navigation/navigation.c` at `f1cd5c6f`. The turn functions are the same in `maintenance-10.x` (`9344310`) and `next-10.1` (`30cad99`).

1. When a mission starts, the first leg runs from the aircraft's position to WP1 (`calculateAndSetActiveWaypointToLocalPosition`). With the course more than 30 deg off that leg, `updateFwTurnArc` treats it as a corner and flies a coordinated arc.
2. `fwArcPlanCornerTurn` puts the circle tangent to both the current course and the leg. That suits a turn that starts before the corner, as at later waypoints. Here the aircraft is at the corner: the tangent point is R tan(turn / 2) behind it, about 130 m for an 83 deg turn at R = 146 m. It starts about 50 m outside the circle.
3. After the 0.6 s ramp, `fwArcLawCd` adds 0.5 deg of bank per metre outside the circle and 0.3 deg per degree off its tangent. The sum is 35 (the turn) + 31 (distance) + 12 (heading) = 78 deg, rising to about 86 deg.
4. An active arc is not held to `nav_fw_bank_angle`, only to `max_angle_inclination_rll` (`getFwControlBankLimit`): 55 deg in our baseline, 45 deg by INAV's default. So the bank goes to 55 deg.

INAV documents that corrections may exceed `nav_fw_bank_angle` up to `max_angle_inclination_rll`, so step 4 is intended. Step 2 is the defect. The turn feed-forward is not involved: it is off while an arc is flown.

### Replay

INAV's arc law, run open loop on the logged position, course and speed, with a simple roll response (`fw_p_level` 20, 50 deg/s):

| | Peak bank, seven flights |
| --- | --- |
| Flown | 55.6 to 55.7 deg, 2.8 s after T0 |
| Replay | 54.9 to 55.0 deg, 2.9 to 3.3 s after T0 (1.4 to 2.6 deg rms over the first 4 s) |
| Replay without the distance term | 42.9 to 43.3 deg |
| Replay with the circle placed beside the aircraft | 35.0 to 35.2 deg |

The last two rows use the flown path, so they show which term asks for the bank, not how such a flight would go. The last is what INAV itself does when the two lines are nearly parallel.

### Check in flight

Same mission and settings, one flight each (`suite-tc001-split-20261218-194605`):

| Run | WP1 off the heading at the start | Peak bank |
| --- | --- | --- |
| `takeoff-20261218-195106` (TC-001, aligned start) | 10 deg | 35.7 deg |
| `takeoff-20261218-195610` (TC-005, turning start) | 84 deg | 55.5 deg |

In X-Plane 11 (28 Dec 2026, rc2, suite `xplane11-sensors-20261228-143110`) TC-005 fails the same way: 55.6 to 55.7 deg in three flights. So does a 60 m jump during the turn onto the last leg (TC-203 with the drift 6.5 s later, suite `xplane11-drift-20261228-160735`): 55.5 to 55.8 deg in three flights. So the defect does not depend on X-Plane 12's flight model.

## Who is affected

Any mission started or resumed with the course 30 to 150 deg off the first leg, from a loiter or not.

## Also: a position jump during a turn (TC-203)

In TC-203 a GPS drift of 60 m ends during the turn onto the last leg. The bank falls from 35 to about 19 deg, then rises to 54.8 to 55.2 deg about 2.7 s after the jump (six flights, 25 Dec 2026). The same replay, with a circle planned 0.1 to 0.5 s after the jump, starts 26 to 31 m outside it:

| | Peak bank, six flights |
| --- | --- |
| Flown | 54.8 to 55.2 deg, 72.7 to 72.8 s after T0 |
| Replay | 54.6 to 54.9 deg, 72.6 to 72.8 s |
| Replay without the distance term | 41.2 to 42.1 deg |

The time of the peak says more than its size, which the 55 deg cap limits. A flight with the blackbox and `debug_mode = FW_TURN` (`takeoff-20261225-174712`, 55.0 deg) shows why INAV plans the turn again:

1. The 60 m jump raises INAV's position uncertainty from 106 to 1421 cm in one GPS update, past `inav_max_eph_epv` (1000). It declares position and speed invalid (speed 0 in the log) and stops commanding roll. The bank starts to fall.
2. The next GPS update, 0.2 s later, resets the estimate to the GPS position. `applyFixedWingPositionController` takes the gap for a glitch and calls `resetFixedWingPositionController`, which forgets the turn being flown (`prevLegBearing = -1`).
3. `updateFwTurnArc` treats "no known leg, more than 30 deg off it" as a corner, and `fwArcPlanCornerTurn` plans a new turn with 65 deg to go. INAV's own numbers put the aircraft 26.8 m outside the new circle, and 54 m by 1.7 s later, when the bank command reaches 55 deg.

So a GPS jump of this size in the middle of a mission turn is enough; no loiter is needed.

## Workaround

TC-001 starts the mission once the loiter heads within 10 deg of WP1 (D-040). TC-005 keeps the turning start and the 45 deg limit, and fails. The fault tests still start in the turn, but judge bank from the fault start, 40 s after T0, so they are not affected.

## On a build with the fix

26 Dec 2026, nightly `9af67f8`, suite `bank-fix-20261226-072022`, calm air. The FC settings equal the rc2 test setup (`configs/applied/2026-12-26-skystarsf722hdpro.txt` differs from `2026-12-25-skystarsf722hdpro-6.txt` in the version line only). Peak bank within 8 s:

| | rc2 | Nightly |
| --- | --- | --- |
| Mission started from the loiter | 55.5 to 55.8 deg | 35.0 to 35.1 deg, six flights |
| 60 m jump at the end of the GPS drift (TC-203) | 54.8 to 55.2 deg | 36.4 to 36.7 deg, three flights |

TC-005 and TC-203 pass 3 of 3 each (limit 45 deg). After the jump the bank still drops from 35 to about 17 deg for a second, so INAV still loses the turn for a moment; it now picks it up again without overshooting.

Limits:

- The nightly left the loiter at another place: WP1 was 66 deg off the heading, on rc2 82 to 84 deg. The start is therefore not the same turn. rc2 did reach 55 deg from a 65 deg turn in the logged TC-203 flight.
- The nightly has about 300 other commits, so this shows the build is good, not that #12271 alone did it.
- No blackbox log of these flights.

## Next steps

INAV fixed this in #12271, merged into `maintenance-10.x` on 23 Dec 2026: with the turn-in point more than 10 m behind the aircraft it no longer flies the circle but a capture limited to `nav_fw_bank_angle`. It also caps the bank on arcs at 44.4 deg for our settings. In the logged TC-203 flight the turn-in point was 91 m behind, so the fix should cover that case too.

- Done: TC-005 and TC-203 flown on the nightly `v10.0.0-20261223.554` (`9af67f8`), as predicted.
- Comment on #12271 with our data (STK-011): draft in [PR-002-inav-comment-draft.md](PR-002-inav-comment-draft.md), for the owner to review (D-055).
