# Nominal flights: scatter, and proposed limits

48 flights in the night of 30 to 31 Dec 2026, to replace guessed limits in [requirements.md](../requirements.md). **The owner approved them on 31 Dec 2026; they are in the graders and the requirements (D-065), except the 40 deg bank limit for TC-101 and TC-201, see [Regraded](#regraded-against-every-saved-flight).**

Setup: Skystars F722 HD Pro, stock INAV 10.0.0-rc2 (`f1cd5c6f`), plain test setup (`configs/applied/2026-12-31-skystarsf722hdpro-5.txt` to `-8.txt`), X-Plane 12, calm air, harness `74797bd`. Suite `nominal-flights`, four rounds. The FC was restarted before each round. No flight was invalid.

## Numbers

| Test | Check | Flights | Lowest | Mean | Highest | Limit now | Proposed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| TC-001 | Cross-track on legs (m) | 16 | 6.3 | 7.7 | 8.8 | 15 | 12 |
| TC-001 | Altitude error on legs (m) | 16 | 0.5 | 1.0 | 1.5 | 10 | 5 |
| TC-001, TC-101, TC-201 | Steepest bank (deg) | 32 | 35.5 | 35.6 | 35.8 | 45 | 40 |
| TC-201 | Altitude change without GPS (m) | 8 | 0.4 | 0.9 | 1.4 | 20 | 5 |
| TC-101 | Failsafe after the cut (s) | 8 | 0.72 | 0.78 | 0.88 | 1.0 | keep |
| TC-101 | Turning home after failsafe (s) | 8 | 0.26 | 0.30 | 0.32 | 2 | 1 |
| landing | Approach track error (deg) | 48 | 2.1 | | 7.0 | 15 | 10 |
| landing | Sink at touchdown (m/s) | 48 | 1.7 | | 1.8 | 2.0 | keep |
| landing | Bank at touchdown (deg) | 48 | 0.5 | | 1.4 | 10 | 5 |
| landing | Heading off the runway (deg) | 48 | 3.4 | | 4.3 | 10 | keep |
| landing | Bounce (m) | 48 | 0.46 | | 0.50 | 1.0 | keep |
| landing | Disarm after the stop (s) | 48 | 2.1 | | 3.1 | 15 | 6 |
| landing | **Touchdown off the centreline (m)** | 48 | **6.0** | | **10.7** | 5 | **keep** |
| landing | **Stop off the centreline (m)** | 48 | **9.2** | | **13.3** | 7.6 | **keep** |
| landing | Touchdown past the aim point (m) | 48 | 110 | | 278 | -100 to 300 | keep for now |

The proposals leave clear room above the worst flight, because these flights are one aircraft, one setup and calm air. Limits this tight would fail TC-001 on newer INAV builds with `apa_pow = 115` (13 to 20 m of cross-track): that is a real difference, so it should show.

Not covered: wind, faults other than TC-101 and TC-201, IMU mode.

## Regraded against every saved flight

The measured values of all saved graded flights (stock and patched builds, X-Plane 11 and 12) were compared with the proposed limits, 31 Dec 2026. Flights that passed and would now fail on the grader that decides the test:

| Test | Limit | Flights | What they are |
| --- | --- | --- | --- |
| TC-001 | cross-track 12 m | 13 | Suites `mission-accuracy` and `landing-fix`, on builds of newer INAV: 12.2 to 15.0 m. Expected |
| TC-101 | bank 40 deg | 4 | X-Plane 11, a different aircraft: 42 to 45 deg |
| TC-201, TC-203, TC-204 | bank 40 deg | 22 | 9 in X-Plane 11. The other 13 are older flights graded before D-058, when the check still ran into the hold above home |
| TC-207 | bank 40 deg | 2 | Stick held off centre: 40.2 and 40.7 deg |

So 40 deg is used for TC-001 only. In X-Plane 12, no TC-101 or TC-201 flight passes 40 deg under today's check, but the limit is shared with the tests above.

Reported, not counted: landings without GPS (TC-206) reach 14.9 deg of approach track error and 7.4 s to the disarm, so their landing report will now note them. TC-206 has its own envelope and its verdicts do not change.

## The two centreline limits should stay

All 48 landings miss them, always to the same side. 7.6 m is half the runway's width, so every one of these aircraft stops beside the runway. A higher limit would hide that. The cause is mostly known ([autoland.md](../autoland.md), E6 and E7): the turn onto final overshoots, and the aircraft is still moving to the right when the motor stops.

Where the offset builds up, means from X-Plane's true position (+ = right of the centreline; the 48 flights and the four with #12416 of 31 Dec):

| | At the aim point | Touchdown | Stop | Added on the ground | Heading off the runway at touchdown |
| --- | --- | --- | --- | --- | --- |
| Short landings (28) | 1.7 m | 8.6 m | 11.6 m | 3.0 m (1.0 to 4.2) | 4.2 deg |
| Long landings (24) | 2.9 m | 7.6 m | 10.6 m | 3.0 m (2.3 to 3.8) | 3.5 deg |

So about 5 to 7 m come from the glide and 3 m from the ground roll of about 135 m.

## Touchdown distance falls into two groups

24 landings at 110 to 146 m and 24 at 264 to 278 m past the aim point, nothing between. By test, long ones: TC-101 8 of 8, TC-201 4 of 8, TC-001 7 of 16, TC-003 5 of 16. The FC's log of one long landing shows a skipped base leg ([PR-005](../problem-reports/PR-005-landing-skips-final-approach.md), [11751](../inav-issues/11751.md)). Set this limit again once INAV has the fix.
