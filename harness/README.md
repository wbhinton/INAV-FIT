# harness

Test orchestrator: loads scenarios, configures X-Plane through its Web API, drives the ESP32-S3, hands fault plans to the bridge, grades envelopes, writes reports and the traceability matrix.

| Module | Does |
| --- | --- |
| `fc_cli.py` | A session with the INAV CLI over the FC's USB port (enter, run, save, exit) |
| `set_rx.py` | `pixi run set-rx esp32 --port COM11`: applies a `configs/inav/rx/` file, reads it back, asks before `save`, verifies after the reboot |
