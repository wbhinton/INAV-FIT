# Interface control document

What crosses each boundary of the rig, in which format, and what each side may rely on. It describes the code as it is. When an interface changes, change this file in the same commit; `tests/test_interfaces_doc.py` checks the names and numbers below against the code.

| ID | Between | Carrier | Owner of the format | Our side |
| --- | --- | --- | --- | --- |
| [IF-FC](#if-fc-bridge-and-flight-controller) | Bridge, flight controller | USB serial, MSP v2 | INAV | `bridge/msp.py`, `msp_simulator.py`, `fc_status.py`, `sensors.py` |
| [IF-RC](#if-rc-esp32-s3-and-flight-controller) | ESP32-S3, flight controller | UART, CRSF | TBS / ExpressLRS, as INAV reads it | `esp32-rx/lib/rxcore/` |
| [IF-XP](#if-xp-bridge-harness-and-x-plane) | Bridge and harness, X-Plane 12 | UDP and HTTP on the PC | Laminar Research | `bridge/xplane_udp.py`, `xplane_truth.py`, `controls.py`, `surfaces.py`, `harness/xplane_reset.py`, `xplane_weather.py` |

The harness drives the ESP32-S3 with text lines over its USB port. We own both ends of that protocol; it is specified in [esp32-rx/README.md](../esp32-rx/README.md#harness-protocol-version-2).

```mermaid
flowchart LR
  X["X-Plane 12"] <-->|"IF-XP: UDP 49000, HTTP 8086"| B["Bridge and harness"]
  B <-->|"IF-FC: MSP v2 over USB"| F["INAV flight controller"]
  B <-->|"text lines over USB"| E["ESP32-S3"]
  E <-->|"IF-RC: CRSF, 420000 baud"| F
```

**Versions:** INAV 10 (`maintenance-10.x`, flown on 10.0.0-rc2), simulator protocol 3, X-Plane 12, ExpressLRS 4.1.0 as the receiver model.

**Rules for every interface**

- Numbers in binary frames are little-endian.
- All times are taken from one host clock, `perf_counter_ns` (SYS-BRG-002). The ESP32-S3 stamps its lines with its own microsecond clock.
- Sensor faults are applied to the IF-FC request only, never to X-Plane's state (SYS-FLT-002). Link faults act on IF-RC. A jammed surface acts on the IF-XP control output.

## IF-FC: bridge and flight controller

### Framing

MSP v2: `$X`, direction (`<` request, `>` reply, `!` error), flags u8, command u16, size u16, payload, CRC-8/DVB-S2 over everything after the direction byte. That is 9 bytes around the payload. The FC drops requests with a payload over 192 bytes. The port is the FC's USB virtual COM port, so the baud rate has no effect.

### Timing

| Item | Value |
| --- | --- |
| Loop | 50 Hz, lock-step: one request, then its reply before the next tick (D-013) |
| FC capacity | About 100 commands/s on a 10 ms cycle; round trip 0.5 to 10.8 ms ([measured](spikes/2026-12-14-loop-timing.md)) |
| Status polls | 4 per second by default, 10 in fault, mission and mode runs, 20 in RC link runs |
| No reply for 0.5 s | The bridge ends the run (SYS-SCN-004) |
| Fewer than 40 of 50 frames answered in any 1 s | The run goes on, but its verdict is INVALID (SYS-BRG-003) |

### Simulator frame: `MSP_SIMULATOR` (0x201F)

Request, 77 bytes of payload, 79 with airspeed, 80 with battery voltage as well:

| Field | Type | Unit and sign | Source in X-Plane |
| --- | --- | --- | --- |
| version, flags | u8, u16 | 3, see below | |
| GPS fix, satellites | u8, u8 | fix 2 = 3D | constants: 2 and 12 |
| latitude, longitude | i32, i32 | 1e-7 deg | RPOS |
| altitude | i32 | cm above sea level | RPOS |
| ground speed, course | i16, i16 | cm/s, 0.1 deg | `groundspeed`, `hpath` |
| velocity north, east, down | 3 x i16 | cm/s | RPOS (D-015) |
| roll, pitch, yaw | 3 x i16 | 0.1 deg; **pitch negated**: nose up is negative | RPOS |
| accelerometer x, y, z | 3 x i16 | 1/1000 g; **x negated** | `g_axil`, `g_side`, `g_nrml` |
| gyro x, y, z | 3 x i16 | 1/16 deg/s; **y and z negated** | RPOS P, Q, R |
| barometer | i32 | Pa | `barometer_current_pas` |
| magnetometer x, y, z | 3 x i16 | north vector in body axes x 16000 | computed from the attitude |
| battery voltage | u8 | 0.1 V; only present with `EXT_BATTERY_VOLTAGE` | constant or fault |
| airspeed | u16 | cm/s, true airspeed; only present with `AIRSPEED` or `EXTENDED_FLAGS` | `true_airspeed` |
| rangefinder, current | u16, u16 | not simulated: 0xFFFF and 0 | |
| 8 RC channels, RSSI | 9 x u16 | not used: RC arrives over IF-RC | |

GPS fields refresh at 5 Hz and `HAS_NEW_GPS_DATA` is set on those frames only. Everything else is new in every frame.

| Flag | Bit | When we set it |
| --- | --- | --- |
| `ENABLE` | 0 | Always |
| `SIMULATE_BATTERY` | 1 | With `--battery-v` |
| `MUTE_BEEPER` | 2 | Always |
| `USE_IMU` | 3 | With `--use-imu`: INAV computes its own attitude. Without it INAV copies ours, and an IMU fault does nothing |
| `HAS_NEW_GPS_DATA` | 4 | On frames with new GPS data |
| `EXT_BATTERY_VOLTAGE` | 5 | With `--battery-v` |
| `AIRSPEED` | 6 | Always |
| `GPS_TIMEOUT` | 8 | Fault `gps-timeout` |
| `PITOT_FAILURE` | 9 | Fault `pitot-fail` |

Reply, 19 bytes and then OSD data, which we ignore:

| Field | Type | Meaning |
| --- | --- | --- |
| roll, pitch, yaw, throttle | 4 x i16 | Stabilised mixer **inputs**, -500 to 500; throttle is -500 when disarmed. Not servo positions: X-Plane's aircraft does the elevon mixing |
| info | u8 | Bits 0-2 debug slot, bit 6 armed, bit 7 airplane |
| debug value | i32 | `debug[slot]` |
| roll, pitch, yaw | 3 x i16 | The FC's attitude, 0.1 deg. Without `USE_IMU` it echoes the request, which is how the bridge recognises a late reply |

### Status and setup commands

| Command | Used for |
| --- | --- |
| `MSP2_INAV_STATUS` (0x2000), `MSP_BOXIDS` (119) | Flight modes, arming flags and blockers |
| `MSP_NAV_STATUS` (121) | Nav mode, state and error. Its desired heading is stale in fixed-wing RTH: not used |
| `MSP_SENSOR_STATUS` (151) | Sensor health, in fault runs |
| `MSP2_INAV_AIR_SPEED` (0x2009), `MSP2_INAV_ANALOG` (0x2002) | Airspeed INAV flies on, battery state |
| `MSP_ALTITUDE` (109) | INAV's estimated height and its barometer's, in barometer fault runs |
| `MSP_SET_WP` (209), `MSP_WP` (118), `MSP_WP_GETINFO` (20) | Mission upload and read-back, disarmed only |
| `MSP2_INAV_FW_APPROACH` (0x204A) | Checks that an upload left the landing approaches alone ([PR-004](problem-reports/PR-004-mission-uploads-wipe-autoland.md)) |

### Hazards and limits

- Flags without `ENABLE` **reboot the FC**. The encoder refuses to build such a frame.
- Flags of 0 leave HITL mode, but **hang the FC** after full sensor frames until its USB is replugged ([PR-001](problem-reports/PR-001-fc-hangs-after-hitl-stop.md)). The bridge therefore ends without it and leaves the FC in HITL mode.
- Simulated GPS is ignored unless a UART is assigned to GPS, even with nothing wired to it.
- INAV hard-codes HDOP, EPH and EPV in HITL, so a degraded HDOP cannot be simulated.
- With `USE_IMU` INAV filters each gyro sample repeatedly ([PR-006](problem-reports/PR-006-hitl-gyro-filtered-again.md)): use the `gyro-filters-off` variant.

## IF-RC: ESP32-S3 and flight controller

### Electrical

| ESP32-S3 | FC | Carries |
| --- | --- | --- |
| GPIO5 (UART1 TX) | UART6 RX | RC channels, link statistics |
| GPIO6 (UART1 RX) | UART6 TX | Telemetry, MSP replies |
| GND | GND | Reference |

420000 baud, 8N1, not inverted, full duplex, 3.3 V, a series resistor in each signal line, no power wire. Details and values: [hardware/wiring.md](../hardware/wiring.md).

### Frames

A CRSF frame is address, length, type, payload and CRC-8/DVB-S2 over type and payload, 64 bytes at most.

| Type | Direction | Content |
| --- | --- | --- |
| 0x16 RC channels | to FC, 26 bytes | 16 x 11 bit; INAV reads `raw * 1024 / 1639 + 881` µs, so 881 to 2159 |
| 0x14 link statistics | to FC, 14 bytes | RSSI, LQ, SNR, at most every 100 ms while connected |
| telemetry, MSP replies | from FC | Relayed to the harness as they are |

### Channels

| Channel | Function | | Channel | Function |
| --- | --- | --- | --- | --- |
| CH1-CH4 | Roll, pitch, throttle, yaw | | CH9 | NAV POSHOLD |
| CH5 | ARM | | CH10 | NAV CRUISE |
| CH6 | ANGLE low, ACRO middle, MANUAL high | | CH11 | NAV ALTHOLD |
| CH7 | NAV RTH | | CH12 | FAILSAFE |
| CH8 | NAV WP | | CH13-CH16 | Not for modes: see below |

Switches are 1000, 1500 or 2000 µs. In ELRS Hybrid and Wide mode CH13 is never sent and CH14 to CH16 carry the arm copy, LQ and RSSI.

### Timing and loss of signal

| Event | What happens |
| --- | --- |
| RC frames | One per ELRS packet received, 150 Hz by default. Telemetry slots, sync packets and lost packets leave gaps, as with a real receiver (D-019) |
| 100 ms without an RC frame | INAV calls the signal stale |
| 200 ms + `failsafe_delay` x 100 ms | INAV enters failsafe: checked on a 100 ms grid. On the baseline's 5 that is 0.7 to 0.8 s after the last frame; measured 0.70 to 0.88 s after the cut |
| LQ and RSSI | Never trigger failsafe; only missing RC frames do |
| 500 ms without a line from the harness | The ESP32-S3 stops transmitting, so INAV enters failsafe |

At power-up the transmitter is off, the throttle and all switches are low.

The harness only counts the relayed telemetry frames. All FC state in the logs comes from IF-FC (SYS-GRD-002, D-063).

## IF-XP: bridge, harness and X-Plane

### UDP, port 49000

X-Plane answers to the port a request came from. There is no acknowledgement.

| Packet | Direction | Format | Used for |
| --- | --- | --- | --- |
| `RPOS` | request, then stream | reply: 5 byte header, 3 x f64, 10 x f32 (69 bytes) | Position, attitude, velocity, body rates |
| `RREF` | request, then stream | request: rate i32, index i32, path 400 bytes; reply: index i32, value f32, repeated | The datarefs below |
| `DREF` | to X-Plane | value f32, path padded to 500 bytes (509 in all) | Controls and overrides |
| `CMND` | to X-Plane | command path | `sim/operation/reset_flight` |

Both streams are requested at 100 Hz but come once per drawn frame, about 62 Hz on the bench. Position comes from `RPOS` because an `RREF` latitude is a 32-bit float and only good to about 0.4 m.

| Read | Dataref |
| --- | --- |
| Airspeed | `sim/flightmodel/position/true_airspeed`, `sim/flightmodel/position/indicated_airspeed` |
| Load factors | `sim/flightmodel/forces/g_nrml`, `sim/flightmodel/forces/g_axil`, `sim/flightmodel/forces/g_side` |
| Pressure | `sim/weather/aircraft/barometer_current_pas` |
| Ground track | `sim/flightmodel/position/groundspeed`, `sim/flightmodel/position/hpath` |
| Time | `sim/time/total_running_time_sec`, `sim/time/paused` |

| Written | Dataref | Value |
| --- | --- | --- |
| Every tick | `sim/operation/override/override_joystick` | 1, and 0 at the end of a run |
| Every tick | `sim/joystick/yoke_roll_ratio` | roll / 500 |
| Every tick | `sim/joystick/yoke_pitch_ratio` | -pitch / 500 |
| Every tick | `sim/joystick/yoke_heading_ratio` | -yaw / 500 |
| Every tick | `sim/cockpit2/engine/actuators/throttle_ratio_all` | (throttle + 500) / 1000 |
| On arming | `sim/flightmodel/controls/parkbrake` | 0 |
| Jammed surface | `sim/operation/override/override_control_surfaces`, `sim/flightmodel2/wing/*_deg` | Every surface, from the measured map (D-030) |

### HTTP, port 8086

X-Plane's Web API (`/api/v2/datarefs`, X-Plane 12.1.4 or later), reachable from the same PC only. The harness uses it between flights to set the wind layers under `sim/weather/region/` (D-047), never in the sensor loop.

### Timing and limits

- X-Plane does not run in step with us. A frame may reuse the last truth sample; the log counts those. Repeatability comes from a fixed start, seeded faults and repeated runs.
- No truth for 0.5 s ends the run (SYS-SCN-004).
- `reset_flight` drops the subscriptions and brings back the loaded flight's weather. The harness subscribes again, then writes the wind.
- The flight loaded in X-Plane must start on the runway. The harness accepts 5 m and 5 deg from its start on GE99 runway 05 (D-035).
