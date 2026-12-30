# Draft for INAV (not posted)

**Not to be opened before the owner's review** (D-055), with [PR-007-walkthrough.md](PR-007-walkthrough.md). The flights behind every number are in [PR-007](PR-007-disarm-on-frozen-wind.md). It replaces the earlier issue draft.

A pull request into `maintenance-10.x`. The branch `fix-landing-detect-estimated-fix` (`88216a196`, on `91b42bb`) is on the owner's PC only.

**Title:** Fixed-wing landing detector: do not trust the ground speed of an estimated GPS fix

---

## Problem

With `inav_allow_gps_fix_estimation = ON` and GPS lost for good, a fixed wing flies home and autolands, but is then disarmed while it still rolls, or never.

In HITL, 5 m/s of headwind at height and 2.1 m/s at the runway, 12 landings without this change: 7 were disarmed while rolling, 5 never, although the aircraft stood still for minutes. With 10 m/s at height and about 4.4 m/s at the runway: 3 of 3 never. With GPS the same landing is disarmed about 3 s after the stop.

## Cause

1. `updateEstimatedGPSFix()` takes the airspeed along the nose plus the estimated wind as the ground speed. The wind estimator does not update on an estimated fix, so the wind stays what it was at height.
2. `isFixedWingLandingDetected()` wants `velXY` below 1 m/s (at the default sensitivity). Landing into the wind, that is true when the airspeed is close to the old wind, not when the aircraft stands still.
3. If the aircraft slows gently, that lasts long enough and it is disarmed while rolling. If it slows quickly, the speed passes through the window, rises again and stays above the limit.

From the blackbox of a landing that was never disarmed (`navVel`, `wind`), with the simulator's true airspeed. INAV's wind stayed at 4.6 m/s:

| | True airspeed | INAV's ground speed | Aircraft |
| --- | --- | --- | --- |
| 3 s before the stop | about 5.4 m/s | 0.4 m/s | rolling at about 3 m/s |
| From the stop on, for 295 s | 2.1 m/s | 2.4 to 2.6 m/s | standing |

`updateEstimatedGPSFix()` does set the speed to zero on the ground, but only in `NAV_STATE_RTH_LANDING` with the throttle at zero, not in the `NAV_STATE_FW_LANDING_*` states. There the throttle is already at zero in the glide, so extending that rule would not be safe.

## Change

On an estimated fix, with the motor off and a working pitot, the detector uses the airspeed instead of the ground speed. It must be

- below half of `fw_reference_airspeed`: too slow to fly, and
- steady to 1 m/s: at rest it is the surface wind, which is unknown, so only a change shows that the aircraft still rolls,

for 5 s plus `nav_auto_disarm_delay`. The checks on vertical speed, rotation and attitude stay as they are. Nothing changes with GPS, without a pitot or with the motor running.

The two speed checks are small functions in `navigation_fixedwing_landing_logic.h`, so that they can be unit-tested.

## Testing

SKYSTARSF722HDPRO, HITL with X-Plane 12 over MSP_SIMULATOR, `pitot_hardware = MSP`, `nav_land_detect_sensitivity`, `nav_auto_disarm_delay` and `fw_reference_airspeed` at their defaults. GPS lost in a mission and never back; INAV flies home and lands by itself.

| Wind at height / at the runway | Disarmed after the stop, before | With this change |
| --- | --- | --- |
| 10 / about 4.4 m/s | 0 of 3 | 3 of 3, after 6.7 to 7.1 s |
| 5 / 2.1 m/s | 0 of 12 | 6 of 6, after 4.4 to 7.0 s |
| Calm | not flown | 3 of 3, after 4.6 to 7.4 s |

- With GPS and this change, in calm air: 12 of 12 landings disarmed 1.3 to 3.0 s after the stop.
- The two speed checks, with the vertical speed and attitude conditions, replayed over 344 logged flights: they never triggered in the air or while rolling. A rule on attitude alone would have triggered in the air in 145 of them.
- Four new unit tests. The other unit tests pass, except five DroneCAN test programs that do not compile with my MinGW setup.
- Built for SKYSTARSF722HDPRO and NEXUSX without warnings.

The flights with this change are on `91b42bb`, except three at 5 m/s and six with GPS on `3b49f08`. "Before" is `91b42bb` for the three at 10 m/s and one at 5 m/s, and 10.0.0-rc2 for the other eleven.

**Limits**

- Simulator only: one board, one airframe, one runway, steady wind along it. No gusts.
- Without a pitot nothing changes, so the aircraft may still be disarmed early or never. I found no safe rule without airspeed.
- With surface wind above half of `fw_reference_airspeed`, or gusts of more than 1 m/s, the disarm comes late or not at all.
- An aircraft that creeps on, slowing by less than 1 m/s in 6 s, can be disarmed while it still moves.
- A pitot stuck at a low value passes the airspeed checks. The other conditions remain.

Found and fixed with the help of an AI assistant (Claude Code); I have reviewed the change.
