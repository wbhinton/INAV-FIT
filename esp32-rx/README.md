# esp32-rx

ESP32-S3 firmware that emulates an ELRS receiver. It sends 16 CRSF channels and link statistics to the FC on UART6, injects RC link faults on command, and relays the FC's CRSF telemetry to the harness over USB. The [test catalog](../docs/esp32-rx-test-catalog.md) lists the tests it enables. C++ on PlatformIO and Arduino (D-018).

| Signal | ESP32-S3 pin | FC |
| --- | --- | --- |
| CRSF out (UART1 TX) | GPIO5 | UART6 RX (R6, PC7) |
| CRSF in (UART1 RX) | GPIO6 | UART6 TX (T6, PC6) |
| Ground | GND | GND |

Wiring and the reasons for it: [hardware/wiring.md](../hardware/wiring.md). The SuperMini is only the board this was developed on; other ESP32 boards work by changing `board` in `platformio.ini` and the two pin constants in `src/main.cpp` (see [Other boards](../hardware/wiring.md#other-boards)).

## Layout

| Path | Contents |
| --- | --- |
| `lib/rxcore/src/crsf.*` | CRSF frames: CRC-8/DVB-S2, channel packing, link statistics, telemetry frame parser |
| `lib/rxcore/src/faults.*` | Seeded fault engine: outage, random drop, burst loss (Gilbert model), CRC corruption |
| `lib/rxcore/src/elrs.*` | ExpressLRS link and receiver model: air rates, switch modes, LQ, connection state machine |
| `lib/rxcore/src/emulator.*` | Slot schedule, profiles, harness watchdog, telemetry relay, the command protocol below |
| `src/main.cpp` | Arduino glue only: USB CDC lines in and out, UART bytes to and from the FC |
| `test/host/` | Unit tests of `rxcore`, built with the PC's g++ (`pixi run fw-test`) |

`rxcore` makes no Arduino or ESP-IDF calls. Time comes in as a microsecond count and all output goes through a `Sink` interface, so the same code is unit-tested on the PC and runs on the board.

## Build, test, flash

PlatformIO is expected system-wide (`pixi global install platformio`; see the main [README](../README.md)).

```powershell
pixi run fw-test                          # unit tests on the PC (also part of pixi run check)
pixi run fw-build                         # build for the ESP32-S3 SuperMini
pixi run fw-flash --upload-port COMx      # build and flash over native USB
```

If flashing fails to connect, hold BOOT, tap RESET, release BOOT, then flash again. After flashing, tap RESET.

## Two profiles

| Profile | What the FC sees | Use for |
| --- | --- | --- |
| `ELRS` (default) | What an ExpressLRS 4.1 receiver sends at the chosen packet rate, telemetry ratio and switch mode: frames only on received RC packets, quantised channels, LQ and RSSI in CH15/CH16, link statistics every 100 ms while connected, the connect and disconnect state machine | Every flight test: the FC is exercised as it would be in the field |
| `IDEAL` | One frame per slot at `RATE` Hz with every channel at full resolution, and link statistics from `LS` at `LSRATE` | Rig checks that need exact values (RX-A1), and wire-level faults (group F) |

Faults act where they would in the real world. In `ELRS`, `DROP`, `BURST` and `OUTAGE` lose packets over the air, and the receiver model decides what the FC sees: a short outage just stops RC frames, while one longer than the rate's disconnect timeout also stops link statistics and forces a resync. `CORRUPT` is always a wire fault: it breaks the CRC of a frame the receiver does send.

## The ELRS model

Built from the ExpressLRS 4.1.0 source (tag `4.1.0`, July 2026): `src/src/common.cpp` (air rates), `src/include/crsf_protocol.h` (channel conversions), `src/lib/OTA/OTA.cpp` (switch modes), `src/src/rx_main.cpp` and `src/src/rx-serial/SerialCRSF.cpp` (receiver), `src/lib/LQCALC/LQCALC.h` (LQ). The code is in `lib/rxcore/src/elrs.*`.

**Packet rates** (`ELRS <name>`, list with `RATES`):

| Band | Names |
| --- | --- |
| 2.4 GHz (SX1280) | `F1000`, `F500`, `D500`, `D250`, `500`, `333F` (333Hz Full), `250`, `150`, `100F` (100Hz Full), `50` |
| 2.4 GHz (LR1121 FSK) | `K1000`, `DK500`, `DK250` |
| 900 MHz | `900-K1000F`, `900-250`, `900-200F`, `900-200`, `900-100F`, `900-100`, `900-50`, `900-25`, `900-D50` |
| Dual band (X-Band) | `X150`, `X100F` |

Each rate carries its slot interval, DVDA repeat count, packet size, Std telemetry ratio, disconnect and lock timeouts, SYNC interval and `rf_mode` value.

**What each switch mode puts on the FC's channels** (`SWITCH`; Hybrid and Wide on 4-byte rates, 8ch, 16ch and 12ch on Full rates):

| Channel | Hybrid | Wide | 8ch | 16ch (Rate/2) | 12ch (Mixed) |
| --- | --- | --- | --- | --- | --- |
| CH1-4 | 10 bit, every packet, 988-2012 µs | same | 10 bit, every packet | 10 bit, every 2nd packet | 10 bit, every packet |
| CH5 | 1 bit: 1000 or 2000 µs | same | 10 bit | 10 bit, every 2nd | 10 bit, every 2nd |
| CH6-11 | 6 positions, round robin (7 packets) | 64 positions, round robin (8 slots) | CH6-8: 10 bit | 10 bit, every 2nd | 10 bit, every 2nd |
| CH12 | 16 positions | 64 positions | not sent | 10 bit, every 2nd | 10 bit, every 2nd |
| CH13 | never sent: raw 2047 (INAV reads 2159 µs) | same | same | 10 bit, every 2nd | same as Hybrid |
| CH14 | copy of the arm bit | same | same | 10 bit, every 2nd | same as Hybrid |
| CH15 | LQ (0-100 % scaled to 988-2012 µs) | same | same | 10 bit, every 2nd | same as Hybrid |
| CH16 | RSSI (sensitivity floor to -50 dBm, scaled) | same | same | 10 bit, every 2nd | same as Hybrid |

Hybrid's 6 positions come out at 1000, 1275, 1425, 1575, 1725 and 2000 µs, plus 1500 µs for a centred switch. Full-resolution channels lose their lowest bit. The arm bit is CH5 above 1500 µs.

**Timing the FC sees:**
- One RC frame per RC packet received, nothing more: telemetry slots (1:N), SYNC slots and lost packets leave gaps. With telemetry 1:2 at 50 Hz the FC gets 25 frames a second, 40 ms apart.
- DVDA rates (D250, D500, DK250, DK500, 900-D50) send each packet 2 or 4 times and output one frame per group if any copy arrives.
- Link statistics at most every 100 ms while connected or resyncing; none once disconnected.
- Connected becomes disconnected after the rate's `DisconnectTimeoutMs` without a packet (2.5 s at 2.4 GHz high rates, 3.5 s at 150 Hz, 6 s at 900 MHz 25 Hz).
- Reconnecting needs a SYNC from the transmitter, about 5 good packets, then a full set of channels. The transmitter sends SYNC every 3 to 11 ms (2.4 GHz) or 600 ms (900 MHz) once it stops hearing telemetry, but only every 5 s while it still thinks the link is up. So **with telemetry off (or `RACE` while armed) a reconnect can take up to 5 s.**
- `TX OFF` means the transmitter stops; the receiver model keeps running, as a real receiver would.

**Simplified or not modelled** (to check against a real receiver on the bench, candidate RX-A12):
- The phase-lock conditions for tentative to connected (`LPF_Offset`) are assumed met at once; only the packet count (`minLqForChaos`) is modelled.
- The transmitter's telemetry-lost timeout is approximated as the larger of 512 ms and five telemetry periods.
- `Race` telemetry switches at once on arming; ELRS applies it at the next SYNC.
- Hop intervals of the 900 MHz and LR1121 FSK rates are assumed (4 and 2); they only change the reconnect packet count.
- Not modelled: TX power in link statistics (sent as 0), the downlink fields, rate cycling before the first connection, model match, MSP and other data packets.
- CH13 going out as 2047 comes from reading ELRS's packing code (an unset `0xFFFF` truncated to 11 bits). Confirm it with `MSP_RC` on a real receiver.

## Harness protocol (version 2)

The protocol is plain text lines over the native USB CDC port, ending in `\n`. Any serial terminal can drive it. Each command gets one reply line, either `OK <command> ...` or `ERR <command> <reason>`. The only exception is `HB`, which gets no reply. Times `t=` are the ESP32-S3's microsecond clock.

| Command | Does |
| --- | --- |
| `PING` | Reply with firmware version, protocol version, the current time (µs since the board started, for clock alignment) and why it last started (`reset=panic`, `usb`, `software`, ...; from 0.3.0). `poweron` can also mean a brownout or an RTC or super watchdog reset |
| `HB` | Heartbeat. Any line feeds the watchdog; `HB` does nothing else |
| `TX ON` / `TX OFF` | Start or stop the transmitter (ELRS) or the frames (IDEAL). Off at power-up |
| `PROFILE ELRS` / `PROFILE IDEAL` | Pick the profile. Default `ELRS` |
| `ELRS <rate>` | ELRS packet rate, e.g. `ELRS 250`, `ELRS F1000`, `ELRS 900-100F`. Default `150`. Drops the link: it resyncs |
| `RATES` | List the rate names |
| `SWITCH <mode>` | `HYBRID` or `WIDE` on 4-byte rates; `8CH`, `16CH` or `12CH` on Full rates. Default Hybrid |
| `TLM <ratio>` | `STD` (default), `OFF`, `RACE` (off while armed), or `2` ... `128` for 1:N |
| `RATE <hz>` | IDEAL frame rate, 1 to 1000 Hz (selects IDEAL). Default 150 |
| `CH <us> ...` | The handset's CH1 onward, 1 to 16 values, 881 to 2159 µs |
| `SET <ch> <us>` | Set one channel |
| `LS <rssi dBm> <lq %> <snr dB>` | RSSI and SNR for both profiles; LQ only for IDEAL (ELRS computes its own) |
| `LSRATE <hz>` | IDEAL link statistics rate, 0 (none) to 100 Hz. Default 10 |
| `OUTAGE <ms>` | Nothing gets through for `ms`; 0 means until `CLEAR` |
| `DROP <permille> <seed>` | Lose each packet (IDEAL: frame) with probability permille / 1000 |
| `BURST <enter> <exit> <seed>` | Gilbert burst loss: per-slot chances (permille) of a good link turning bad and back |
| `CORRUPT <permille> <seed>` | Send RC frames to the FC with a wrong CRC |
| `CLEAR` | End every fault |
| `WDOG <ms>` | Harness watchdog, 0 (off) to 60000 ms. Default 500 |
| `LOG ON` / `LOG OFF` | Report every slot (`F` lines) |
| `RAW <hex>` | Send up to 64 bytes to the FC as given: malformed frames, MSP over CRSF, device ping |
| `STATUS` | Settings, receiver state, LQ and counters |

Lines the ESP32-S3 sends without being asked:

| Line | Means |
| --- | --- |
| `HELLO esp32-rx <version> proto=<n>` | Power-up |
| `S <t> <state>` | ELRS receiver state changed: `TENTATIVE`, `CONNECTED` or `DISCONNECTED` |
| `T <t> <hex>` | One CRSF frame from the FC with a good CRC (telemetry, MSP replies) |
| `F <t> <slot> <fate>` | With `LOG ON`, one per slot. `S` frame sent to the FC, `C` sent with a bad CRC, `D` lost (DROP or BURST), `O` outage. ELRS only: `T` telemetry slot, `Y` SYNC received, `R` RC packet received but no frame (not connected, channels incomplete, or a DVDA repeat), `L` lost with no fault (transmitter idle) |
| `LATE <t> <slots>` | With `LOG ON`: the loop ran late and skipped this many slots |
| `E <t> OUTAGE_END` | A timed outage ended |
| `W <t> ...` | Watchdog fired: TX is OFF until the next `TX ON` |

Defaults at power-up are safe (candidate test RX-A4): TX off, sticks centred, throttle and every switch at 1000 µs, watchdog 500 ms. If the harness stops talking, the watchdog turns the transmitter off; RC frames stop at once and INAV enters failsafe (RX-A5).

Fault draws are repeatable. Each random fault has its own xorshift32 generator seeded by its command, and draws once per slot. The same seed at the same rate therefore loses the same packets.

While the transmitter is off, the main loop rests 1 ms per pass to run cooler (from 0.3.1); `TX ON` returns it to full speed. Deep sleep is not used: it would drop the USB port, and waking is a restart.

If the USB buffer is full, the firmware drops lines rather than wait, so frame timing never depends on the PC.

## Not yet done

- Decoding the relayed telemetry. The Python driver (`harness/rx_link.py`) counts the frames and hands them to a callback.
- Measuring frame timing on the bench (candidate RX-A6). Channel values arrive at the FC as sent: checked once through `MSP_RC` on 17 Dec 2026 (RX-A1, by hand; no automated test yet).
- Comparing the ELRS model with the real ELRS receiver on UART1 (candidate RX-A12).
- Changing the UART baud rate on command (candidate RX-F5).
