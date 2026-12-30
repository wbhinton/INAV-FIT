# ESP32-S3 receiver emulator: candidate test catalog

Draft, 16 Dec 2026. A deliberately exhaustive list of the tests the ESP32-S3 makes possible when it stands in for the ELRS receiver on UART6. Many will never run. The list exists so that we choose tests on purpose rather than by what came to mind first. Chosen candidates become `TC-nnn` test cases with requirements in [requirements.md](requirements.md). Until a candidate is chosen it is not a test: the project rule "no test without a requirement" still holds.

IDs here are candidate IDs (`RX-<group><n>`), not test case IDs. Fault IDs `F-RC-01` to `F-RC-03` already exist in the fault catalog. `F-RC-04` and later are proposals.

## What the ESP32-S3 can do

The ESP32-S3 controls everything the FC sees on its receiver UART, and nothing else:

- **RC channels:** 16 channels in CRSF `RC_CHANNELS_PACKED` frames (0x16) at any rate, with any values, including out-of-range ones.
- **Link statistics:** `LINK_STATISTICS` frames (0x14) with any RSSI, LQ, SNR and RF mode. INAV takes RSSI from the active antenna's uplink RSSI and keeps LQ as reported.
- **Framing faults:** it can drop frames, delay them, corrupt their CRC, truncate them, insert garbage bytes or stretch the gaps between bytes. INAV's parser resets when a frame takes over 1750 µs.
- **UART faults:** it can hold the line idle or low, or send at the wrong baud rate (CRSF is 420000 baud, 8N1, not inverted).
- **Behave like ExpressLRS:** in its default ELRS profile it reproduces what an ExpressLRS 4.1 receiver sends at a chosen packet rate, telemetry ratio and switch mode: frames only for received packets, quantised channels, LQ and RSSI in CH15 and CH16, and the receiver's connect and disconnect timing ([firmware README](../esp32-rx/README.md#the-elrs-model)). Faults then act on the radio link, and the model decides what the FC sees.
- **Telemetry back:** it can read everything the FC sends on UART6 and relay it to the harness. That covers the scheduled telemetry frames (attitude, battery, flight mode, GPS, baro altitude and vario, airspeed, each at 10 Hz), plus replies to MSP-over-CRSF requests (0x7A/0x7C, answered with 0x7B) and device info (0x29).

Checked against INAV `maintenance-10.x` (`rx/crsf.c`, `rx/crsf.h`, `telemetry/crsf.c`, `docs/Failsafe.md`). One finding matters for grading: on a normal two-wire (full-duplex) link, INAV keeps sending telemetry when RC frames stop. The harness therefore still sees the FC's own view, including the `!FS!` flight mode, during an RC-loss test. RX-H1 confirms this on the bench.

## What the ESP32-S3 cannot test

| Out of reach | Use instead |
| --- | --- |
| Sensor faults (GPS, pitot, IMU, baro, mag, battery) | The bridge's sensor transforms |
| Control-surface faults | X-Plane surface overrides |
| Real RF effects: range, interference, antennas, binding, ELRS's own packet-rate switching | Real ELRS hardware (out of scope) |
| Bugs in real ELRS receiver firmware | Not in scope: we test INAV |
| Single-wire half-duplex CRSF (`serialrx_halfduplex`) | Possible, but needs rewiring; see RX-F9 |

## How results are observed

| Source | Gives | Cost |
| --- | --- | --- |
| CRSF telemetry relayed by the ESP32-S3 | Flight mode text (`!FS!`, `RTH`, `WP`, `HOLD`, `ANGL` and others), attitude, GPS, baro altitude, airspeed, battery, at 10 Hz | Free: it uses no USB MSP budget |
| MSP over USB (bridge) | `MSP2_INAV_STATUS` (modes, arming flags), `MSP_NAV_STATUS`, `MSP_RC` (channel values as INAV decoded them) | Uses the ~50 spare commands per second |
| X-Plane truth | What the aircraft really did | Free |
| ESP32-S3 log | Exact time of every frame sent, dropped or corrupted | Free |
| Blackbox (SPI flash) | Failsafe phase, RC commands and nav state at loop rate | Pulled after the run |

The harness takes the FC's state from MSP (D-063). It counts the relayed telemetry but does not decode it yet, so the tests below that read telemetry need a decoder first.

Priority key: **G1** means needed for the phase 1 exit gate. **P2** means phase 2. **C** means candidate: worth having, not scheduled. **X** means listed for completeness and unlikely to run.

## A. Rig checks and tool qualification (TC-0xx)

These tests check the tester (the DO-330 idea). They prove the ESP32-S3 and its harness driver do what the scenario says before any INAV verdict is trusted.

| ID | Test | How | Pass means | Maps to | Pri |
| --- | --- | --- | --- | --- | --- |
| RX-A1 | Channel values end to end | Send fixed patterns on all 16 channels (988, 1500, 2012 µs, and distinct values per channel); read them back with `MSP_RC` | Every channel matches within ±1 µs (CRSF 11-bit rounding); the order is right (AETR) | SYS-SCN-003, SYS-CFG-003 | G1 |
| RX-A2 | Mode map | Toggle CH5 to CH12 one at a time; read the active boxes over MSP | Each channel turns on only its own mode, per the fixed channel map. Nav modes that need GPS are checked with a fix | SYS-CFG-003 | G1 |
| RX-A3 | Receiver source check | With the ESP32-S3 silent, read the arming flags | The FC reports RX lost, which proves no other receiver (UART1) is feeding it; the config check alone cannot show this | SYS-CFG-002 | G1 |
| RX-A4 | Safe power-up | Reset the ESP32-S3 and the FC in both orders | No arm, no mode change; channels stay at the safe defaults (ARM low, throttle low) until the harness commands otherwise | SYS-SAF-001, STK-010 | G1 |
| RX-A5 | Harness watchdog | Kill the harness, or unplug the ESP32-S3's USB, mid-flight | The ESP32-S3 stops sending RC frames within its timeout (proposed: 500 ms), so INAV enters failsafe | SYS-SCN-004 | G1 |
| RX-A6 | Frame cadence | Run at 50, 150, 250 and 500 Hz; compare the ESP32-S3 timestamps with a logic analyser on the TX line | Mean rate within 1 %, jitter under 100 µs (guess) | new SYS-FLT (fault timing) | P2 |
| RX-A7 | Fault timing accuracy | Command 100 ms, 500 ms and 5 s outages; measure them on the TX line | Outage within ±1 frame of the command | SYS-FLT-001 | P2 |
| RX-A8 | Command latency | Harness command, then the FC's mode change seen over MSP and telemetry | Bounded latency, measured and subtracted in time-to-detect envelopes | SYS-GRD-001 | P2 |
| RX-A9 | Telemetry decoder | Compare relayed attitude, GPS and altitude with MSP and truth over a nominal flight | Decoded values agree within their resolution | SYS-GRD-002 | P2 |
| RX-A10 | Known-bad run | Inject an RC loss into TC-001 (nominal mission) without telling the grader | The grader reports FAIL. A PASS means the grader is broken | DO-330, tests/ | P2 |
| RX-A11 | Fault ends cleanly | After each fault, check the next frames are nominal | Nominal frames resume within one frame period | SYS-FLT-004 | P2 |
| RX-A12 | ELRS model against a real receiver | Same packet rate, telemetry ratio and switch mode on the GX12 and the real ELRS receiver (UART1), then on the ESP32-S3 (UART6); for each, read `MSP_RC` and the arming flags while switching the transmitter off for 1 s and for 5 s | Channel values (including CH13 to CH16), time to RX lost and time to recover match within one frame period plus the model tolerances in `esp32-rx/README.md` | DO-330, SYS-FLT-001 | P2 |

## B. Arming and disarming

| ID | Test | How | Checks | Maps to | Pri |
| --- | --- | --- | --- | --- | --- |
| RX-B1 | Normal arm and disarm | Throttle low, then ARM high, then low | Arms; disarms on the ground | SYS-SCN-003 | G1 |
| RX-B2 | Arming refused: throttle high | ARM high with throttle above low | Refused, with the throttle arming flag set | new SYS-SAF | C |
| RX-B3 | Arming refused: switch already on | Boot, or link up, with ARM already high | Refused until the switch is cycled | new SYS-SAF | C |
| RX-B4 | Arming refused: RX lost | No frames, or failsafe active, then ARM high | Refused | new SYS-SAF | C |
| RX-B5 | Arming refused: nav mode on | ARM with RTH, WP or POSHOLD already on (`nav_extra_arming_safety`) | Refused or allowed per setting | new SYS-SAF | C |
| RX-B6 | Re-arm lockout after a failsafe disarm | Failsafe disarm, then restore the link | Arming stays locked until the signal has been back 30 s and ARM is off (`Failsafe.md`) | new SYS-SAF | C |
| RX-B7 | ARM switch dropped in flight | ARM low for 1 frame, 100 ms and 1 s while airborne | What a fixed wing does: disarms, ignores, or needs a hold. Documents a hazard | new SYS-SAF | C |

## C. Flight modes through RC

| ID | Test | How | Checks | Maps to | Pri |
| --- | --- | --- | --- | --- | --- |
| RX-C1 | Each mode in and out | ANGLE, ACRO, MANUAL, ALTHOLD, CRUISE, POSHOLD, RTH, WP, one at a time | Each mode engages (MSP and telemetry) and the aircraft behaves as the mode should | SYS-SCN-003 | G1 for ANGLE and RTH, P2 for the rest |
| RX-C2 | FAILSAFE switch (CH12) | CH12 high, then low | The procedure starts with no `failsafe_delay`; control returns at once on release (per `Failsafe.md`) | F-RC-01 (logic only) | G1 |
| RX-C3 | Mode priority | Several switches on at once (RTH and WP; WP and POSHOLD; MANUAL and RTH) | INAV's priority order; no unexpected mode | new SYS-SCN | C |
| RX-C4 | Mode refused | WP with no mission, nav modes with no GPS fix or no home | Refused, and the FC stays in its previous mode | new SYS-SCN | C |
| RX-C5 | Switch chatter | Toggle a mode switch at 2, 5 and 10 Hz for 5 s | No unsafe attitude transient; final mode correct | proposed F-RC-04 | C |
| RX-C6 | Pilot input in nav modes | Roll stick in CRUISE, pitch in ALTHOLD, throttle above mid in RTH | Heading, altitude and throttle respond per INAV settings (`nav_fw_allow_manual_thr_increase` was a hazard on 14 Dec) | new SYS-SCN | C |
| RX-C7 | Runway takeoff and climb-out | The [standard run sequence](requirements.md#standard-run-sequence): arm on the runway, ANGLE takeoff on harness sticks, handover to the start mode, established gate (TC-002). There is no NAV LAUNCH: X-Plane has no catapult or hand launch (D-020) | Arms; lifts off within the distance limit; reaches the established gate; T0 logged. Every flight test depends on it | SYS-SCN-005, SYS-SCN-006 | G1 |
| RX-C8 | Waypoint mission flown by script | Upload a mission over MSP, switch WP on over RC | Needed by TC-001 | SYS-SCN-002 | G1 |

## D. RC link loss (F-RC-01, F-RC-03)

The baseline has `failsafe_delay = 5` (0.5 s), `failsafe_recovery_delay = 5` (0.5 s) and procedure RTH. From INAV 10 source (`rx/rx.c`, `flight/failsafe.c`): only RC frames count as signal (link statistics do not); the signal goes stale 100 ms after the last RC frame; the failsafe link goes DOWN once no valid data has been processed for 200 ms + `failsafe_delay` x 100 ms, checked on a 100 ms grid, so about 800 ms after the last frame. Recovery needs 200 ms + `failsafe_recovery_delay` x 100 ms of good data (about 700 ms). LQ and RSSI never trigger failsafe. RX-D2 confirms these numbers on the bench.

| ID | Test | How | Checks | Maps to | Pri |
| --- | --- | --- | --- | --- | --- |
| RX-D1 | Link lost in cruise | Stop all frames | Failsafe, then RTH (TC-101) | F-RC-01, TC-101 | G1 |
| RX-D2 | Outage length sweep | Outages of 0.1, 0.2, 0.3, 0.5, 0.7, 1 and 5 s | The real detection threshold. Below it: no failsafe, with stage-1 channel behaviour recorded. Above it: failsafe. Boundary-value testing | F-RC-01 | P2 |
| RX-D3 | Link back during RTH | Restore after N s, sticks centred, then move the sticks | Recovery delay respected; whether stick motion is needed (`failsafe_stick_threshold`); no transient over 20° (TC-102) | F-RC-03, TC-102 | G1 |
| RX-D4 | Link back with different switch states | Restore with ARM low, another mode selected, or throttle high | What INAV does with each. ARM low in the air is a hazard to document | F-RC-03 | P2 |
| RX-D5 | Loss in every mode and phase | Loss in MANUAL, ACRO, ANGLE, CRUISE, ALTHOLD, POSHOLD, mid-WP, climbing, turning, near home | Same procedure from every state | F-RC-01 | P2 |
| RX-D6 | Procedure variants | Repeat RX-D1 with the `variants/` files: LAND, trackback, RTH landing on failsafe only; plus DROP and NONE (new variants) | Each procedure as configured | F-RC-01 | P2 |
| RX-D7 | Loss near home | Inside `failsafe_min_distance` (needs a variant that sets it) | The min-distance procedure runs instead | F-RC-01 | C |
| RX-D8 | Loss on the ground, disarmed | Stop frames while disarmed, then restore | Arming blocked, then allowed again | F-RC-01 | C |
| RX-D9 | Flapping link | 2 s off, 2 s on, repeated; then 0.4 s on, 0.6 s off | The failsafe state machine does not thrash; the recovery delay holds | proposed F-RC-05 | P2 |
| RX-D10 | Long loss | 10 min outage | RTH loiter holds; nothing times out unexpectedly | F-RC-01 | C |
| RX-D11 | Loss with no home or no GPS fix | Loss before GPS fix or home is set | INAV's fallback (land or drop) | F-RC-01 | C |
| RX-D12 | Loss plus GPS loss | F-RC-01 plus bridge F-GPS-01 | RTH without position: emergency landing or dead reckoning per variant | F-RC-01, F-GPS-01 | P2 |
| RX-D13 | Loss plus other faults | F-RC-01 with pitot failure, GPS jump, gyro drift or jammed elevon | Failsafe still completes inside the envelope | combined | C |

## E. Degraded link (F-RC-02 and proposals)

| ID | Test | How | Checks | Maps to | Pri |
| --- | --- | --- | --- | --- | --- |
| RX-E1 | Random frame drop | Drop 10, 50, 80, 95 and 99 % of frames, at random from a logged seed | No false failsafe while frames still arrive inside the timeout; find where it starts | F-RC-02 | P2 |
| RX-E2 | Burst loss | Bursts just under and just over the detection threshold (Gilbert-Elliott model) | Clean behaviour either side of the threshold | F-RC-02 | P2 |
| RX-E3 | Low packet rate | 500, 250, 150, 50, 25 and 4 Hz (ELRS rates) | Control quality, RC smoothing; no failsafe | proposed F-RC-06 | C |
| RX-E4 | Rate change mid-flight | Step from 150 to 25 Hz and back | No transient | proposed F-RC-06 | C |
| RX-E5 | Timing jitter | Same mean rate, irregular gaps | No effect below the timeout | proposed F-RC-06 | C |
| RX-E6 | RSSI and LQ ramp down | Link statistics drop to 0 while RC frames keep coming | INAV reports it (telemetry, OSD warning) and does not fail safe on LQ alone. Logic conditions on LQ, if configured, fire | F-RC-02 | P2 |
| RX-E7 | Inconsistent statistics | LQ 0 but RC frames normal; or LQ 100 with no RC frames | Which signal INAV trusts | proposed F-RC-07 | C |
| RX-E8 | No link statistics | RC frames only, no 0x14 frames | RSSI and LQ shown as 0 or unknown; no false failsafe | proposed F-RC-07 | X |

## F. Corrupt and malformed frames (robustness)

These cases check that the FC's CRSF parser fails safe. A bad frame must never become a bad command.

| ID | Test | How | Checks | Maps to | Pri |
| --- | --- | --- | --- | --- | --- |
| RX-F1 | Bad CRC | Corrupt the CRC on N % of frames | Treated as lost frames; no wrong channel values reach `MSP_RC` | proposed F-RC-08 | P2 |
| RX-F2 | Malformed frames | Truncated frames, wrong length byte, wrong sync or address byte, unknown type, oversized length | Parser resyncs; no lock-up; recovery time measured | proposed F-RC-08 | C |
| RX-F3 | Garbage between frames | Random bytes and UART breaks between valid frames | Resync time; no false channel values | proposed F-RC-08 | C |
| RX-F4 | Slow bytes | Inter-byte gap over 1750 µs inside a frame | Frame discarded (parser reset), as the source says | proposed F-RC-08 | C |
| RX-F5 | Baud rate error | ±1, 2, 3 and 5 % from 420000 | Where frames start to fail; documents the margin | proposed F-RC-09 | X |
| RX-F6 | Bit errors | Flip random bits at a set error rate | CRC catches them; any escape is counted (statistical) | proposed F-RC-08 | X |
| RX-F7 | Frames too fast | Back-to-back frames with no gap, above 1 kHz | No overrun; latest values used | proposed F-RC-06 | X |
| RX-F8 | Line stuck | TX held low (break) or high (idle) | Same as link loss | F-RC-01 | C |
| RX-F9 | Half-duplex CRSF | Single wire, `serialrx_halfduplex` on (rewire) | Same results as full duplex | none yet | X |

## G. Wrong channel values (receiver failsafe modes and stuck sticks)

Real ELRS receivers can be set to send "no pulses", the last position or custom positions on link loss. Only "no pulses" lets INAV detect the loss. These tests show what the other two settings do to an INAV aircraft.

| ID | Test | How | Checks | Maps to | Pri |
| --- | --- | --- | --- | --- | --- |
| RX-G1 | Receiver holds last position | Keep sending frozen channels; LQ to 0 | INAV cannot tell; the aircraft holds its last command. A configuration hazard to document | proposed F-RC-10 | P2 |
| RX-G2 | Receiver sends custom positions | Switch to preset values: CH12 FAILSAFE high, or throttle low and sticks centred | FAILSAFE-switch path works as a receiver failsafe; the throttle-low preset's outcome is recorded | proposed F-RC-10 | C |
| RX-G3 | Flight channel out of range | AETR below `rx_min_usec` or above `rx_max_usec` | Failsafe (per `Failsafe.md`) | proposed F-RC-11 | P2 |
| RX-G4 | Aux channel out of range | An aux channel out of range | Per-channel `rxfail` behaviour (hold or set value) | proposed F-RC-11 | C |
| RX-G5 | Stuck stick | One stick channel frozen while the others move | Effect on the mode in use; nav modes should mask it | proposed F-RC-12 | C |
| RX-G6 | Single-frame glitch | One frame with a spike on a stick, ARM or a mode switch | Any reaction? Debounce? | proposed F-RC-12 | C |
| RX-G7 | Stick noise | ±5 to ±50 µs noise on the sticks | Deadband holds; no servo jitter or mode drift | proposed F-RC-12 | X |
| RX-G8 | Channel order mistake | Send TAER instead of AETR | RX-A1 or the pre-flight check catches it before flight | SYS-CFG-003 | C |
| RX-G9 | Throttle stuck high in nav modes | Throttle above mid through RTH | Full nav throttle and wide turns, as seen on 14 Dec 2026: document it, or require mid throttle in scenarios | new SYS-SCN | C |

## H. Telemetry and MSP over CRSF

| ID | Test | How | Checks | Maps to | Pri |
| --- | --- | --- | --- | --- | --- |
| RX-H1 | Telemetry during RC loss | Stop RC frames; keep listening | Telemetry keeps flowing on full duplex, as the source says; the grader can rely on `!FS!` | SYS-GRD-002 | G1 |
| RX-H2 | Mode text tracks modes | Compare the telemetry flight-mode text with MSP modes in every test | Same mode, within one telemetry period (100 ms) | SYS-GRD-002 | P2 |
| RX-H3 | FC belief versus truth | Telemetry attitude, GPS, altitude and airspeed against X-Plane truth during sensor faults | Shows how the FC read each fault (pitot failure, GPS loss) | SYS-GRD-002 | P2 |
| RX-H4 | Telemetry rate | Count frames per type | 10 Hz per type; drops counted | SYS-GRD-002 | C |
| RX-H5 | MSP over CRSF | Send MSP requests in 0x7A frames, read 0x7B replies | Status and nav state read over the RC link, freeing the USB MSP budget. Mission upload with 0x7C is possible | SYS-GRD-002, SYS-SCN-002 | C |
| RX-H6 | Device info | Request 0x29 | FC identity read over CRSF for the pre-flight check | SYS-CFG-002 | X |
| RX-H7 | Telemetry under MSP load | Heavy MSP over CRSF during flight | Telemetry rate holds | SYS-GRD-002 | X |

## P. Packet rate and ELRS settings

These tests check whether the receiver settings a pilot picks change how INAV handles a bad link. INAV's thresholds are fixed in time (100 ms stale, about 800 ms to failsafe), but the packet rate, telemetry ratio and switch mode change how many lost packets reach those thresholds, how fast the link recovers, and what the aux channels carry. Each test runs in the ELRS profile at several rates, for example `F1000`, `500`, `250`, `150`, `50`, `D250`, `900-100` and `900-25`.

| ID | Test | How | Checks | Maps to | Pri |
| --- | --- | --- | --- | --- | --- |
| RX-P1 | Failsafe time across rates | RX-D1 (transmitter off in cruise) at each rate | Time from the last RC frame to `!FS!` is the same, about 800 ms, at every rate. INAV's thresholds do not depend on the rate | F-RC-01 | P2 |
| RX-P2 | Random loss against packet rate | `DROP` and `BURST` sweeps at each rate | At low rates fewer lost packets make a gap over 100 ms (three at 25 Hz). Find the loss level where the signal starts to drop out, and where failsafe starts, per rate | F-RC-02 | P2 |
| RX-P3 | Telemetry ratio gaps | `TLM 2` at `50` (40 ms gaps) and at `900-25` (80 ms gaps: one lost packet makes 120 ms) | No false failsafe on a clean link; how much margin is left before the 100 ms threshold | F-RC-02, proposed F-RC-06 | P2 |
| RX-P4 | Recovery depends on the telemetry setting | 5 s outage during RTH with `TLM STD`, `OFF` and `RACE` (armed) | With telemetry off the transmitter keeps its 5 s SYNC interval, so control can come back up to 5 s later than with Std. Measure the extra time in failsafe | F-RC-03 | P2 |
| RX-P5 | Short against long outage | Outages just under and just over the rate's disconnect timeout (2.5 s at `F1000`, 3.5 s at `150`, 6 s at `900-25`) | Under: frames resume on the first packet, and link statistics continue with LQ falling. Over: link statistics stop, and frames return only after resync and a full channel set | F-RC-01, F-RC-03 | P2 |
| RX-P6 | Switch positions against mode ranges | Step every mode switch through all six Hybrid positions (1000, 1275, 1425, 1575, 1725, 2000 µs and centre 1500) and through Wide's 64 | Which positions turn each INAV mode on. With "on" at 1700-2100 µs, Hybrid's 1725 µs position counts as on | SYS-CFG-003 | P2 |
| RX-P7 | CH13 to CH16 under ELRS | Hybrid, Wide and 8ch: read `MSP_RC` | CH13 arrives as 2159 µs (never sent), which is above `rx_max_usec`, so INAV treats it as invalid. CH14 is the arm copy, CH15 is LQ, CH16 is RSSI. Confirms that no mode can live on CH13 to CH16 under these switch modes (see the note below) | SYS-CFG-003 | G1 |
| RX-P8 | Full-resolution modes | `333F` and `100F` with `16CH` and `12CH` | 16ch halves the update rate of every channel, sticks included; control quality against 8ch | proposed F-RC-06 | C |
| RX-P9 | DVDA under loss | `D250` against `F500` and `250` with the same `DROP` | DVDA's repeats keep frames coming at loss levels that cause gaps on other rates | F-RC-02 | C |
| RX-P10 | Rate change in flight | `ELRS <other rate>` in cruise (the link resyncs, as when a pilot changes rate) | The length of the gap, and whether it causes a failsafe | proposed F-RC-06 | C |
| RX-P11 | 900 MHz recovery | 5 s outage at `900-100` and `900-25` | Recovery is slower (600 ms SYNC interval); measure the extra time in failsafe | F-RC-03 | C |

**Channel map note (RX-P7).** Under Hybrid and Wide, ELRS carries CH5 (one bit) and CH6 to CH12; CH13 is never sent, and CH14 to CH16 carry the arm copy, LQ and RSSI. 8ch carries only CH5 to CH8, 12ch CH5 to CH12, and 16ch everything. With NAV LAUNCH dropped (D-020), every mode sits on CH5 to CH12, so every switch mode except 8ch drives the full map. In 8ch the nav and FAILSAFE switches (CH9 to CH12) do not arrive, which limits 8ch to tests that need none of them.

## Proposed new faults

| ID | Fault |
| --- | --- |
| F-RC-04 | Mode-switch chatter |
| F-RC-05 | Flapping link (repeated short outages) |
| F-RC-06 | Packet rate change, low rate or jitter |
| F-RC-07 | Inconsistent or missing link statistics |
| F-RC-08 | Corrupt or malformed CRSF frames |
| F-RC-09 | Wrong UART baud rate |
| F-RC-10 | Receiver failsafe set to hold or custom positions |
| F-RC-11 | Channel values out of range |
| F-RC-12 | Stuck, glitching or noisy channel |

## What this means for the firmware

The G1 and P2 rows set the minimum ESP32-S3 feature set. Firmware 0.2.0 has all eight, plus the ELRS profile for group P ([esp32-rx/README.md](../esp32-rx/README.md)):

1. Send 16 channels at a set rate (50 to 500 Hz), with values set by the harness.
2. Send link statistics with set RSSI and LQ values.
3. Stop sending, for a set time or until told otherwise.
4. Drop frames at random from a seed, and in bursts.
5. Corrupt the CRC on chosen frames.
6. Run a watchdog that stops RC frames if the harness goes quiet.
7. Relay every FC telemetry frame to the harness with a timestamp.
8. Log every frame sent, dropped or corrupted, with a timestamp.

Groups F, G7, E3 to E5 and H5 to H7 need more byte-level control. The firmware should keep the frame encoder separate from the scheduler, so those cases can be added later without a rewrite.

## Open points

- Measure INAV's own RX signal timeout (RX-D2). It decides every RC-loss envelope.
- Read `failsafe_stick_threshold` on the FC (not set in our config files). It decides whether RX-D3 passes control back on link return alone.
- Read the `rxfail` defaults for aux channels (RX-G4). `Failsafe.md` does not cover them.
