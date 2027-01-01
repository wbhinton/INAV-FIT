# Reproductions and fixes

What an INAV developer needs to see a defect and check its fix without our test rig (D-055).

| File | What it is |
| --- | --- |
| `pr004_approach_wipe.py` | Shows [PR-004](../PR-004-mission-uploads-wipe-autoland.md) on any FC with fixed-wing autoland, in under a minute (about 4 min on a board that is slow to reboot) |
| `pr004-output-rc2.txt`, `pr004-output-patched.txt` | What it printed on our FC before the fix (26 Dec 2026, rounds 1 to 5 only: 6 and 7 did not exist yet) and with it (28 Dec 2026, all seven rounds) |
| `pr004-output-nexusx-rc2.txt`, `pr004-output-nexusx-patched.txt` | The same on a second board, a RadioMaster Nexus-XR, before and with the fix (30 Dec 2026, all seven rounds) |
| `pr004-output-rc2-8rounds.txt`, `pr004-output-f3544db2f.txt` | Our FC on 30 Dec 2026 with round 8 added (a waypoint sent too early): rc2, and `f3544db2f`, the last commit of [#12415](https://github.com/iNavFlight/inav/pull/12415) |
| `pr004-output-sitl.txt` | The same on INAV's SITL, all eight rounds: nightly builds 594 (`3b334ccfe`) and 596 (`c52e730b2`, the merge of #12415), 1 Jan 2027 |
| `pr004-fix.patch` | Our fix, against INAV `maintenance-10.x` at `3b49f08` |
| `pr008-fix.patch` | Fix for [PR-008](../PR-008-gps-failsafe-freezes-fc.md) (INAV #12410), on `2ab7f3ec6`, flown 30 Dec 2026: 3 of 3 flights without a freeze, against 0 of 3 on rc2 |
| `pr009-fix.patch` | Fix for [PR-009](../PR-009-crsf-telemetry-floods.md), on `21ef277`; the same line on rc2 ran for 88 min and four flights at the normal telemetry rate, 31 Dec 2026 |
| `pr007-fix.patch` | Candidate fix for [PR-007](../PR-007-disarm-on-frozen-wind.md), same base, flown 28 Dec 2026: 3 of 3 landings without GPS disarmed after the stop, against 0 of 3 on rc2 the same day |
| `pr007_replay.py`, `pr007-replay-output.txt` | Its landing rule replayed over our logged flights (needs our run logs, not in git) |
| `pr005-fix.patch` | Fix for [PR-005](../PR-005-landing-skips-final-approach.md), same base, flown 26 Dec 2026: 7 of 7 landings that needed it. There is no bench script: it takes a landing in HITL |
| `pr005-fix-review.patch` | The same fix after INAV's review (limit 90 deg, helper in `navigation_fixedwing_turn_math`), for `maintenance-10.x` at `ce266fa77`; flown 1 Jan 2027: 7 of 7 landings that needed it |

## Run the script

Disarmed FC on USB, INAV Configurator closed, Python 3.12 or later:

```
pip install pyserial
python pr004_approach_wipe.py COM11
```

In this repository: `pixi run python docs/problem-reports/repro/pr004_approach_wipe.py COM11`. It reboots the FC several times, never saves, and checks at the end that the stored approaches are back. Exit code 0 means the defect is gone, 1 that it is there, 2 or an error message that the test did not run.

## Without a board: on INAV's SITL

Download `sitl-resources.zip` of two [nightly builds](https://github.com/iNavFlight/inav-nightly/releases), one without the fix and one with it, and unpack each into a folder of its own. On Windows, in this repository:

```
pixi run sitl-check OLD/resources/sitl/windows/inav_SITL.exe NEW/resources/sitl/windows/inav_SITL.exe docs/problem-reports/repro/pr004_approach_wipe.py
```

It starts both, runs the script on each and compares (D-069). Exit code 0 means that the defect shows without the fix and not with it. For one SITL that already runs: `python pr004_approach_wipe.py socket://127.0.0.1:5760`.

## Build the fix

```
git clone -b maintenance-10.x https://github.com/iNavFlight/inav.git
cd inav
git checkout 3b49f08
git apply path/to/pr004-fix.patch
cmake -S . -B build -G Ninja
cmake --build build --target SKYSTARSF722HDPRO
```

Pick your own board as the target. CMake, Ninja and Ruby must be installed; INAV fetches its own compiler. For the unit tests, configure another folder with `-DTOOLCHAIN=none` and build the target `check`.

## License

The patches change INAV and quote its source, so INAV's license applies to them (GPL-3.0 or later), not this repository's Apache-2.0.
