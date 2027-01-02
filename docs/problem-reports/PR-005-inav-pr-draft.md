# Pull request for INAV: posted as [#12416](https://github.com/iNavFlight/inav/pull/12416)

Reviewed by the owner on 30 Dec 2026 with [PR-005-walkthrough.md](PR-005-walkthrough.md). The branch `fix-autoland-skipped-base-leg` (`942f05a5a`, on `91b42bb`) is on the owner's fork; the owner opened the pull request the same day, with the commit's title.

A pull request into `maintenance-10.x`, as a follow-up to #12176. The change is [`repro/pr005-fix.patch`](repro/pr005-fix.patch); the flights behind every number are in [PR-005](PR-005-landing-skips-final-approach.md). It replaces an earlier issue draft that did not say our tracking angle was not the default.

**1 Jan 2027:** new, shorter text below, with flights on the day's `maintenance-10.x`. The text posted on 30 Dec 2026 is in this file's history.

**1 Jan 2027, evening:** b14ckyy's review ([CHANGES_REQUESTED](https://github.com/iNavFlight/inav/pull/12416#pullrequestreview-6586137027)) is answered by [`repro/pr005-fix-review.patch`](repro/pr005-fix-review.patch) and the text and reply below. Status: pushed (`6a747f4a3`); description and [reply](https://github.com/iNavFlight/inav/pull/12416#issuecomment-8295085311) posted by the owner on 1 Jan 2027. The earlier texts are in this file's history.

**Title:** Fixed-wing autoland: do not skip the base leg while flying away from it

---

## Problem

An autoland can drop `FW_AUTOLAND_WP_FINAL_APPROACH` about 20 ms after it becomes the active waypoint, also with #12176. The aircraft then skips the base leg and reaches the runway line late, at an angle, or not at all. GPS is good and there is no warning.

It is an edge case: it depends on the direction from which the aircraft comes home, and on speed. With the default landing pattern it takes roughly 100 km/h or more over the ground. In a simple geometry simulation of that pattern (loiter radius 75 m, approach 350 m, calm air) there were no cases up to 94 km/h and the first ones at 101 km/h.

## Design

`calculateVirtualPositionTarget_FW()` cuts a FLY_BY corner as soon as `wpDistance` is below the turn lead distance. That distance assumes an aircraft flying along the leg to the waypoint. The landing legs are short: right after TURN a fast aircraft can already be inside the lead distance of FINAL_APPROACH while still flying away from it. The corner is then "cut" at once and the waypoint is gone.

So in `NAV_STATE_FW_LANDING_APPROACH` a corner may now be cut only while the course over ground is within 90 deg of the leg, that is, not while flying away from it. In the logged bad cases the course was 154 deg or more off the leg.

The check applies to every FLY_BY corner in that state, so to the TURN waypoint as well, where it is harmless. Missions, RTH and everything else are unchanged.

It is a small function next to the other turn helpers in `navigation_fixedwing_turn_math`, with unit tests.

## Testing

Flights on `maintenance-10.x` (`ce266fa77`) without and with this PR. SKYSTARSF722HDPRO, simulated sensors over `MSP_SIMULATOR` with X-Plane 12, about 32 m/s (115 km/h), wind 5 m/s from 310 deg, runway 05/23. Times are from the blackbox.

Settings that differ from the defaults: `nav_fw_land_approach_length` 600 m (default 350), `nav_fw_loiter_radius` 50 m (default 75), and where the table says so, tracking accuracy and angle.

| `nav_fw_wp_tracking_accuracy` | `..._max_angle` | Home from | | FINAL_APPROACH active for | Touchdown off the centreline |
| --- | --- | --- | --- | --- | --- |
| **0 (default)** | not used | northwest | without | **0.02, 0.03 s** | **218, 220 m** |
| | | | with this PR | 19.8, 19.9 s | 35, 38 m |
| **0 (default)** | not used | west | with this PR | 18.5, 18.6 s | 39, 40 m |
| 1 | 60 (default) | west | without | **0.02 s** (3 of 3) | 12.7 to 15.6 m |
| | | | with this PR | 18.8 s | 5.4 m |
| 1 | 30 (minimum) | northwest | without | **0.02 s** (2 of 2) | **108 m** |
| | | | with this PR | 18.7, 18.8 s | 0.3, 0.5 m |

- Some flights from the west landed in the other direction, where this does not happen. Without and with this PR they are alike: with tracking off 9.5 s and 78 to 80 m off the centreline on both (2 flights each), with tracking on 7.6 and 7.7 s and 7.3 m (1 each).
- So with tracking off these landings stay 35 to 80 m beside the centreline at this speed. That is not the skipped leg, and this PR does not change it.
- Two new unit tests, which fail with the rule switched off. All 602 unit tests that build here pass; five CAN and DroneCAN programs do not compile with my MinGW setup.
- SKYSTARSF722HDPRO, NEXUSX and MATEKF405 build without warnings.

**Not tested:** a real aircraft, another airframe, the default pattern in flight, and a right-hand pattern that reaches this geometry.

Flights and logs in detail: https://github.com/wbhinton/INAV-FIT/blob/main/docs/problem-reports/PR-005-landing-skips-final-approach.md

Found and fixed with the help of an AI assistant (Claude Code); I have reviewed the change.

---

## Reply to the review

> Thanks for the thorough review. I agree with all of it, and it is all in the new commit:
>
> - **Limit 90 deg.** In a simple geometry simulation 90 stops every bad case that 60 does. With the default pattern, 60 made some approaches at 28 to 30 m/s overshoot and 90 made none.
> - **Helper** moved to `navigation_fixedwing_turn_math` and now uses `wrap_18000()`. Your comments and test values are in.
> - **Description** rewritten: an edge case at roughly 100 km/h or more, the settings that differ from the defaults, and the TURN waypoint. "It happens at default settings" was wrong, sorry about that.
>
> **`nav_fw_wp_tracking_accuracy = 0`, HITL, in the bad geometry:**
>
> | Home from | | FINAL_APPROACH active for | Touchdown off the centreline |
> | --- | --- | --- | --- |
> | northwest | without the PR | 0.02, 0.03 s | 218, 220 m |
> | northwest | with the PR | 19.8, 19.9 s | 35, 38 m |
> | west | with the PR | 18.5, 18.6 s | 39, 40 m |
>
> So after a blocked cut the aircraft turns back, flies the base leg and cuts the corner normally, also with tracking off. The 35 to 40 m left over are not from the blocked cut: with tracking off, landings in the other direction, where the cut is never blocked, were 78 to 80 m off both without and with the PR.
