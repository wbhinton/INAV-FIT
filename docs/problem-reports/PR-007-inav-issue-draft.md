# Draft for INAV (not posted)

On hold: a candidate fix was flown on 28 Dec 2026 (3 of 3), but the owner has not reviewed it (D-055). The text below is from before the fix and its flights.

A new bug report, laid out as INAV's template asks. Not a duplicate as far as a search on 25 Dec 2026 shows. The nearest are #11644 and its open fix #12054, about detecting flight during a GPS loss; #12054 does not change `isFixedWingLandingDetected()`.

**Title:** Fixed-wing autoland on an estimated GPS fix: disarms while still rolling, or never

## Current Behavior

With `inav_allow_gps_fix_estimation = ON` and GPS lost for good, the aircraft flies home and autolands. The landing detector then works with the wrong ground speed. In eight landings in the same wind:

- six were disarmed while the aircraft was still rolling
- two were never disarmed, although the aircraft stood still (for 5 minutes in one of them)

With GPS, the same landing is disarmed 2 to 3 s after the aircraft stops.

From the blackbox of one early disarm, against the simulator's truth. The wind was 5 m/s at height and 2.1 m/s at the runway:

| Before the disarm | Airspeed | Wind INAV uses | INAV's ground speed | True ground speed |
| --- | --- | --- | --- | --- |
| 10 s | 9.9 m/s | 5.0 m/s | 5.0 m/s | about 7.6 m/s |
| 1.8 s | 5.9 m/s | 5.0 m/s | 0.93 m/s | about 3.7 m/s |
| 0 s | 5.3 m/s | 5.0 m/s | 0.34 m/s | about 3.1 m/s |

INAV's speed went below 1 m/s 2.0 s before the disarm, which is the detector's 1 s plus `nav_auto_disarm_delay`.

**Cause, from the source**

1. `updateEstimatedGPSFix()` takes the airspeed along the nose plus the estimated wind as the ground speed. The wind estimator does not update on an estimated fix, so the wind stays what it was at height.
2. `isFixedWingLandingDetected()` wants `velXY` below 1 m/s (at the default sensitivity). Landing into the wind, that is true when the airspeed is within 1 m/s of the old wind, not when the aircraft stands still.
3. Once it stands still, the airspeed is only the surface wind. Here that makes INAV's speed about 2.9 m/s, so the detector never triggers. I worked this out from the numbers above; one of the two landings without a disarm has a blackbox log, but the memory filled up while the aircraft was still rolling (INAV's speed 3.8 m/s).

`updateEstimatedGPSFix()` does set the speed to zero on the ground, but only in `NAV_STATE_RTH_LANDING` with the throttle at zero, not in the `NAV_STATE_FW_LANDING_*` states.

From reading only, not tested: without a pitot the function uses the fixed reference airspeed, so the speed should never come near zero and the autoland should never disarm.

## Steps to Reproduce

1. Fixed wing with a pitot, `inav_allow_gps_fix_estimation = ON`, a safehome with a `fwapproach`, and an RTH that ends in the autoland.
2. Fly with GPS until the wind estimate is valid, in a wind that is at least 1 m/s weaker at the ground than at height.
3. Remove GPS for the rest of the flight and let it come home and land.
4. Compare the disarm with the moment the aircraft stops.

## Expected behavior

A disarm shortly after the aircraft has stopped, as with GPS.

## Suggested solution(s)

Ideas only, none of them tested:

- On an estimated fix, do not let `velXY` alone decide. With a healthy pitot, a low airspeed could replace it.
- Or extend the existing "speed is zero on the ground" rule to the autoland states, with a check that the aircraft is really down. The throttle is already at zero in the glide, so that alone is not enough.

## Additional context

- HITL: a real FC flying X-Plane 12 over `MSP_SIMULATOR`. Not seen on a real aircraft.
- One airframe, one runway, one wind (5 m/s headwind above 140 m AGL, weaker at the ground).
- `nav_land_detect_sensitivity`, `nav_auto_disarm_delay` and `nav_disarm_on_landing` at their defaults, `pitot_hardware = MSP` (`VIRTUAL` in the first four landings).
- The code in question is the same in `maintenance-10.x` (`3b49f08`), apart from how a pitot is judged valid, and in `next-10.1` as of 25 Dec 2026.
- Blackbox log and `diff all`: available, to be attached.

---

- FC Board name and vendor: Skystars F722 HD Pro
- INAV version string: INAV/SKYSTARSF722HDPRO 10.0.0-rc2 (`f1cd5c6f`)
