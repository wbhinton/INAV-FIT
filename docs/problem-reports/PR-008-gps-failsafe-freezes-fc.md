# PR-008: GPS lost in a mission while the sticks move freezes the flight controller

| Field | Value |
| --- | --- |
| Status | Found by someone else: [INAV #12410](https://github.com/iNavFlight/inav/issues/12410). Confirmed here on a real FC, 3 of 3 freezes on rc2. Our fix flown on 30 Dec 2026: 3 of 3 flights without a freeze. Someone else opened a fix at INAV on 31 Dec, [#12428](https://github.com/iNavFlight/inav/pull/12428); it passes the same five flights (below). **Closed on our side, 31 Dec 2026 (owner): our fix will not be posted.** The defect stays open at INAV until [#12428](https://github.com/iNavFlight/inav/pull/12428) is merged |
| Firmware | Defect: INAV 10.0.0-rc2 (`f1cd5c6f`). Fix: one commit on `maintenance-10.x` at `2ab7f3ec6` |
| Needs | `inav_allow_gps_fix_estimation = ON` (off by default), a waypoint mission, a healthy RC link |
| Tests | TC-207, against TC-201 |

The freeze itself, its evidence and its limits are in [inav-issues/12410.md](../inav-issues/12410.md). This page is about the fix.

## Cause

`failsafeUpdateState()` in `flight/failsafe.c` repeats its state machine until nothing changes any more. It reads the RC link and the sticks once, before the loop.

1. IDLE: the GPS estimation has lasted 7 s, so the failsafe RTH starts.
2. RETURN_TO_HOME: the RC link is good and the sticks move, so the pilot gets control back and the RTH is aborted.
3. RX_LOSS_RECOVERED: back to IDLE. The 7 s are still over, so it starts again.

The function never returns, and INAV runs one task at a time, so everything stops.

## Fix

[`repro/pr008-fix.patch`](repro/pr008-fix.patch): `checkGPSFixFailsafe()` no longer starts the RTH while the pilot is in control, by the same test that would abort it. The 7 s timer keeps running, so the RTH starts once the sticks are released. This is the first of the reporter's three suggestions.

Left out:

- **Restarting the timer when the pilot takes over** (their second). Not needed: after an RTH has run, INAV's own check already restarts it. Logged below: 7.0 s from the abort to the next RTH.
- **Checking for RC loss before GPS loss** (their third). It changes which failsafe runs and has nothing to do with the freeze.

**With `failsafe_stick_threshold = 0`** INAV counts the sticks as always moving. From the source, rc2 then freezes even with centred sticks. With the fix it does not, but the RTH after a GPS loss does not start either while the RC link is good. The default is 50.

## Evidence

Build `83bd6a492` (the same source tree as the final commit `20310d27a`, which only has a longer message), settings `configs/applied/2026-12-30-skystarsf722hdpro-15.txt`, harness commit `8f62ee7`, suite `inav-12410-fix-20261230-204430`, calm air. Times are from the GPS loss, which lasts 30 s.

| Run | Sticks | Failsafe RTH starts | Frames unanswered | Outcome |
| --- | --- | --- | --- | --- |
| `takeoff-20261230-204652` | roll +150 us from 5 to 15 s | 15.1 s | 0 of 6602 | PASS |
| `takeoff-20261230-204912` | the same | 15.0 s | 0 of 6522 | PASS |
| `takeoff-20261230-205133` | the same | 15.2 s | 0 of 6521 | PASS |
| `takeoff-20261230-205337` | centred | 7.3 s | 0 of 5721 | PASS |
| `takeoff-20261230-205545` | roll +150 us from 12 to 15 s, after the RTH has started | 7.2 s, ended at 12.0 s by the stick, again at 19.0 s | 0 of 5902 | PASS |

In the last flight the failsafe let go at 12.0 s, but INAV stayed in an ordinary RTH: the NAV WP switch is still on, and INAV does not resume an interrupted mission.

These runs are on a patched build, so they do not count for TC-207 (D-056).

**Unit tests:** six new ones in `flight_failsafe_gps_estimation_unittest.cc`. Without the fix three fail, with it all pass. 590 tests pass in all; the CAN and DroneCAN test programs do not compile on this PC. SKYSTARSF722HDPRO and NEXUSX build without warnings.

## The fix open at INAV: #12428

[#12428](https://github.com/iNavFlight/inav/pull/12428), by the INAV contributor XinyiLiu577086410, a draft on 31 Dec 2026. It has the same condition as ours, no RTH while the pilot moves the sticks, and adds the two things we left out: the 7 s timer restarts after a pilot takeover, and a lost RC link or the FAILSAFE switch goes before the GPS check. It has seven unit tests, which pass here. With `failsafe_stick_threshold = 0` it behaves like ours: no freeze, and no RTH on GPS loss while the RC link is good (from its source and one of its unit tests).

Flown on 31 Dec 2026: build `22a95569c`, the head of the pull request, on INAV `21ef277`; settings `configs/applied/2026-12-31-skystarsf722hdpro-10.txt`; harness commit `b4d4f02`; suite `inav-12410-pr12428-20261231-074800`; calm air. The same five flights as above.

| Run | Sticks | Failsafe RTH starts | Frames unanswered | Outcome |
| --- | --- | --- | --- | --- |
| `takeoff-20261231-075021` | roll +150 us from 5 to 15 s | 15.1 s | 0 of 6602 | PASS |
| `takeoff-20261231-075242` | the same | 15.1 s | 0 of 6522 | PASS |
| `takeoff-20261231-075502` | the same | 15.1 s | 0 of 6521 | PASS |
| `takeoff-20261231-075707` | centred | 7.3 s | 0 of 5720 | PASS |
| `takeoff-20261231-075915` | roll +150 us from 12 to 15 s, after the RTH has started | 7.3 s, ended at 12.1 s by the stick, again at 19.1 s | 0 of 5922 | PASS |

Not flown: its new order of RC loss before GPS loss. These runs do not count for TC-207 either (D-056).

### Comment for #12428

Status: [posted by the owner on 31 Dec 2026](https://github.com/iNavFlight/inav/pull/12428#issuecomment-8255853985).

> I flew this on real hardware: SKYSTARSF722HDPRO (STM32F722), your commit `22a95569c`, fixed wing, simulated sensors over `MSP_SIMULATOR` from X-Plane 12, RC over CRSF. **No freeze in five flights**, and the FC answered every simulator frame.
>
> The same waypoint mission each time, `inav_allow_gps_fix_estimation = ON`, GPS lost for 30 s, RC link healthy, `failsafe_stick_threshold` at its default of 50:
>
> | Sticks | Flights | Result |
> |---|---|---|
> | Roll held 150 us off centre from 5 to 15 s into the loss | 3 | Keeps running, failsafe RTH starts at 15.1 s, when the stick is released |
> | Centred | 1 | Failsafe RTH at 7.3 s |
> | Roll moved at 12 s, after the RTH has started | 1 | Failsafe ends at once, starts again at 19.1 s, 7 s later |
>
> On stock 10.0.0-rc2 the first case froze the same board 3 times out of 3 (my comment in #12410).
>
> In the last flight INAV stayed in an ordinary RTH after the takeover, because the NAV WP switch was still on.
>
> Your unit tests pass here too, 7 of 7. Not flown: RC loss or the FAILSAFE switch during the GPS loss, `failsafe_stick_threshold = 0`, and your base commit without the change.

## Limits

- Simulated sensors, one board, one airframe, calm air, one stick deflection.
- The three freezes were on rc2 and the fix was flown on `2ab7f3ec6`. The unpatched `2ab7f3ec6` was not flown; the loop in `failsafe.c` is the same in both.
- `failsafe_stick_threshold = 0` is covered by a unit test only.
- Whether the last flight's pilot takeover works on rc2 was not flown.
