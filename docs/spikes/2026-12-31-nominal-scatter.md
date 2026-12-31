# Nominal flights: scatter, and proposed limits

48 flights in the night of 30 to 31 Dec 2026, to replace guessed limits in [requirements.md](../requirements.md). **The limits below are proposals. Nothing in the requirements or the graders has changed; the owner decides.**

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

## The two centreline limits should stay

All 48 landings miss them, always to the same side. 7.6 m is half the runway's width, so every one of these aircraft stops beside the runway. A higher limit would hide that. An error this steady points at an offset in the approach or the setup, which can be looked for.

## Touchdown distance falls into two groups

24 landings at 110 to 146 m and 24 at 264 to 278 m past the aim point, nothing between. By test, long ones: TC-101 8 of 8, TC-201 4 of 8, TC-001 7 of 16, TC-003 5 of 16. The FC's log of one long landing shows a skipped base leg ([PR-005](../problem-reports/PR-005-landing-skips-final-approach.md), [11751](../inav-issues/11751.md)). Set this limit again once INAV has the fix.
