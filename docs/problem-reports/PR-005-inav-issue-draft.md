# Draft for INAV (not posted)

On hold until we have a tested fix (D-055). **Not correct as it stands** (26 Dec 2026): all these flights had `nav_fw_wp_tracking_max_angle` at 30, not the default 60, which the draft does not say. At 60 the same mission landed normally in 3 of 3 flights, but one coming home from the west lost FINAL and touched down 16 and 17 m off in 2 of 2. To be rewritten with those flights and the fix. See the correction in PR-005.

**Title:** Fixed-wing autoland still skips the base leg after #12176 when the turn point is reached close to the final-approach point

**Build:** nightly v10.0.0-20261223.554 (`9af67f8`, contains #12176), SKYSTARSF722HDPRO. Also seen on 10.0.0-rc2.

**What happens**

With `nav_fw_wp_turn_max_lead_time` at its default (6000), an autoland can still drop `FW_AUTOLAND_WP_FINAL_APPROACH` right after it becomes active. The aircraft then flies straight at the LAND waypoint and touches down beside the runway: 133, 130 and 112 m off the centreline in three landings out of three. GPS was good throughout.

**From the blackbox** (`navTgtPos`, `navPos`), first of the three; in the others FINAL_APPROACH was active for 13 and 20 ms

| Time in FW_LANDING_APPROACH | Active target | Distance to FINAL_APPROACH |
| --- | --- | --- |
| up to 34.168 s | TURN (counted 190.3 m before it, 31.9 m/s) | |
| 34.168 s | FINAL_APPROACH | 128.2 m |
| 34.181 s | LAND | 128.6 m |

**Why, as far as I can tell**

This is not the stale `wpDistance` that #12176 fixed: the new distance is itself too short. At 32 m/s and 35 deg of bank the 90 deg turn at FINAL_APPROACH asks for about 200 m of lead, so `calculateVirtualPositionTarget_FW()` uses the cap, about 191 m. When the landing loiter ends on a heading that brings the aircraft to TURN from the runway side, TURN is counted 190 m early at a place that is only 128 m from FINAL_APPROACH. `wpDistance < turnStartDistance` is true at once, and the base leg is skipped.

The two points are only `MAX(4 x loiter radius, approach length / 2)` apart, 300 m here.

**With a shorter lead**

Same build, mission and wind with `nav_fw_wp_turn_max_lead_time` = 4000 (limit 127 m): three landings out of three were good: FINAL_APPROACH became active 176 to 177 m away, stayed active for 20 to 21 s, and the touchdowns were 0.3, 0.4 and 1.1 m off the centreline. The flights at the two settings were interleaved.

On rc2, without #12176, 4000 did not help: 198 and 203 m off, with FINAL_APPROACH active for 13 ms in the flight whose log I have, at 208 m. That fits the defect #12176 fixed.

**Setup**

HITL with X-Plane 12 over MSP_SIMULATOR, ground speed 32 m/s, wind 5 m/s from 310 deg above 140 m AGL, runway 05/23. `nav_fw_loiter_radius` 5000, `nav_fw_land_approach_length` 60000, `nav_fw_bank_angle` 35, one `fwapproach` with heading 40.

**Limits:** three flights at each setting on the nightly; simulator only; one approach geometry and one wind.

**A possible direction:** limit the lead at FINAL_APPROACH in the landing pattern to a part of the leg that is left when it becomes active, or do not count TURN from so early when that puts the aircraft inside the next turn.
