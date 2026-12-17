# Bench wiring: ESP32-S3 receiver emulator to FC UART6

Draft, 16 Dec 2026. The ESP32-S3 SuperMini stands in for the ELRS receiver: CRSF at 420000 baud, 8N1, not inverted, full duplex on two wires (D-003, D-012, D-016).

These are the boards this rig was built with. Any INAV 10 flight controller with a free UART, and any ESP32 board, should work. See [Other boards](#other-boards) for what to change.

## Diagram

```
          PC USB (harness: CRSF commands,                PC USB (bridge: MSP_SIMULATOR,
           telemetry relay, USB CDC COMx)                 CLI, COM11)
                      |                                             |
       +--------------+--------------+              +---------------+------------------+
       |   ESP32-S3 SuperMini        |              |   Skystars F722 HD Pro           |
       |                             |   470 ohm    |                                  |
       |  GPIO5  (UART1 TX) o--------+--/\/\/--+--->o  R6  (UART6 RX, PC7)            |
       |                             |   470 ohm    |                                  |
       |  GPIO6  (UART1 RX) o<-------+--/\/\/--+----o  T6  (UART6 TX, PC6)            |
       |                             |              |                                  |
       |  GND               o--------+-------------+o  GND                             |
       |                             |              |                                  |
       |  5V   do not connect        |              |  5V / 4V5  do not connect        |
       |  3V3  do not connect        |              |                                  |
       +-----------------------------+              |  T1/R1: real ELRS receiver       |
                                                    |  (UART1, powered by the FC)      |
                                                    +----------------------------------+
```

```mermaid
flowchart LR
  PC1["PC USB<br/>harness (USB CDC)"] --- ESP
  PC2["PC USB<br/>bridge (MSP, COM11)"] --- FC
  subgraph ESP["ESP32-S3 SuperMini"]
    TX5["GPIO5 · UART1 TX"]
    RX6["GPIO6 · UART1 RX"]
    G1["GND"]
  end
  subgraph FC["Skystars F722 HD Pro"]
    R6["R6 · UART6 RX (PC7)"]
    T6["T6 · UART6 TX (PC6)"]
    G2["GND"]
  end
  TX5 -->|"470 Ω · RC channels, link stats"| R6
  T6 -->|"470 Ω · telemetry, MSP replies"| RX6
  G1 --- G2
```

## Connections

| Wire | ESP32-S3 SuperMini | Resistor | Skystars F722 HD Pro | Carries |
| --- | --- | --- | --- | --- |
| 1 (suggest yellow) | GPIO5, UART1 TX | 470 Ω in line | R6 (UART6 RX, MCU pin PC7) | RC channels and link statistics to the FC |
| 2 (suggest white) | GPIO6, UART1 RX | 470 Ω in line | T6 (UART6 TX, MCU pin PC6) | Telemetry and MSP replies to the harness |
| 3 (black) | GND | none | GND | Signal reference |
| none | 5V, 3V3 | | 5V, 4V5 | Never connected: each board has its own USB power |

TX always goes to RX. The UART6 pins come from INAV's target (`src/main/target/SKYSTARSF722HD/target.h`, shared by the HD, HD Pro and Mini HD): `UART6_TX_PIN PC6`, `UART6_RX_PIN PC7`, with no inverter. **Check the pad labels against the silkscreen** on your board before soldering. The T6/R6 names above are the usual Skystars style, not something read off this board.

## Why these choices

- **GPIO5 and GPIO6, not the TX/RX pins (GPIO43/44).** GPIO43/44 are UART0, the ESP32-S3's boot and console UART. At every reset they can print boot messages, which would land on the FC's receiver input. GPIO5 and GPIO6 sit on the side header, are not strapping pins (those are GPIO0, 3, 45 and 46) and are free on the SuperMini. The ESP32-S3 routes its UART1 to any pin, so the firmware sets them (`esp32-rx/`).
- **470 Ω series resistors.** The two boards are powered by separate USB cables, so one can be powered while the other is not. Without a resistor, a driven-high TX pin back-powers the unpowered board through its input protection diodes. 470 Ω limits that current to a few mA. At 420000 baud (2.4 µs per bit) the resistor and the pin capacitance (about 10 pF) give an edge time near 5 ns, which costs nothing. Put the resistor at the TX end of each wire, or anywhere along it.
- **A ground wire, even though both boards share the PC's USB ground.** The ground wire is the short return path for the signal. Without it the signal current returns through two USB cables and the PC, which picks up noise.
- **No power wire.** The FC's 5 V regulator is dead (see [CLAUDE.md](../CLAUDE.md)) and its 5 V pads may sit on USB VBUS. Joining two USB supplies can push current from one port into the other.
- **Logic levels match.** Both chips use 3.3 V logic. The STM32F722 pins are 5 V tolerant anyway, so no level shifter is needed.

## Parts

| Part | Qty | Note |
| --- | --- | --- |
| ESP32-S3 SuperMini | 1 | Native USB-C, no USB-UART chip |
| Resistor, 470 Ω, 1/8 W or 0603 | 2 | Anything from 220 Ω to 1 kΩ works |
| Silicone wire, 28 to 30 AWG | 3 colours, ~10 cm | Short, to fit the bench stand |
| Heat shrink | | Over the inline resistors |
| USB-C cables (data) | 2 | One per board |

## Other boards

The method doesn't change with the hardware: one free FC UART for CRSF, TX to RX, RX to TX, a common ground, series resistors, and no power wire. On other hardware, change the following:

| Item | Where | What to check |
| --- | --- | --- |
| FC UART | `configs/inav/rx/rx-esp32.txt` and `rx-elrs.txt`: `serial <port id> 64 ...` (port id = UART number - 1) | The UART must be a hardware UART with no inverter; INAV's `target.h` for your board lists the pins and any inverters. Avoid UARTs that share pins with a softserial or LED strip on that target |
| Other FC ports | `configs/inav/00-base-hitl.txt` (GPS and SmartAudio ports) | Pick UARTs that exist on your board |
| ESP32 board | `esp32-rx/platformio.ini`: `board` and flash size | Native-USB boards (S2, S3, C3, C6) keep `ARDUINO_USB_CDC_ON_BOOT=1`; boards with a USB-UART chip drop the two USB flags |
| ESP32 pins | `kFcTxPin` and `kFcRxPin` in `esp32-rx/src/main.cpp` | Not strapping pins, not flash or PSRAM pins, not UART0 if a USB-UART chip uses it |
| Logic level | | Both sides must be 3.3 V logic. Every ESP32 is; nearly every INAV FC (STM32F4, F7 and H7, AT32) is |

## Bring-up checklist

1. Before applying power, check continuity on each wire, and check there is no short between the signal wires and GND or 5V.
2. Plug in the FC alone. Switch the receiver to the ESP32-S3: `pixi run set-rx esp32 --port COM11`. It shows the change and asks before saving.
3. Plug in the ESP32-S3. With its firmware sending frames, the FC should report the receiver as present (no RX-lost arming flag). `MSP_RC` should show the values sent (candidate test RX-A1).
4. Unplug the ESP32-S3's USB. The FC should report RX lost within about a second (candidate RX-A3).
5. To fly by hand again, run `pixi run set-rx elrs --port COM11`. The ESP32-S3 can stay wired: UART6 is then not a receiver port.
