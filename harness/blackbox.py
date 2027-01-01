"""Copy, check or erase the FC's blackbox log in its onboard SPI flash (SYS-LOG-002).

INAV starts a log at every arming and appends it to the flash until that is full;
later flights are then not logged at all. So before a flight that matters: read,
then erase. ``read`` changes nothing on the FC. ``erase`` clears the logs only,
not the settings, and needs no reboot, so INAV keeps its wind estimate.

On INAV 10.0.0-rc2 the FC's USB port locked up on reads after a flight had filled
the flash (progress log, 24 Dec 2026); replugging the FC cured it. The
``blackbox-log`` variant logs slowly enough to keep the flash from filling, and
``read`` leaves out the last 8 KiB of a full one.

``check`` needs no FC. It counts the flights in saved files and says which of them stop
before INAV's end mark, as they do when the flash fills up in flight: what happened after
that is not in the log. ``read`` does the same with what it saved.

Run: ``pixi run blackbox info|read|erase --port COM11``, ``pixi run blackbox check FILE...``
"""

from __future__ import annotations

import argparse
import re
import struct
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path

from bridge.msp import MspDirection
from bridge.serial_link import MspSerialLink, open_serial_link
from harness.set_rx import check_disarmed

__all__ = ["BlackboxError", "Flash", "cut_short", "erase", "flash_info", "main", "read_log"]

MSP_DATAFLASH_SUMMARY, MSP_DATAFLASH_READ, MSP_DATAFLASH_ERASE = 70, 71, 72
BLOCK = 4096
FULL_MARGIN = 8192
# ``blackbox.c`` in INAV 10: each log's first header line, and its last event.
LOG_START, LOG_END = b"H Product:Blackbox", b"E\xffEnd of log"
LOG_DIR = Path(__file__).resolve().parents[1] / "runs" / "blackbox"


class BlackboxError(RuntimeError):
    """The FC did not answer, or refused."""


@dataclass(frozen=True, slots=True)
class Flash:
    ready: bool
    total: int
    used: int

    @property
    def readable(self) -> int:
        """Bytes ``read_log`` copies: all that is used, short of the very end."""
        return max(0, min(self.used, self.total - FULL_MARGIN))


def flash_info(link: MspSerialLink) -> Flash:
    reply = link.request(MSP_DATAFLASH_SUMMARY, timeout_s=1.0)
    if reply is None or len(reply.payload) < 13:
        raise BlackboxError("no answer about the flash; if this repeats, replug the FC's USB")
    ready, _, total, used = struct.unpack("<BIII", reply.payload[:13])
    return Flash(bool(ready), total, used)


def _read_block(link: MspSerialLink, address: int, size: int) -> bytes:
    for _ in range(3):
        reply = link.request(MSP_DATAFLASH_READ, struct.pack("<IH", address, size), timeout_s=1.0)
        if reply is not None and len(reply.payload) > 4:
            (at,) = struct.unpack("<I", reply.payload[:4])
            if at == address:
                return reply.payload[4 : 4 + size]
        link.drain_input()
    raise BlackboxError(f"read stopped at byte {address}; if this repeats, replug the FC's USB")


def read_log(link: MspSerialLink, size: int, write: Callable[[bytes], object]) -> None:
    """Pass the first ``size`` bytes of the flash to ``write``, block by block, so that
    what was read before a failure is kept."""
    done = 0
    while done < size:
        block = _read_block(link, done, min(BLOCK, size - done))
        write(block)
        done += len(block)


def erase(link: MspSerialLink, timeout_s: float = 120.0, poll_s: float = 2.0) -> None:
    """Erase the whole flash and wait until the FC reports it empty."""
    reply = link.request(MSP_DATAFLASH_ERASE, timeout_s=2.0)
    if reply is not None and reply.direction is MspDirection.ERROR:
        raise BlackboxError("the FC refused to erase: it is still writing a log")
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        time.sleep(poll_s)
        try:
            flash = flash_info(link)
        except BlackboxError:
            continue  # the FC may not answer while it erases
        if flash.ready and flash.used == 0:
            return
    raise BlackboxError(f"the flash is not empty after {timeout_s:.0f} s")


def cut_short(data: bytes) -> list[bool]:
    """For each flight in the log, in order: does it stop before INAV's end mark?"""
    starts = [match.start() for match in re.finditer(re.escape(LOG_START), data)]
    return [LOG_END not in data[a:b] for a, b in pairwise([*starts, len(data)])]


def _report(path: Path) -> bool:
    """Print what ``path`` holds. True when it has a flight and every flight is whole."""
    flights = cut_short(path.read_bytes())
    cut = [str(n) for n, short in enumerate(flights, 1) if short]
    print(
        f"{path.name}: {len(flights)} flight(s), "
        + (
            f"cut short: {', '.join(cut)}"
            if cut
            else "all complete"
            if flights
            else "nothing logged"
        )
    )
    return bool(flights) and not cut


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Copy, check or erase the FC's blackbox log.")
    parser.add_argument("action", choices=("info", "read", "erase", "check"))
    parser.add_argument("files", nargs="*", type=Path, help="saved logs, for check")
    parser.add_argument("--port", help="FC serial port, e.g. COM11")
    parser.add_argument(
        "--out", type=Path, help="file to write (default: runs/blackbox/<time>.bbl)"
    )
    parser.add_argument("--yes", action="store_true", help="erase without asking")
    args = parser.parse_args(argv)
    if (args.action == "check") != bool(args.files):
        parser.error("check needs files, and only check takes them")
    if args.action == "check":
        try:
            return 0 if all([_report(path) for path in args.files]) else 1
        except OSError as exc:
            print(f"Blackbox: {exc}", file=sys.stderr)
            return 1
    if args.port is None:
        parser.error(f"{args.action} needs --port")
    out: Path = args.out or LOG_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.bbl"
    try:
        with open_serial_link(args.port) as link:
            check_disarmed(link)
            flash = flash_info(link)
            print(f"Flash: {flash.used} of {flash.total} bytes used")
            if args.action == "read":
                out.parent.mkdir(parents=True, exist_ok=True)
                with out.open("xb") as f:  # never overwrites a log
                    read_log(link, flash.readable, f.write)
                print(f"Saved {flash.readable} bytes to {out}")
                _report(out)
            elif args.action == "erase":
                if not args.yes and input("Erase every log on the FC? [y/N] ").lower() != "y":
                    print("Nothing erased.")
                    return 1
                erase(link)
                print("Erased.")
    except (BlackboxError, OSError, RuntimeError) as exc:
        print(f"Blackbox: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
