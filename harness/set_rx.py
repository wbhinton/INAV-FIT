"""Switch the FC's serial receiver between the ESP32-S3 and the ELRS receiver.

The commands come from the versioned receiver files in ``configs/inav/rx/``
(``rx-esp32.txt``: CRSF on UART6, for every automated run; ``rx-elrs.txt``:
CRSF on UART1, for flying by hand; D-012), so this tool never holds settings
of its own (SYS-CFG-001). Only ``serial`` lines are accepted from those files.

Steps:

1. Connect over MSP, check the FC runs INAV and is disarmed.
2. Enter the CLI and read the current ``serial`` settings.
3. Show what will change and ask the owner to confirm (``--yes`` skips this).
   Nothing to change: leave the CLI without saving.
4. Send the ``serial`` lines, read them back, and ``save`` only if every
   line reads back as written; otherwise leave without saving.
5. After the FC reboots, reconnect and read the settings back once more
   (``--no-verify`` skips this).

Leaving INAV's CLI always reboots the FC, including the "no change" and
"aborted" paths, so this drops HITL mode. Never run it while the bridge is
flying: the COM port is then busy anyway.

Run: ``pixi run set-rx esp32 --port COM11``
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from bridge.fc_status import MSP2_INAV_STATUS, decode_inav_status
from bridge.serial_link import MspSerialLink, identify_fc
from harness.fc_cli import CliError, CliSession

if TYPE_CHECKING:
    from bridge.serial_link import Transport

__all__ = [
    "RX_DIR",
    "Change",
    "Outcome",
    "apply_receiver",
    "check_disarmed",
    "load_rx_commands",
    "main",
    "parse_serial_lines",
    "plan_changes",
]

RX_DIR = Path(__file__).resolve().parents[1] / "configs" / "inav" / "rx"

# INAV's serial port identifiers on this target, for readable messages.
PORT_NAMES = {0: "UART1", 1: "UART2", 2: "UART3", 3: "UART4", 4: "UART5", 5: "UART6", 20: "USB VCP"}


@dataclass(frozen=True, slots=True)
class Change:
    port_id: int
    before: str | None  # None: the FC listed no such port
    after: str

    def describe(self) -> str:
        name = PORT_NAMES.get(self.port_id, f"port {self.port_id}")
        return f"{name}: {self.before or '(not listed)'}  ->  {self.after}"


class Outcome(Enum):
    UNCHANGED = "unchanged"
    ABORTED = "aborted"
    SAVED = "saved"


def _normalise(line: str) -> str:
    return " ".join(line.split())


def load_rx_commands(path: Path) -> list[str]:
    """Return the ``serial`` lines of a receiver file, without comments or ``save``."""
    commands = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = _normalise(raw.split("#", 1)[0])
        if not line or line == "save":
            continue
        if not line.startswith("serial "):
            raise ValueError(f"{path.name}: only 'serial' lines are allowed, found {line!r}")
        commands.append(line)
    if not commands:
        raise ValueError(f"{path.name}: no 'serial' lines")
    return commands


def _port_id(line: str) -> int:
    try:
        return int(line.split()[1])
    except (IndexError, ValueError):
        raise ValueError(f"not a 'serial <port id> ...' line: {line!r}") from None


def parse_serial_lines(text: str) -> dict[int, str]:
    """Map port id to its ``serial`` line, from the CLI's ``serial`` output."""
    lines = (_normalise(raw) for raw in text.splitlines())
    return {_port_id(line): line for line in lines if line.startswith("serial ")}


def plan_changes(current: dict[int, str], commands: Sequence[str]) -> list[Change]:
    """The commands whose port does not already read exactly as written."""
    return [
        Change(_port_id(cmd), current.get(_port_id(cmd)), cmd)
        for cmd in commands
        if current.get(_port_id(cmd)) != cmd
    ]


def _mismatches(current: dict[int, str], commands: Sequence[str]) -> list[str]:
    return [
        f"{cmd!r} reads back as {current.get(_port_id(cmd))!r}"
        for cmd in commands
        if current.get(_port_id(cmd)) != cmd
    ]


def check_disarmed(link: MspSerialLink) -> None:
    """Raise unless the FC answers ``MSP2_INAV_STATUS`` and is disarmed."""
    reply = link.request(MSP2_INAV_STATUS)
    if reply is None:
        raise RuntimeError("FC did not answer MSP2_INAV_STATUS")
    if decode_inav_status(reply.payload).armed:
        raise RuntimeError("FC is ARMED: disarm it before changing settings")


def apply_receiver(
    cli: CliSession,
    commands: Sequence[str],
    confirm: Callable[[list[Change]], bool],
    report: Callable[[str], None] = print,
) -> Outcome:
    """Apply ``commands`` in an open CLI session and save them if confirmed.

    Every path ends the session (``save`` or ``exit``), so the FC reboots.
    Raises ``CliError`` and leaves without saving if the read-back differs.
    """
    try:
        changes = plan_changes(parse_serial_lines(cli.run("serial")), commands)
        if not changes:
            report("Receiver ports already set as in the file; nothing to save.")
            cli.exit()
            return Outcome.UNCHANGED
        for change in changes:
            report(f"  {change.describe()}")
        if not confirm(changes):
            report("Aborted: leaving the CLI without saving.")
            cli.exit()
            return Outcome.ABORTED
        for change in changes:
            cli.run(change.after)
        problems = _mismatches(parse_serial_lines(cli.run("serial")), commands)
        if problems:
            raise CliError("read-back after applying differs: " + "; ".join(problems))
        cli.save()
        return Outcome.SAVED
    finally:
        if cli.active:
            cli.exit()


def _open(port: str, wait_s: float) -> Transport:
    """Open the FC's COM port, retrying while it re-enumerates after a reboot."""
    import serial  # imported here so the offline core does not need pyserial

    deadline = time.perf_counter() + wait_s
    while True:
        try:
            transport: Transport = serial.Serial(port, 115200, timeout=0.01, write_timeout=1.0)
            return transport
        except serial.SerialException:
            if time.perf_counter() >= deadline:
                raise
            time.sleep(0.5)


def _verify_after_reboot(port: str, commands: Sequence[str]) -> list[str]:
    time.sleep(2.0)  # let the FC drop the old USB port before reopening
    transport = _open(port, wait_s=20.0)
    try:
        time.sleep(1.0)  # INAV ignores the CLI until it has finished booting
        cli = CliSession(transport)
        cli.enter()
        try:
            return _mismatches(parse_serial_lines(cli.run("serial")), commands)
        finally:
            cli.exit()
    finally:
        transport.close()


def _ask(changes: list[Change]) -> bool:
    answer = input("Apply these changes and save? The FC reboots. Type 'yes': ")
    return answer.strip().lower() == "yes"


def receivers() -> list[str]:
    return sorted(p.stem.removeprefix("rx-") for p in RX_DIR.glob("rx-*.txt"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Select which UART carries the FC's CRSF receiver (configs/inav/rx/).",
    )
    parser.add_argument("receiver", choices=receivers(), help="receiver file to apply")
    parser.add_argument("--port", required=True, help="FC COM port, e.g. COM11")
    parser.add_argument("--yes", action="store_true", help="save without asking")
    parser.add_argument(
        "--no-verify", action="store_true", help="skip the read-back after the reboot"
    )
    args = parser.parse_args(argv)

    path = RX_DIR / f"rx-{args.receiver}.txt"
    commands = load_rx_commands(path)
    print(f"Receiver file: {path.relative_to(RX_DIR.parents[2])}")

    transport = _open(args.port, wait_s=0.0)
    try:
        link = MspSerialLink(transport)
        link.drain_input()
        info = identify_fc(link)
        if info.get("variant") != "INAV":
            print(f"Not an INAV FC: {info}", file=sys.stderr)
            return 1
        print(f"FC: INAV {info.get('version', '?')} {info.get('build', '')}".rstrip())
        check_disarmed(link)
        cli = CliSession(transport)
        cli.enter()
        confirm = (lambda _changes: True) if args.yes else _ask
        outcome = apply_receiver(cli, commands, confirm)
    except (CliError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        transport.close()

    if outcome is not Outcome.SAVED:
        return 0 if outcome is Outcome.UNCHANGED else 2
    print("Saved. The FC is rebooting.")
    if args.no_verify:
        return 0
    try:
        problems = _verify_after_reboot(args.port, commands)
    except (CliError, OSError) as exc:
        print(f"Could not read the settings back after the reboot: {exc}", file=sys.stderr)
        return 1
    if problems:
        print("Read-back after the reboot differs: " + "; ".join(problems), file=sys.stderr)
        return 1
    print(f"Verified after the reboot: receiver is {args.receiver}. The FC reboots once more.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
