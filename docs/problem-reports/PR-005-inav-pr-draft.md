# Pull request for INAV: posted as [#12416](https://github.com/iNavFlight/inav/pull/12416)

Reviewed by the owner on 30 Dec 2026 with [PR-005-walkthrough.md](PR-005-walkthrough.md). The branch `fix-autoland-skipped-base-leg` (`942f05a5a`, on `91b42bb`) is on the owner's fork; the owner opened the pull request the same day, with the commit's title.

A pull request into `maintenance-10.x`, as a follow-up to #12176. The change is [`repro/pr005-fix.patch`](repro/pr005-fix.patch); the flights behind every number are in [PR-005](PR-005-landing-skips-final-approach.md). It replaces an earlier issue draft that did not say our tracking angle was not the default.

**Title:** Fixed-wing autoland: don't skip the base leg while still flying away from it

---

## Problem

After #12176 an autoland can still drop `FW_AUTOLAND_WP_FINAL_APPROACH` right after it becomes active. The aircraft then turns away from the runway and comes back to the runway line late or not at all. GPS is good throughout and there is no warning.

It depends on the direction from which the aircraft comes home. In HITL, on unpatched builds that contain #12176, with `nav_fw_wp_turn_max_lead_time` at its default:

| `nav_fw_wp_tracking_max_angle` | Coming home from | Landings that missed | Touchdown off the centreline |
| --- | --- | --- | --- |
| 60 (default) | west | 2 of 2 | 16 and 17 m, crossing the runway line at 29 deg |
| 60 (default) | three other directions | 0 of 5 | 0.1 to 5.8 m |
| 30 (the minimum) | northwest | 4 of 4 | 112 to 133 m |

**The large misses are at 30, which is my setting and not the default.** At the default the same defect costs much less, but the base leg is skipped all the same.

There is a second, milder symptom. The descent to LAND is scaled from the distance and height at which LAND becomes active. When the base leg is dropped early, the aircraft holds its height until it is back inside that distance, then comes down more steeply and lands about 100 m farther along.

## Cause

This is not the stale `wpDistance` that #12176 fixed: the new distance is itself too short.

1. The landing loiter ends on a heading that brings the aircraft to TURN from the runway side. TURN is counted early, about 190 m before it.
2. FINAL_APPROACH becomes active. It is only 110 to 181 m away, while its lead distance is at the cap, about 191 m at 32 m/s.
3. `wpDistance < turnStartDistance` is true at once, so the corner is "cut" and LAND becomes active 13 to 26 ms later.

At that moment the aircraft is flying 156 to 173 deg away from the base leg. The lead distance is worked out for an aircraft that flies along the leg, so it means nothing there.

From the blackbox (`navTgtPos`, `navPos`), at the default angle, from the west: FINAL_APPROACH became active at 181 m and was dropped after 26 ms.

## Change

In `NAV_STATE_FW_LANDING_APPROACH`, a turn may begin early only while the course over ground is within 60 deg of the leg to the active waypoint. Missions, RTH and everything outside the landing approach are unchanged.

60 deg lies between what I logged on builds with #12176: 109 deg or more off the leg when FINAL_APPROACH becomes active, 43 deg or less when it is given up normally.

The check is a small function in `navigation_waypoint_logic.h`, so that it can be unit-tested.

## Testing

SKYSTARSF722HDPRO, HITL with X-Plane 12 over MSP_SIMULATOR, 32 m/s ground speed, runway 05/23, `nav_fw_loiter_radius` 5000, `nav_fw_land_approach_length` 60000, `nav_fw_bank_angle` 35.

Sixteen landings with this change, twelve in 5 m/s of wind from 310 deg above 140 m AGL and four in calm air. In seven of them, all in that wind, FINAL_APPROACH became active inside the lead distance, the case that fails without it:

| Angle | From | Flights | FINAL_APPROACH active for, before | With this change | Off the centreline, before | With this change |
| --- | --- | --- | --- | --- | --- | --- |
| 60 | west | 3 | 26 ms (one log) | 18.1 to 18.8 s | 16 and 17 m | 2.8 to 5.2 m |
| 30 | northwest | 4 | 13 to 20 ms (three logs) | 18.1 to 18.5 s | 112 to 133 m | 0.0 to 0.9 m |

- The other nine did not reach that geometry. Six landed 0.1 to 8.6 m off, one of them on a right-hand pattern and one after an ordinary mission. Three failsafe landings were 11 to 14 m off: the aircraft was still settling onto the runway line when the motor stopped. The change did not act in them.
- Two new unit tests. They fail with the rule switched off.
- The other unit tests pass, except five DroneCAN test programs that do not compile with my MinGW setup.

**Limits**

- Simulator only: one board, one airframe, one approach length, and one wind besides calm air.
- No right-hand landing reached the bad geometry, so there the change is only shown to do no harm.
- Three of the four "before" landings at 30 are from the nightly `9af67f8`, the rest from `3b49f08`.
- The sixteen landings with this change were flown on `3b49f08`. This branch is the same change on `91b42bb`; between the two only a comment changed in `src/main/navigation`. There I built SKYSTARSF722HDPRO and NEXUSX without warnings and ran the unit tests, but did not repeat the flights.

#12415 adds lines in the same place in `navigation_waypoint_logic.h` and its unit test. Whichever is merged second needs a small rebase; I will do it.

Found and fixed with the help of an AI assistant (Claude Code); I have reviewed the change.
