# Pull request for INAV

For [PR-009](PR-009-crsf-telemetry-floods.md). Reviewed and opened by the owner on 31 Dec 2026 as [#12433](https://github.com/iNavFlight/inav/pull/12433) (D-055). One commit, `3d8223a49`, on `maintenance-10.x` at `21ef277`, branch `fix-crsf-telemetry-rate-after-71-min` of the owner's fork.

**Title:** CRSF telemetry: fix the frame rate after 71.6 minutes of uptime

---

## Problem

2^32 us (71 min 35 s) after power-up, CRSF telemetry jumps from its normal rate to a frame on every call, and stays there until the FC restarts.

## Cause

`handleCrsfTelemetry()` keeps the time of the last frame in a `uint32_t`, but `currentTimeUs` has 64 bits (`USE_64BIT_TIME`). After 2^32 us, `currentTimeUs >= crsfLastCycleTime + ...` is always true.

The same code is in 7.1.2, 8.0.1 and 9.1.0 (read, not tested).

## Change

`crsfLastCycleTime` becomes a `timeUs_t`, as `ghstLastCycleTime` in `ghst.c` already is.

## Testing

On a flight controller (SKYSTARSF722HDPRO, simulated sensors over `MSP_SIMULATOR` with X-Plane 12), counting the telemetry frames that a CRSF receiver gets:

| Build | Before 71.6 min | After |
| --- | --- | --- |
| 10.0.0-rc2, idle | 54.6 per second | **491.9** |
| 10.0.0-rc2 with this change, idle | 54.4 to 54.6 | 54.5 |
| 10.0.0-rc2 with this change, four flights from 75 to 88 min of uptime | | 55.3 to 55.6 |

I also saw it on rc2 in 47 simulated flights in a row, 71.6 minutes after a restart. They all flew normally.

- The four flights include two 8 s losses of the RC link and one complete one, with failsafe and landing as usual.
- On this branch I built SKYSTARSF722HDPRO and NEXUSX without warnings and ran the unit tests (five CAN and DroneCAN programs do not compile with my MinGW setup). I did not run this branch on a flight controller; the changed line is the same.

**Not known:** what the extra frames do to a real ELRS or Crossfire link. My receiver is an ESP32-S3 that emulates one.

Found and fixed with the help of an AI assistant (Claude Code); I have reviewed the change.
