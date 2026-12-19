# PR-003: after a GPS loss INAV gives up the mission and loiters above home without landing

| Field | Value |
| --- | --- |
| Status | Open; INAV behaviour, explained from the source. The harness works around the missing landing |
| Found | 18 Dec 2026, first TC-201 flight (`takeoff-20261218-165542`) |
| Firmware | INAV 10.0.0 `f1cd5c6f`, baseline plus `autoland-ge99` (`configs/applied/2026-12-17-skystarsf722hdpro-7.txt`) |
| Host | Windows 11, harness at `2ddd871` |
| Affects | TC-201 and TC-204 (until D-039 the mission had to resume within 15 s), the landing after them |

## What happens

GPS fix lost for 30 s in NAV WP at 200 m, RC link up, NAV WP switch held on:

| Time after T0 | INAV |
| --- | --- |
| 40.0 s | Fix lost. NAV WP flies on |
| 54.2 s | NAV WP drops out, throttle 0; emergency landing reported at 54.5 s |
| 70.0 s | Fix back, 87 m lower |
| 70.5 s | RTH, not the mission, although only the NAV WP switch is on |
| 108 s | Loiter above home at 111 m. It stays there for the remaining 454 s, 262 s of them with the NAV RTH switch on |

`grade-fault`, with the envelope of that day: bank 34.8 deg and 106.9 m minimum height pass; altitude change (86.9 m, limit 20) and mission flying again (never, limit 15 s) fail.

Six more flights did the same (`takeoff-20261218-172825`, `-173105`, `-173348`, `-180527`, `-180951`, `-181413`): 84 to 88 m lost, RTH in place of the mission, loiter above home. Two of them had no GPS data at all (`gps-timeout`) instead of no fix.

## Cause

Read in `navigation/navigation.c`, branch `maintenance-10.x` (not compared with the 10.0.0 tag):

1. `selectNavEventFromBoxModeInput`: once a mission was active and NAV WP mode has dropped out, it cannot start again until the NAV WP switch is turned off. Until then the switch means RTH.
2. `navigationRTHAllowsLanding`: in that RTH the landing permission comes from the last waypoint's `p1`, not from `nav_rth_allow_landing`. Ours is 0, so the RTH ends in `NAV_STATE_RTH_LOITER_ABOVE_HOME`.
3. That state has no transition for `SWITCH_TO_RTH`. Turning NAV RTH on does not start a landing. Nor, from the same table, would a failsafe RTH: the seven runs after this one started with the FC still in that loiter, in failsafe, and it did not land in any of them (about 50 s each).

## Workaround

When the landing step starts in that loiter, the harness selects NAV POSHOLD for 1 s and then NAV RTH, as a pilot would have to. In the three flights that went on to the end, INAV then landed and disarmed. The mission program ends after 10 s of that loiter instead of at its 300 s timeout. TC-201 and TC-204 now expect the return home instead of the mission (owner's decision, D-039). TC-201 still fails, on the height lost only.

## Next steps

1. Set `p1` = 1 on the last waypoint and see whether the fallback RTH then lands.
2. Compare with the 10.0.0 tag, then consider reporting points 2 and 3 upstream (STK-011).
