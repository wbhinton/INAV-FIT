# Draft for INAV (not posted)

**Do not open this pull request.** Owner's instruction, 26 Dec 2026: no pull request to the official INAV repository. This text is kept as a record of the fix.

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
- A waypoint sent again, for example after a lost reply, is not counted twice. `setWaypoint()` ignores it too.

The choice is now a small function in `navigation_waypoint_logic.h`, so that it can be unit-tested. Uploads of several missions still use one slot per mission.

## Testing

On two boards, SKYSTARSF722HDPRO and NEXUSX (RadioMaster Nexus-XR), with the same results. A two-waypoint mission uploaded ten times after a reboot, all 17 slots filled beforehand:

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

- NEXUSX, all seven rounds of the script on both builds: 40 of 40 uploads clear the wrong slots on 10.0.0-rc2, 0 of 40 on this branch. SKYSTARSF722HDPRO on this branch: also 0 of 40.
- The script needs only Python, pyserial and an FC on USB, and saves nothing: [`pr004_approach_wipe.py`](https://github.com/wbhinton/INAV-FIT/blob/955b2d4/docs/problem-reports/repro/pr004_approach_wipe.py)
- Four new unit tests. Three fail with the old logic, the fourth without the check for repeated waypoints.
- The other unit tests pass, except five DroneCAN test programs that do not compile with my MinGW setup.
- One HITL flight in X-Plane 12: a five-waypoint mission, then RTH and autoland on the configured approach.

Not tested: a real aircraft, and processors other than the STM32F722 that both boards use. The HITL flight was on SKYSTARSF722HDPRO only, and is from before the check for repeated waypoints was added; the bench results are with it. The "before" column is from rc2; the lines in question are the same in `maintenance-10.x` at `3b49f08`, which the patched build is based on, and the patch still applies at `91b42bb` (30 Dec 2026).

Found and fixed with the help of an AI assistant (Claude Code); I have reviewed the change.
