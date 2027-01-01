# Pull request for INAV: posted as [#12416](https://github.com/iNavFlight/inav/pull/12416)

Reviewed by the owner on 30 Dec 2026 with [PR-005-walkthrough.md](PR-005-walkthrough.md). The branch `fix-autoland-skipped-base-leg` (`942f05a5a`, on `91b42bb`) is on the owner's fork; the owner opened the pull request the same day, with the commit's title.

A pull request into `maintenance-10.x`, as a follow-up to #12176. The change is [`repro/pr005-fix.patch`](repro/pr005-fix.patch); the flights behind every number are in [PR-005](PR-005-landing-skips-final-approach.md). It replaces an earlier issue draft that did not say our tracking angle was not the default.

**1 Jan 2027:** new, shorter text below, with flights on the day's `maintenance-10.x`. The text posted on 30 Dec 2026 is in this file's history.

**Title:** Fixed-wing autoland: do not skip the base leg while flying away from it

---

## Problem

An autoland can drop `FW_AUTOLAND_WP_FINAL_APPROACH` about 20 ms after it becomes the active waypoint, also with #12176. The aircraft then skips the base leg and reaches the runway line late, at an angle, or not at all. GPS is good and there is no warning.

It depends on the direction from which the aircraft comes home, and it happens at default settings.

## Design

`calculateVirtualPositionTarget_FW()` cuts a FLY_BY corner as soon as `wpDistance` is below the turn lead distance. That distance assumes an aircraft flying along the leg to the waypoint. The landing legs are short: right after TURN the aircraft can be 110 to 166 m from FINAL_APPROACH, inside the lead distance of about 190 m, while still flying away from it. The corner is then "cut" at once and the waypoint is gone.

So in `NAV_STATE_FW_LANDING_APPROACH` a corner may now be cut only while the course over ground is within 60 deg of the leg. In my logs the course was 108 deg or more off the leg when FINAL_APPROACH became active, and 43 deg or less when the corner was cut normally, so 60 separates the two clearly. Missions, RTH and everything else are unchanged.

The check is a small function in `navigation_waypoint_logic.h`, so that it can be unit-tested.

## Testing

Same flights on `maintenance-10.x` (`ce266fa77`) without and with this PR. SKYSTARSF722HDPRO, simulated sensors over `MSP_SIMULATOR` with X-Plane 12, about 32 m/s, 600 m approach length, wind 5 m/s from 310 deg, runway 05/23. Times are from the blackbox.

| `nav_fw_wp_tracking_max_angle` | Home from | | FINAL_APPROACH active for | Touchdown off the centreline |
| --- | --- | --- | --- | --- |
| 60 (default) | west | without | **0.02 s** (3 of 3) | 12.7 to 15.6 m |
| | | with this PR | 19.1 to 19.6 s (3 of 3) | 3.9 to 5.5 m |
| 30 (minimum) | northwest | without | **0.02 s** (2 of 2) | **108 m** |
| | | with this PR | 18.8 s (2 of 2) | 0.2 to 0.4 m |

- One more flight from the west per build landed in the other direction, where this does not happen: 7.6 s on both, 7.3 m off without and 6.4 m with this PR.
- Two new unit tests, which fail with the rule switched off. All 602 unit tests that build here pass; five CAN and DroneCAN programs do not compile with my MinGW setup.
- SKYSTARSF722HDPRO and NEXUSX build without warnings.

**Not tested:** a real aircraft, another airframe or approach length, and a right-hand pattern that reaches this geometry.

Flights and logs in detail: https://github.com/wbhinton/INAV-FIT/blob/main/docs/problem-reports/PR-005-landing-skips-final-approach.md

Found and fixed with the help of an AI assistant (Claude Code); I have reviewed the change.
