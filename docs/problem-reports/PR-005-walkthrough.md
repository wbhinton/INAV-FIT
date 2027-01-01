# PR-005 walkthrough, for the owner's review

Written 30 Dec 2026, before the change was posted to INAV as [#12416](https://github.com/iNavFlight/inav/pull/12416).

The aim is that you can explain the bug and the fix without help: what goes wrong, the patch line by line, the evidence, questions a developer might ask, and one decision for you.

All flights and numbers are in [the report](PR-005-landing-skips-final-approach.md). The change is [`repro/pr005-fix.patch`](repro/pr005-fix.patch), the same as commit `b6581658c` on the local branch `fix-autoland-base-leg`.

**Since INAV's review (1 Jan 2027)** the limit is 90 deg, not 60, and the function is `fwIsOnCourseForCornerCut()` in `navigation_fixedwing_turn_math`, with `wrap_18000()` in place of its own wrap ([patch](repro/pr005-fix-review.patch)). The text below describes the version before. The idea and the place are the same.

## 1. What goes wrong

### The landing pattern

INAV's autoland flies through three points. With our settings and a left-hand pattern:

```
 TURN  o
       |
       |  base leg, 300 m
       |
 FINAL o------------- X ------------- o  LAND
          600 m    touchdown   600 m
```

| Point | Where                                                | Job                            |
| ----- | ---------------------------------------------------- | ------------------------------ |
| TURN  | 300 m beside FINAL                                   | Start of the base leg          |
| FINAL | On the runway line, 600 m before the touchdown point | Turn onto the runway line here |
| LAND  | On the runway line, 600 m past the touchdown point   | Aim here while descending      |

In the source, FINAL is `FW_AUTOLAND_WP_FINAL_APPROACH`.

### Corners are cut on purpose

An aircraft needs room to turn. So INAV begins each turn some distance **before** the point, and counts the point as reached at that moment. This is the *lead distance*. At our 32 m/s, a 90 deg corner asks for about 204 m (149 m of turn radius and 55 m of roll-in). The setting `nav_fw_wp_turn_max_lead_time` limits it to 6 s of flight, about 191 m.

The rule is one line: *distance to the point is less than the lead distance, so turn now*. That works for an aircraft flying **along the leg** towards the point.

### Why the rule fails here

INAV circles above home before it lands, and leaves the circle when its time is up, on whatever heading it has then. From some headings it reaches TURN from the runway side, flying **away** from FINAL:

1. TURN counts as reached early, as always. FINAL becomes the target.
2. The base leg is only 300 m long, so the aircraft is already within 110 to 181 m of FINAL.
3. That is less than the lead distance of 191 m. The rule says "turn now", and FINAL counts as reached too.
4. LAND becomes the target, 13 to 26 **milliseconds** after FINAL did. The base leg is never flown.

The aircraft is flying up to 173 deg away from the base leg at that moment. It is near FINAL, but it is not arriving there.

### What the pilot sees

The aircraft turns away from the runway instead of towards it, then comes back to the runway line late or not at all. GPS is good and there is no warning.

| `nav_fw_wp_tracking_max_angle`    | Coming home from | Off the centreline at touchdown |
| --------------------------------- | ---------------- | ------------------------------- |
| 60 (INAV's default)               | west             | 16 and 17 m                     |
| 30 (the minimum, our old setting) | northwest        | 112 to 133 m                    |

**Say this part plainly:** the defect is INAV's, but the very large misses came with our own setting. That setting limits how sharply the aircraft may cut back to the line. At 60 it nearly recovers, at 30 it does not.

There is a milder symptom as well: a landing that loses FINAL comes down later and steeper, about 100 m farther along the runway.

### INAV already fixed a neighbour of this bug

[#12176](https://github.com/iNavFlight/inav/pull/12176), merged on 23 Dec 2026, has the same symptom and another cause:

|                   | #12176                          | This one                                                      |
| ----------------- | ------------------------------- | ------------------------------------------------------------- |
| Distance used     | An old one, left over from TURN | The right one                                                 |
| Why FINAL is lost | The number is wrong             | The number is right, but the rule does not suit the situation |
| When              | Depends on timing               | Every time the aircraft is inside the lead distance           |

All our "before" flights for this bug are on builds that contain #12176.

## 2. The patch, line by line

### The changed rule, in `navigation_fixedwing.c`

Before:

```c
if (posControl.wpDistance < turnStartDistance) {
```

After:

```c
const bool cornerCutAllowed = posControl.navState != NAV_STATE_FW_LANDING_APPROACH
                              || navFwIsOnCourseForCornerCut(posControl.actualState.cog, posControl.activeWaypoint.bearing);
if (cornerCutAllowed && posControl.wpDistance < turnStartDistance) {
```

Read `cornerCutAllowed` as two cases:

- **Not in the landing approach?** Allowed, exactly as before. Missions and RTH do not change.
- **In the landing approach?** Allowed only if the aircraft is on course for the leg.

`cog` is the *course over ground*: where the aircraft is really going, not where its nose points. `activeWaypoint.bearing` is the direction of the leg.

### The new function, in `navigation_waypoint_logic.h`

**The limit**, in hundredths of a degree, so 60 deg:

```c
#define NAV_FW_CORNER_CUT_MAX_OFF_LEG_CD 6000
```

**The angle between course and leg.** Compass angles wrap at north: 355 and 10 deg are 15 apart, not 345. These lines bring the difference into the range -180 to 180:

```c
int32_t offLegCd = (courseOverGroundCd - legBearingCd) % 36000;
if (offLegCd > 18000) {
    offLegCd -= 36000;
} else if (offLegCd < -18000) {
    offLegCd += 36000;
}
```

**The answer:** yes if the course is within 60 deg of the leg, to either side:

```c
return offLegCd <= NAV_FW_CORNER_CUT_MAX_OFF_LEG_CD && offLegCd >= -NAV_FW_CORNER_CUT_MAX_OFF_LEG_CD;
```

### One bad landing, followed through

From the west at 60 deg. The course at TURN is 317 deg and the base leg runs 130 deg, so the aircraft is 173 deg off the leg.

|                                            | Old code                       | With the patch                       |
| ------------------------------------------ | ------------------------------ | ------------------------------------ |
| FINAL becomes the target, about 180 m away | 180 is less than 191: turn now | 173 deg is more than 60: not yet     |
| Next                                       | LAND after 0.026 s             | Turns onto the base leg and flies it |
| FINAL stays the target for                 | 0.026 s                        | 18.8 s                               |
| Touchdown off the centreline               | 17.1 m                         | 5.1 m                                |

### The two unit tests

| Test                                 | Shows                                                                                     |
| ------------------------------------ | ----------------------------------------------------------------------------------------- |
| `CutsTheCornerOnlyOnCourseForTheLeg` | Exactly 60 deg passes, 60.01 does not, on both sides; the logged landing above is refused |
| `CornerCutCourseWrapsAroundNorth`    | The angle is right across north                                                           |

Both fail with the rule switched off. They test the function, not the landing; the landing itself was flown.

## 3. The evidence

Sixteen landings with the patch. **Only seven count for the fix:** those where FINAL was set inside the lead distance, the case that fails without it.

| Angle | From      | Flights | FINAL kept for: before | with the patch | Off the centreline: before | with the patch |
| ----- | --------- | ------- | ---------------------- | -------------- | -------------------------- | -------------- |
| 60    | west      | 3       | 0.026 s                | 18.1 to 18.8 s | 16 and 17 m                | 2.8 to 5.2 m   |
| 30    | northwest | 4       | 0.013 to 0.020 s       | 18.1 to 18.5 s | 112 to 133 m               | 0.0 to 0.9 m   |

The other nine show that the patch does no harm. They include one right-hand pattern (0.5 m off), one ordinary mission, and three failsafe landings that were 11 to 14 m off for another reason: the aircraft was still settling onto the line when the motor stopped.

## 4. Questions a developer might ask

Try to answer each one before reading on.

**Didn't #12176 fix this?**
No. It made the distance correct. Here the correct distance is still inside the lead distance.

**Why 60 deg?**
It lies in a wide gap in our logs. When FINAL has just been set the aircraft is 109 deg or more off the leg. When it gives FINAL up normally it is 43 deg or less off. Any limit in between would have worked in these flights; 60 was a choice, not a calculation.

**Why only in the landing approach?**
That is where we saw it, and where the legs are short. Mission legs are usually long enough. A mission with very short legs might have the same problem; we have not tested that, and left missions alone to keep the change safe.

**Can the aircraft now miss FINAL and circle it for ever?**
From the source, no. Only the *early* turn is held back. FINAL still counts as reached inside the waypoint radius, or once its bearing is more than 100 deg off the leg, that is, when it has been passed. No flight needed that way out.

**Why course over ground and not heading?**
In a crosswind the nose points elsewhere. What matters is the path over the ground.

**Does it touch TURN and LAND?**
TURN goes through the same check: it is not cut either until the aircraft is heading for it. LAND has no corner after it, so there is nothing to cut.

**Could a setting do the job instead?**
Lowering `nav_fw_wp_turn_max_lead_time` to 4000 cured it in three landings out of three on a build with #12176. But it changes the turns in every mission too, and INAV's own help text warns of overshoot. A longer base leg should also work; we have not flown one.

**What was not tested?**
A real aircraft, other airframes and speeds, other pattern sizes, stronger wind, and a right-hand landing that reaches the bad geometry. All seven flights that count were in 5 m/s of wind. Three of the four "before" landings at 30 deg are from a slightly older build (`9af67f8`), the rest from `3b49f08`, the base of the patch.

**Is it up to date?**
The patch merges cleanly into INAV as of 30 Dec 2026 (`91b42bb`). Since `3b49f08` only a comment has changed in INAV's navigation code. The patch has not been built or tested on `91b42bb` yet. It also adds lines in the same place as #12415, so whichever is merged second needs a small, mechanical fix.

## 5. For you to decide: the right-hand pattern

No right-hand landing of ours reached the bad geometry. The one we flew shows no harm, not a cure. The rule treats both sides alike, and a unit test covers both.

| Option                                                                       | For                                                            | Against                                                         |
| ---------------------------------------------------------------------------- | -------------------------------------------------------------- | --------------------------------------------------------------- |
| **A. Submit as it is, and say so** (my recommendation)                       | The draft already states the limit; seven of seven on the left | A developer may ask for it                                      |
| **B. First find a right-hand landing that misses, then fly it with the fix** | Closes the gap                                                 | Several flights to find one, and flashing the FC there and back |

## 6. Review checklist

- [x] I can explain what the lead distance is, and why INAV cuts corners.
- [x] I can explain why being close to FINAL is not the same as arriving there.
- [x] I can say how this differs from #12176.
- [x] I can explain what our 30 deg setting had to do with the large misses.
- [x] I can say what `cornerCutAllowed` does in a mission, and in a landing.
- [x] I can explain why only seven of the sixteen landings count.
- [x] I agree with what is listed as not tested.
- [x] I have decided about the right-hand pattern (part 5).
- [x] I have read [the draft text](PR-005-inav-pr-draft.md), including its last line about the AI assistant.
