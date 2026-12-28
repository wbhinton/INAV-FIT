# PR-007: after a landing without GPS, INAV disarms while rolling or not at all

| Field | Value |
| --- | --- |
| Status | Cause confirmed in a blackbox log on 25 Dec 2026 for the early disarm; the missing disarm follows from the same numbers but was not logged. Candidate fix written on 28 Dec 2026, not flown. Not reported upstream |
| Found | 24 Dec 2026, TC-206 in 5 m/s of headwind |
| Firmware | INAV 10.0.0-rc2 (`f1cd5c6f`), SKYSTARSF722HDPRO, `inav_allow_gps_fix_estimation = ON` |
| Affects | TC-206: fails on the disarm in all eight landings in this wind |

## What happens

GPS is lost for good, INAV flies home on its estimated position and lands. Of eight landings, INAV disarmed in six while the aircraft was still rolling, and in two it never did, although the aircraft stood still (for 5 minutes in `takeoff-20261225-135743`). With GPS the same landing is disarmed 2 to 3 s after the stop.

## Evidence

`takeoff-20261225-175911`, log `2026-12-25-tc206.bbl` (not in git). INAV's own numbers against truth, at the end of the roll:

| Before the disarm | INAV's airspeed | INAV's wind | INAV's ground speed | True ground speed |
| --- | --- | --- | --- | --- |
| 10 s | 9.9 m/s | 5.0 m/s | 5.0 m/s | about 7.6 m/s |
| 1.8 s | 5.9 m/s | 5.0 m/s | 0.93 m/s | about 3.7 m/s |
| 0 s | 5.3 m/s | 5.0 m/s | 0.34 m/s | about 3.1 m/s |

The true ground speed is the true airspeed less the 2.1 m/s of wind at the runway.

## Cause

Read at `f1cd5c6f`:

1. Without GPS, `updateEstimatedGPSFix` (`io/gps.c`) takes airspeed along the nose plus the estimated wind as the ground speed. `wind_estimator.c` stops updating with an estimated fix, so the wind stays as it was at height: 5.0 m/s, against 2.1 m/s at the runway.
2. `isFixedWingLandingDetected` (`navigation_fixedwing.c`) wants less than 1 m/s of ground speed, held for a set time. That is met when the airspeed is within 1 m/s of the frozen wind, not when the aircraft stands still. The log shows the disarm 2.0 s after INAV's speed fell under 1 m/s, as the source asks (1 s plus `nav_auto_disarm_delay`, 1 s by default).
3. Standing still, the airspeed is the 2.1 m/s of surface wind, so INAV's speed is 2.9 m/s, over the limit for good. An aircraft that slows through the window too quickly is therefore never disarmed. Not logged: the log of `takeoff-20261224-193758`, which never disarmed, fills the memory while still rolling (INAV's speed 3.8 m/s).

`updateEstimatedGPSFix` sets the speed to zero after touchdown, but only in `NAV_STATE_RTH_LANDING` with the throttle at zero, not in the fixed-wing autoland states.

## Who is affected

Any fixed-wing autoland on an estimated position where the wind measured at height differs from the wind at the ground by more than 1 m/s. That is normal in real wind.

## Candidate fix (28 Dec 2026, not flown yet)

[`repro/pr007-fix.patch`](repro/pr007-fix.patch), commit `6d15bb127` on the local branch `fix-estimated-fix-landing`, base `3b49f08`. Private, like the other fixes.

On an estimated fix, with the motor off and a working pitot, `isFixedWingLandingDetected` no longer looks at the ground speed. It asks instead for:

| Condition | Why |
| --- | --- |
| Airspeed under half of `fw_reference_airspeed` (7.5 m/s by default) | Too slow to fly: a quarter of the lift |
| Airspeed steady to 1 m/s | At rest it is the surface wind, which nobody knows, so only a change shows that the aircraft still rolls |
| Held for 5 s plus `nav_auto_disarm_delay`, not 1 s plus | INAV's own longer time for invalid speeds; a slow roll-out changes by more than 1 m/s in it |

Level attitude, low rotation rates and low vertical speed are needed as before. Nothing changes with GPS, without a pitot, or with the motor running.

**Attitude alone would be dangerous.** Leaving the ground speed out and waiting 6 s looks simpler. Replayed over 344 logged flights ([`repro/pr007_replay.py`](repro/pr007_replay.py), [output](repro/pr007-replay-output.txt)), such a rule would have seen a landing in the air in 145 of them. The patch's rule: none in the air, none while rolling, and 6.3 to 6.8 s after the stop in all six landings that INAV never disarmed.

What the replay cannot show: the landings INAV disarmed early, because their logs end there. It also leaves out the motor condition and takes the vertical speed from X-Plane.

Tested on the PC: four new unit tests and INAV's others pass, except the DroneCAN programs that do not compile here. They cover the speed checks, not the detector around them. The firmware builds without warnings.

Known limits:

- **No pitot, or `VIRTUAL`:** unchanged, so the aircraft may still not be disarmed. Without airspeed there is nothing safe to go by.
- **Surface wind over half the reference airspeed, or gusts over 1 m/s:** the disarm comes late or not at all.
- **A pitot that is stuck at a low value** passes the airspeed checks, because INAV checks a pitot only against real GPS. The motor-off, vertical speed and attitude conditions remain.

## Next steps

1. Fly it on the bench (owner's OK to flash needed, D-056): TC-206 in the headwind, several landings on the unpatched base and on the patch, then TC-101 and TC-001 as regression.
2. Log a landing that never disarms on the unpatched base.
3. Owner's review. Nothing goes to INAV without it (STK-011, D-055). Draft: [PR-007-inav-issue-draft.md](PR-007-inav-issue-draft.md). The code is unchanged in `maintenance-10.x` and `next-10.1` as of 25 Dec 2026, and no existing report was found.
