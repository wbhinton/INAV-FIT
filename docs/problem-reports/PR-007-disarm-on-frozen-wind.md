# PR-007: after a landing without GPS, INAV disarms while rolling or not at all

| Field | Value |
| --- | --- |
| Status | Cause confirmed in a blackbox log on 25 Dec 2026 for the early disarm; the missing disarm logged on 30 Dec 2026. Our fix, flown on 28 and 30 Dec 2026: 12 of 12 landings without GPS disarmed after the stop. Waiting for the owner's review; not reported upstream |
| Found | 24 Dec 2026, TC-206 in 5 m/s of headwind |
| Firmware | INAV 10.0.0-rc2 (`f1cd5c6f`), SKYSTARSF722HDPRO, `inav_allow_gps_fix_estimation = ON` |
| Affects | TC-206: fails on the disarm in all eleven landings on rc2 in this wind |

## What happens

GPS is lost for good, INAV flies home on its estimated position and lands. Of eight landings, INAV disarmed in six while the aircraft was still rolling, and in two it never did, although the aircraft stood still (for 5 minutes in `takeoff-20261225-135743`). With GPS the same landing is disarmed 2 to 3 s after the stop. Three more landings on rc2 on 28 Dec: one disarmed at 3.4 m/s, two never.

## Evidence

`takeoff-20261225-175911`, log `2026-12-25-tc206.bbl` (not in git). INAV's own numbers against truth, at the end of the roll:

| Before the disarm | INAV's airspeed | INAV's wind | INAV's ground speed | True ground speed |
| --- | --- | --- | --- | --- |
| 10 s | 9.9 m/s | 5.0 m/s | 5.0 m/s | about 7.6 m/s |
| 1.8 s | 5.9 m/s | 5.0 m/s | 0.93 m/s | about 3.7 m/s |
| 0 s | 5.3 m/s | 5.0 m/s | 0.34 m/s | about 3.1 m/s |

The true ground speed is the true airspeed less the 2.1 m/s of wind at the runway.

## Cause

Read at `f1cd5c6f`:

1. Without GPS, `updateEstimatedGPSFix` (`io/gps.c`) takes airspeed along the nose plus the estimated wind as the ground speed. `wind_estimator.c` stops updating with an estimated fix, so the wind stays as it was at height: 5.0 m/s, against 2.1 m/s at the runway.
2. `isFixedWingLandingDetected` (`navigation_fixedwing.c`) wants less than 1 m/s of ground speed, held for a set time. That is met when the airspeed is within 1 m/s of the frozen wind, not when the aircraft stands still. The log shows the disarm 2.0 s after INAV's speed fell under 1 m/s, as the source asks (1 s plus `nav_auto_disarm_delay`, 1 s by default).
3. Standing still, the airspeed is the 2.1 m/s of surface wind, so INAV's speed is 2.9 m/s, over the limit for good. An aircraft that slows through the window too quickly is therefore never disarmed. Logged on 30 Dec 2026, see below.

`updateEstimatedGPSFix` sets the speed to zero after touchdown, but only in `NAV_STATE_RTH_LANDING` with the throttle at zero, not in the fixed-wing autoland states.

## Who is affected

Any fixed-wing autoland on an estimated position where the wind measured at height differs from the wind at the ground by more than 1 m/s. That is normal in real wind.

## Candidate fix (28 Dec 2026)

[`repro/pr007-fix.patch`](repro/pr007-fix.patch), commit `6d15bb127` on the local branch `fix-estimated-fix-landing`, base `3b49f08`. Private, like the other fixes.

On an estimated fix, with the motor off and a working pitot, `isFixedWingLandingDetected` no longer looks at the ground speed. It asks instead for:

| Condition | Why |
| --- | --- |
| Airspeed under half of `fw_reference_airspeed` (7.5 m/s by default) | Too slow to fly: a quarter of the lift |
| Airspeed steady to 1 m/s | At rest it is the surface wind, which nobody knows, so only a change shows that the aircraft still rolls |
| Held for 5 s plus `nav_auto_disarm_delay`, not 1 s plus | INAV's own longer time for invalid speeds; a slow roll-out changes by more than 1 m/s in it |

Level attitude, low rotation rates and low vertical speed are needed as before. Nothing changes with GPS, without a pitot, or with the motor running.

**Attitude alone would be dangerous.** Leaving the ground speed out and waiting 6 s looks simpler. Replayed over 344 logged flights ([`repro/pr007_replay.py`](repro/pr007_replay.py), [output](repro/pr007-replay-output.txt)), such a rule would have seen a landing in the air in 145 of them. The patch's rule: none in the air, none while rolling, and 6.3 to 6.8 s after the stop in all six landings that INAV never disarmed.

What the replay cannot show: the landings INAV disarmed early, because their logs end there. It also leaves out the motor condition and takes the vertical speed from X-Plane.

Tested on the PC: four new unit tests and INAV's others pass, except the DroneCAN programs that do not compile here. They cover the speed checks, not the detector around them. The firmware builds without warnings.

### Flown on the bench, 28 Dec 2026

Suite `gps-loss-headwind` (a warm-up with GPS, then TC-206 three times) on the patched build and then on rc2, same settings and same wind (5 m/s at height, 2.1 m/s at the runway). Patched build: SHA-256 of the hex `5ed5faa0658873185ec68072ccf10ec6dc699bde1830fdce9b2edfff6ddaae92`, `configs/applied/2026-12-28-skystarsf722hdpro-2.txt`.

| Firmware | Run | TC-206 | INAV's disarm |
| --- | --- | --- | --- |
| Patch | `takeoff-20261228-064653` | PASS | 6.7 s after the stop |
| Patch | `takeoff-20261228-065203` | PASS | 4.4 s after the stop |
| Patch | `takeoff-20261228-065707` | PASS | 6.7 s after the stop |
| rc2 | `takeoff-20261228-074532` | FAIL | never |
| rc2 | `takeoff-20261228-075007` | FAIL | still rolling at 3.4 m/s |
| rc2 | `takeoff-20261228-080010` | FAIL | never |

- **The second patched landing shows the margin.** The aircraft crept to its stop, and the 6 s count began while it still rolled at about 1 m/s. An aircraft that rolls on at a steady walking pace would be disarmed while moving.
- **With GPS nothing changed at the landing:** TC-101 three times and TC-001 three times (suite `landing-fix`), all six disarmed 2.8 to 2.9 s after the stop.
- TC-001 failed one of its three on cross-track, but the unpatched base does the same (1 of 3 fails, 13.0 to 15.8 m against 13.9 to 15.9 m), so it is not the patch: see the progress log of 28 Dec.
- "Before" is rc2, not the unpatched base `3b49f08`: that build was flashed but not flown. The detector is the same in both apart from how a pitot is judged valid.
- One airframe, one runway, one wind. Results on a patched build do not count for TC-206 (D-056).

Known limits:

- **No pitot, or `VIRTUAL`:** unchanged, so the aircraft may still not be disarmed. Without airspeed there is nothing safe to go by.
- **Surface wind over half the reference airspeed, or gusts over 1 m/s:** the disarm comes late or not at all.
- **A pitot that is stuck at a low value** passes the airspeed checks, because INAV checks a pitot only against real GPS. The motor-off, vertical speed and attitude conditions remain.

## Flight plan, written 30 Dec 2026

The change as one commit on today's INAV `91b42bb`: `88216a196`, local branch `fix-landing-detect-estimated-fix`. The firmware to fly names itself `858d5af9`: the same source, built before the commit message was tidied. No conflict with #12415 or #12416. SKYSTARSF722HDPRO and NEXUSX build without warnings; 565 unit tests pass (five DroneCAN programs do not compile here). Not flown on this base yet.

X-Plane 12, as for the flights above: X-Plane 11 has less wind at the runway and froze after touchdown in 5 of 8 landings with wind.

| Step | Firmware | Suite | Question | Time |
| --- | --- | --- | --- | --- |
| 1 | Fix | `gps-loss-headwind-10` | Does it disarm with about 4 m/s at the runway, nearer the 7.5 m/s limit? | 25 min |
| 2 | Fix | `gps-loss-headwind` | Does the result of 28 Dec hold on the new base? | 22 min |
| 3 | Fix | `landing-fix-calm` | No harm in calm air? | 15 min |
| 4 | Fix | `landing-fix` | Nothing changed with GPS? | 25 min |
| 5 | Unpatched `91b42bb` | `gps-loss-headwind-10` | "Before" on the same base | up to 40 min |
| 6 | Unpatched `91b42bb` | Warm-up, then one TC-206 at 5 m/s, variant `blackbox-log` | A log of a landing that is never disarmed | 15 min |

The FC is restarted before step 3, so that INAV's wind estimate starts at zero. If step 1 fails, the rest waits.

### Flown, 30 Dec 2026

All six steps, in one session. Fix: `configs/applied/2026-12-30-skystarsf722hdpro.txt`; unpatched: `-2.txt`, and `-3.txt` for step 6. Both firmwares were read back identical.

| Step | Suite run | Wind at height / runway | Disarmed after the stop | TC-206 |
| --- | --- | --- | --- | --- |
| 1, fix | `gps-loss-headwind-10-20261230-143024` | 10 / 4.0 to 4.6 m/s | 3 of 3, 6.7 to 7.1 s | 0 of 3, see below |
| 2, fix | `gps-loss-headwind-20261230-145044` | 5 / 2.1 m/s | 3 of 3, 6.5 to 7.0 s | 3 of 3 |
| 3, fix | `landing-fix-calm-20261230-151157` | calm | 3 of 3, 4.6 to 7.4 s | 3 of 3 |
| 4, fix, with GPS | `landing-fix-20261230-152633` | calm | 6 of 6, 1.3 to 3.0 s | TC-101 and TC-001 3 of 3 each |
| 5, unpatched | `gps-loss-headwind-10-20261230-160050` | 10 m/s | **0 of 3, never** | 0 of 3 |
| 6, unpatched, logged | `takeoff-20261230-165125` | 5 / 2.1 m/s | **never**, 296 s after the stop | not graded |

- **The missing disarm is now logged** (`2026-12-30-pr007-unpatched-headwind5.bbl`, not in git). INAV's wind stayed at 4.6 m/s. Its ground speed fell under 1 m/s about 3.5 s before the stop, was 0.4 m/s at a true 3.3 m/s, and rose again after just under 2 s. Standing, it read 2.4 to 2.6 m/s until the harness disarmed. Rotation, vertical speed and attitude were still all that time: the ground speed alone held the disarm back. That is what the numbers above predicted.
- **At 10 m/s TC-206 fails on the hold, with and without the fix:** 322 to 338 m from the safehome with it, 322 to 331 m without, limit 300 m (a guess, made for lighter wind). At 5 m/s it is 206 to 230 m. The fix acts only with the motor off. The limit was not changed.
- **The 1.3 s with GPS is INAV's own rule:** that aircraft crept to its stop at under 1 m/s.
- **The 4.6 s in calm air** is the margin seen on 28 Dec again: the wait began about 1.4 s before the stop.
- Over all flights in 5 m/s of headwind in X-Plane 12: without the fix 12 landings, 7 disarmed while rolling and 5 never; with it 6 of 6 right.

## Next steps

1. Owner reviews the patch with [PR-007-walkthrough.md](PR-007-walkthrough.md) and the text in [PR-007-inav-pr-draft.md](PR-007-inav-pr-draft.md). Nothing goes to INAV without it (STK-011, D-055).
2. Searched INAV again on 30 Dec 2026: no existing report found. Nearest are still #11644 and #12054, about detecting flight without GPS.
