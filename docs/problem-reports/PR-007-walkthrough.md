# PR-007 walkthrough, for the owner's review

Written 30 Dec 2026. Nothing has been posted to INAV about this one.

The aim is that you can explain the bug and the fix without help. All flights and numbers are in [the report](PR-007-disarm-on-frozen-wind.md). The change is commit `88216a196` on the local branch `fix-landing-detect-estimated-fix`; [`repro/pr007-fix.patch`](repro/pr007-fix.patch) is the same change on an older base.

## 1. What goes wrong

### When it matters

All of these at once:

- a fixed wing with `inav_allow_gps_fix_estimation = ON` (it is off by default)
- GPS lost, and still lost at the landing
- an automatic landing
- wind at the ground that differs from the wind at height by more than about 1 m/s, which is normal

### How INAV knows it has landed

INAV disarms by itself when the aircraft looks still: low vertical speed, hardly any rotation, a steady attitude, and a **ground speed under 1 m/s**. All of that must hold for 2 s (1 s plus `nav_auto_disarm_delay`).

### Why the ground speed is wrong without GPS

Without GPS nobody measures the ground speed, so INAV works it out:

> ground speed = airspeed + the wind it last measured

That wind was measured at height while GPS still worked, and stays frozen. Near the ground the real wind is weaker.

### One landing, followed through

Our logged flight without the fix, `takeoff-20261230-165125`. INAV's frozen wind is a 4.6 m/s headwind; the real wind at the runway is 2.1 m/s.

| Time after the stop | True airspeed | INAV thinks the ground speed is | Truth |
| --- | --- | --- | --- |
| -5 s | about 7.5 m/s | 2.6 m/s | about 5.4 m/s, rolling |
| -3 s | about 5.4 m/s | **0.4 m/s** | about 3.3 m/s, rolling |
| 0 s | 2.1 m/s | 2.5 m/s | stopped |
| +290 s | 2.1 m/s | 2.5 m/s | still stopped |

So INAV's speed is low at the wrong moment and high at the right one. Here it stayed under 1 m/s for just under 2 s, so INAV did not disarm. What happens next depends on how fast the aircraft slows:

- **It slows gently:** the speed stays under 1 m/s for 2 s, and INAV disarms **while the aircraft is rolling**.
- **It slows quickly:** the 2 s are never reached, and INAV **never disarms**. The motor stays armed next to whoever walks up to the aircraft.

## 2. The patch, line by line

All in `navigation_fixedwing.c`, `isFixedWingLandingDetected()`, with two small functions in the new file `navigation_fixedwing_landing_logic.h`.

### When the new rule applies

```c
if (STATE(GPS_ESTIMATED_FIX) && STATE(NAV_MOTOR_STOP_OR_IDLE) && pitotIsValidForAirspeed(false)) {
    useAirspeed = true;
    airspeed = getAirspeedEstimate();
}
```

GPS is estimated, **and** the motor is off, **and** there is a working pitot. In every other case the old rule runs unchanged.

### Is the speed low?

```c
if (useAirspeed) {
    return airspeed < 0.5f * referenceAirspeed;
}
return groundSpeed < 100.0f * sensitivity;
```

Half of `fw_reference_airspeed` is 7.5 m/s by default. At half the cruise speed a wing makes a quarter of the lift, so the aircraft cannot be flying. The last line is the old rule.

### Is the speed steady?

```c
return !useAirspeed || fabsf(airspeed - airspeedDatum) < 100.0f * sensitivity;
```

Under 7.5 m/s the aircraft may still be rolling. Once it stands, the pitot shows only the wind, and we do not know how strong that is. But it stops *changing*. So the airspeed must stay within 1 m/s of its value when the wait began.

### How long?

```c
const uint16_t safetyTime = useAirspeed || ... ? 5000 : 1000;
```

5 s instead of 1 s, plus `nav_auto_disarm_delay`: 6 s in all. INAV already used 5 s when its speeds are not valid. A slowing aircraft changes by more than 1 m/s in that time, and the wait starts again.

### The four unit tests

| Test | Shows |
| --- | --- |
| `GroundSpeedDecidesWithGps` | With GPS the old rule is unchanged |
| `StandingInWeakerWindThanEstimatedIsALanding` | The "never disarms" case now counts as landed |
| `RollingWithEstimatedGroundSpeedNearZeroIsNotALanding` | The "too early" case does not |
| `SteadyFlightIsNotALanding` | Hovering against a strong headwind is not a landing |

They test the two functions. The detector around them was tested by flying.

## 3. The evidence

Landings without GPS, X-Plane 12, NK Surfwing V2:

| Wind at height / at the runway | Without the fix | With the fix |
| --- | --- | --- |
| 10 / 4.4 m/s | 0 of 3: never disarmed | 3 of 3, 6.7 to 7.1 s after the stop |
| 5 / 2.1 m/s | 0 of 12: 7 disarmed while rolling, 5 never | 6 of 6, 4.4 to 7.0 s after the stop |
| Calm | not flown on this base | 3 of 3, 4.6 to 7.4 s after the stop |

- **With GPS and the fix, calm air:** 12 of 12 disarmed after the stop, eleven 2.8 to 3.0 s after it and one 1.3 s. That one crept to its stop at under 1 m/s, which INAV's normal rule accepts.
- **Replayed over 344 logged flights:** the new rule never fired in the air or while rolling. A rule on attitude alone would have fired in the air in 145.

Eleven of the twelve 5 m/s landings without the fix are on rc2, the rest of the "without" flights on today's `91b42bb`. Three with the fix at 5 m/s are on the older `3b49f08`.

## 4. Questions a developer might ask

Try to answer each one before reading on.

**Could this disarm an aircraft in the air?**
The motor must already be off, the airspeed under half of cruise and steady for 6 s, the vertical speed under 0.5 m/s, and the attitude still. An aircraft that slow is falling. A pitot stuck at a low value is the weak spot: it passes the two airspeed checks, and then the other conditions have to protect.

**Why not just set the ground speed to zero after landing?**
INAV does that in the ordinary RTH landing, with the throttle at zero. In the autoland the throttle is already at zero in the glide, so that would say "stopped" in the air.

**Why not keep updating the wind?**
INAV needs GPS to measure wind. Without it there is nothing to update from.

**What if there is no pitot?**
Nothing changes: the bug stays. Without airspeed we found no safe rule.

**What about strong wind on the ground?**
Over 7.5 m/s, or with gusts of more than 1 m/s, the disarm comes late or not at all. That is no worse than today.

**Can it disarm while still rolling?**
Yes, if the aircraft creeps: slowing by less than 1 m/s in 6 s. In two of our landings the wait began before the stop, and the disarm still came 4.4 and 4.6 s after it.

**Is it slower than before?**
Yes, about 7 s instead of 3 s, only without GPS.

**What was not tested?**
A real aircraft, other airframes, gusts, wind near the 7.5 m/s limit, crosswind, and calm air without the fix on this base.

**Did anything fail?**
Yes. At 10 m/s, TC-206 fails our own check on how far the aircraft strays while circling at home (322 to 338 m, limit 300 m). It does so without the fix as well (322 to 331 m), so the fix is not the cause. It is no part of this bug.

## 5. For you to decide

| Question | My recommendation |
| --- | --- |
| Post it as a third open pull request now, or wait for a reaction to #12415 and #12416? | **Wait a few days.** They need the same few reviewers, and this is the hardest of the three to judge. Nothing is lost by waiting |
| Fix only for aircraft with a pitot? | **Yes, and say so.** A rule without airspeed is not safe |

## 6. Review checklist

- [ ] I can explain where INAV's ground speed comes from without GPS.
- [ ] I can explain why the same bug disarms one landing too early and another never.
- [ ] I can name the three conditions that switch the new rule on.
- [ ] I can explain why the airspeed must be low **and** steady.
- [ ] I can explain why a rule on attitude alone would be dangerous.
- [ ] I can say what happens without a pitot, and in strong wind on the ground.
- [ ] I agree with what is listed as not tested.
- [ ] I have decided when to post it (part 5).
- [ ] I have read [the pull request text](PR-007-inav-pr-draft.md), including its last line about the AI assistant.
