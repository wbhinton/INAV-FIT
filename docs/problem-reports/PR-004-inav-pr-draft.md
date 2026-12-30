# Draft for INAV (not posted)

A pull request into `maintenance-10.x`, as INAV's `Development.md` asks for fixes that break nothing. On hold for the owner's review (D-055). The change is [`repro/pr004-fix.patch`](repro/pr004-fix.patch).

The last line says the owner has reviewed the change: only true, and only to be posted, once that has happened.

**Title:** MSP: mission upload no longer clears other autoland approaches

---

## Problem

Every waypoint received with `MSP_SET_WP` clears a fixed-wing autoland approach, picked by a counter that only waypoint 0 resets. Missions start at waypoint 1, so for a tool that never sends waypoint 0 the counter runs on from one upload to the next:

- The first upload already clears two approaches: slot 8 (its own) and slot 9 (mission 2's).
- Each further upload clears one more slot.
- The ninth mission since boot reaches index 17, in nine uploads or in one upload of nine missions. `resetFwAutolandApproach()` treats that as "clear all", so the safehomes' approaches are lost as well.

An RTH then circles down over the safehome instead of flying the configured approach. That is how I noticed it, in a simulator.

INAV Configurator hides this, because it sends all 17 approaches again after each mission upload. It affects tools that send only the waypoints. I have not checked other ground stations.

## Change

- Waypoint 1 starts the count again.
- The approach is chosen before the count goes up, so the last waypoint of a mission clears its own slot, not the next one.
- Waypoints 0 and 255, and missions beyond the ninth, clear nothing.

The choice is now a small function in `navigation_waypoint_logic.h`, so that it can be unit-tested. Uploads of several missions still use one slot per mission.

Not covered: after a finished upload the count already points at the next mission. A tool that then sends a single waypoint again, without starting at waypoint 1, can still clear that mission's slot, as it can today. It can no longer clear all of them. This is from reading the code, not tested.

## Testing

SKYSTARSF722HDPRO, a two-waypoint mission uploaded ten times after a reboot, all 17 slots filled beforehand:

| Uploads since boot | Slots cleared, 10.0.0-rc2 | Slots cleared, this branch |
| --- | --- | --- |
| 1 | 8, 9 | 8 |
| 2 | 8 to 10 | 8 |
| 8 | 8 to 16 | 8 |
| 9 | 0 to 16 | 8 |

Several missions in one upload:

| Upload | Slots cleared, 10.0.0-rc2 | Slots cleared, this branch |
| --- | --- | --- |
| 3 missions | 8 to 11 | 8 to 10 |
| 9 missions | 0 to 16 | 8 to 16 |

- The script needs only Python, pyserial and an FC on USB, and saves nothing: [`pr004_approach_wipe.py`](https://github.com/wbhinton/INAV-FIT/blob/18f5f9a5d91e8fa1068f54a155819b64a2b0db99/docs/problem-reports/repro/pr004_approach_wipe.py)
- Three new unit tests. They fail with the old logic.
- The other unit tests pass, except five DroneCAN test programs that do not compile with my MinGW setup.
- One HITL flight in X-Plane 12: a five-waypoint mission, then RTH and autoland on the configured approach.

Not tested: a real aircraft and other boards. The "before" column is from rc2; the lines in question are the same in `maintenance-10.x` at `3b49f08`, which the patched build is based on, and at `2f0d231` (29 Dec 2026), where the patch still applies.

Found and fixed with the help of an AI assistant (Claude Code); I have reviewed the change.
