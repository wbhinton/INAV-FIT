# Pull request for INAV: withdrawn, never posted

**31 Dec 2026: withdrawn by the owner.** Someone else opened [#12428](https://github.com/iNavFlight/inav/pull/12428) for the same bug, and it passes our flights. The comment for it is in [PR-008](PR-008-gps-failsafe-freezes-fc.md#comment-for-12428).

For [PR-008](PR-008-gps-failsafe-freezes-fc.md). Nothing goes to INAV or to the owner's fork before the owner has reviewed it ([walkthrough](PR-008-walkthrough.md)). One commit, `20310d27a`, on `maintenance-10.x` at `2ab7f3ec6`.

**Title:** Failsafe: don't start the GPS estimation RTH while the sticks move

---

Fixes #12410.

## Problem

With `inav_allow_gps_fix_estimation = ON`, GPS lost during a waypoint mission and the RC link healthy, the flight controller freezes in flight if the sticks are off centre when `failsafe_gps_fix_estimation_delay` runs out.

`failsafeUpdateState()` starts the RTH in `FAILSAFE_IDLE`, aborts it in `FAILSAFE_RETURN_TO_HOME` because the pilot is moving the sticks, goes back to `FAILSAFE_IDLE`, and starts it again. All of that is one call, and it never returns. #12410 has the full analysis; thanks to @XinyiLiu577086410 for it.

## Change

`checkGPSFixFailsafe()` doesn't start the RTH while the pilot is in control: RC link good and sticks moving, the same condition that would abort it. The delay keeps counting, so the RTH starts as soon as the sticks are released.

RC loss, the failsafe switch and the case with centred sticks behave as before.

**One case to check:** with `failsafe_stick_threshold = 0` the sticks always count as moving. From the code, that freezes today even with centred sticks. With this change it doesn't, but the RTH on GPS loss doesn't start either while the RC link is good. If it should, `FAILSAFE_RETURN_TO_HOME` would have to know why the RTH was started. I left that out to keep the fix small.

I also left out the suggestion in #12410 to check for RC loss before GPS loss, because it changes which procedure runs.

## Testing

SKYSTARSF722HDPRO, fixed wing, HITL with X-Plane 12 over `MSP_SIMULATOR`, RC over CRSF. GPS fix and satellites to 0 for 30 s during a mission:

| Build | Roll stick | Flights | Result |
| --- | --- | --- | --- |
| 10.0.0-rc2 | held 150 us off centre from 5 s after the loss | 3 | FC stops 7.0 to 7.1 s after the loss, armed |
| this branch | the same, released at 15 s | 3 | keeps running; RTH at 15.0 to 15.2 s |
| this branch | centred | 1 | RTH at 7.3 s |
| this branch | moved from 12 to 15 s, during the RTH | 1 | failsafe ends at once, starts again 7 s later |

- Six new unit tests link the real `failsafe.c`. Three of them fail without the change.
- The other unit tests pass, except the CAN and DroneCAN programs, which do not compile with my MinGW setup.
- SKYSTARSF722HDPRO and NEXUSX build without warnings.

**Limits:** simulated sensors, one board, one airframe. The "before" flights are on rc2; I did not fly the unpatched branch, but the loop is the same in both. The zero threshold is covered by a unit test only.

Test rig and all runs: https://github.com/wbhinton/INAV-FIT/blob/main/docs/problem-reports/PR-008-gps-failsafe-freezes-fc.md

Found by the reporter of #12410; fixed with the help of an AI assistant (Claude Code). I have reviewed the change.
