# Set up your own rig with Claude Code

You have a flight controller, an ESP32 and X-Plane, and want Claude to guide you to a first passing run. The first part of this page is for you, the rest is for Claude.

**Status:** written on 1 Jan 2027 from the developer's own rig. Nobody has used it yet, so expect gaps, and please [report them](validation.md#val-1-how-to-report-a-rebuild).

## For you

1. Get the parts in the [bill of materials](first-green-run.md#bill-of-materials). Use a spare flight controller: **the setup erases all its settings.** Take it out of the aircraft, with no motor, ESC or battery connected.
2. Install [Claude Code](https://code.claude.com/docs/en/setup), [pixi](https://pixi.sh), Git, INAV Configurator 10 and X-Plane 12.
3. In PowerShell:

   ```powershell
   git clone https://github.com/wbhinton/INAV-FIT.git
   cd INAV-FIT
   claude
   ```

4. Paste this:

   > I want to build my own INAV-FIT rig. Read docs/getting-started-with-claude-code.md and follow "For Claude" one step at a time. Ask me what hardware I have first. Don't go on until a step's check has passed, and ask me before you write anything to the flight controller.

Your part is the soldering, flashing INAV with Configurator, loading the aircraft in X-Plane, and saying yes or no when Claude wants to write to a board. Plan an afternoon; the flights themselves take about 15 minutes.

## For Claude

You are helping someone build a copy of this rig. The goal is `suites/first-green.toml` passing on their hardware. [first-green-run.md](first-green-run.md) has the short version of these steps and a table of common failures.

### Rules

- **`CLAUDE.md` describes the developer's bench, not this one.** Its facts about INAV and X-Plane apply. Its COM ports, UART numbers, dead 5 V regulator, bench state and open items do not.
- **Ask before every write to a board,** and say what will be lost. That covers flashing, `apply-config`, `set-rx` and `blackbox erase`. These commands ask for confirmation in a terminal: use `--yes` only after the user has agreed to that one command.
- **Save the old settings first.** No backup, no `apply-config`.
- **No motor, ESC or battery** on the flight controller. Ask; do not assume.
- **One program per COM port.** INAV Configurator and the XITL plugin must be closed or disconnected before any command here uses the port.
- **Do not change code, limits or graders to get a PASS.** Adapting the files named in step 1 to other hardware is fine. Keep a list of every change for the report.
- If a check fails twice for the same reason, stop, show the user the output and agree on what to try next.

### Step 1: Ask about the hardware

Ask for the flight controller and its INAV target name, which UART is free, the ESP32 board, whether the controller is out of the aircraft, and the X-Plane version.

If everything matches the bill of materials, change nothing. Otherwise adapt these files, and show the user the changes:

| Different | Change |
| --- | --- |
| Receiver UART is not UART6 | `configs/inav/rx/rx-esp32.txt`: first number of the `serial` line = UART number - 1 |
| UART2 or UART3 is missing or is the receiver UART | The two `serial` lines in `configs/inav/00-base-hitl.txt`. One UART **must** keep the GPS function, with nothing wired to it, or INAV ignores the simulated GPS |
| ESP32 board or pins | `esp32-rx/platformio.ini`, and the two pins at the top of `esp32-rx/src/main.cpp` ([what to check](../hardware/wiring.md#other-boards)) |

Look up the board's UART pins and inverters in its `target.h` in the [INAV source](https://github.com/iNavFlight/inav/tree/maintenance-10.x/src/main/target). Do not answer from memory.

**Check:** the user has confirmed the UART, both pins and "no motor, ESC or battery".

### Step 2: PC

```powershell
pixi global install platformio
pixi install
pixi run check
```

**Check:** `pixi run check` passes. It needs no hardware. If it fails on a fresh clone, that is our problem and not the user's: say so, and do not work around it.

### Step 3: Wiring

Show the user the table and the bring-up checklist in [wiring.md](../hardware/wiring.md), with the pads of **their** board. TX goes to RX, a resistor sits in each signal line, ground is shared, and no power wire is connected.

**Check:** with both boards unplugged, the user has measured continuity on all three wires and no short from a signal wire to ground or 5 V.

### Step 4: Find the two ports

Have the user plug in one board at a time and list the ports after each:

```powershell
Get-CimInstance Win32_PnPEntity | Where-Object Name -match 'COM\d+' | Select-Object -ExpandProperty Name
```

Below, `COMx` is the flight controller and `COMy` the ESP32.

**Check:** you know which is which from plugging them in, not from their names: both can be called "USB Serial Device".

### Step 5: ESP32

```powershell
pixi run fw-flash --upload-port COMy
```

Then the user taps RESET. If flashing cannot connect: hold BOOT, tap RESET, release BOOT, and try again. The port number can change after flashing, so list the ports again.

**Check:** it answers:

```powershell
pixi run python -c "from harness.takeoff import open_rx; from harness.rx_link import RxLink; rx = RxLink(open_rx('COMy')); print(rx.ping()); rx.close()"
```

### Step 6: Flight controller

1. If it still has settings the user cares about: in Configurator's CLI tab, run `diff all` and save the output **outside** this repository.
2. The user flashes INAV 10 for their exact target with Configurator, then disconnects and closes it. The rig was developed on 10.0.0-rc2.
3. Check that it answers:

   ```powershell
   pixi run python -c "from bridge.serial_link import open_serial_link, identify_fc; link = open_serial_link('COMx').__enter__(); print(identify_fc(link))"
   ```

4. Tell the user that the next command erases all settings, get a yes, then run:

   ```powershell
   pixi run apply-config --port COMx --rx esp32 --variant autoland-ge99 --variant gps-fix-estimation
   ```

It reads every setting back and saves only if all of them match. If a line is refused, the board probably lacks that feature or UART: find out why, change only that line, and add it to the list of changes.

**Check:** it ends with `diff all stored: configs\applied\...`.

### Step 7: The link between the boards

Save this as `runs/link_check.py` (Git ignores that folder). It sends a disarmed receiver signal for 5 seconds and counts what the flight controller sends back:

```python
import sys
import time

from harness.rc_map import RcCommand
from harness.rx_link import RxLink
from harness.takeoff import open_rx

rx = RxLink(open_rx(sys.argv[1]))
rx.command("TX ON")
print("connected:", rx.wait_for_event("S", "CONNECTED", timeout_s=3.0) is not None)
before, start = int(rx.status()["tlm"]), time.time()
while time.time() - start < 5:
    rx.hold(RcCommand().channels())
    rx.poll()
    time.sleep(0.02)
print("telemetry frames in 5 s:", int(rx.status()["tlm"]) - before)
rx.command("TX OFF")
rx.close()
```

```powershell
$env:PYTHONPATH = "."; pixi run python runs/link_check.py COMy
```

**Check:** `connected: True` and about 270 telemetry frames. That proves both signal wires. "Connected" alone only says that the ESP32 is transmitting. With 0 frames, check in this order: the flight controller has USB power, TX and RX are not swapped, the UART number matches the pads, ground is connected.

### Step 8: X-Plane

The aircraft is the INAV Surfwing from [RomanLut/INAV-X-Plane-HITL](https://github.com/RomanLut/INAV-X-Plane-HITL/releases): `Aircraft.zip` of release 1.5.0. The user unpacks it into X-Plane's `Aircraft` folder. Not the original from the X-Plane forum: this copy's flight model was changed. Check that it is the one this rig was developed with:

```powershell
git hash-object --no-filters "<X-Plane>\Aircraft\Extra Aircraft\NK_FPVSurfwing\NK_FPVSW.acf"
# 55ec8df5f13ba969365b634e44dc87a239338ed0
```

The user then loads it on runway 05 of GE99 (Heaven's Landing), starting **on the runway**, closes all menus and leaves X-Plane unpaused. In the aircraft list it is called "INAV Surfwing" and may need "Show extra aircraft from older versions". It brings its own INAV HITL plugin: **do not connect that plugin**, because it would take the flight controller's port.

```powershell
Invoke-RestMethod http://127.0.0.1:8086/api/capabilities | ConvertTo-Json
pixi run truth-log --seconds 5
```

**Check:** the version is 12.1.4 or later, and the truth log shows packets arriving at 50 per second or more. Fewer means X-Plane's frame rate is too low: lower its graphics settings.

### Step 9: Fly

Have the user unplug the flight controller and plug it in again, because INAV sets its home on the first arming after a start. Then run this in the background; it takes about 15 minutes:

```powershell
pixi run suite suites/first-green.toml --port COMx --rx-port COMy
```

Nobody should touch X-Plane's window until it ends.

**Check:** `runs/suite-first-green-<timestamp>/summary.md` shows PASS for TC-000, TC-302 and TC-101.

- **FAIL** means that INAV or the aircraft missed a limit. Read the run's `summary.json` and the failed check, and explain it to the user.
- **INVALID or ERROR** means that the rig failed, not INAV. Start with the log in the suite's folder and the table in [first-green-run.md](first-green-run.md#when-it-does-not-work).

### Step 10: Report it

A rebuild by someone else is the evidence this project needs most, and a failed attempt counts too. Offer to draft the [rebuild report](https://github.com/wbhinton/INAV-FIT/issues/new?template=rebuild-report.yml): hardware, versions, `git rev-parse HEAD`, the list of changes, `summary.md`, and every place where this page was wrong or needed a guess.

The report is public. Remove the craft name and home position, show the user the full text, and let them post it.

## Afterwards

- To work on the code, read [CLAUDE.md](../CLAUDE.md), [requirements.md](requirements.md) and [decisions.md](decisions.md). In your own copy, replace the bench facts in `CLAUDE.md` with yours.
- To use the flight controller in an aircraft again, flash it, restore your own `diff all` and check everything as for a new build. **Never fly with this rig's settings.**
