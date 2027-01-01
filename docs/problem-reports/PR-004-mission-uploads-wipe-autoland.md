# PR-004: mission uploads over MSP wipe autoland approaches

| Field | Value |
| --- | --- |
| Status | Worked around in the harness (D-038). Reproduced on the bench without a simulator, and fixed by our own patch, shown on two boards (28 and 30 Dec 2026) and in one flight (26 Dec 2026). Reviewed by the owner on 30 Dec 2026; **merged into INAV's `maintenance-10.x` on 1 Jan 2027** as [#12415](https://github.com/iNavFlight/inav/pull/12415) (`c52e730b2`) |
| Found | 18 Dec 2026, `takeoff-20261218-171025` |
| Firmware | INAV 10.0.0-rc2 (`f1cd5c6f`), baseline plus `autoland-ge99` (`configs/applied/2026-12-17-skystarsf722hdpro-7.txt`) |
| Host | Windows 11, harness at `2ddd871` with uncommitted changes |
| Affects | Every landing after the ninth mission upload since the FC booted (TC-001, TC-201 to TC-204, TC-003) |

## What happens

After a clean TC-001 mission, RTH circled down over the safehome and touched down at 29.4 m/s, heading 144 deg, 85 m off the centreline. The landing before it, same commands, flew the 40 deg approach. Read over MSP afterwards, `safehome 0` was intact and `fwapproach 0` was all zeros (configured: `5000 0 0 40 0 0`). Without an approach heading INAV uses its old circling landing.

## Cause

Read in `fc/fc_msp.c` and `navigation/navigation.c`, branch `maintenance-10.x`; the same code is in `f1cd5c6f`, the firmware on the FC:

1. `MSP_SET_WP` keeps a static `mmIdx`, adds 1 for each waypoint flagged last, and calls `resetFwAutolandApproach(8 + mmIdx)`. Only a waypoint numbered 0 sets `mmIdx` back to 0.
2. There are 17 approach records (8 safehomes + 9 missions). The ninth mission since boot gives index 17.
3. `resetFwAutolandApproach` clears **all** records when the index is out of range.

The flight above was the twelfth upload since the FC's last reboot. The wipe is in RAM; a save (`MSP_EEPROM_WRITE`, Configurator's Save) would make it permanent.

There is a second defect in the same lines: the count goes up **before** the record is cleared, so the last waypoint of a mission clears the next mission's record. The very first upload clears records 8 and 9, though only 8 belongs to it. A waypoint 0 does not prevent that.

## Reproduced on the bench

[`repro/pr004_approach_wipe.py`](repro/pr004_approach_wipe.py) needs an FC on USB, Python and pyserial, and takes 30 s. It works in the FC's memory only and reboots to undo it. On rc2 (`f1cd5c6f`), 26 Dec 2026, a two-waypoint mission uploaded ten times:

| Uploads since boot | Records lost, waypoints 1 and 2 sent (two rounds, the same) | Records lost, waypoint 0 sent first |
| --- | --- | --- |
| 1 | 8, 9 | 8, 9 |
| 2 | 8 to 10 | 8, 9 |
| 8 | 8 to 16: every mission record | 8, 9 |
| 9 | **0 to 16: the safehomes' as well** | 8, 9 |

Only record 8 should go.

Several missions in one upload, from a fresh boot:

| Upload | Should lose | rc2 loses |
| --- | --- | --- |
| Three missions | 8 to 10 | 8 to 11 |
| The same, third time | 8 to 10 | **0 to 16** |
| Nine missions, once | 8 to 16 | **0 to 16** |

Full output: [`repro/pr004-output-rc2.txt`](repro/pr004-output-rc2.txt).

## Who is affected

Tools that send waypoints and nothing else, as our harness did. INAV Configurator hides the defect: it starts at waypoint 1 too, but sends all 17 approach records again after every mission upload (`saveWaypoints`, then `saveFwApproach` in `mission_control.js`, read on 26 Dec 2026). Other ground stations were not checked.

## Workaround

`harness.mission.upload` sends a waypoint 0 first, which INAV only uses as home while armed, and uploads only to a disarmed FC. It reads the safehome approach records before and after and fails if they changed. A run with `--end land` is refused if the FC has no approach.

## Fix

[`repro/pr004-fix.patch`](repro/pr004-fix.patch), against `maintenance-10.x` at `3b49f08`, where the defect is unchanged. Waypoint 1 starts the count again, the record is chosen before the count goes up, and special waypoints (0 and 255) and missions beyond the ninth clear nothing. The choice is a small function in `navigation_waypoint_logic.h` with three unit tests.

- The three new tests pass with the fix and fail with the old logic put back.
- INAV's other unit tests still pass: 531 tests in 44 of its 49 test programs. The other five, all DroneCAN, do not compile with the MinGW compiler used here, in files the patch does not touch.

### The bug and the fix, step by step

INAV keeps 17 autoland approach records in one list. Records 0 to 7 belong to the safehomes, 8 to 16 to missions 1 to 9. An uploaded mission may land somewhere new, so INAV clears that mission's old approach. To know which record that is, it counts missions during the upload in `mmIdx`.

The old code, for every waypoint received:

```c
if (msp_wp_no == 0) {
    mmIdx = 0;
} else if (msp_wp.flag == NAV_WP_FLAG_LAST) {
    mmIdx++;
}
resetFwAutolandApproach(fwAppraochStartIdx + mmIdx);
```

| Problem | Why | What the fix does |
| --- | --- | --- |
| The count never starts again | It waits for waypoint 0, but missions start at waypoint 1; waypoint 0 means "home" | Waypoint 1 sets the count to 0 |
| The next mission's record goes too | On the last waypoint the count goes up first, and the record is cleared after | The record is chosen first, then the count goes up |
| The ninth upload clears everything | 8 + 9 = 17 is past the end of the list, and `resetFwAutolandApproach()` takes any number outside the list as "clear all" | A mission without a record clears nothing |
| Waypoints 0 and 255 clear a record | They set home or a target position and are not part of a mission, but the last line runs for them as well | They clear nothing |
| A last waypoint sent twice counts the mission twice | `setWaypoint()` ignores the repeat, the count does not | A waypoint that is not newer than the last one handled clears and counts nothing |

An upload of several missions still works: its waypoints are numbered straight through, so waypoint 1 comes only once, and each "last" flag moves on to the next record.

Not changed: INAV refuses new waypoints while a mission is being flown, but the approach record is cleared all the same. That is from reading the source, not tested.

The last row was added on 28 Dec 2026 (owner's decision), as a second commit, `f2138323b`. INAV's unit tests pass, and the new test fails with the check taken out. The firmware builds without warnings. The script has two new rounds for it, 6 and 7, and passes on the FC (28 Dec). The regression flight below is from the first commit, `ffb2d2c54`.

### On the FC

**Second board, 30 Dec 2026:** RadioMaster Nexus-XR, target NEXUSX, also an STM32F722. Both commits (`f2138323b`), all seven rounds, 40 uploads on each firmware:

| Firmware | Uploads that cleared the wrong records | Output |
| --- | --- | --- |
| 10.0.0-rc2 (`f1cd5c6f`), official build | 40 of 40 | [`pr004-output-nexusx-rc2.txt`](repro/pr004-output-nexusx-rc2.txt) |
| Patch, SHA-256 of the hex `0d009cb5111121e9a2ed3a779e8ed1106d65e79a7d9a3875fdd306bc6556b903` | 0 of 40 | [`pr004-output-nexusx-patched.txt`](repro/pr004-output-nexusx-patched.txt) |

The rc2 run was with the owner's settings, the patched one with INAV's defaults; the script writes its own records. This board needs about 20 s for each reboot, so the script takes about 4 min on it. Not flown. The owner's firmware and settings were put back afterwards and compared.

**Both commits, 28 Dec 2026** (`f2138323b`, SHA-256 of the hex `beb50832996e2c881bb7b8e9d15ba27b5276f2ce10d940018321cb6c91cb8b9b`): the script is right in all seven rounds, 40 uploads, six of them with a last waypoint sent twice ([`repro/pr004-output-patched.txt`](repro/pr004-output-patched.txt)). Not flown.

**First commit only, 26 Dec 2026** (D-056): `3b49f08` plus the patch, SKYSTARSF722HDPRO, built with INAV's own GCC 13.2.1. The FC reports `3b49f08b` built 26 Dec 2026 09:14:31, the same hash as an unpatched build. SHA-256 of the hex: `1a2da2d0a787d59acfc95744a2db7bd6721b83cccbef2c1964821fe118a18e53`.

- **Reproduction script:** right in all five rounds, 34 uploads: each clears the records of the missions in it and no others, with several missions at once as well. The FC had INAV's default settings at the time; the script writes its own records.
- **Regression flight** `takeoff-20261226-093507` (calm air, `configs/applied/2026-12-26-skystarsf722hdpro-3.txt`): the box mission passes, and the autoland flew its approach. Touchdown 6.4 m off the centreline (limit 5.0) and stop 7.7 m (limit 7.6), like the nightly flights of the same day (5.2 to 7.2 m and 7.6 to 11.1 m).

Limits: two boards with the same processor type, one flight. The script's "before" run was on rc2, not on an unpatched `3b49f08`; the lines in question are the same in both.

## Which ground stations are affected

Read in their source on 30 Dec 2026, not run against an FC. "Since boot" counts every mission in every upload.

| Tool | Sends waypoint 0 | Sends approaches again | Effect of the defect |
| --- | --- | --- | --- |
| INAV Configurator (`95504dc`) | no | all 17, after every mission upload | Hidden |
| mwp (`6273b87`), "Upload Active Mission" and "Upload All Missions" | no | only for missions with a LAND waypoint, never the safehomes | The ninth mission since boot clears the safehomes' approaches |
| mwp, "Save Mission to EEPROM" | no | none | The same, and mwp then sends `MSP_EEPROM_WRITE`, which makes the loss **permanent** |
| impload (`1315b67`) | no | each mission's own, never the safehomes | The ninth mission since boot clears the safehomes' approaches |
| MAVLink ground stations (QGroundControl, Mission Planner) | | | None: INAV's MAVLink upload does not go through these lines |

- So the plain case is an mwp user with safehome approaches who uploads or saves nine missions in one session, for example a set of three, three times.
- **mwp sends its last message again when no reply comes in time** (`resend_last()`). So a waypoint can arrive twice, the case of the second commit.
- **Not cured by our fix:** "Save Mission to EEPROM" in mwp also clears the approaches of the missions it uploads, as INAV means to, and does not send them again. That is for mwp to change.
- No upload over MSP was found in BulletGCSS; YAMSPy lists the command as not used. Closed-source apps were not checked.

## Review at INAV

- 30 Dec 2026, review bot on #12415: a waypoint that arrives **too early** (3 before 2) is refused by `setWaypoint()`, but our function remembers it and then skips 2 and 3 when they come in order. Their mission can keep an old approach. Right: a unit test shows it. No tool we read sends waypoints out of order.
- Fixed with one line: accept only waypoint 1 or the next number, as `setWaypoint()` does. Pushed to #12415 the same day as `f3544db2f`, with a fifth unit test. Both boards build without warnings and 48 unit test programs pass (566 tests). Not run on an FC; [`repro/pr004-fix.patch`](repro/pr004-fix.patch) is the fix without this line.
- **Run on the Skystars later that day**, with an eighth round that sends waypoint 3 before 2: rc2 got 43 of 43 uploads wrong, `f3544db2f` 0 of 43 ([before](repro/pr004-output-rc2-8rounds.txt), [after](repro/pr004-output-f3544db2f.txt)). The Nexus-XR has not run this commit.
- **1 Jan 2027: merged** by @sensei-hacker into `maintenance-10.x` as `c52e730b2`, without further questions.

## Next steps

1. Done, 30 Dec 2026: the owner reviewed the patch. It is on `fix-mission-upload-autoland-approach` in the fork `wbhinton/inav`, rebased onto `91b42bb`. Both boards build there without warnings and 48 unit test programs pass; the five DroneCAN ones do not compile here.
2. Done, 30 Dec 2026: the owner opened [#12415](https://github.com/iNavFlight/inav/pull/12415) with the text in [PR-004-inav-pr-draft.md](PR-004-inav-pr-draft.md). No existing report was found on 26 and 30 Dec 2026.
3. Once a release has the fix, drop the harness workaround (D-038).
