# Draft for INAV (not posted)

A comment on [#12271](https://github.com/iNavFlight/inav/pull/12271), not a new report: that pull request, merged on 23 Dec 2026, fixes the defect of PR-002. Its author wrote that a HITL test in X-Plane was still to come. Best posted after flying a build that has the fix, with those results added.

---

HITL data from X-Plane 12 for this one, in case it helps. All of it is from 10.0.0-rc2 (`f1cd5c6f`), so **before** this fix; I have not flown the fix yet.

Settings: `nav_fw_bank_angle = 35`, `max_angle_inclination_rll = 550`, `nav_fw_wp_tracking_accuracy = 1`, about 32 m/s.

**1. WP mode entered from a loiter, about 85 deg off WP1.** Eight flights, all peaked at 55.5 to 55.7 deg of bank, 2.8 s after the switch in the seven I timed. The same mission entered 10 deg off WP1 peaked at 35.7 deg. Running the arc law on the logged position, course and speed gives 55 deg as well, and 43 deg without the radial term, which fits your explanation.

**2. A GPS position jump during a waypoint turn gets there too.** This is not in your description, and no mode change is involved. A slow 60 m GPS drift ends in the middle of a turn, so the position jumps back by 60 m. Seven flights peaked at 54.8 to 55.2 deg. From the blackbox of one, with `debug_mode = FW_TURN`:

- The jump lifts the horizontal position uncertainty from 106 to 1421 cm, over `inav_max_eph_epv`, and position and speed are invalid for one GPS update (0.2 s).
- `resetFixedWingPositionController()` then runs and sets `prevLegBearing` to -1.
- `updateFwTurnArc()` takes that as a new leg and `fwArcPlanCornerTurn()` plans a corner with 65 deg to go. The turn-in point is 91 m behind the aircraft (R = 142 m), which puts it 27 m outside the circle.

With 91 m behind, your new check should catch this case as well, and the turn should fly the bounded capture.
