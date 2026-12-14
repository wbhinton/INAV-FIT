# PR-001: FC hangs after the HITL stop frame

| Field | Value |
| --- | --- |
| Status | Open; worked around (bridge leaves the FC in HITL mode) |
| Found | 14 Dec 2026, Phase 0 bench work |
| Firmware | INAV 10.0.0 `f1cd5c6f`, SKYSTARSF722HDPRO, owner's XITL config (`configs/reference/2026-12-14-skystarsf722hdpro-xitl.txt`) |
| Host | Windows 11, bridge at commit `2f4abdf` and later |
| Affects | SYS-SCN-004 (clean abort), every run after the first in a session |

## What happens

After a bridge run that fed full sensor frames (GPS at 5 Hz, airspeed, magnetometer) ends with the `MSP_SIMULATOR` stop frame (flags 0), the FC answers the stop frame normally. Shortly afterwards it stops responding: the next attempt to open COM11 blocks inside Windows' open call, and the FC's LEDs show an abnormal pattern. Only unplugging and replugging USB recovers it.

## Evidence

| Session | Sensor content | Ending | Next open |
| --- | --- | --- | --- |
| Timing spike, FC only | attitude, accel, gyro, baro | stop frame, close | worked |
| Timing spike, X-Plane running | same | stop frame, close | worked |
| Bridge ground check, 30 s, disarmed | full frames | stop frame, close | hung |
| Bridge check, 5 s, disarmed | full frames | stop frame answered, line drained, close | hung (abnormal LEDs) |
| Bridge flight, 300 s, armed | full frames | **no stop frame**, close | worked |

Draining the line before closing did not help, so unsent FC output at close is not the cause. The stop frame after full sensor frames is.

## Suspected cause

On flags 0, `mspProcessSimulatorCommand` clears `SIMULATOR_MODE_HITL` and disarms. With GPS, airspeed and a `FAKE` magnetometer having been driven by the simulator, the switch back to normal sensor handling may fault or lock up the FC. Not yet confirmed in the INAV source.

## Workaround

`bridge.run` ends without the stop frame by default (`--stop-hitl` restores it). The FC stays in HITL mode, holding its last sensor values, until the next run or a power cycle. Disarm with the transmitter after a run.

## Next steps

1. Find which sensor flag triggers it: repeat the 5 s check with the stop frame, adding GPS, airspeed and magnetometer one at a time (one USB replug per trial).
2. Read INAV's HITL exit path (`fc_msp.c`, sensor and GPS tasks) for the fault.
3. If it reproduces on stock INAV with a minimal frame sequence, report it upstream to INAV with the scenario, logs and firmware hash (STK-011).
