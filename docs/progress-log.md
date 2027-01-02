# Progress log

Newest first. One entry per working session: what was done, what was learned, what comes next. Decisions themselves go in [decisions.md](decisions.md), defects in [problem-reports/](problem-reports/).

## 2027-01-01: first fix merged at INAV

- **[#12415](https://github.com/iNavFlight/inav/pull/12415), our fix for PR-004, was merged on 1 Jan 2027** into `maintenance-10.x`. That meets VAL-2 ([validation.md](validation.md)).
- **[#12416](https://github.com/iNavFlight/inav/pull/12416) flown on the day's INAV, with and without the change:** the base leg was lost in 5 of 5 landings without it and kept in 5 of 5 with it ([PR-005](problem-reports/PR-005-landing-skips-final-approach.md)). New suites `pr005-west` and `pr005-northwest`.
- The merge of #12415 gave #12416 a conflict: both add code at the end of `navigation_waypoint_logic.h` and of its unit test. Resolved by merging `maintenance-10.x` into the branch (`88d46b353`), not by a force push.
- **[Setup guide for Claude Code](getting-started-with-claude-code.md)** rewritten for people who build their own rig. The Surfwing's source is recorded: [RomanLut/INAV-X-Plane-HITL](https://github.com/RomanLut/INAV-X-Plane-HITL), same files as installed here.
- The README says why the project exists.
- Comments posted by the owner: [#12391](https://github.com/iNavFlight/inav/pull/12391#issuecomment-8281442382) and [#12394](https://github.com/iNavFlight/inav/pull/12394#issuecomment-8281468001). #12416 has its new description and the merge commit.
- [#12432](https://github.com/iNavFlight/inav/pull/12432): @MartinovEm confirmed the bug and the fix in SITL, and found that without #12391 it makes the dive above a ceiling start at once instead of after 30 s.
- **New fault: a stuck barometer** (`baro-freeze`, F-BAR-01, TC-304, D-067), written but not flown. It came from a Discord talk with @error414, who tests INAV's I2C drivers on a simulator and found that INAV calls a sensor on a stuck line healthy ([#12328](https://github.com/iNavFlight/inav/pull/12328)). A model of INAV's height estimator gives 6.5 m of error at the default setting and about 100 m with `inav_default_alt_sensor = BARO`.
- **`pixi run blackbox check`** (D-068), from a look through the INAV maintainer's [inav-claude](https://github.com/sensei-hacker/inav-claude): 24 of our 77 saved logs hold a flight that stops before INAV's end mark, always the last one in a full flash. No log named in a problem report or an issue page is among them.
- **`pixi run sitl-check`** (D-069): a reproduction script on two SITL builds, without and with a fix. PR-004 shows in all eight rounds on INAV's nightly 594 and in none on 596, the merge of our #12415 ([output](problem-reports/repro/pr004-output-sitl.txt)).
- **`pixi run inav-watch`** (D-070) lists new INAV issues the rig could test. First run, 30 days back: 14 listed, 6 read. One is worth a suite: [#12262](https://github.com/iNavFlight/inav/issues/12262), where INAV 9.1.1 often refuses to arm at ELRS 333 Hz and always at 100 Hz. The ESP32-S3 models both rates.
- **Suite `inav-12262` (TC-118) flown: [not reproduced](inav-issues/12262.md)**, 75 of 75 arming attempts at the first try at ELRS 150, 333F and 100F.
- **Review of [#12416](https://github.com/iNavFlight/inav/pull/12416#pullrequestreview-6586137027) by b14ckyy:** limit 90 deg instead of 60, a flight with tracking off. Both done: the base leg is flown in 7 of 7 landings that needed it, and without the change lost in 2 of 2 with tracking off ([PR-005](problem-reports/PR-005-landing-skips-final-approach.md)). Pushed, and [answered](https://github.com/iNavFlight/inav/pull/12416#issuecomment-8295085311) by the owner.
- **[#12447](https://github.com/iNavFlight/inav/pull/12447) tested at its author's request (new TC-119, suite `inav-12447`):** ending a geofence's position hold sets INAV's target to 0 m in 4 of 4 flights, and with the change in none of 4 ([page](inav-issues/12447.md)). The first eight flights passed on both builds because the hold lay outside the fence, where INAV's return to the zone hides the defect; the test now refuses that. First flights on `next-10.1`, which fits the board with geozones.
- **`pixi run pr-check`** (D-071) looks for existing work before we write a fix for INAV.

Next: fly `baro-freeze` on both settings; reactions to #12416 and #12433, then PR-007.

## 2026-12-31: INAV's fix for the freeze and our #12416, flown

- **[#12428](https://github.com/iNavFlight/inav/pull/12428), someone else's fix for #12410: 5 of 5 flights without a freeze** on its own build, the same behaviour as our PR-008. PR-008 is closed (owner): our fix will not be posted, the result is there instead ([comment](problem-reports/PR-008-gps-failsafe-freezes-fc.md#comment-for-12428)).
- **[#12416](https://github.com/iNavFlight/inav/pull/12416) on rc2: 4 of 4 radio-loss landings fly the base leg and touch down at 122 to 127 m**, against 266 to 272 m in all eight of the night. They are still 11 to 12 m beside the centreline. [PR-005](problem-reports/PR-005-landing-skips-final-approach.md), [#11751](inav-issues/11751.md).
- **PR-009 repeated on the idle bench:** 55 to 492 telemetry frames per second at 07:43, 71.6 min after the restart.
- **Eight guessed limits replaced (D-065)**, after comparing them with every saved flight: no stock rc2 verdict changes. A 40 deg bank limit is used for TC-001 only; TC-101 and the GPS fault tests keep 45. [Spike](spikes/2026-12-31-nominal-scatter.md#regraded-against-every-saved-flight).
- Comments posted by the owner: [#12428](https://github.com/iNavFlight/inav/pull/12428#issuecomment-8255853985), [#12341](https://github.com/iNavFlight/inav/issues/12341#issuecomment-8255797876), [#11751](https://github.com/iNavFlight/inav/issues/11751#issuecomment-8255721412), [#11117](https://github.com/iNavFlight/inav/issues/11117#issuecomment-8256221097), [#12317](https://github.com/iNavFlight/inav/pull/12317#issuecomment-8256390348), [#12329](https://github.com/iNavFlight/inav/pull/12329#issuecomment-8256337638), [#12289](https://github.com/iNavFlight/inav/pull/12289#issuecomment-8256527512).
- Also posted: the second comment on [#12317](https://github.com/iNavFlight/inav/pull/12317#issuecomment-8262558679) (its build works) and the one on [#12427](https://github.com/iNavFlight/inav/issues/12427#issuecomment-8262609079).
- **PR-009 reviewed by the owner.** Branch `fix-crsf-telemetry-rate-after-71-min` (`3d8223a49`, on `21ef277`) pushed to their INAV fork, and the owner opened [#12433](https://github.com/iNavFlight/inav/pull/12433).
- **[#12432](inav-issues/12432.md) (geofence ignored in NAV ALTHOLD): confirmed, and its fix works.** Stock INAV has no geozones on this board, but they fit once a few unused protocols are left out (D-066). New flight TC-115: through the fence 4 of 4 times on rc2, back 4 of 4 times with the change.
- **[#12394](inav-issues/12394.md) (a geofence action blocks the mode switches): confirmed in NAV ALTHOLD, and the fix works.** New flight TC-116: outside the fence with ANGLE on, rc2 ignored NAV RTH and NAV ALTHOLD off for 20 s, 4 of 4 times; with #12394 and #12391 it obeyed within 0.5 s, 4 of 4. Missions not flown.
- **[#12391](inav-issues/12391.md) (above a geofence's ceiling INAV aims for 0 m): confirmed, and the fix works.** New flight TC-117: 3.5 m above the ceiling with ANGLE on, the FC's log shows a target of 0.0 m and the aircraft dived, 4 of 4 times; with the change the target was 215 m, 4 of 4. The first six runs were INVALID (the program climbed in NAV ALTHOLD, which INAV stops 10 m under the ceiling; it now climbs in ACRO). X-Plane froze once, after 27 hours of running: restart it before long sessions.
- **New issue [#12427](inav-issues/12427.md) (AUTOTUNE's `& 25`): confirmed**, first in the logs of 30 Dec: updates come in bursts of four. Flown with `% 25`: one every 500 ms, and tuning takes 2 to 4 times as long.
- **#12317's build fixes the endless calibration**, 3 of 3 starts, against 0 of 3 on rc2 ([page](inav-issues/12317.md)).
- **Offset from the centreline:** most of it comes from the glide, 3 m from the ground roll. At 30 deg instead of 60, with #12416, touchdown is 7 m off instead of 11 to 12: better, still over the limit ([autoland.md](autoland.md), E9). Mirrored (E10), touchdown is 0.2 to 1.3 m off: about 4 m come from INAV's turn onto final and change sides with it; the glide and the ground roll each add 3 to 4 m to the right, whatever the pattern, so that part is the aircraft model.
- The FC was back on its own rc2 and settings after these flights, from a full copy of its flash; only gyro calibration values differ.

Next: reactions to #12415, #12416 and #12433, then PR-007.

Surfwing's pull to the right ([autoland.md](autoland.md), E10): flown with body part 58 straightened (no change) and with the propeller reversed (stronger pull). The propeller hides part of it; the source is still unknown and not being pursued.

## 2026-12-31: a night of 167 flights

Unattended from 21:36 to 06:31 on stock rc2, with settings changed per group: **137 PASS, 27 FAIL, 3 INVALID**. One stop of two minutes at 00:26, when a health check of ours got no reply from the ESP32-S3; cause below.

- **Failures, all known:** TC-113 4 of 4 (INAV #12329, fixed after rc2), TC-203 3 of 3 (bank 55 deg, PR-002), TC-206 3 of 3 (no disarm, PR-007), TC-401 1 of 1 valid (13 deg), TC-003 16 of 16 (6.0 to 10.7 m off the centreline, limit 5).
- **Invalid:** TC-401 once and TC-402 twice, bank over 30 deg after liftoff, all right after the gyro drift flight. Probably the FC still carried an error from it: not checked. The suite `imu` needs a restart of the FC after TC-401. TC-402 has no result from this night.
- **The whole fault catalogue passes otherwise on the current baseline:** 61 of 61 radio tests (TC-102 to TC-106, TC-109 to TC-112), TC-004, TC-107, TC-108, TC-204, TC-205, TC-302, TC-303 on both pitot setups, TC-501, TC-601.
- **INAV issues:** [#10275](inav-issues/10275.md) (15 jumps) and [#10588](inav-issues/10588.md) not reproduced; #11117 not reproduced in five flights now; #12329 real in five of five on rc2.
- **#11751 explained, for our setup:** the final's target line starts at the aircraft's real height, and in the long landings INAV skips the base leg (PR-005, #12416). The landings fall into two exact groups. [Page](inav-issues/11751.md).
- **New: [PR-009](problem-reports/PR-009-crsf-telemetry-floods.md)**, CRSF telemetry at 500 frames per second from 71.6 min after power-up.
- **Measured scatter of 48 nominal flights, with proposed limits:** [spike](spikes/2026-12-31-nominal-scatter.md). Waiting for the owner; no limit has changed.
- The FC is on its plain test setup; only gyro calibration values differ from the evening's copy.

## 2026-12-30: PR-004 confirmed on a second board

- **RadioMaster Nexus-XR (NEXUSX): 40 of 40 uploads wrong on rc2, 0 of 40 with the fix**, in the same pattern as on the Skystars. Table in [PR-004](problem-reports/PR-004-mission-uploads-wipe-autoland.md); the pull request draft now names both boards.
- The board is back on its own rc2 and settings: the whole flash was copied before and compared after. The first restore was cut off by a time limit of ours and repeated; allow several minutes for a full 512 KB write.
- `interfaces-and-validation` merged into `main`; its D-057 to D-059 are now D-061 to D-063.
- **New in INAV, [#12410](https://github.com/iNavFlight/inav/issues/12410) (29 Dec), not tested here:** with GPS fix estimation on, a mission running, GPS lost for 7 s and the sticks moving, the failsafe code can loop for good and freeze the FC. rc2 has the same code, and our test setup has the estimation on. Scripted runs keep the sticks centred; do not fly that case by hand.

- **PR-004 reviewed by the owner.** Branch `fix-mission-upload-autoland-approach` pushed to the fork, on INAV `91b42bb`; builds and unit tests pass there. The owner opened the pull request: [#12415](https://github.com/iNavFlight/inav/pull/12415).

- **Ground stations read for PR-004:** mwp and impload are affected, Configurator hides it, MAVLink is not affected. mwp's "Save Mission to EEPROM" can make the loss permanent. Table in [PR-004](problem-reports/PR-004-mission-uploads-wipe-autoland.md).
- **INAV's review bot found a gap in our fix** (a waypoint sent too early). Confirmed in a unit test; fixed with one line, pushed to #12415 as `f3544db2f`; not run on an FC.
- [PR-005 walkthrough](problem-reports/PR-005-walkthrough.md) written. The PR-005 draft now gives the wind right: four of the sixteen landings were in calm air, none of them among the seven that count.

- **PR-005 reviewed by the owner.** Branch `fix-autoland-skipped-base-leg` pushed to the owner's INAV fork: the same change on `91b42bb`, both boards build without warnings, 563 unit tests pass (five DroneCAN programs do not compile here). Not flown on that base. Owner's decision: submit without a right-hand landing that reaches the bad geometry.

- The owner opened the PR-005 pull request: [#12416](https://github.com/iNavFlight/inav/pull/12416).

- **PR-007 made ready to fly:** the fix is one commit on INAV `91b42bb` (local branch only), both boards build, unit tests pass. New suites `gps-loss-headwind-10` and `landing-fix-calm`; the plan is in [PR-007](problem-reports/PR-007-disarm-on-frozen-wind.md). Nothing flashed or flown at that point.
- **PR-007 flown, 18 graded flights and one logged landing:** with the fix INAV disarmed after the stop in 9 of 9 landings without GPS (10 m/s, 5 m/s, calm) and 6 of 6 with GPS; without it, on the same base, in 0 of 4. A landing that is never disarmed is now in a blackbox log. At 10 m/s TC-206 fails on the hold distance, with and without the fix. Results in [PR-007](problem-reports/PR-007-disarm-on-frozen-wind.md); [walkthrough](problem-reports/PR-007-walkthrough.md) and [pull request text](problem-reports/PR-007-inav-pr-draft.md) written.
- The FC is back on its own rc2 and settings, from a full copy of its flash.

- **Last commit of #12415 run on the Skystars:** 0 of 43 uploads wrong, against 43 of 43 on rc2, with a new round that sends a waypoint too early ([PR-004](problem-reports/PR-004-mission-uploads-wipe-autoland.md)).
- **`first-green` flown as a suite for the first time: 3 of 3 PASS** (`suite-first-green-20261230-170753`, 8 minutes).
- **15 minutes in one run:** 948 s, 47422 of 47422 frames answered (SYS-BRG-001).
- **`apa_pow` widens the swing after mission turns.** rc2 with `apa_pow = 115`, INAV's default after rc2, flew TC-001 with 18.3 to 20.1 m of cross-track on WP4-WP5, and fails the 15 m limit 3 of 3 (`suite-mission-accuracy-20261230-173248`). On rc2 with 0 it was 5.2 to 9.3 m, on newer builds with 115 13 to 15.9 m (28 Dec). So the setting alone is enough to cause it; whether it explains all of the newer builds' difference is not shown. Expect TC-001 to fail on the release unless the baseline sets `apa_pow = 0` or the tune changes.
- **Suites for seven open INAV issues** ([inav-issues.md](inav-issues.md), D-064), with TC-006, TC-007, TC-008, TC-113, TC-114 and TC-207. The harness can now restart the FC, set gains for one run and hold a stick in a mission.

- **Seven INAV issues flown the same evening**, each with a findings page and a draft comment ([inav-issues.md](inav-issues.md)): #12410 (FC freeze) 3 of 3, #12341 2 of 2, #12317 3 of 3, #12329 1 of 1 and #12265 (milder than described) are real; #11751's long touchdowns show here too, cause unknown; #11117 not reproduced. Three fixes by others flown and working: #12343, #12289 and the merged #12329.
- The owner posted our result on [#12410](https://github.com/iNavFlight/inav/issues/12410#issuecomment-8239361682).
- **PR-008, our fix for #12410:** 5 of 5 flights without a freeze ([report](problem-reports/PR-008-gps-failsafe-freezes-fc.md), [walkthrough](problem-reports/PR-008-walkthrough.md)). One local commit, not on the fork.
- Learned: TC-114's verdict cannot show #12265, because both gains reach INAV's maximum; count the updates in the blackbox. TC-113's heading check does not suit a cut so close to home.
- The FC is back on its own rc2 and settings.

Next: owner's review of PR-008; post the remaining comments one by one. PR-007 waits for reactions to #12415 and #12416 (owner, 30 Dec).

## 2026-12-29: Interface document and validation evidence

- `docs/interfaces.md` replaces the interface section of the requirements, which dated from before the bridge existed. Written from the code; a unit test compares its sizes, flags, commands, datarefs and rates with it (SYS-DOC-002).
- `docs/validation.md` says what counts as validation (D-061). **There is none yet.** New for a rebuild: `docs/first-green-run.md` with the parts list, the `first-green` suite and an issue form. The suite has not been flown; its three tests are the ones flown in G1.
- Found while writing: the harness counts the FC's CRSF telemetry but does not use it, though SYS-GRD-002 named it as the first source. All FC state in the logs comes over MSP. Settled the same day: the requirement now names MSP (D-063).

### Next

1. PR-004: owner reviews the patch and the pull request draft; it is the shortest way to validation evidence.
2. Fly `first-green` once on the bench, then find someone to rebuild the rig.
3. Record where the Surfwing model is downloaded and its version.
4. SYS-BRG-003: look at `fewest_answered_1s` in the first bench runs. The limit is 40; a healthy loop should show 49 or 50.
5. SYS-BRG-001: one 15 min run on the bench.

### Suite summary for a reader who knows no test IDs (STK-006)

- `summary.md` now opens with the result, ground contact, lowest height and steepest bank (X-Plane truth, T0 to INAV's landing), what each test flew in plain words, and the runs that did not pass. The table of every run follows. `results.csv` has the same numbers.
- A new test case needs a sentence in `harness/suite_text.py`; a unit test asks for it.
- Not flown yet. SYS-RPT-001's HTML report with plots is still to be built.

### Slow-loop check (SYS-BRG-003)

- Built: a run with fewer than 40 of 50 frames answered in any 1 s ends INVALID, even if the flight was completed. Until today only TC-000 looked at the loop rate. It counts from the first answered frame to the end of the loop, so time on the runway counts too. Tested offline only; earlier runs were not checked.

### The guessed numbers (D-062)

- The stakeholder and system requirements have no guesses left; each number has a basis and the evidence so far. The test-case envelopes still have theirs: those need the run logs, which are on the bench PC.
- A clean clone, install and check took 50 s on the developer's PC.

## 2026-12-28: PR-004 closed its gap, first fix for PR-007

First on the PC, then on the bench (below).

- **PR-004: a last waypoint sent twice is no longer counted twice** (owner's decision). Second commit `f2138323b`, a fourth unit test, and rounds 6 and 7 in the reproduction script.
- **PR-007: candidate fix**, commit `6d15bb127`: without GPS, with the motor off and a working pitot, the landing detector uses a low and steady airspeed instead of the estimated ground speed.
- **Replayed over 344 logged flights** (`repro/pr007_replay.py`): no trigger in the air or while rolling, and 6.3 to 6.8 s after the stop in the six landings that were never disarmed. A rule on attitude alone would have triggered in the air in 145 flights.
- Both firmwares build without warnings: `runs/firmware/pr004-f2138323b.hex` and `pr007-6d15bb127.hex` (not in git). INAV's unit tests pass on both, except the DroneCAN programs that do not compile here.
- The review booklet of 27 Dec shows PR-004 without the second commit, and PR-007 without a fix.

### On the bench

Four flashes, each read back and compared: the PR-004 build, the unpatched base, the PR-007 build, rc2.

- **PR-004 on the FC:** 40 of 40 uploads right in seven rounds, six of them with a last waypoint sent twice.
- **PR-007, TC-206 in 5 m/s of headwind** (suite `gps-loss-headwind`): 3 of 3 PASS on the patch (`gps-loss-headwind-20261228-063646`), disarmed 4.4 to 6.7 s after the stop; 0 of 3 on rc2 (`-073036`), one disarmed at 3.4 m/s and two never. Table in [PR-007](problem-reports/PR-007-disarm-on-frozen-wind.md).
- **The unpatched base was flashed but not flown:** the suite opened the port while the FC was still rebooting after `apply-config`, and stopped. The comparison was flown on rc2 instead, to stay within the four flashes the owner approved.
- **With GPS** (new suite `landing-fix`, `landing-fix-20261228-065714`, on the PR-007 build): TC-101 3 of 3, TC-001 2 of 3, all six disarmed 2.8 to 2.9 s after the stop.
- **TC-001's failure: cross-track 15.9 m, limit 15.** The leg judged worst is WP4-WP5:

  | Firmware | Landing angle | Flights | WP2-WP3 | WP4-WP5 |
  | --- | --- | --- | --- | --- |
  | `3b49f08` + PR-004 or PR-005 patch (26 Dec) | 30 | 2 | 3.3 to 3.4 m | 5.1 to 6.5 m |
  | `3b49f08` + PR-007 patch (28 Dec) | 60 | 3 | 11.0 to 13.3 m | 13.9 to 15.9 m |
  | rc2 (27 Dec) | 60 | 5 | 5.4 to 8.3 m | 5.2 to 8.8 m |
  | rc2 (28 Dec, `tc001-rc2-20261228-080121`) | 60 | 3 | 8.0 to 8.5 m | 7.3 to 9.3 m |

  X-Plane repeated about 20 frames in 1000 in all of today's flights, ten times the usual, but rc2 flew them as well as before, so that is not it. Settled later the same day, see below.
- The FC is back on rc2 and the normal setup, `2026-12-28-skystarsf722hdpro-3.txt`: the same as `2026-12-27-skystarsf722hdpro-3.txt` except for three `gyro_zero` calibration lines.

### The cross-track: newer INAV code, not the PR-007 patch

Suite `mission-accuracy` (TC-001 three times) on the unpatched base `3b49f08` at 60 and at 30 deg, `mission-accuracy-20261228-085313` and `-090954`, on `2026-12-28-skystarsf722hdpro-4.txt` and `-5.txt`. Two flashes, both read back.

| Firmware | Angle | Flights | WP2-WP3 | WP4-WP5 |
| --- | --- | --- | --- | --- |
| rc2 | 60 | 8 | 5.4 to 8.5 m | 5.2 to 9.3 m |
| `3b49f08` unpatched | 60 | 3 | 13.1 to 14.9 m | 13.0 to 15.8 m (1 of 3 fails) |
| `3b49f08` + PR-007 patch | 60 | 3 | 11.0 to 13.3 m | 13.9 to 15.9 m (1 of 3 fails) |
| `3b49f08` unpatched | 30 | 3 | 3.4 to 4.7 m | 5.7 to 6.9 m |
| `3b49f08` without #12076 (`0473c305`) | 60 | 3 | 12.2 to 14.4 m | 12.4 to 14.0 m |
| `3b49f08` without #12271 (`fbf2c4c6`) | 60 | 3 | 12.7 to 13.7 m | 12.9 to 13.9 m |

- **The PR-007 patch is cleared:** the unpatched base does the same.
- **It is an overshoot after the turn, not poor tracking.** On WP4-WP5 the aircraft runs about 57 m wide, cuts back and crosses the line. The judged part of the leg starts at 30 %, in the middle of that. By half way every build is within about 3 m. At 30 deg it runs only about 30 m wide and cuts back more gently.
- **Neither #12076 nor #12271 causes it alone** (`mission-accuracy-20261228-164245` and `-170133`, on `-18.txt` and `-19.txt`): both builds overshoot like the full base. #12076 had been the main suspect.
- **New main suspect, not proven: the default of `apa_pow`.** INAV raised it from 0 to 115 after rc2 (`1a0d63814`, `c4ee3705a`). The baseline does not set it, and `diff all` lists only settings that differ from the build's own default, so the snapshots of rc2 and `3b49f08` look the same. By INAV's formula, 115 cuts P, D and FF to about 42 % at 32 m/s with `fw_reference_airspeed` at its default of 15 m/s. Every flight of ours on a build after `c4ee3705a` with a valid airspeed flew that way. Next: rc2 with `apa_pow = 115` (variant `apa-115`), which needs no flash.
- The FC is back on rc2 and the normal setup (`-20.txt`, same as `-6.txt`). The setting `nav_fw_wp_tracking_max_angle` stays at 60 (D-057); on rc2 TC-001 is within its limit.

### X-Plane 11 as a second reference (D-059)

X-Plane 11.55r2 with the same Surfwing, FC on rc2 and the normal setup. Its results do not count for a test case.

- **The harness works with it:** air pressure, wind, reset and start spot follow X-Plane's build number. Reset 3 s, wind set in 6 s, 77 frames/s. The flight can be loaded by script (UDP `ACPR`, tried once, not in the harness).
- **Suite `xplane11-rig`: 6 of 6 INVALID**, stopped in the takeoff roll at 30 deg off the runway heading. The Surfwing swerves left under power in X-Plane 12 too (29 deg at liftoff in `takeoff-20261228-080631`). Less throttle (1700, 1550) and a full yaw stick did not help: INAV passes on 15 % rudder. New option `--max-swerve`, 45 in this suite; the default stays 30.
- **It is much faster there:** 43.7 m/s at 1600 us against 32.0 in X-Plane 12 (E0 sweeps `takeoff-20261228-102808` and `takeoff-20261217-111507`). The harness's 40 m/s limit for T0 stopped the first full takeoff; option `--max-tas`. For the same speeds the new variant `xplane11-surfwing` lowers the cruise and minimum throttle (1320 and 1130). Applied for the second try below.
- **Second try with `xplane11-surfwing`** (`xplane11-rig-20261228-103049`, `2026-12-28-skystarsf722hdpro-7.txt`): TC-000 PASS once, then two rig errors. X-Plane 11's `reset_flight` had put the aircraft on the other runway end, 1511 m away; the harness refused to fly. The harness now names the start itself (UDP `PREL`: GE99, runway 05), tried live from that end. The FC is back on the normal setup (`-8.txt`). Suite `xplane11-flights` is ready for the flights after that.
- **Third try, FC on `2026-12-28-skystarsf722hdpro-9.txt`** (rc2, `xplane11-surfwing`):
  - `xplane11-rig-20261228-103732`: TC-000 and TC-002 3 of 3 each.
  - `xplane11-flights-20261228-104602`, TC-001: 3 of 3. Overshoot after the turn onto WP4-WP5 1.6 to 1.8 m, against 7.4 to 9.4 m in three rc2 flights in X-Plane 12. Mean speed on the long legs is the same (30.1 and 30.5 m/s, one flight each), but the turn runs 44 to 45 m wide instead of 57 to 58, so the turns differ. The newer INAV base has not flown there.
  - TC-101: 1 PASS, 1 INVALID, 1 rig error. TC-206 with its warm-up: 3 of 4 flights INVALID. In the complete TC-206 flight INAV got home and landed but never disarmed, 290 s after the stop (PR-007, as on rc2 in X-Plane 12). The other two were cut off as the aircraft stopped, so they say nothing about the disarm.
  - All four landings that came to a stop with a grade ended 8.5 to 12.7 m off the centreline as graded, with X-Plane 12's runway in the grader (1.1 to 1.5 m of it is that).
- **Open: X-Plane 11 dropouts.** Four flights aborted on "no X-Plane truth" for over 0.5 s, and the rig error was X-Plane not answering. X-Plane's clock lost about 0.4 to 1.6 s against the PC's each time, so it seems to have frozen briefly and then gone on. First at 11:07, after ten good flights and about 50 min. Cause unknown: no file written, no Windows event at those times; one idle minute afterwards had no gap over 17 ms. The timeout stays at 0.5 s.
- **Fourth try, X-Plane 11 restarted** (`xplane11-refly-20261228-121550`, FC on `-11.txt`), with X-Plane's frame gaps logged (`frames11.log` in the suite's folder):
  - TC-101: 3 of 3, bank 42.4 to 44.8 deg (limit 45), disarmed 2.8 to 3.4 s after the stop. With the flight before, 4 of 4 complete flights.
  - TC-206: 1 FAIL, 2 INVALID. Again the complete flight never disarmed, 289 s after the stop. That makes 2 of 2 complete flights in X-Plane 11 with PR-007. Its warm-up (TC-003, same wind, with GPS) was disarmed at once.
  - The dropouts are real freezes of X-Plane: 0.5 to 0.9 s without a frame, while its clock moves on 0.06 to 0.12 s. One comes near each start of a run and does no harm. The harmful ones came 3 to 5 s after touchdown, in 5 of 8 landings with wind over both suites and in none of the 7 calm ones. The one in a climb on the first day is the exception. Cause unknown; the program in front made no difference.
- The FC is back on the normal setup (`-12.txt`, same as `-6.txt` apart from `gyro_zero`).

- **Sensor faults** (`xplane11-sensors-20261228-143110`, calm, three flights each, FC on rc2 with `xplane11-surfwing`, `-14.txt`). No flight was cut off by a freeze.

  | Test | X-Plane 11 | X-Plane 12, rc2 | Note |
  | --- | --- | --- | --- |
  | TC-005 | 0 of 3, bank 55.6 to 55.7 deg | fails, 55.5 deg | PR-002 seen in both |
  | TC-203 | 3 of 3, bank 43.5 to 45.0 deg | 0 of 3, 54.8 to 55.0 deg | not the same test, see below |
  | TC-201, TC-202, TC-204 | 3 of 3 each | pass | TC-202 at most 37.1 to 37.5 m off the leg, 41.8 to 42.3 in X-Plane 12 |
  | TC-302, TC-303 | 3 of 3 each | pass | pitot failure reported after 0.66 to 0.68 s, 0.68 to 0.88 in X-Plane 12 |

  - **TC-203 does not test the same thing there.** The fault is timed from T0, and in X-Plane 11 the mission runs several seconds later. The drift ends 0.9 s before INAV switches to WP5, in X-Plane 12 3.5 to 3.7 s after it, well into that turn. So the jump that sets off PR-002 comes at another point. The passes say nothing against PR-002.
  - **With the drift 6.5 s later it fails there too** (`xplane11-drift-20261228-160735`, 0 of 3): 55.5 to 55.8 deg, 2.0 to 2.2 s after the jump (X-Plane 12: 54.8 to 55.0 deg after 2.7 to 2.8 s). The jump came 2.6 to 2.8 s after the switch to WP5, not 3.5 to 3.7, and the bank had already eased to 13 deg. So the moment is close, not equal.
  - X-Plane 11 ran at 10 flight models per frame here, at 2 in the flights before. One TC-001 at 10 (`xp11-control-20261228-142527`) matches the three at 2: 3.80 m off the legs against 3.79 to 4.04.
  - Freezes of about 0.5 to 0.7 s came once per flight, between flights.
- The FC is back on the normal setup (`-17.txt`, no difference from the reference).

### FPV31 flying wing for X-Plane (D-060)

Generator in `aircraft/fpv31/`, from the owner's CAD, CFD and stability data. Set to 3S and to the owner's measured 26.8 m/s at full throttle. It loads in X-Plane 11, stands on its wheels, mixes its elevons correctly and flies. With three correction factors for X-Plane it matches the measured top speed and AVL's trim at 16 and 20 m/s (table in its README). Its roll rate at 20 m/s agrees with the tune of the real aircraft, which was read over USB (settings unchanged). That tune is now the variant `airframe-fpv31`. First hand flights with INAV in X-Plane 11: it flies in ANGLE, ACRO and MANUAL, but a stall locked it into a flat spin the real aircraft does not have. Corrected in the airfoil file and tested in forced spins by script (its README); not flown by hand since. Not flown in X-Plane 12 yet.
- **Wind at the runway:** with 5 m/s set down to the ground, 0.9 m/s at the parked aircraft, against 2.1 in X-Plane 12. That changes TC-206.
- Models added for later: the 2018 Surfwing and the Penguin to X-Plane 12, our Surfwing to X-Plane 11. Not loaded yet, except the last.

Next: the owner's review of PR-004, PR-005 and PR-007. In X-Plane 11 with `xplane11-surfwing`: nothing more needed for PR-007; the newer INAV base for the overshoot is still open. In X-Plane 12: TC-001 on the build without #12076.

## 2026-12-27: G1 tests flown again on the current baseline

The G1 tests not yet reflown since the pitot type (D-053) and the landing angle (D-057) changed, plus TC-202. New suite `g1-regression`, run `g1-regression-20261227-143453`, calm air, rc2, FC on `2026-12-26-skystarsf722hdpro-28.txt` (checked first). 23 flights, no rig errors, none INVALID.

| Test | PASS |
| --- | --- |
| TC-000 rig self-check | 5 of 5 |
| TC-002 takeoff | 5 of 5 |
| TC-201 GPS loss | **4 of 5** |
| TC-001 mission | 5 of 5 |
| TC-202 GPS jump | 3 of 3 |

- **TC-201's failure** (`takeoff-20261227-145814`): 47.5 deg of bank, limit 45, in the 30 s hold above home and the start of the landing, 25 s after GPS came back. Not on the way home. Highest bank by phase, five flights of 18 Dec against five of today:

  | | 18 Dec | 27 Dec |
  | --- | --- | --- |
  | GPS loss to the hold | 35.6 deg | 35.5 to 35.7 deg |
  | Hold, GPS still out | 38.0 to 39.3 deg | 40.4 to 41.2 deg |
  | Hold, GPS back | 37.6 to 41.2 deg | 42.2 to 46.6 deg |
  | Start of the landing, to 30 s after the fault | 40.5 to 42.7 deg | 43.2 to 47.5 deg |

- The bank peaks in the hold are higher than on 18 Dec in all five. The landing angle does most of it, see below.
- TC-101, TC-205 and TC-206 end their bank check where the hold begins (D-042, D-046). TC-201 does not, although D-042 says its window ends before the hold: it runs to 30 s after the fault, through the hold and into the landing. The owner chose the same rule for it (D-058). Regraded in memory, the ten flights and the three TC-204 flights of 25 Dec all pass; the stored grades and the suite's table above are unchanged.
- Landings, not counted: 6.1 to 7.7 m off the centreline at touchdown, all 13.
- **Review booklet for the owner** (PDF, `runs/review/`, not in git): PR-001 to PR-007 with briefs, patches, drafts and open decisions. Found while making it, not yet corrected: the PR-005 draft gives 5 m/s of wind for all sixteen patched landings, but four were flown in calm air (none of the seven that needed the fix); the PR-002 comment draft gives two ranges for rc2's bank (55.5 to 55.8 and 55.5 to 55.7 deg).

### Why the bank peaks are higher: the landing angle (D-057)

Suite `gps-loss-hold`, four `gps-loss` flights on each of two setups that differ from the normal one in one setting (`gps-loss-hold-20261227-164239` on `2026-12-27-skystarsf722hdpro.txt`, `-170241` on `-2.txt`). All eight pass. With the ten flights above, highest bank by phase:

| Pitot type | Angle | Flights | Hold reached, after T0 | Hold, GPS out | Hold, GPS back | Start of the landing |
| --- | --- | --- | --- | --- | --- | --- |
| `VIRTUAL` | 30 | 5 (18 Dec) | 65.3 to 65.7 s | 38.0 to 39.3 deg | 37.6 to 41.2 deg | 40.5 to 42.7 deg |
| `MSP` | 30 | 4 | 65.3 to 65.9 s | 37.9 to 38.9 deg | 40.6 to 42.1 deg | 41.3 to 42.7 deg |
| `VIRTUAL` | 60 | 4 | 64.1 to 64.3 s | 39.9 to 40.5 deg | 41.1 to 43.9 deg | 42.5 to 44.0 deg |
| `MSP` (normal setup) | 60 | 5 | 63.5 to 64.3 s | 40.4 to 41.2 deg | 42.2 to 46.6 deg | 43.2 to 47.5 deg |

- **While GPS is out the two angles do not overlap, whatever the pitot type:** at most 39.3 deg of bank at 30, at least 39.9 at 60. At 60 the aircraft also reaches the hold 1 to 2 s earlier and on another heading. Probably it cuts back to its line more directly; not checked in a log.
- The pitot type makes no difference there. After GPS is back `MSP` may add about a degree, but the ranges overlap.
- **Only the peaks are higher, not the hold as a whole:** the mean bank is about 35 deg on all four setups.
- The 47.5 deg flight stands alone: the other eight at 60 stay at 44.1 or below. What made that one worse is not known.
- A known cost of D-057, small beside the misses of 110 m and more at 30 (PR-005). No reason seen to go back.
- The normal setup is back on the FC: `2026-12-27-skystarsf722hdpro-3.txt`, identical to `2026-12-26-skystarsf722hdpro-28.txt`.

### Next

1. The owner's answers from the review booklet.

## 2026-12-26: When a finding goes to INAV

- Owner's decision: nothing is posted to INAV without a fix we have tested and evidence others can repeat (D-055). Patched builds are allowed for proving such a fix only (D-056). The issue drafts for PR-005 and PR-007 are on hold.
- Proposed first fix: PR-004 (mission uploads wipe the autoland approaches). It shows on the bench without flying.

- **INAV's fix for PR-002 works: `bank-fix` 6 of 6** (`bank-fix-20261226-072022`, nightly `9af67f8`, FC on `2026-12-26-skystarsf722hdpro.txt`). TC-005 and TC-203 pass 3 of 3 each. Peak bank 35 deg at the mission start and 36.4 to 36.7 deg after the GPS jump, against 55 deg on rc2. The mission started 66 deg off WP1 instead of rc2's 82 to 84; limits in PR-002.
- Landings on the nightly: 5.2 to 7.2 m off the centreline at touchdown (limit 5.0), stop 7.6 to 11.1 m (limit 7.6). Recorded, not counted; much like rc2.

- rc2 and the normal test setup are back on the FC: `2026-12-26-skystarsf722hdpro-2.txt`, identical to `2026-12-25-skystarsf722hdpro-6.txt`.
- **PR-004 reproduced on the bench in 30 s, without a simulator**, and it is worse than thought: the first upload already clears a second mission's approach record. Configurator hides the defect by sending all approaches again. Our patch cures it on the FC (34 of 34 uploads clear only the right records, several missions at once included), and a mission with autoland flies as before.
- **The FC can be flashed from the command line.** `dfu-util` 0.11 (`pio pkg install -g -t platformio/tool-dfuutil`) works with the WinUSB driver already on this PC. Done four times, each read back and equal to the image:
  - INAV's CLI command `dfu` starts the bootloader. The hex must be converted to a binary image from 0x08000000, gaps filled with 0xFF.
  - `dfu-util -a 0 -d 0483:df11 -s 0x08000000:mass-erase:force -D image.bin`, about 1.5 min; read back with `-U`; then `-s 0x08000000:leave`.
  - The FC answers MSP about 7 s after leaving the bootloader. `apply-config` started sooner stopped without applying anything visible; wait for the FC first.
- **PR-005 is partly wrong, corrected there.** On rc2 INAV skips the final-approach point in every landing we have a log of, the good ones too, so the skip alone does not cause the miss. Our `nav_fw_wp_tracking_max_angle = 30` (INAV's default is 60) limits how fast the aircraft gets back to the runway line. 
- **PR-005 at INAV's default angle: no miss.** Northwest mission on unpatched `3b49f08`: 4.6 and 5.8 m off at 60 deg, 113.6 m at 30. At 60 the aircraft reaches TURN farther from FINAL and turns towards the runway. The margin looked small, so five more were flown with logs where the flash allowed.
- **PR-005 is INAV's defect after all:** at 60 deg the northwest mission keeps FINAL by about 2 m, and coming home from the west INAV drops it after 0.026 s and lands 16 and 17 m off, 2 of 2. Our 30 deg turns that into 110 m or more. Fix written: no early turn while the course is over 60 deg off the leg.
- **The PR-005 fix works in both flights that needed it** (patched `b6581658`): from the west at 60 deg 5.1 m off instead of 17, from the northwest at 30 deg 0.3 m instead of over 110, with FINAL kept for 18 s where it was dropped in 0.03 s. Two more flights did not reach the bad geometry.
- **Nine more patched flights: 7 of 7 now, counting only those that needed the fix.** Northwest at 30 deg 0.0 to 0.9 m off (4 flights), west at 60 deg 2.8 to 5.2 m (3 flights). An ordinary mission passes and a right-hand pattern lands 0.5 m off, but that one did not reach the bad geometry. Five of the nine fail `grade-landing` on the centreline limits only. The draft for INAV is rewritten as a pull request.
- The blackbox flash holds about one flight at the current settings: copy and erase after each when the log matters. The full flash from before was saved as `runs/blackbox/2026-12-26-before-erase.bbl`.
- The owner forked INAV (`wbhinton/inav`); our fixes get one branch each there (`fix-mission-approach-wipe`, `fix-autoland-base-leg`), local clone in `development/inav`. Nothing pushed.
- **Landing angle flown again on rc2, 13 landings (E6 in `docs/autoland.md`):** at 60 deg the S-turn is back, but it is over by the aim point and the touchdowns are about the same as at 30. No miss. All three ordinary missions pass. The owner chose 60 (D-057); 30 is now the variant `track-angle-30`.
- **The two approach heights are explained:** in the high landings INAV dropped the final-approach point early and began its descent about 200 m late. It is a second symptom of PR-005 and #12176, not a new defect; found in the log of one landing in four on rc2.
- **TC-101 at 60 deg: 5 of 5 PASS**, failsafe 0.74 to 0.84 s after the cut. The landings, reported but not counted, are wider than at 30: 8.0 to 9.7 m off the centreline at touchdown against 6.3 to 7.0, just beside the 15 m wide runway. INAV dropped the final-approach point in all five.
- **Why TC-101 lands wide at 60 (E7 in `docs/autoland.md`):** not the dropped final-approach point. On the patched build INAV kept it 3 of 3 and landed wider, 11.4 to 13.9 m off. The motor stops while the S-turn is still swinging the aircraft right at 4 to 5 deg, and it drifts 8 to 9 m in the glide. rc2's late descents hide this. INAV's position is right to 0.4 m.
- **45 deg is no compromise (E8):** TC-101 on the patched build still lands 12.1 and 12.7 m off, and a lost final-approach point costs 46 m (unpatched `3b49f08`, northwest). `autoland-ge99` stays at 60.
- Nothing else unusual in those eight or in the nine angle flights: no lost frames, all disarmed by INAV within 3.1 s of stopping. The 55 deg of bank at the mission start is PR-002, as known on rc2.
- Owner: the fixes stay private until reviewed completely; the blackbox may be erased before a test flight once its log is saved.

Bench: FC on rc2 with the plain test setup (`2026-12-26-skystarsf722hdpro-28.txt`, identical to `-23`; differs from `2026-12-25-skystarsf722hdpro-6.txt` only in the landing angle, now 60, D-057).

**Owner, 26 Dec 2026: no pull request to the official INAV repository.** The PR-004 and PR-005 drafts stay in this repository only.

### Next

1. PR-004: owner reviews the patch with `docs/problem-reports/PR-004-walkthrough.md` (D-055) and decides about the gap found while writing it: a last waypoint sent twice still clears the next mission's record.
2. PR-005: owner reviews the patch and the pull request draft; landings nearer the centreline need another cure than the angle (E7, E8 in `docs/autoland.md`).
3. Perhaps a `flash-fc` command for the steps above.
4. Owner: review the comment draft for #12271.

## 2026-12-25: The unflown suites made ready and flown

Preparation, X-Plane only: one reset with `--wind 0`, and the surface probe. The flights follow below.

- **None of the unflown suites would have taken off.** The loaded X-Plane flight still has 5.1 m/s from 310 (2.2 m/s at the runway), none of them set a wind, and the parked aircraft stood at 27.6 deg. They now fly in calm air (D-050). Step 1 as the suites run it (reset, `--wind 0`, start check) worked live: 9 s, parked at 36.3 deg. D-049's second reset was not needed, so it is still untried live.
- **Surface map measured** (`configs/xplane/surfwing-surfaces.toml`): ailerons +-10 deg, elevators and rudder +-15 deg. Surface 0 is `aileron1_deg[0]`, the left aileron, not `aileron1_deg[8]` as written since 18 Dec: the `.acf` numbers wings 8 higher than these datarefs. The seven elements that moved are exactly the `.acf`'s wings 8, 9, 16 to 19 and 24, less 8. X-Plane reports aileron, elevator and rudder angles for all seven, so 16 of the map's 21 entries are not real surfaces. A test now checks that TC-501 jams a real aileron.
- **TC-301 and TC-303 are on hold: they would pass without testing anything.** From the rc2 source (`f1cd5c6f`):
  - `pitot_hardware = VIRTUAL` makes INAV skip its blocked-pitot check (`isPitotAirspeedValid`). With `MSP` it should run in HITL, without a sensor, but not tried.
  - `apa_pow` is 0 (default) and Auto Speed is not used, so airspeed changes neither gains nor throttle. What is left is the turn coordination, and the fault falls on a straight leg.
  - The same goes for TC-302's 5 of 5: it shows that INAV reports the failure, not that it copes with it.
  - `MSP_SENSOR_STATUS` shows only a pitot that stopped answering, not one INAV has judged implausible. A test of that needs another signal.
- **Terrain under `missions/tc301-ge99-climb.mission`:** X-Plane's ground is flat there (818.8 to 818.9 m MSL over 14 flights), 80 m of clearance or more.
- TC-004 now reports the FC's largest attitude errors (`rig` grader, not counted).

### Flown

74 runs, no rig errors, and no ESP32-S3 restart (its clock ran on through all of them). FC on `configs/applied/2026-12-24-skystarsf722hdpro-7.txt`, for TC-601 on `2026-12-25-skystarsf722hdpro.txt` (the same plus `battery-sim`), for the second TC-303 set on `2026-12-25-skystarsf722hdpro-2.txt` (`pitot-msp` instead), checked before each suite, calm air. A fan on its own supply now cools the FC and the ESP32-S3.

| Test | PASS | Suite |
| --- | --- | --- |
| TC-107 arming checks | 3 of 3 | `arming-modes-20261225-055352` |
| TC-108 flight modes | 2 of 2 after a test fix | `tc108-refly-20261225-060446` |
| TC-501 jammed aileron | 2 of 2 | `actuator-20261225-060035` |
| TC-004, TC-401, TC-402 IMU | no valid result (PR-006) | `imu-20261225-060949` |
| TC-203 GPS drift | 0 of 3 | `sensor-faults-2-20261225-062040` |
| TC-204 4 satellites | 3 of 3 | same |
| TC-109 random packet loss | 8 of 8 | `degraded-link-20261225-065039` |
| TC-110 burst loss | 4 of 4 | same |
| TC-111 bad CRC | 4 of 4 | same |
| TC-112 wrong channel values | 9 of 11, 11 of 11 regraded (D-051) | same |
| TC-601 battery sag | 2 of 2 | `battery-20261225-090159` |
| TC-303 pitot drained, `VIRTUAL` | 3 of 3 | `pitot-drain-20261225-101503` |
| TC-303 pitot drained, `MSP` | 3 of 3 | `pitot-drain-20261225-102331` |

- **TC-108's first two flights ended in an emergency landing that our own test asked for.** Its chatter step alternated CRUISE and POSHOLD every 0.1 s, and five POSHOLD cycles are INAV's manual emergency landing (`checkManualEmergencyLandingControl`). The step now flips CRUISE alone. Recorded: ARM off for 1 s in flight disarms, and INAV re-arms about 1 s after the switch is back on.
- **TC-501:** at most 43 deg of bank and 1.2 m of altitude lost with the left aileron held at 5 deg.
- **IMU:** with `--use-imu` INAV's attitude lags about 0.3 s or more and misses part of the motion; four of six takeoffs ended INVALID. The two FAILs (TC-401 14.1 deg, TC-402 18.8 deg) do not count: the rig check TC-004 failed. Probable cause in INAV's HITL mode, see PR-006.
- **TC-203 fails on bank only, 54.8 to 55.0 deg.** The drift itself is followed smoothly. It ends at 70 s, during the turn onto the last leg: the position jumps back 60 m and the bank peaks about 1.5 s later. Six flights of the same mission without a fault stay under 45 deg there. It fits PR-002's arc law (bank per metre outside the circle, up to 55 deg), but that was not replayed.
- **TC-109 to TC-111:** up to 70 % random loss, short bursts and half the frames bad never failed safe, bank at most 1.2 deg. 95 % loss failed safe after 3.1 and 3.5 s, long bursts after 3.0 and 3.1 s, all frames bad after 0.73 s. Control came back within 0.1 s of the stick moving each time.
- **TC-112's two failures are the limit, not INAV:** throttle at 2159 us failed safe after 1.02 and 1.05 s (limit 1.0). INAV first holds an invalid flight channel for 300 ms (`MAX_INVALID_RX_PULSE_TIME`), then its 0.7 s starts. The limit for this case is now 1.3 s (owner, D-051), and both runs pass regraded. A roll stick stuck at 1600 us gave 7 deg of bank.
- **TC-601:** WARNING 43.7 and 43.5 s into the sag, CRITICAL 55.7 and 55.5 s, about 1.5 s after the sent voltage passed 10.5 and 9.9 V. INAV stayed armed in NAV POSHOLD, and the state went back to OK when the voltage did.
- **TC-303, in the loiter (D-052): INAV's blocked-pitot check works, and the aircraft survives without it.** Both sets fly the same until the reading falls to 30 % of true, 7 s into the drain, with the yaw command growing from about -28 to -89.
  - `VIRTUAL`: INAV flies on 0 m/s to the end of the fault. Yaw stays at -92, true airspeed falls from 32.2 to 30.7 m/s, altitude moves by up to 2.8 m, and the nose dips 4 deg when the reading comes back.
  - `MSP`: about 0.2 s after the 30 % point INAV switches to its own estimate (32.3 m/s, true 32.2) and yaw returns to -30. Altitude moves by up to 1.4 m, and the end of the fault passes without a bump.
  - The check leaves a gap: down to 30 % a wrong reading is believed, with up to three times the normal yaw command. The yaw command drives a rudder in the X-Plane model, so an aircraft with another rudder, or none, may react differently. Calm air only.
- **Pitot, read in the rc2 source before those flights.** `pitot_hardware = MSP` turns the blocked-pitot check on: ten bad readings (about 0.2 s) outside 30 to 200 % of the GPS-and-wind estimate, and INAV flies on that estimate until 2 s of good readings. So it can catch TC-303 (drained to zero) but not TC-301: a reading frozen near cruise speed stays inside that band. Correction to the preparation notes: airspeed does matter without `apa_pow`, in turns. TURN ASSIST divides by it (limited to 3 to 60 m/s), so a pitot reading zero asks for about ten times the turn rate. The climb of TC-301 and TC-303 is straight and does not show that; a loiter would.
- **Later the same day: `pitot_hardware = MSP` is the baseline (owner, D-053).** TC-302 on it: 5 of 5 (`pitot-fail-20261225-115116`), failure reported after 0.68 to 0.88 s (limit 1.0).
- **PR-006 confirmed: with INAV's gyro filters off, its attitude keeps up.** TC-004 2 of 2 (`imu-check-20261225-120117`, FC on `2026-12-25-skystarsf722hdpro-3.txt`): lag 0.06 s in roll instead of 0.28 s or more, all of the motion followed, at most 3.0 deg of attitude error in the loiter. The variant turns off the low-pass, the dynamic notch and the Kalman filter; which one matters most was not tested.
- **TC-401 and TC-402 on that setup (`imu-faults-refly-20261225-120711`), the first valid results:**
  - TC-401 (gyro roll drift, 1 deg/s per minute) **0 of 2**: the attitude error passes the 5 deg limit 130 s into the drift, at a bias of 2.2 deg/s, and grows to 13.1 and 12.9 deg by the end (5 deg/s). INAV does not remove the bias, and nothing we log shows a warning (not checked further). It kept flying the loiter, with bank under 44 deg and altitude up to about 7 m above the start. When the drift stopped the error was under 5 deg again in 3.7 s, but the aircraft lost 11 m on the way.
  - TC-402 (accelerometer off by 50 mg) **2 of 2**: at most 3.4 and 2.8 deg, about the 3 deg that 50 mg of false tilt amounts to.
- **The gyro filters do not cause TC-203's 55 deg.** Flown again with them off (`tc203-filters-off-20261225-122407`): 0 of 3, peak bank 55.1 to 55.2 deg against 54.8 to 55.0 this morning, and the same peaks elsewhere in the mission within 0.7 deg. So PR-006 hardly matters for this mission without `--use-imu`; other tests were not compared. The pitot type differed too (`MSP`, this morning `VIRTUAL`), with a good reading throughout.
- **TC-203 fits PR-002's defect (`fwArcPlanCornerTurn`), replayed on all six flights.** When the drift ends in the middle of a turn, the bank falls from 35 to about 19 deg and then builds up again, as if INAV started a new turn there. A circle planned at that moment leaves the aircraft 26 to 31 m outside it. The replay then peaks at 54.6 to 54.9 deg, within 0.1 s of the flights, and at 41 to 42 deg without the term for distance outside the circle. Not proven: the peak is close to INAV's 55 deg cap in any case, and what makes INAV start afresh was not found in the source.
- **TC-206 again, 0 of 3** (`gps-loss-headwind-20261225-133739`, FC on `2026-12-25-skystarsf722hdpro-4.txt`, the new baseline): home, held and down on the estimate every time, but 43.3, 29.2 and 83.6 m left of the centreline (limit 7.6), sinking 2.0 to 2.2 m/s. The warm-up with GPS touched down 5.8 m off.
  - Seven landings in this wind now, from 84 m left to 4 m right; two meet the limit.
  - **Most of the spread is there before the final approach.** From 20 s before touchdown to touchdown all seven move 15 to 29 m to the left; 20 s before touchdown they are anywhere from 55 m left to 19 m right.
  - **Disarm:** two of the three disarmed while rolling, at 4.9 and 5.0 m/s of airspeed (2.8 and 3.0 m/s over the ground); the third stood still for 5 minutes and never disarmed. As on 24 Dec: five of seven rolling, two never.
  - Today's misses are larger than most of yesterday's, and the pitot type changed in between (D-053). From the rc2 source it is not the cause: `updateEstimatedGPSFix` takes the same airspeed for both types as long as the reading is plausible, and the wind estimator does not read the pitot. Not tested in flight.
- The lowest clearance in the outage runs, 36 m, is terrain: INAV held its altitude within 0.3 m, and the ground rises about 24 m under the outbound leg.
- **TC-206's distance from the centreline is now recorded, not judged** (owner, D-054). The seven landings regraded in memory (their files are unchanged): all still FAIL, each only on the disarm.
- **Logged flights prepared, nothing written to the FC yet.** New variant `blackbox-log` (`blackbox_rate_denom` 16, `debug_mode = FW_TURN`) and `pixi run blackbox info|read|erase` (SYS-LOG-002). The FC loop runs at 2 kHz; at a denominator of 2 a log grows by 65 kB/s and fills the flash in 4 minutes, at 16 it should last 13 to 18 minutes (worked out from yesterday's log, not flown). TC-206 stays armed for up to 550 s.
- The flash is still full with the log of `takeoff-20261224-193758`; 152 blocks compared equal to the copy in `runs/blackbox/`, so it can be erased. Reading it did not lock the USB port.
- **The logged flights, on `2026-12-25-skystarsf722hdpro-5.txt`.** One flight takes 4 to 5 MB at a denominator of 16 (16 kB/s, so about 17 minutes fit), and none of the three reads locked the USB port.

  | Run | Result |
  | --- | --- |
  | `takeoff-20261225-174712`, TC-203 | FAIL, 55.0 deg |
  | `takeoff-20261225-175341`, warm-up with GPS | 6.0 m off the centreline, disarmed 2.4 s after the stop |
  | `takeoff-20261225-175911`, TC-206 | 41.5 m left, FAIL only on the disarm (still rolling) |

- **TC-203 explained: PR-002, set off by the jump itself.** When the drift ends, INAV rejects its position for one GPS update, resets its turn controller and plans the turn afresh, from 26.8 m outside the new circle. Steps in PR-002.
- **TC-206's distance explained: small sideways errors over 162 s.** INAV believed it was within 7 m of the line, so the whole miss is its position estimate, 44.6 m of drift to one side.
  - About 34 m is the frozen wind: right within 0.05 m/s along the runway, but 0.2 m/s off across it (against the 5 m/s from 40 deg that X-Plane was set to).
  - About 13 m is mostly sideslip: the aircraft flies about 0.3 m/s to the left of its nose, in calm air too, and INAV assumes it does not.
  - Yesterday's logged flight fits: wind 0.07 m/s off across gives 13 m, sideslip 12 m, 21 m measured. The unlogged 84 m left would take a wind about 0.4 m/s off; not checked.
  - To land within 7.6 m after this long, INAV would have to know the wind to about 0.05 m/s. That is no fair limit, so the distance stays recorded (D-054).
- **TC-206's disarm explained: PR-007 (new).** INAV takes airspeed minus the frozen 5.0 m/s as its ground speed, and disarmed at a true 3.1 m/s believing 0.3.
- The normal test setup is back on the FC (`2026-12-25-skystarsf722hdpro-6.txt`, identical to `-4.txt`).

- **PR-002 is already fixed in INAV:** #12271, merged on 23 Dec, after rc2. No new report; a comment with our data is drafted. PR-007 has a bug report drafted. Neither is posted.
- New suite `bank-fix` (TC-005 and TC-203, three runs each) for a build with that fix, not flown. The nightly `v10.0.0-20261223.554` (`9af67f8`) has the fix, its file matches the published checksum, and it knows all 67 settings we use.

Bench at the end of the day: FC on rc2 (`f1cd5c6f`) with the plain test setup (`configs/applied/2026-12-25-skystarsf722hdpro-6.txt`); ESP32-S3 on COM10, with a fan on its own supply blowing on both boards. The blackbox flash holds the log of `takeoff-20261225-175911`, which is saved in `runs/blackbox/`.

### Next

**First, the test of INAV's fix for PR-002, about an hour with the flashing:**

1. Owner: flash `runs/firmware/inav_10.0.0_SKYSTARSF722HDPRO_ci-20261223-9af67f8.hex` with INAV Configurator, full chip erase. Skip the defaults it offers, then close it. This PC has no command-line flasher.
2. `pixi run apply-config --port COM11 --rx esp32 --variant autoland-ge99 --variant gps-fix-estimation` (wipes the FC: owner's word first). Check that the snapshot says `9af67f8`.
3. X-Plane on GE99 runway 05, then `pixi run suite suites/bank-fix.toml --port COM11 --rx-port COM10 --check-config`. Prediction: all six pass, with bank under 45 deg.
4. Owner: flash `runs/firmware/inav_10.0.0-rc2_SKYSTARSF722HDPRO.hex` the same way; then step 2 again, and the snapshot should equal `2026-12-25-skystarsf722hdpro-6.txt`.
5. Add the results to PR-002 and to the comment draft.

**For the owner to decide or post:**

- Post the PR-007 issue (attach the blackbox log and the `diff all`), and the comment on #12271 after step 5.
- TC-206 fails on PR-007 until INAV changes; should its disarm check stay counted?
- TC-401: is the 5 deg limit right for a drift that ends at 5 deg/s? It is a guess.

**Later:** TC-301 is on hold (needs `apa_pow` to mean anything); PR-005 as listed under 24 Dec.

## 2026-12-24: The harness sets the wind; TC-205's mission in wind without a fault

- **Wind layers (D-047):** `--wind 5,310` now writes X-Plane's wind layers after the reset: calm up to 80 m above the runway, full wind from 140 m. Live check: set in 6 s with one write, still there 15 s later, no wind at the parked aircraft. With the old preset wind the parked aircraft had swung to 28 deg (runway start 39.6).
- **TC-205's mission in that wind, no fault** (`takeoff-20261224-064401`, wind at T0 5.3 m/s from 313): takeoff without trouble, all five waypoints, landing by INAV on runway 23, 2.4 m off the centreline. `grade-mission` fails only on 55.6 deg of bank in the first turn, as in calm air; `grade-landing` only on the stop, 10.1 m off the centreline (limit 7.6). 4 frames without a reply.
- **So this wind and runway 23 do not always lead to a landing far off the runway**, as `takeoff-20261223-194313` had (155 m). One flight of each only; see the suite below.

- **Suite `gps-loss-wind-20261224-064545` stopped after one flight.** TC-205 FAIL (`takeoff-20261224-065126`): 335 m from the safehome when the hold began (limit 300), 192 m when GPS came back. It then landed 154.4 m beside the runway on 23, almost exactly as in `takeoff-20261223-194313` (155.3 m).
- **Rig fault, second time:** in the next flight the ESP32-S3's USB port failed (`ClearCommError`) as the landing began. The following run found the FC still armed, disarmed it, and the suite stopped as designed. The board's own clock shows it **reboots**: it ran without a break from before the first flight, restarted at about the time of the dropout, and again at 06:56:39 with no run going. Cause unknown (supply, cable or firmware); the firmware does not report its reset reason.
- **The 155 m miss is probably INAV's landing pattern, not a bad position.** GPS was good again: the position sent to INAV was within a few metres of truth throughout the landing. From INAV's source (`NAV_STATE_FW_LANDING_LOITER`, `isWaypointReached`): it leaves the landing loiter once 30 s are up, on whatever heading it has, and counts an approach point as reached when it has been passed by bearing (over 100 deg), however far off. Both misses left the loiter heading 130 and 147 deg, came to the turn point from the runway side, turned left instead of right and rolled out 370 to 400 m beside the line, then flew straight at the landing point. The good landing on 23 left it heading 59 deg. On 05 the same exit headings land within 10 m, GPS loss or not. INAV does not report its approach step, so this is inferred from the track.
- **Not proven:** there are only three such landings on 23, and both misses also had a GPS loss. A landing on 23 without a fault that leaves the loiter at 130 to 150 deg would settle it.

- **ESP32-S3 firmware 0.3.0** reports why the board last started (`PING` ... `reset=`), saved with every run. Flashed on COM3 after a change of USB cable and port; no reset in the first 2 minutes, idle.
- **Suite `gps-loss-wind-20261224-082810`: nothing flown, 2 rig errors in 33 s.** The ESP32-S3 dropped out in both runs, then about every 6 s (nine more restarts seen from 08:28:58 to 08:29:46). Every restart reports `poweron`, which says less than it seems to (see the boot-mode test below). The new cable and port did not cure it.

- **The ESP32-S3 fails on its own:** with the wires to the FC off, on USB only, it stayed up 29 s after being plugged in and then restarted every 3 to 6 s, always `poweron`; also with its port closed (nine connections in 35 s seen by Windows). So not the FC, its wiring or the harness. Suspects: the board's supply (regulator, USB connector, a solder joint) or its RST line. A longer first run and then shorter ones would fit something heating up; not checked.

- **Boot-mode test (USB only):** held in its built-in loader the board had no dropout from 08:58:28 to 09:04:20, nearly 6 minutes. Restarted into our firmware on the same connection it dropped out after about 150 s, and again about 16 s later. So the fault shows only with our firmware running: either the board cannot carry the load (the loop is busy all the time), or the firmware causes it. Two short runs, not proof.
- **`reset=poweron` is ambiguous:** a watchdog reset forced with `esptool` reports `poweron` too (2 of 2), a USB reset `usb`. In Espressif's `reset_reasons.h` power-on, brownout and the super watchdog share one code.

- **Not our firmware** (whether it is the board: see the next entry). Two test builds with none of our code, same USB connection, FC wires off: one that sleeps between prints ran 300 s without a restart; one that loops without pause ran about 5 minutes, then restarted eight times in 49 s (up 3 to 7 s each time); back to the sleeping one, 75 s without a restart. In the stand it failed only when the processor was kept busy, which our firmware does on purpose for frame timing. Which part fails (regulator, solder joint, chip) is not known. Firmware 0.3.0 is back on it.

- **PR-005, why landings miss the runway:** INAV can count its final-approach point as reached in the same moment as the turn point before it, and then lands from wherever it is. Replaying its rules (INAV commit `f1cd5c6f`) over 79 logged landings marks three flights: the two 155 m misses on 23 and TC-206's 49.6 m miss on 05 (`takeoff-20261223-175444`), the three largest of all. This replaces the explanation given further up (passed by bearing). INAV's fix of 23 Dec for the same symptom (#12176, not in our rc2) has another trigger and should not cure it, from the source. Not flown without a GPS loss yet.

- **Out of its base the same board is stable:** taken off the bench stand, no wires, same firmware 0.3.0, it ran 26 minutes without a restart (09:48 to 10:14). Every failing test today was made with it in the stand. So the board alone is not shown to be bad. Suspects now: the stand pressing RST or shorting a pin, heat, or a weak joint that handling has eased. Next check: back in the stand without wires.

- **Back in the stand, still without wires, the restarts returned:** first after 205 s, then every 4 to 7 s (10:52:12 to 10:52:38), always `poweron`. Nobody was asked to touch it. So the stand brings the fault on; how (RST, a shorted pin, heat, strain) is not known. To confirm: out of the stand once more.

- **The old ESP32-S3 is faulty and overheats.** Out of the stand again: 10 minutes without a restart (10:54 to 11:04), but hot to the touch, header pins included, with its BAT (charging) light on and no battery connected. A new board with the same firmware and work is not even warm and its BAT light is off. So the old board draws too much current; the stand probably only kept the heat in. Which part is not known (charging circuit suspected). Retired.
- **New ESP32-S3** (MAC `A0:F2:62:F1:AD:D0`, **COM10**, no pin headers): firmware 0.3.0, 20 minutes on USB alone without a restart. Then wired and in the stand, with the FC connected and powered: 20 minutes more (12:24 to 12:44), no restart, slightly warm.
- **Link check, FC disarmed:** three sets of stick values came back through `MSP_RC` within 1 us; over a 30 s hold, 120 reads with none wrong, 1636 telemetry frames with no CRC error, LQ 100. Both directions work. Commands and suites now say `--rx-port COM10`.
- **Firmware 0.3.1:** the main loop rests 1 ms per pass while the transmitter is off, so the board runs cooler between tests; nothing changes while transmitting. Link check repeated on the bench with the same result (120 reads, none wrong; 1635 telemetry frames; no late slots). The heat saved is not measured.
- The FC's `HWFAIL` arming blocker outside HITL is the GPS, which is not wired (`MSP_SENSOR_STATUS`: GPS unavailable, all others fine).

- **Suite `gps-loss-wind-20261224-124846`: all six flights flown, no rig errors, no ESP32-S3 restart.** Wind at T0 5.3 to 5.4 m/s from 312 to 313.
- **TC-205: 2 of 3 PASS.** The failure (`takeoff-20261224-125428`) was 335.7 m from the safehome when the hold began (limit 300), the same as this morning's 335 m; the other two 175 m. All three then landed beside runway 23 with GPS back: 155.4, 115.5 and 113.5 m off the centreline (not counted in TC-205). The PR-005 replay marks FINAL as skipped in all three, so the four TC-205 landings in wind today and the one on 23 Dec all missed; the same mission without a fault did not (2.4 m).
- **PR-005 shown without a GPS loss:** with GPS good throughout and no fault, INAV landed 154.8 m beside runway 23 after coming home from the northwest (`takeoff-20261224-144236`, loiter exit 140 deg, FINAL skipped in the replay). Coming from the northeast it left at 237 deg, skipped nothing and landed 0.7 m off (`takeoff-20261224-143756`). New missions `pr005-ge99-northeast` and `-northwest`.
- **PR-005's workaround failed:** with `nav_fw_wp_turn_max_lead_time` 4000 on the FC (`configs/applied/2026-12-24-skystarsf722hdpro.txt`) the northwest mission landed 198.3 m off (`takeoff-20261224-145537`), the northeast one 0.2 m (`takeoff-20261224-150127`). FINAL was skipped from 205 m, outside the 128 m the explanation allows.
- **The blackbox shows why:** flown again at 4000 (`takeoff-20261224-151720`, 202.6 m off), INAV's target was FINAL for 13 ms and then LAND, 208 m from FINAL. That matches the defect INAV fixed in #12176. At 6000 again: 152.0 m off (`takeoff-20261224-152143`). The setting is back to 6000 (`configs/applied/2026-12-24-skystarsf722hdpro-2.txt`).
- **INAV's fix is not enough:** on nightly 20261223.554 (`9af67f8`, has #12176) the northwest mission still missed by 133.3 m at the default 6000 (`takeoff-20261224-161058`, FINAL dropped after 13 ms, 128 m away) and landed 1.1 m off at 4000 (`takeoff-20261224-161740`). Both as expected beforehand. Repeated twice each: 129.6 and 111.8 m off at 6000, 0.3 and 0.4 m at 4000, so 3 of 3 each way. Issue draft for INAV in `docs/problem-reports/`. The FC is back on rc2 (`f1cd5c6f`) with our configuration and 6000 (`configs/applied/2026-12-24-skystarsf722hdpro-7.txt`, same as before apart from self-calibration and the unused landing slot 8); receiver link checked. Both firmware files are in `runs/firmware/` (not in git).
- **Harness fix:** if INAV disarms below 1 m/s before the harness has seen 0.5 m/s, that moment now counts as the stop. Two good landings (`takeoff-20261224-162615`, `-164444`) had failed `grade-landing` on it; their logs are unchanged.
- **Blackbox:** the flash was full of old logs; saved to `runs/blackbox/` (not in git) and erased. One flight of 5 minutes takes about 15.7 MB of the 16 MB at `blackbox_rate_denom` 2, so it needs erasing before every flight that matters. It holds INAV's own position, target and wind estimate: what TC-206 needs. The FC's USB port locked up while the full flash was being read to its very end; a replug cured it. It locked up again on the first read after the TC-206 flight, so reading to the end was not the cause; both times rc2 had just filled the flash.
- **TC-206: 0 of 3 PASS.** Home, held and down on the estimate, sinking 1.8 m/s, but 326, 437 and 428 m left of the runway line (as seen from 05), and INAV did not disarm by itself. The harness disarmed at the end.
- **Probable cause of the TC-206 misses: our wind profile.** Left is where the wind comes from. INAV presumably goes on correcting for the wind it last measured with GPS, but below about 110 m the wind is gone (D-047). It was 78, 82 and 74 s from there to the ground: at 5.3 m/s about 415, 435 and 390 m, close to the misses. In calm air the same landings were 5 to 50 m off. Not proven: INAV's wind estimate and position are not logged. Real wind drops near the ground too, but not to zero, so these numbers should not be read as INAV's normal error.
- **TC-206 with the blackbox on (`takeoff-20261224-174004`, rc2, same wind, first flight after an FC start): 76 m left, not disarmed by INAV, every other check PASS.** INAV's own position and wind against truth (within 1.1 m rms while GPS was on):
  - INAV's wind estimate froze when GPS was lost, as `wind_estimator.c` says it should with an estimated fix. It froze at 2.1 m/s; the real wind was about 5.
  - Its position therefore drifted about 3 m/s towards the wind aloft (176 m at most) and about 2 m/s back once the real wind had stopped. 58 m was left at touchdown.
  - The miss itself is PR-005: FINAL was the target for 21 ms, 156 m away. By its own estimate INAV came down about 134 m left of the line; the drift made that smaller, not larger.
  - No disarm: standing still, INAV still believed it was moving at 2.1 m/s, the frozen wind. The landing detector wants less than 1 m/s (default sensitivity). This should happen after any landing without GPS if the frozen wind is above 1 m/s, whatever our wind profile.
  - INAV's estimate builds up slowly in the first flight after a start (1.8 to 2.1 m/s after 80 s in two logs) and faster in a later one (4.4 m/s in one log). The three misses of 326 to 437 m were later flights, so a frozen wind of 4 to 5 m/s and a larger drift in the calm air are likely there. Not logged, so inferred.
- **TC-206 in a wind down to the ground (D-048), after a warm-up flight: much closer, still FAIL.** 5 m/s from 40 deg, straight down runway 05; three flights without restarting the FC:

  | Run | GPS | Touchdown off the centreline | Disarm |
  | --- | --- | --- | --- |
  | `takeoff-20261224-192218` (warm-up) | on | 5.6 m | INAV, 2.7 s after the stop |
  | `takeoff-20261224-192720` | lost at T0 + 40 s | 42.0 m | INAV, still rolling at about 3 m/s |
  | `takeoff-20261224-193758`, blackbox | lost at T0 + 40 s | 13.3 m | not by INAV |

  - From the blackbox of the last one: INAV's wind froze at 4.9 m/s, close to the real 5, and its position stayed within about 25 m of truth over 172 s without GPS. At touchdown it was about 21 m off across the runway: INAV believed it was about 8 m right of the line, truth was 13 m left. So this miss is the estimate's.
  - FINAL was skipped here too (27 ms, PR-005), but 1.1 km before the landing point and with the runway line still caught in time.
  - Disarm: rolling out, INAV believed 5.6 m/s when it was 8.0. Without GPS its speed is airspeed minus the frozen wind, and near the ground the wind is only about 2 m/s. Taking 4.9 from the airspeed gives about 0.3 m/s for the first flight when it disarmed at 3 m/s, and about 2.7 m/s backwards for the second one standing still, which is over the detector's 1 m/s. The log ends before the stop, so those two numbers are worked out, not logged.
  - The first flight's 42 m is not explained: it was not logged.
  - The FC's USB port locked up at the log copy again: three times out of three on rc2 after a flight filled the flash, never on the nightly. A replug cured it each time.

- **Suite `gps-loss-headwind-20261224-200612`: TC-206 landed on the runway twice, FAIL only on the disarm.** FC restarted first, then the warm-up (5.9 m off with GPS). No blackbox (flash full).

  | Run | Touchdown off the centreline | INAV disarmed at |
  | --- | --- | --- |
  | `takeoff-20261224-201625` | 3.5 m | 2.6 m/s ground speed, 4.7 m/s airspeed |
  | not flown | rig error | |
  | `takeoff-20261224-202142` | 4.1 m | 3.2 m/s ground speed, 5.3 m/s airspeed |

  - So in this wind 3.5, 4.1, 13.3 and 42.0 m so far. Why they spread is not known.
  - **INAV disarms while the aircraft is still rolling:** three of four landings, at 4.7 to 5.3 m/s of airspeed. That is within 1 m/s of a frozen wind of 4.9 m/s, as the explanation above predicts. The fourth slowed down faster and never disarmed.
  - **Rig error:** X-Plane's reset left the aircraft at 34 deg and the start check (D-035) wants 40 within 5. Not the wind: over 27 runs of 23 and 24 Dec with the wind set by the harness, the parked heading was 35.0 to 38.6 deg, so the check has had almost no room all along.

### Next

- TC-206: more landings in this wind, one of them logged, then decide with the owner whether 7.6 m is a fair limit for a landing on the estimate.
- Problem report for INAV's disarm on the frozen wind (F722, rc2): needs one stop without GPS in a blackbox log.
- Start check: a crooked start now makes the harness reset X-Plane again (D-049). Tested offline only, X-Plane was closed: watch the first run.
- For the logged TC-206: `blackbox_rate_denom` 2 to 4, so that the log covers the stop (FC save and reboot, then a warm-up flight).

Bench at the end of the day: FC on rc2 with the test configuration (`configs/applied/2026-12-24-skystarsf722hdpro-7.txt`), blackbox flash full (its last log, `takeoff-20261224-193758`, is saved); ESP32-S3 on COM10 with firmware 0.3.1.
- TC-205: why the hold sometimes starts 335 m out and sometimes 175 m.
- PR-005: post the issue (owner).
- Takeoff steering, and TC-206's sideways error, as below.

## 2026-12-23 (evening): First flights home without GPS, calm air

FC back on the G1 test setup (`configs/applied/2026-12-23-skystarsf722hdpro-5.txt`, identical to the 18 Dec snapshot). Surfwing, GE99 runway 05, measured wind 0.38 to 0.41 m/s.

- **Setup check:** TC-101 PASS (`takeoff-20261223-155244`). The TC-205 mission without a fault (`takeoff-20261223-161714`) flew all five waypoints, never below 199 m AGL, and landed; `grade-mission` fails only on 55.6 deg of bank in the first turn (waypoint 1 was 83 deg off), long before TC-205's GPS loss.
- **TC-205, 3 of 3 PASS** after D-046 (suite `gps-loss-calm-20261223-161823`; two failed as flown, on bank in the hold only). GPS lost 1.4 km out, turned back at up to 1.78 km, hold reached 74 to 75 s after the loss, true position within 195 m of the safehome in the hold, altitude within 0.5 m.
- **TC-206, 1 of 3 PASS.** All three came home, held 30 s, landed and disarmed by themselves after 153 to 156 s without GPS, sinking 1.8 m/s. The touchdown point varies:

| Run | Right of the centreline (m) | Past the 05 threshold (m) | Verdict |
| --- | --- | --- | --- |
| `takeoff-20261223-164129` | 19.5 | 908 | FAIL |
| `takeoff-20261223-175444` | 49.6 | 629 | FAIL |
| `takeoff-20261223-175949` | -4.6 (left) | 828 | PASS |

- **Rig fault:** in the second TC-206 flight of the first suite the ESP32-S3's USB port (COM3) failed after 120 s (`ClearCommError`), the first time in a suite. The next run found the FC still armed, disarmed it and stopped, as designed. Nothing in the Windows logs; cause unknown. Flown again in suite `gps-loss-calm-refly-20261223-175032` without a dropout.
- **D-046:** bank check ends at the hold; TC-206's touchdown is judged against the runway.

- **Suite `gps-loss-wind-20261223-182057`: no takeoff** (5 INVALID, 1 ERROR). With 5 m/s from 310 aloft X-Plane gives 2.2 m/s at the runway; the aircraft swung left past the 30 deg limit in the takeoff roll. In calm air it already swings 24 to 25 deg, with at most 7 % rudder against it (yaw stick limit 300 us, `yaw_rate` 3).
- **First TC-205 in wind: PASS** (`takeoff-20261223-194313`), with the runway calm: X-Plane's `sim/weather/region` layers at 0 m/s at 900 m MSL and 5 m/s from 310 at 960 m, written over the Web API by a scratch script. `reset_flight` restores the preset wind, so they must be written after each reset. Wind at T0 5.3 m/s from 312. Flew home about 100 m further downwind than in calm air (110 to 130 m right of the runway line, calm 13 to 46), hold reached 66.7 s after the loss, at most 202 m from the safehome; bank in the hold 55.7 deg (calm 45).
- **Its landing, with GPS back, touched down 155 m beside the runway.** INAV landed on 23, reached the final about 380 m off the line and was still closing on it at 25 deg at touchdown. Not known: GPS loss, the wind aloft and calm below, or the runway 23 pattern itself. Needs the same flight without a fault.

### Next

- Write the wind layers from the harness after the reset, then a TC-205 flight without a fault in that wind, then `gps-loss-wind`.
- Takeoff steering: more rudder in the roll, as a job of its own.
- Compare INAV's estimate with truth through the TC-206 landings to see where the sideways error builds up.

## 2026-12-23: Review of the results, and two GPS-loss tests prepared

No harness flights; three by hand with the Simple Cub.

- **Checked in the logs, GPS loss (TC-201):** with `gps-fix-estimation` the return home goes to the safehome, not the arming point 584 m away. RTH began about 340 m from the safehome, a trip of about 18 s, and GPS came back about 4.5 s into the 30 s hold, so no landing has been flown without GPS.
- **TC-302 shows detection only:** true airspeed stayed between 31.7 and 32.4 m/s in all five G1 runs (limits 15 and 45), with no visible upset. Check how INAV uses airspeed in our configuration before flying TC-301 and TC-303.
- **Prepared offline, not flown:** TC-205 (GPS lost 1.4 km out, in a crosswind) and TC-206 (GPS never back), `missions/tc205-ge99-far.mission`, suites `gps-loss-calm` and `gps-loss-wind`, the grader `grade-estimate`, faults to the end of the run (`+end`) and the wind check (`--wind`) (D-044).
- The new grader on logged flights: the five G1 runs of TC-201 pass (168 m from the safehome when the hold starts in `203417`), three runs from before `gps-fix-estimation` fail.
- **The Surfwing is not a flying wing to X-Plane:** its `.acf` has a straight wing with ailerons and a tail about 0.75 m behind it with elevator and rudder. The requirements still call it a flying wing.
- **Simple Cub started** (`aircraft/simple-cub/`, D-045): 3D object and Plane Maker values from the Flite Test plan, 750 g all-up. Span computes to 963 mm (published 965) and wing area to 19.0 dm2 (published 19.5). `make_acf.py` fills a blank Plane Maker aircraft; the power system is a 1200 kV motor on 3S with an 8x6. Plane Maker opened and saved it, with two surprises, both corrected in the script: it twists the propeller for the design speed (now the pitch speed, so an 8x6 stays an 8x6), and it reset the wheel springs so soft that the fuselage would rest almost on the ground. In X-Plane it stands still on GE99 runway 23, 22.2 deg nose-up (calculated 22.1). INAV settings prepared in `variants/airframe-simple-cub.txt`, applied on 23 Dec for hand flying, every setting read back (`configs/applied/2026-12-23-skystarsf722hdpro.txt`). The first try would not arm: the variant's four-servo mixer needs more outputs than this board has (`PWMOUT`; two servos beside the motor), so the variant no longer sets a mixer; corrected and applied again the same day (`configs/applied/2026-12-23-skystarsf722hdpro-2.txt`). 17 s into that session the FC also missed 9 frames, went back to calibrating and lost its accelerometer calibration (`CAL`, `ACC`, `NAV`), probably a stick command (INAV saves settings on some stick corners at zero throttle), not confirmed. `pixi run bridge` now prints what blocks arming. For flying by hand, `variants/radio-inav-fw.txt` follows the channels of the GX12's INAV-FW model (`--rx elrs` only).
- **Simple Cub's first flight** (by hand through INAV, `runs/bridge-20261223-151118`, about 100 s in the air): INAV's RTH held about 50 m within a metre at 18 m/s on 1490 throttle. Pilot: nose-down on takeoff and landing, nosed over at touchdown. Log: before takeoff ANGLE held 46 % down elevator, levelling the 22 deg ground attitude; the elevator was neutral at 18 m/s but needed 20-40 % up at 13-15 m/s, and full stick could only give about 46 % (`pitch_rate` 4 with `fw_ff_pitch` 180). It touched down 4.7 deg nose-low at 12.5 m/s and tipped over the wheels. Changed, not flown: tail incidence -1.5 deg and the pilot's eye above the wing (installed in X-Plane); `pitch_rate` 7, `fw_i_pitch` 10 and `nav_fw_cruise_thr` 1350 in `airframe-simple-cub` (applied the same day, `configs/applied/2026-12-23-skystarsf722hdpro-3.txt`).
- **Simple Cub's second flight** (`runs/bridge-20261223-152640`, armed 289 s): takeoff in MANUAL, touch-and-goes, rolls and loops, a landing on the wheels at 11 m/s. The tail trim worked: the elevator is now neutral at about 14 m/s, not 18. POSHOLD held height within 1.3 m and 0.4 m in two holds, at 15 m/s on 1350 throttle. Pilot: handles well, rudder mushy; full stick gave only 19 % rudder. Changed in `airframe-simple-cub`, applied the same day (`configs/applied/2026-12-23-skystarsf722hdpro-4.txt`): `yaw_rate` 12 (was 3), `nav_fw_cruise_thr` 1300.
- **Simple Cub's third flight** (`runs/bridge-20261223-153810`; the pilot disarmed twice in the air on purpose): rudder reached 76 % in ACRO, pilot happy with it. The blocked cockpit view was X-Plane's 2D panel (Ctrl+W hides it). Cruise throttle 1300 did not slow POSHOLD (15 m/s, INAV sent about 1390) and RTH, engaged at 31 m, climbed straight ahead at 0.7 m/s towards its 50 m, flying from 606 to 762 m from home before the pilot took over (`nav_rth_climb_first = ON`). `airframe-simple-cub` is back to 1350, **not on the FC yet**. Open: INAV seems to ask for 7-9 deg more nose-up than the Cub flies in nav modes; a complete RTH has not been flown at the new settings.

### Next

- Simple Cub: check that the controls move the right way, fly it by hand through INAV, autotune, then fly the standard takeoff (needs the ESP32-S3 receiver back). Set its throttle, feed-forward and airspeeds from the logs.
- Check `missions/tc205-ge99-far.mission` against the terrain on a map, fly it once without a fault, then `gps-loss-calm`, then `gps-loss-wind`.
- Watch the first TC-206 by eye: nobody has seen what INAV does after the hold without GPS.

## 2026-12-21: G1 flown on the current configuration; TC-000 graded for the first time

FC as on 18 Dec: baseline + `autoland-ge99` + `gps-fix-estimation` (`configs/applied/2026-12-18-skystarsf722hdpro.txt`), ESP32-S3 receiver. X-Plane restarted on runway 23: the first suite try stopped at the start check before arming (2 rig errors, `suite-g1-20261221-161754`); reloaded on runway 05.

### Suite `g1` (20 runs, `runs/suite-g1-20261221-162032`)

- `--check-config`: `diff all` matched the 18 Dec snapshot (the first try; the second skipped it).
- **TC-002 5 of 5, TC-302 5 of 5, TC-001 5 of 5 PASS.**
- **TC-101: 4 FAIL, 1 INVALID.** Each failure on one check only: bank 45.6 to 46.2 deg (limit 45), every time while entering the 30 s hold above home (nav state 11, LAND_SETTLE) that D-041 added to every failsafe RTH. On the way home bank stayed at or below 35.6 deg. Failsafe and RTH 0.72 to 0.84 s after the cut, heading home after 13.9 s, never below 44 m, landed and disarmed by INAV.
- The INVALID run (`takeoff-20261221-170957`) lost X-Plane truth for over 0.5 s, 4 s after failsafe; X-Plane did not crash. Cause unknown, like run 1 of `mission-sensors` on 18 Dec.

### Changes

- **D-042:** TC-101's bank check ends at the hold above home or the landing pattern, whichever comes first; the hold's bank is recorded. The altitude floor still runs to the landing pattern. Regraded, the four failures pass.
- **D-043, TC-000 grader** (`harness/rig_grade.py`, `pixi run grade-rig`, suite grader `rig`): loop rate in the slowest 5 s, no unanswered frame, FC attitude within 2 deg of truth, timestamps in order, 60 s of level flight in NAV CRUISE at 200 m AGL, disarmed at the end. Without `--use-imu` the attitude check proves our encoding and frame pairing, not INAV's AHRS (TC-004).
- Suites `g1` and `g1-refly`.

### Suite `g1-refly` (10 runs, `runs/suite-g1-refly-20261221-172156`)

- **TC-000 5 of 5 PASS**, its first runs: 50.00 Hz in the slowest 5 s, no missing frames, attitude within 0.05 deg, bank at most 1 deg, at least 199.7 m AGL. Round trip 5.8 ms typical, 11.3 ms worst.
- **TC-101 5 of 5 PASS:** failsafe 0.72 to 0.84 s after the cut, bank 35.6 deg to the hold, 45.8 to 46.0 deg in it (recorded), at least 44.5 m AGL, landed and disarmed by INAV each time.
- Both suites ran on `1755e9f` plus the uncommitted changes that became `205a665`.
- **G1 is met:** TC-000, TC-001, TC-002, TC-101, TC-201 and TC-302 each passed 5 of 5 unattended on the current FC configuration.

### Next

- Fly the GPS-loss tests in wind (bank margin 2 to 3 deg in calm air).
- Unflown suites: `arming-modes`, `degraded-link`, `sensor-faults-2` (TC-301 and TC-303 wait for the altitude check of `missions/tc301-ge99-climb.mission`), `imu`, `battery-actuator`.
- Draft the upstream INAV reports for PR-002, PR-003 and PR-004.
- Find the cause of the X-Plane truth dropouts.

## 2026-12-18: Next test rounds prepared offline (RC link, missions, sensor faults)

Nothing in this entry has flown yet. All of it runs offline: `pixi run check` passes with 222 Python tests and 66 firmware tests.

### Done

- **Housekeeping.**
  - `main` fast-forwarded to `runway-takeoff`.
  - Suites can name report-only graders (`report = [...]`): TC-101 now counts only its own checks, and its landing is shown as "not counted".
  - Link runs read FC modes every 0.1 s (was 0.2 s); the link-loss grader reads the period from the run.
  - Every run records the harness commit and the `configs/applied` snapshot; `pixi run suite --check-config` compares `diff all` once before the suite (D-028, SYS-CFG-002 amended).
- **RC link round** (D-025): `--program outage --outage-ms N [--outage-count K --outage-gap-ms G]` and `pixi run grade-outage`. New TC-103 (outage sweep), TC-104 (packet rates), TC-105 (telemetry on/off), TC-106 (flapping link); TC-102 made concrete. `--elrs-tlm` sets the ESP32-S3 telemetry ratio. Suites `rc-outage-sweep` (19 runs) and `rc-link-settings` (15 runs).
- **Mission round** (D-026): `harness/mission.py` uploads an mwp mission over MSP with read-back; `--program mission --mission FILE` flies it in NAV WP; `pixi run grade-mission`. New `missions/tc001-ge99-box.mission`: 1.2 km along runway 05, 300 m to the northwest, 80 m above home, first waypoint 85 m from the takeoff spot (INAV refuses to arm over 100 m).
- **Sensor-fault layer** (D-027): `bridge/faults.py`, `--fault KIND@START+DURATION[:ARGS]` timed from T0 (`gps-loss`, `gps-timeout`, `gps-jump`, `pitot-fail`, `pitot-freeze`); the bridge polls `MSP_SENSOR_STATUS` in fault runs; `pixi run grade-fault`. Suite `mission-sensors` (14 runs: TC-001, TC-201, TC-202, TC-302).
- **Checked in INAV 10 source:** a failsafe RTH does not clear on link return while the sticks are within `failsafe_stick_threshold` (default 50 µs); waypoint upload rules and the 100 m first-waypoint arming check; `HITL_PITOT_FAILURE` makes the pitot UNHEALTHY after 500 ms.

### Later the same day: a second round, all four groups the owner picked

Still offline only; `pixi run check` passes with 261 Python tests and 66 firmware tests.

- **Sensor faults** (D-032): `pitot-drain`, `gps-drift`, `gps-sats`, `bat-sag`, `gyro-drift` and `acc-bias`, some ramped from their start. TC-203, TC-204, TC-301 (pitot frozen in a climb, new `missions/tc301-ge99-climb.mission`), TC-303, TC-401, TC-402, TC-601, and the TC-004 rig check for `--use-imu`. `--battery-v` simulates a 3S battery; the bridge reads its state from `MSP2_INAV_ANALOG`. New variant `battery-sim` (`feature VBAT`), not applied.
- **Arming and modes** (D-031): `--ground-checks` (TC-107) runs arming checks on the runway and ends the run; `--program modes` (TC-108) steps through every mode, priority, the FAILSAFE switch, switch chatter and the ARM switch dropped in flight. `pixi run grade-modes`.
- **Degraded link** (D-029): `--link-fault` holds an ESP32-S3 fault (`DROP`, `BURST`, `CORRUPT`) or a channel fault (`set`, `glitch`, `noise`, `swap`) in place of an outage; `--expect` says whether INAV should fail safe. TC-109 to TC-112.
- **Actuator** (D-030): `--actuator-fault jam@START+DURATION:SURFACE,DEG` takes over X-Plane's control surfaces and holds one; `pixi run surface-probe` measures the surface map first. TC-501.
- **Checked in INAV 10 source:** no low-battery RTH (only warnings); the HITL voltage needs `feature VBAT`; fewer than `gps_min_sats` (6) is no fix; ARM switch disarms after 250 ms and never in failsafe; in-flight rearm within 5 s of a switch disarm; ten ARM flips in 10 s force an emergency arm; a nav switch other than ALTHOLD blocks arming; a flight channel outside 885 to 2115 us makes the frame invalid.
- New suites: `arming-modes` (5 runs), `degraded-link` (27), `sensor-faults-2` (12), `imu` (6), `battery-actuator` (4).

### Review fixes before flying (D-033)

- TC-601 passed with no battery simulated, and TC-501 with a jam that did nothing: both now have to show the fault itself.
- TC-112's 2159 us values never reached the FC at 150 Hz (ELRS clamps them): those runs use `100F`, and `pixi run takeoff` refuses the combination.
- TC-108's switch-chatter and in-flight rearm steps matched at 0.00 s: they now wait for the chatter to stop and for the disarm.
- The surface probe read wings 0 to 7, but the Surfwing's surfaces are on 8 to 18: it now reads all 48 (D-034). The model has separate ailerons and elevators, so TC-501 jams an aileron, not an elevon.
- TC-301 and TC-303 outlasted the climb: they now run from 20 to 45 s after T0, and the grader checks that the fault stayed on the climbing leg (D-034). The timing is an estimate until TC-001 flies.

### First flight of the outage program

- `--program outage --outage-ms 8000` by hand (`runs/takeoff-20261218-150332`): `grade-outage` PASS. Failsafe and NAV RTH 0.84 s after the cut, failsafe held with the link back and the sticks centred, cleared 0.08 s after the stick moved.
- The first `rc-outage-sweep` stopped at `--check-config` before flying: the FC had stored its own `gyro_zero_*` and `ins_gravity_cmss`. The check now ignores those four (D-028).
- `rc-outage-sweep` (`runs/suite-rc-outage-sweep-20261218-151038`): TC-102 5 of 5 PASS, TC-103 13 of 13 flown PASS. Run 1 (300 ms) was INVALID: it started while the FC was still rebooting after `--check-config`. The suite now waits until the FC answers MSP, and the refly passed (`runs/suite-rc-outage-refly-300ms-20261218-153544`).
- Where failsafe starts: none at 300, 500 and 600 ms (2 runs each); one of two at 700 ms; always at 800 ms and above. It came 0.72 to 0.86 s after the cut (limit 1.0 s; FC modes are read every 0.1 s), and cleared within 0.08 s of the stick moving.
- These runs used `98aad77` plus uncommitted changes (the D-034 fixes and the `--check-config` fixes), none of them in the outage program or its grader.
- The suite summary now has one row per test, not one per suite entry.
- `rc-link-settings` (`runs/suite-rc-link-settings-20261218-153811`): 15 of 15 PASS (TC-104 7, TC-105 4, TC-106 4). Failsafe 0.70 to 0.88 s after the cut at every packet rate. Ten 0.6 s dropouts with 0.4 s gaps never triggered it.
- TC-105's failsafe-clear times cannot show the telemetry difference: the program always waits 5 s with the sticks centred after the link returns. The ESP32-S3 log does: it reconnected 0.02 to 0.03 s after the outage with telemetry on, 0.9 and 1.15 s after with it off. The grader does not read this yet.
- All flights on 18 Dec so far started on runway 23 (34.919425, -83.454160), not 05 as on 17 Dec. The first TC-001 attempt was refused before arming: WP1 was 1416 m away.
- The TC-001 box is now level at 200 m above home, to clear the hills on INAV's terrain map, and its runs hand over at 200 m. TC-201 to TC-204's fault times (25 s after T0) still belong to a 60 m handover: reset them from the first TC-001 flight.
- TC-001, first flight (`runs/takeoff-20261218-160751`): not valid. It started on a parking spot beside runway 05, with INAV's home still on runway 23. `pixi run takeoff` now checks the start (D-035).
- TC-001 from runway 05 (`runs/takeoff-20261218-161914`): flown in order and landed on 05, altitude within 0.5 m on the judged legs, at least 199 m above ground; X-Plane's ground is flat under the whole box. `grade-mission` FAIL: cross-track 168 m, bank 55.7 deg. `grade-landing` FAIL on one check: stopped 9.2 m off the centreline (limit 7.6).
  - Leg 1: the aircraft reaches WP1 flying 233 deg and has to turn back to 40 deg. It is back within 10 m of the leg only about 62 s after T0, 6 s before WP2.
  - Last leg: from about 530 m before WP4 INAV leaves the line to join its loiter circle there (`navigation_fixedwing.c`, `loiterApproachActive`) and passes WP4 about 115 m abeam. Same on both flights.
  - Bank peaks 2.8 s after T0, when NAV WP takes over from the POSHOLD circle. Same on both flights; cause not traced.
- TC-001 box reversed (WP1, northwest corner, up the far side, back down the runway; 5 waypoints): WP1 is now about a 90 deg turn. Flown once (`runs/takeoff-20261218-162622`): within 3 m of the WP2-WP3 leg from 38 to 58 s after T0. `grade-mission` still FAIL on two checks: cross-track 15.3 m (limit 15) on the 300 m WP1-WP2 leg, which is all turn at a 150 m radius (now recorded, not judged), and bank 55.6 deg at 2.8 s after T0, as before ([PR-002](problem-reports/PR-002-bank-overshoot-loiter-to-mission.md), still judged).
- The mission grader no longer judges the last 600 m before the final waypoint, where INAV joins its loiter.
- TC-201 to TC-204 now start 40 s after T0. Graded at those times, the fault-free flight passes all four; before that TC-202 failed it at 190 m, because its cross-track check counted the turn onto the next leg.
- TC-301 and TC-303 still fly the old box, so their first turn is the same reversal at WP1 and their fault times are not confirmed. Do not run `sensor-faults-2` before that is checked.

### Before the first flights

- `battery-actuator` needs two bench steps first: apply the `battery-sim` variant (with `autoland-ge99`), and run `pixi run surface-probe` and check that surface 0 is an aileron (`aileron1_deg[8]`).
- `imu`: if TC-004 fails, INAV's own AHRS does not cope with our gyro and accelerometer conventions yet; fix that before reading TC-401 and TC-402.
- Look at the TC-301 climb mission on a map too (160 m above home).
- Fly one run of each new program by hand first (`pixi run takeoff ... --program outage --outage-ms 8000`, `--program mission`, `--fault pitot-fail@15+30`) before the suites.
- Every envelope number in the new graders is a guess.

### `mission-sensors`, first try (14 runs, `suite-mission-sensors-20261218-162904`)

- **Valid: 5 runs.** TC-302 passed 3 of 3. TC-001 run 3 failed on bank only (55.6 deg, PR-002). TC-201 run 1 is logged INVALID (600 s limit) but its fault was flown: it fails on altitude (86.9 m) and on the mission not resuming ([PR-003](problem-reports/PR-003-no-landing-after-mission-fallback.md)).
- **Lost: 9 runs.** Run 1: X-Plane sent nothing for over 0.5 s, cause unknown. Run 2 (graded FAIL) and runs 8 to 14 started with the FC still armed from the run before. Do not use run 2's grade.
- **Fixed** (D-037): runs always end disarmed, and refuse to start armed or airborne.
- **Next flight** (`takeoff-20261218-171025`): mission as before (bank only), but the landing circled down off the runway. Our twelfth upload since boot had hit an INAV bug that wipes the autoland approaches ([PR-004](problem-reports/PR-004-mission-uploads-wipe-autoland.md)); worked around (D-038).

### `mission-sensors` refly (10 runs, `suite-mission-sensors-refly-20261218-171528`)

- **TC-001:** 2 of 2 fail on bank only (55.6 deg, PR-002).
- **TC-202:** 3 of 3 PASS: 40 m off the leg after a 50 m jump (limit 60).
- **TC-201 `gps-loss`:** 3 runs, the same as the first: 84 to 87 m lost and the mission not resumed (PR-003). Logged INVALID because the landing step did not accept INAV's autoland as RTH (fixed); `grade-fault` fails all three.
- **TC-201 `gps-timeout`:** the 2 runs (one FAIL, one PASS) do not count. The fault set INAV's timeout flag but kept sending positions, and INAV navigated on them. The fault now sends no GPS data.
- **TC-201 after both fixes** (3 runs, `suite-tc201-refly-20261218-180057`): 2 `gps-timeout` and 1 `gps-loss`, all FAIL alike: 86 to 88 m lost, mission not resumed, bank (35 deg) and lowest height (104 m) fine. With no GPS data the two faults look the same to INAV. All three landed and disarmed by themselves after the RTH was selected again.
- **Total for TC-201 today:** 7 valid flights, 7 FAIL. INAV stops the motor about 14 s into the loss and comes down at about 5.5 m/s, so from 200 m a loss of roughly 50 s would reach the ground (extrapolated, not flown).
- **TC-201 and TC-204 now expect the return home**, not the mission resuming (D-039). The 7 flights regraded: RTH and home pass in all of them, and all still FAIL on the height lost.
- **TC-001 bank overshoot explained** ([PR-002](problem-reports/PR-002-bank-overshoot-loiter-to-mission.md)): INAV places the first turn's circle as if the turn had started before the corner, so the aircraft begins about 50 m outside it and banks to the 55 deg ANGLE limit to get back. Replaying INAV's law on the logs gives the same peak in all seven flights.
- **TC-001 split** (D-040): TC-001 now starts the mission once the loiter heads for WP1; the old start is TC-005. One flight each (`suite-tc001-split-20261218-194605`): TC-001 PASS, its first, at 35.7 deg of bank; TC-005 FAIL on bank only (55.5 deg), as expected. Both landed and disarmed; landings still miss the centreline limits (reported only). TC-001's 5 of 5 for G1 is still to fly.
- **TC-201 height loss explained** (INAV 10.0.0-rc2 source; no flights). INAV behaves as configured, so there is no problem report:
  - Without GPS the position's uncertainty grows 1 m every second. About 9 s in it passes `inav_max_eph_epv` (10 m), and `nav_position_timeout` (5 s) later INAV starts its emergency landing: motor at `failsafe_throttle` (off) and up to 5 m/s of descent (`nav_emerg_landing_speed`). That is the 14 s seen in every flight.
  - `inav_allow_dead_reckoning`, the variant we had planned for this, does nothing here.
  - `inav_allow_gps_fix_estimation` is the setting for it: INAV estimates its position from heading, airspeed and wind, and starts a failsafe RTH 7 s into the loss.
  - Predicted for TC-201: RTH at T0 + 47 s and home at about T0 + 64 s, before GPS returns at 70 s. INAV would then descend to land on the estimate alone, so the variant also holds above home for 30 s (`nav_rth_fs_landing_delay`).
- **Applied the `gps-fix-estimation` variant and flew TC-201 with it** (`configs/applied/2026-12-18-skystarsf722hdpro.txt`; only its two settings differ from the previous snapshot):
  - `gps-loss`, `takeoff-20261218-200625`: PASS. Failsafe RTH 7 s into the loss, above home at T0 + 65 s, altitude within 0.4 m during the loss, 30 s hold, then autoland and disarm. Bank peaked at 43.0 deg up to 30 s after the fault (limit 45), and at 55 deg later, in the descending landing loiter, which TC-201 does not judge. The landing missed the centreline limits again (8.0 m at touchdown, 9.2 m at the stop).
  - `gps-timeout`, `takeoff-20261218-200911`: **INVALID**. X-Plane crashed (`VK_ERROR_DEVICE_LOST`) in the hold after GPS had returned; Windows logged a new NVIDIA display driver (610.88 to 621.47) being installed at that moment. Up to then it flew like the first one.
  - `gps-timeout` reflown, `takeoff-20261218-201813`: PASS, with the same sequence and times. Altitude within 0.4 m during the loss, bank 42.0 deg up to 30 s after the fault. Landing 7.5 m and 10.5 m off the centreline.
  - TC-204 with the same configuration (`gps-sats@40+30:4`), `takeoff-20261218-202828`: PASS, the same sequence. INAV treats 4 satellites as a lost fix although the fix flag stays set. Altitude within 0.4 m, bank 42.6 deg up to 30 s after the fault. Landing 7.5 m and 10.8 m off the centreline.
  - **TC-201 passed 5 of 5 in one unattended suite**, as G1 asks (`runs/suite-tc201-g1-20261218-202936`): three `gps-loss` (`203417`, `203903`, `204348`) and two `gps-timeout` (`204830`, `205315`). Altitude within 0.5 m during the loss, bank 40.5 to 42.7 deg up to 30 s after the fault (limit 45), above home at T0 + 65 to 66 s, landed and disarmed each time. Calm air, as before. The landings, not judged here, were 6.2 to 7.5 m off the centreline at touchdown and 9.9 to 10.8 m at the stop, and bank reached 55 deg in the descending landing loiter.
  - The test phase now ends about 5 s after the fault, inside the 30 s bank window, so `grade-fault` missed the rest of it. Its bank checks now read on into the landing phase; the other checks still read the test phase only.
  - Calm air and a perfect simulated airspeed flatter the estimate: this says nothing about drift in wind.
- The truth dropout in run `163028` (same day) was X-Plane's window being resized: its log shows two resizes 14 s apart, and the truth gaps match them. Leave the window alone during runs.
- The mission program no longer ends a return home while the fault is on, and `grade-fault` counts INAV's autoland as part of the return.
- The FC's firmware, `f1cd5c6f`, is INAV's tag `10.0.0-rc2`. The code behind PR-002, PR-003 and PR-004 was read in that version.

### Where we stopped

- Branch `main`, pushed. Nothing is running.
- FC: baseline + `autoland-ge99` + `gps-fix-estimation` (`configs/applied/2026-12-18-skystarsf722hdpro.txt`), ESP32-S3 receiver active. Every failsafe RTH now holds above home for 30 s before it lands.
- X-Plane: NK FPV Surfwing on GE99 runway 05, calm, NVIDIA driver 621.47. Leave its window alone during runs, and install no driver updates.
- G1 (5 of 5 unattended):

| Test | Stands at |
| --- | --- |
| TC-201 | **Done**, 5 of 5 on the current FC configuration |
| TC-001 | 1 of 1 from the aligned start, on the previous configuration |
| TC-302 | 3 of 3, on the previous configuration |
| TC-002 | 3 of 3 on 17 Dec, on the previous configuration |
| TC-101 | 5 of 5 on its own checks on 17 Dec, before the 30 s hold; refly |
| TC-000 | No run logged |

### Next

- Fly TC-001 five times on the current configuration, then TC-101, TC-302 and TC-002, and TC-000.
- Fly the GPS-loss tests in wind. The bank margin is only 2 to 3 deg (up to 43.0 of 45) in calm air.
- `sensor-faults-2`: TC-204 has one pass; TC-301 and TC-303 wait for the owner's altitude check of `missions/tc301-ge99-climb.mission`.
- `battery-actuator` needs the `battery-sim` variant and `pixi run surface-probe` first.
- Draft the upstream INAV reports for PR-002, PR-003 and PR-004; the owner sees them before anything is posted.
- Not looked into: a short stall in run `203417` (3 late FC replies, 189 s after T0, during the landing), which also left a negative round trip in the bridge statistics.
- Landing tuning is still paused: every landing misses the centreline limits, and bank reaches 55 deg in the descending loiter.

## 2026-12-17: ESP32-S3 on the bench, runway takeoff, autoland, RC link loss, first unattended suites

### Done

- **PlatformIO** installed system-wide (`pixi global install platformio`, Core 6.2.0). The first `fw-build` downloads the espressif32 9.0.0 platform and toolchains and took 20 minutes; later builds take seconds.
- **ESP32-S3 wired and flashed** (firmware 0.2.0, COM3; FC on COM11). Wired as in D-016 (GPIO5 to R6, GPIO6 to T6, ground), with 560 Ω series resistors instead of 470 Ω. Two wiring mistakes on the way (pins 1/2, then 6/7) gave a link where the ESP32 sent frames but the FC saw nothing: when that happens, check the pin numbers first.
- **`pixi run set-rx esp32`** ran on the FC for the first time: INAV's CLI accepted the commands exactly as the fake does, and the read-back after the reboot matched.
- **Link checked end to end** (RX-A1 by hand): in IDEAL every channel reaches `MSP_RC` exactly as sent; in ELRS Hybrid the switches land on their positions (1425, 1575), CH14-16 carry the arm copy, LQ and RSSI, the `RX` arming blocker clears when frames start and returns after `TX OFF`. 2107 FC telemetry frames relayed, 0 CRC errors.
- **Baseline applied** with the new **`pixi run apply-config --port COM11 --rx esp32`** (`harness/apply_config.py`): base, nav defaults and receiver file in one CLI session; every value read back before `save`; `diff all` stored as `configs/applied/2026-12-17-skystarsf722hdpro.txt`. The owner's XITL config is kept as `configs/applied/2026-12-17-skystarsf722hdpro-before-baseline.txt`. Checked in INAV source first: HITL marks the accelerometer calibrated, so `defaults` does not block arming.
- **ESP32-S3 driver** (`harness/rx_link.py`) and the **fixed channel map** (`harness/rc_map.py`).
- **Standard run sequence** (`harness/runway.py`, `harness/takeoff.py`, D-021): `pixi run takeoff --port COM11 --rx-port COM3`. Pre-arm gate, arm, control check, takeoff roll, climb, handover, establish, test, disarm. Steps into the bridge loop through a new `TickObserver` hook. Tested offline against a toy aircraft.
- **First scripted takeoff** (`runs/takeoff-20261217-103352`): armed in 0.04 s; control check pitch +1.00, roll +1.00, yaw +0.15; rotation speed (14 m/s) after 16 m; liftoff after 31 m; 30 m AGL 4.5 s later, max bank 10°; NAV POSHOLD within 0.24 s, then a steady loiter at 29-31 m AGL. Marked INVALID because the guessed airspeed band (10-30 m/s) was below the loiter speed (30-33 m/s TAS at `nav_fw_cruise_thr = 1600`). Band widened to 12-40 m/s; the yaw control-check limit lowered to 0.05 (direction check).
- **Second scripted takeoff: COMPLETE** (`runs/takeoff-20261217-103708`). Nearly identical to the first: armed in 0.04 s, rotation speed after 16 m, liftoff after 32 m, max bank 10°, POSHOLD, T0 20.5 s after arming at 28 m AGL and 31 m/s, 30 s of test time, disarmed.
- **TC-002 repeated: 6 of 6 COMPLETE** (run 3 plus a 5-run batch, `runs/takeoff-20261217-1040*` to `-1049*`). Liftoff after 30-33 m, max bank after liftoff 8-15°, T0 20.0-20.5 s after arming at 25-31 m AGL.
- **Runway reset automated** (D-022, `harness/xplane_reset.py`): every `pixi run takeoff` starts with X-Plane's `sim/operation/reset_flight` over UDP and waits for the aircraft at rest. Two runs back to back, the second started while the first aircraft was still in the air: both COMPLETE, 22 s per reset.
- **Autoland defined** ([autoland.md](autoland.md)): RTH to a safehome with an `fwapproach`, 50 m approach, left pattern, landing on 05 (40°) or 23 (220°) by wind, aiming 600 m down GE99's 1534 m runway. New SYS-SCN-007, SYS-GRD-005 and TC-003.

- **Autoland variant applied** (`configs/applied/2026-12-17-skystarsf722hdpro-2.txt`) after fixing the read-back of settings a variant overrides.
- **E0 slow flight and E0b glide** (`--program slowflight|glide`): minimum flying speed about 12-13 m/s; idle glide at INAV's default 0 deg pitch about 18 m/s with 1.6 m/s sink ([autoland.md](autoland.md)).
- **First autoland** (`--end land`, `runs/takeoff-20261217-112601`): RTH, wind loiter, pattern, touchdown and INAV's own disarm. Landed on 23 because X-Plane had 2.6 m/s of wind; the base-to-final turn overshot and it touched down 14 m off the centreline at 27 m/s. Graded FAIL by the new `pixi run grade-landing`.
- **Calm-wind landings** (X-Plane weather set to calm): with the 350 m final the overshoot stayed (`runs/takeoff-20261217-143052`, 4 checks FAIL), so it is the geometry. A 600 m final (`configs/applied/2026-12-17-skystarsf722hdpro-3.txt`) halved the track error and touched down at 0.9 m/s sink, 5.5 m off the centreline (limit 5): FAIL on 2 checks (`runs/takeoff-20261217-144806`).
- **E2, approach speed** (`nav_fw_land_final_approach_pitch2throttle_mod` 200, `configs/applied/2026-12-17-skystarsf722hdpro-4.txt`): two landings, both within 1 m and 0.2 m/s of each other, but only 0.4 m/s slower than at 100. On a 5 deg final the modifier cuts just 40 us; speed comes from the cruise throttle.
- **E3, glide start at 8 m** (`configs/applied/2026-12-17-skystarsf722hdpro-5.txt`, `runs/takeoff-20261217-150723`, `-151034`): touchdown 21.5 m/s instead of 27, rollout 138 m instead of 190, but sink 1.8 m/s. Off centreline 5.6-11 m: INAV's glide only holds the landing course, so the aircraft, still crossing the line at 5 deg from the base-turn S-turn, keeps drifting.
- **E4, line intercept at 30 deg** (`configs/applied/2026-12-17-skystarsf722hdpro-6.txt`, `runs/takeoff-20261217-151614`, `-151927`): the S-turn is gone (track error 2 deg instead of 7), but the aircraft holds 3 m right of the centreline on final (2 m tracking deadband, 40 deg line against a 39.6 deg runway) and yaws right in the glide: touchdown 6.5 m off the centreline in both runs.
- **E5, tracking deadband 1 m** (`configs/applied/2026-12-17-skystarsf722hdpro-7.txt`, `runs/takeoff-20261217-152522`, `-152839`): no effect, still 3 m right. Likely the airframe's right-turning tendency against INAV's position controller. Two of the four landings with the 30 deg intercept came down final 13 m high and touched down 255 m past the aim point.
- **Landing tuning paused** (owner's call): good enough as a baseline for the fault tests.
- **Suite runner and TC-101 built** (D-024, SYS-SCN-008): `pixi run suite suites/first-hour.toml` (3 x TC-002, 5 x TC-003, 5 x TC-101); `--program link-loss` cuts the RC link in NAV CRUISE and leaves INAV's failsafe to RTH and land; `pixi run grade-link-loss`.
- **First TC-101 flight** (`runs/takeoff-20261217-154401`, attended): FAILSAFE and NAV RTH 0.86 s after the cut, INAV turned home at once at a steady 35 deg bank (13.7 s for 140 deg; the guessed 10 s limit was replaced by a turn-rate-based one), lost 15 m in the turn, then landed on the runway 2.1 m off the centreline and disarmed by itself. TC-101: PASS.
- **First unattended suite** (`runs/suite-first-hour-20261217-154711`, 13 runs in 31 min, 0 rig errors). TC-002 2 PASS, 1 INVALID; TC-003 5 FAIL; TC-101 3 FAIL (landing only), 2 INVALID.
  - All three INVALIDs were `FS` at pre-arm, each on the run after a failsafe landing: INAV blocks arming until it has had 30 s of good RC after a failsafe landing (`failsafe.c`, `PERIOD_OF_30_SECONDS`), and the pre-arm gate gave up at 30 s. Gate raised to 45 s.
  - Takeoffs (10 flown): liftoff 28.5-29.3 m, max bank 15.1-15.6 deg, T0 20.0-20.5 s after arming (23.4 s with the 60 m handover).
  - TC-101 RTH part, 3 of 3 PASS: failsafe 0.82-0.94 s after the cut (limit 1.0 s, status seen every 0.2 s), turn starts 0.2-0.3 s after failsafe, course home after 13.7-13.8 s (limit 16.4 s), max bank 35.6 deg, 15 m height loss in the turn (min 44-45 m AGL), INAV landed and disarmed every time.
  - Landings (8): touchdown 21 m/s, sink 1.8 m/s, heading 3.4-3.5 deg right of the runway every time. Touchdown 250-256 m past the aim point in 7 of 8 (the high approach), 145 m in one. Off the centreline 6.2-6.9 m in TC-003 but 1.9-4.3 m in TC-101, whose RTH reaches the pattern from another side. Every landing stopped 9.3-11.5 m off the centreline, past the runway edge.
- **Second unattended suite** (`runs/suite-first-hour-20261217-162908`, after the 45 s pre-arm gate; landing limits kept by the owner): 13 runs, 0 INVALID, 0 rig errors. TC-002 3 of 3 PASS; TC-003 5 FAIL and TC-101 5 FAIL, all on the landing checks only.
  - TC-101's own checks (cut to landing pattern, D-024) passed 5 of 5 unattended, 8 of 8 over both suites: failsafe 0.78-1.00 s after the cut (one run exactly at the 1.0 s limit, status seen every 0.2 s), turn starts 0.14-0.28 s after failsafe, course home after 13.7-13.8 s, max bank 35.6 deg, min 44-45 m AGL, landing pattern 50 s after the cut, INAV landed and disarmed every time. Runs after a failsafe landing wait 30 s at pre-arm, as INAV requires.
  - Takeoffs (13): liftoff 28.4-29.2 m, max bank 15.2-15.6 deg.
  - Landings (10): TC-003 off the centreline 5.2-7.1 m, TC-101 2.5-3.0 m; touchdown 141-143 m or 247-255 m past the aim point (two approach heights, no third value); sink 1.7-1.8 m/s; stopped 9.4-11.5 m off the centreline every time.

### Learned

- INAV applies `rc_expo` before the ANGLE target: the harness's angles were 30 % small until it inverted the curve (D-023).
- INAV's landing turn point sits max(4 x loiter radius, approach length / 2) beside final: 200 m here, less than the ~310 m a 180 deg turn needs at 33 m/s.
- INAV's autoland glide only holds the landing course; it does not track the runway line (`navigation.c`, `NAV_STATE_FW_LANDING_GLIDE`). Final-approach speed comes from `nav_fw_cruise_thr`; the pitch-to-throttle modifier barely changes it.
- After a failsafe landing INAV blocks arming (`FS`) until it has had 30 s of good RC (`failsafe.c`).
- INAV turns home from failsafe at once, at exactly `nav_fw_bank_angle`, and loses about 15 m in a 35 deg turn.

- The heading drifted from 39° to 20° during rotation before the roll-stick heading hold caught it. Harmless here, but watch it on repeated runs.
- The baseline keeps `mag_hardware = NONE` (compass off, by design), while all earlier bridge flights ran the XITL config with `FAKE`. The bridge's magnetometer is now ignored by the FC.
- In the climb the pitch reached 27.7° against a 15° target: either `max_angle_inclination_pit` is not the assumed 30° or ANGLE overshoots. In POSHOLD the bank reached 45-49° against `nav_fw_bank_angle = 35`. Both to check from the logs.
- POSHOLD settled about 2 m below the handover height.
- The owner's X-Plane setup puts the aircraft back on the runway about 10 s after a crash, so the disarm at the end of a run already resets it. That makes unattended repeats possible before the Web API reset exists.

### Where we stopped

- Branch `runway-takeoff`, pushed; `main` fast-forwarded to it on 18 Dec.
- FC: baseline + `autoland-ge99` (`configs/applied/2026-12-17-skystarsf722hdpro-7.txt`): 600 m final, pitch2throttle modifier 200, glide from 8 m, intercept 30 deg, tracking deadband 1 m (no effect; put back to INAV's 2 m with the next config apply). ESP32-S3 receiver active.
- X-Plane: GE99 runway 05, weather overridden to clear and calm.
- Landing tuning paused (owner): limits kept as guessed, so TC-003 fails on the centreline checks by design for now. Unexplained: two approach heights (touchdown 141-143 m or 247-255 m past the aim point).

### Next

- Suite: count only TC-101's own checks toward its verdict and report its landing grade (option (a), D-024).
- Failsafe timing: one TC-101 run measured exactly the 1.0 s limit with status read every 0.2 s; read it finer around the cut.
- TC-102 (link restored during RTH), then the bridge fault layer and mission upload for TC-201 and TC-202 (GPS).
- Log `diff all` and the harness commit with every run (SYS-CFG-002); the suite records only the commit and the last applied config.
- Fast-forward `main` to `runway-takeoff`.

## 2026-12-16: Bench stand, ESP32-S3 groundwork

### Done

- **ESP32-S3 test catalog** ([esp32-rx-test-catalog.md](esp32-rx-test-catalog.md)): an exhaustive list of about 70 candidate tests in eight groups (rig checks, arming, modes, link loss, degraded link, corrupt frames, wrong channel values, telemetry). Each has a priority and a mapping to requirements, plus proposed faults F-RC-04 to F-RC-12 and the minimum firmware feature set.
- **Wiring** ([hardware/wiring.md](../hardware/wiring.md), D-016): GPIO5/GPIO6 to UART6 (PC7/PC6 per INAV's target file), 470 Ω series resistors, a ground wire, no power wire.
- **`pixi run set-rx esp32|elrs --port COM11`** (`harness/set_rx.py`, `harness/fc_cli.py`, D-017): switches the receiver UART from the `configs/inav/rx/` files through the CLI, with a read-back and the owner's confirmation before `save`. Tested offline against a fake CLI; not yet run on the FC.
- **ESP32-S3 firmware, first draft** (`esp32-rx/`, D-018): C++17 on PlatformIO + Arduino. The pure core `lib/rxcore` covers CRSF encoding (checked against INAV's `crsfReadRawRC` for every µs value), the seeded fault engine (outage, drop, burst, corrupt), the harness watchdog, the telemetry relay and a text command protocol. 48 host unit tests (`pixi run fw-test`, now part of `check`). Not yet flashed.
- **ELRS receiver model** (firmware 0.2.0, D-019): the ESP32-S3 now behaves like an ExpressLRS 4.1 receiver at any of 24 packet rates (2.4 GHz, 900 MHz, dual band), with telemetry ratio (Std, Off, Race, 1:2 to 1:128) and switch mode (Hybrid, Wide, 8ch, 16ch, 12ch). Faults act on the air link. 66 host tests; builds for the board (25 % flash). New catalog group P (packet-rate tests) and RX-A12 (model against the real receiver).
- **Found and settled:** under ELRS Hybrid/Wide, CH13 is never sent (INAV reads 2159 µs) and CH14 to CH16 carry the arm copy, LQ and RSSI. X-Plane has no catapult or hand launch anyway, so NAV LAUNCH is dropped and every test takes off from the runway under a scripted sequence (D-020): new SYS-SCN-005 and SYS-SCN-006, TC-002, and a standard run sequence in `requirements.md`. The baseline config loses its LAUNCH `aux` line.
- **Docs:** the README, the wiring doc and the firmware README now say that any INAV 10 FC and any ESP32 board should work, and what to change.
- **Checked in INAV source:** on a full-duplex link the FC keeps sending CRSF telemetry when RC frames stop (`rx/crsf.c`). The grader can use telemetry during RC-loss tests.

- **Bench stand** (`hardware/bench-stand/`): a parametric FreeCAD script (`bench_stand.py`, also writes STEP, STL and an `.FCStd`) for a compact 68 x 47 mm stand. The FC sits on standoffs (30.5 x 30.5 mm pattern) with the ELRS receiver (23 x 13 mm) under it, the ESP32-S3 SuperMini sits beside it with its USB-C off the plate edge, and the 53 mm u.FL dipole snaps into clips along the front edge. Both USB-C ports stay reachable. Zip ties run through tunnels in the plate top, so nothing passes underneath and the stand sits flat.

### Next

- Print it and check the ESP32-S3 fit, the receiver pocket size and the FC USB-C clearance; update the defaults in the README to measured values.
- Run `pixi run set-rx` on the FC (the owner confirms the save), and record whether INAV's CLI accepts the commands exactly as the fake does.
- Choose which catalog candidates become test cases, then write their requirements.
- Wire and flash the ESP32-S3; check frames and channel values on the FC (RX-A1, RX-A6) and compare the ELRS model with the real receiver (RX-A12).
- Python driver for the ESP32-S3 protocol in `harness/`, then the standard run sequence (SYS-SCN-005, SYS-SCN-006): reset on the runway, arm, ANGLE takeoff, handover, established gate. Tune takeoff throttle, rotation speed and climb angle for the Surfwing on the first flights (TC-002).
- Owner to give the GX12 link settings (packet rate, telemetry ratio, switch mode, ELRS version) to make them the firmware default.

## 2026-12-14: Phase 0, first flights on our own bridge

### Done

- **Bridge loop** (`pixi run bridge --port COM11`): lock-step 50 Hz loop, X-Plane truth in, `MSP_SIMULATOR` frames out, FC outputs written to X-Plane controls. Watchdogs abort on missing truth or FC replies, and controls always go back to X-Plane on exit. The parking brake is released on arming, as XITL does.
- **First flight** (300 s, hand-flown with the GX12): 15000/15000 frames, FC round trip 5.8 ms median and 11.0 ms max, truth 0.3 ms old when sent.
- **PR-001: the FC hangs after the HITL stop frame.** Ending a run with the stop frame (flags 0) after full sensor frames hung the FC until a USB replug. The bridge now leaves the FC in HITL mode (`--stop-hitl` opts back in). Disarm from the transmitter after each run.
- **FC status logging** (`bridge/fc_status.py`): flight modes, arming flags and nav state at 4 Hz, plus every sensor value sent in each frame row. Mode and nav changes print live.
- **D-015: true GPS NED velocity by default.** The hands-off RTH A/B flights:

  | Run | Velocity | Result |
  | --- | --- | --- |
  | `bridge-20261214-114220` (A) | zero (XITL) | RTH landing began 522 m from home, drifted away and flew into the ground |
  | `bridge-20261214-115210` (B) | true | RTH turned home; landing loiter centred 22 m from home, radius 239 m |

  So XITL-style zero velocity throws off INAV's position estimate. That, not our bridge, caused the poor nav in the first flight.

### Learned

- `MSP_NAV_STATUS`'s desired heading does not update in fixed-wing RTH. It held the same values in two different flights, so do not analyse it.
- The owner's XITL config has `nav_fw_allow_manual_thr_increase = ON`. With the throttle stick high, nav modes fly at full throttle, about 40 m/s, and turns cannot get tighter than about 170 m radius at the 45° bank limit. Keep the stick at or below mid in nav modes.
- The same config lets RTH land. The INAV-FIT baseline sets `nav_rth_allow_landing = NEVER` (D-009).
- The FC is still on the owner's XITL config. The INAV-FIT baseline has not been applied.
- Run logs in `runs/` are gitignored, so the A/B evidence above exists only on the bench PC. A policy for archiving evidence runs belongs in the Configuration Management Plan.

### Next steps

1. **Nominal flights with true velocity:** takeoff, RTH and loiter, repeated. Measure loiter radius and centre, altitude hold and RTH time, and replace the guessed limits in `docs/requirements.md`.
2. **Apply the INAV-FIT baseline config.** It needs the owner's go-ahead, because it wipes the XITL setup. Take a `diff all` first, then save a snapshot in `configs/applied/`.
3. **Isolate PR-001:** repeat a 5 s run with `--stop-hitl`, adding GPS, airspeed and magnetometer one at a time (one replug each). Then read INAV's HITL exit path. Report upstream if it reproduces on stock INAV.
4. **ESP32-S3 receiver firmware** (CRSF on UART6), so the harness can arm and switch modes without the transmitter.
5. **Optional:** one XITL RTH flight with the same profile, to confirm XITL shows the zero-velocity drift.
6. **Smaller items:**
   - add X-Plane frame rates under 50 Hz to the SYS-BRG-003 invalid-run checks;
   - consider turning off the OSD bytes in simulator replies;
   - grader analysis scripts (the circle-fit and RTH tables used today were one-off scripts).
