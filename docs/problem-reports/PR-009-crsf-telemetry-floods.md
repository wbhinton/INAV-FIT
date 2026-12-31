# PR-009: INAV's CRSF telemetry runs about nine times too fast after 71.6 minutes

| | |
| --- | --- |
| Status | Open. Seen twice: in the overnight flights, and again on the bench with nothing flying (31 Dec). **Our one-line fix works**: 88 min of uptime and four flights at the normal rate (31 Dec). Reviewed by the owner on 31 Dec and open at INAV as [#12433](https://github.com/iNavFlight/inav/pull/12433) ([text](PR-009-inav-pr-draft.md)). No report found at INAV in a wider search on 31 Dec (open and closed). |
| Found | 30 Dec 2026, in the overnight run: the harness lost a reply of the ESP32-S3 and stopped |
| Where | `src/main/telemetry/crsf.c`, `handleCrsfTelemetry()`, in 10.0.0-rc2 (`f1cd5c6f`) and in `maintenance-10.x` at `2ab7f3ec6` |
| Effect | From 71.6 min after power-up the FC sends about 500 telemetry frames per second instead of 55, until it is restarted. Effect on a real receiver not known |

## What happened

The FC had restarted at about 22:13 to 22:14 (settings change). Frames per second of flight, from the runs' own counters:

| Run | Frames per second |
| --- | --- |
| all 71 runs from 18:20 to `takeoff-20261230-232452`, except six too short to give a rate | 49 to 56 |
| `takeoff-20261230-232606` | 421 on average |
| the 46 flights after it, to `takeoff-20261231-002355` | 495 to 507 |

2^32 microseconds are 71 min 35 s, which puts the change at about 23:25.

## Repeat on the bench, 31 Dec 2026

The FC restarted at about 06:31 and was then left alone: no simulator link, no RC commands from the harness. A script listened to the ESP32-S3 and counted telemetry frames.

| Time | Frames per second |
| --- | --- |
| up to 07:43:09 | 54.6 |
| the 20 s to 07:43:29 | 179.7 on average |
| from 07:43:49 | 491.9 |

The average of the middle interval puts the change at about 07:43:23, which is 71 min 35 s after 06:31:48. The restart is only known to the minute, so this agrees with the cause below but does not measure the time to the second.

## Cause

From INAV's source:

    static uint32_t crsfLastCycleTime;
    ...
    if (currentTimeUs >= crsfLastCycleTime + (CRSF_CYCLETIME_US / crsfScheduleCount)) {
        crsfLastCycleTime = currentTimeUs;

`currentTimeUs` has 64 bits (`USE_64BIT_TIME` in `target/common.h`). The stored time keeps only 32 of them. After 2^32 us the clock is always larger than the stored value, so every call sends a frame. The clock never comes back below it, so it does not recover.

The same code is in 7.1.2, 8.0.1 and 9.1.0 (read, not tested).

## Fix

[`repro/pr009-fix.patch`](repro/pr009-fix.patch): `crsfLastCycleTime` becomes a `timeUs_t`, which has 64 bits like the clock. `ghst.c` does the same thing already with `ghstLastCycleTime`. The other telemetry protocols were only searched for this pattern, not tested; nothing else turned up.

Tested on 31 Dec 2026 with rc2 plus only this line (build `d86f8a332`), with the FC's own settings copied into the image. The FC restarted at 08:47 and was not restarted again until after the last flight: its own `status` then read 5296 s of uptime (88 min).

| | Telemetry frames per second |
| --- | --- |
| Idle, 0 to 71 min | 54.4 to 54.6 |
| Idle, 71.7 to 75.0 min | 54.5 to 54.6 (rc2 without the fix: 491.9) |
| `takeoff-20261231-100357` (TC-102) | 55.6 |
| `takeoff-20261231-100512` (TC-102) | 55.4 |
| `takeoff-20261231-100938` (TC-101) | 55.4 |
| `takeoff-20261231-101527` (TC-001) | 55.3 |

All four flights PASS with no missed simulator frame. They began after 75 min of uptime, so all of them flew past the point where the flood starts. They are on a patched build and do not count for their test cases (D-056).

The same line on `maintenance-10.x` at `21ef277` (`3d8223a49`) builds for SKYSTARSF722HDPRO and NEXUSX without warnings, and 597 unit tests pass; five CAN and DroneCAN test programs do not compile on this PC. That build was not run on an FC. No unit test covers this line.

## Effect on the rig

- The ESP32-S3 drops a reply to the harness when its USB buffer is full. With 500 frames per second the long `STATUS` reply was lost four times in a row.
- 47 flights flew with the flood, all PASS, none with a missed simulator frame. They count.
- Long unattended runs should restart the FC at least once an hour.

## Not known

- What a real ELRS or Crossfire receiver does with this many frames: whether the pilot's telemetry gets slow or old, and whether the RC link itself is affected.
- How much CPU time it costs the FC.
