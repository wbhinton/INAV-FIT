# Spike: MSP_SIMULATOR loop timing (Phase 0)

Run 14 Dec 2026 with `pixi run spike-timing --port COM11`. Decides the bridge language (D-001) and the simulator loop rate. Supports SYS-BRG-001, SYS-BRG-002 and SYS-BRG-003.

## Setup

- FC: Skystars F722 HD Pro, stock INAV 10.0.0 (`f1cd5c6f`), owner's XITL config, USB VCP on COM11.
- Host: Windows 11, Python 3.15 (pixi), pyserial. Two runs: FC only, then with X-Plane 12 running the Surfwing on the runway (sim not paused, XITL disconnected).
- Each rate: 2 s warm-up, then 60 s of v3 frames with flags `ENABLE | MUTE_BEEPER`. The loop is strictly lock-step: send a frame, wait up to one period for its reply, then send the next frame on schedule. Replies are matched by the yaw value the FC echoes back.

## Results

### FC only

| Rate | Sent | Matched replies | Late (stale) | Send lateness p99 / max | Round trip p50 / p99 / max | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| 50 Hz | 3000 | 3000 | 0 | 0.30 / 0.39 ms | 4.6 / 10.6 / 10.8 ms | Holds |
| 75 Hz | 4500 | 4500 | 0 | 0.27 / 0.34 ms | 5.7 / 10.6 / 10.9 ms | Holds |
| 100 Hz | 6000 | 3052 | 2947 | 17.1 / 17.8 ms | 10.8 / 15.5 / 16.2 ms | Misses |

### With X-Plane 12 running

| Rate | Sent | Matched replies | Late (stale) | Send lateness p99 / max | Round trip p50 / p99 / max | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| 50 Hz | 3000 | 3000 | 0 | 0.38 / 1.12 ms | 5.5 / 10.5 / 10.9 ms | Holds |
| 75 Hz | 4500 | 4500 | 0 | 0.35 / 0.45 ms | 5.4 / 10.6 / 10.9 ms | Holds |
| 100 Hz | 6000 | 3163 | 2836 | 28.0 / 28.8 ms | 10.6 / 15.5 / 16.2 ms | Misses |

With X-Plane running, only 1 of 7500 sends at 50 and 75 Hz was more than 0.5 ms late (1.1 ms, at 50 Hz). X-Plane's frame rate was not recorded.

In both runs: no CRC errors or discarded bytes at any rate. The FC answered every frame at every rate (100.0 replies/s at 100 Hz). Replies were 106 to 108 bytes, of which 19 are fixed fields and the rest OSD data.

## What it means

- **Python is not the bottleneck, even with X-Plane on the same PC.** At 50 and 75 Hz the worst send was 0.39 ms behind schedule without X-Plane and 1.1 ms with it (one outlier).
- **The FC answers MSP on a cycle of about 10 ms.** Round trips spread evenly from 0.5 to 10.8 ms as our send times drift against that cycle. This fits INAV's serial task running at about 100 Hz and handling one MSP command per cycle (to confirm in `fc_tasks.c` and `msp_serial.c`).
- **At 100 Hz a lock-step loop cannot keep up:** a reply can take longer than the 10 ms period. Sending without waiting for replies would hold 100 Hz, but it would use the FC's entire MSP budget of about 100 commands per second, leaving nothing for mission upload or state polls.
- **A Rust bridge would not raise the ceiling,** which is set by the FC.

## Decision

D-013: keep the bridge in Python, and run the simulator loop lock-step at 50 Hz. That leaves about 50 MSP commands per second for everything else and a full period of slack (20 ms against a 10.8 ms worst-case round trip). Confirmed with X-Plane 12 running on the same PC.

## Still to do

- Re-check during real bridge runs, where the bridge also reads X-Plane UDP each frame; SYS-BRG-003 flags any run whose loop rate drops.
- Turn off the OSD payload in replies if INAV allows it, to cut each reply from about 107 bytes to 19.
