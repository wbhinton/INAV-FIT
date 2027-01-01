"""PR-004: uploading missions over MSP clears INAV's autoland approaches.

Standalone: needs Python 3.12, pyserial and a flight controller on USB, no
simulator and none of the INAV-FIT code.

    python pr004_approach_wipe.py COM11

INAV's SITL works too: give socket://127.0.0.1:5760 in place of the port.

Each round reboots the FC, writes a marker into all 17 approach records, uploads
and prints which records are still there. Rounds 1 to 3 upload the same
two-waypoint mission ten times, rounds 4 and 5 several missions at once, rounds
6 and 7 send the last waypoint of every mission twice, as after a lost reply,
and round 8 sends waypoint 3 once too early, before 2, which INAV refuses.
Everything stays in the FC's memory: nothing is saved, and the last reboot
brings the stored settings back (checked).

Exit code: 0 if every upload cleared the records of the missions in it and no
others, 1 if not, 2 if the test could not run.
"""

from __future__ import annotations

import struct
import sys
import time

import serial

MSP_REBOOT, MSP_ACTIVEBOXES, MSP_BUILD_INFO, MSP_SET_WP = 68, 113, 5, 209
MSP2_INAV_FW_APPROACH, MSP2_INAV_SET_FW_APPROACH = 0x204A, 0x204B
RECORDS = 17  # 0 to 7 belong to safehomes, 8 to 16 to missions 1 to 9
UPLOADS = 10
FLAG_LAST = 0xA5


def crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0xD5) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


class Fc:
    def __init__(self, port: str) -> None:
        self.port = port
        self.ser = serial.serial_for_url(port, 115200, timeout=1.0)

    def request(self, cmd: int, payload: bytes = b"") -> bytes:
        body = struct.pack("<BHH", 0, cmd, len(payload)) + payload
        self.ser.reset_input_buffer()
        self.ser.write(b"$X<" + body + bytes([crc8(body)]))
        while True:
            head = self.ser.read(8)
            if len(head) < 8 or head[:3] != b"$X>":
                raise RuntimeError(f"MSP {cmd:#x}: no valid reply ({head.hex()})")
            _, got, size = struct.unpack("<BHH", head[3:])
            rest = self.ser.read(size + 1)
            if len(rest) != size + 1 or crc8(head[3:] + rest[:-1]) != rest[-1]:
                raise RuntimeError(f"MSP {cmd:#x}: damaged reply ({(head + rest).hex()})")
            if got == cmd:  # else a late reply to an earlier request, seen after a reboot
                return rest[:-1]

    def reboot(self) -> None:
        self.request(MSP_REBOOT)
        self.ser.close()
        time.sleep(3.0)
        deadline = time.monotonic() + 20.0
        while True:
            try:
                self.ser = serial.serial_for_url(self.port, 115200, timeout=1.0)
                self.request(MSP_BUILD_INFO)
                return
            except (serial.SerialException, RuntimeError):
                self.ser.close()
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)

    def approaches(self) -> list[bytes]:
        return [self.request(MSP2_INAV_FW_APPROACH, bytes([i])) for i in range(RECORDS)]


def marker(i: int) -> bytes:
    """An approach record that differs from every other one."""
    return struct.pack("<BiiBhhB", i, 5000 + i, i, 0, 10 + i, 0, 0)


def upload(
    fc: Fc, missions: tuple[int, ...], wp0_first: bool, last_twice: bool, early: bool
) -> None:
    """Send missions of the given lengths as one upload, numbered straight through."""
    if wp0_first:
        fc.request(MSP_SET_WP, bytes(21))
    flags = [FLAG_LAST if i == length else 0 for length in missions for i in range(1, length + 1)]
    order = [n for n, flag in enumerate(flags, 1) for _ in range(2 if last_twice and flag else 1)]
    if early:
        order.insert(1, 3)
    for n in order:
        wp = (n, 1, 349100000 + n * 10000, -834600000, 5000, 0, 0, 0, flags[n - 1])
        fc.request(MSP_SET_WP, struct.pack("<BBiiihhhB", *wp))


def run_round(
    fc: Fc,
    missions: tuple[int, ...],
    uploads: int,
    wp0_first: bool = False,
    last_twice: bool = False,
    early: bool = False,
) -> bool:
    """One round from a fresh boot; whether a wrong set of records was cleared."""
    fc.reboot()
    for i in range(RECORDS):
        fc.request(MSP2_INAV_SET_FW_APPROACH, marker(i))
    if fc.approaches() != [marker(i) for i in range(RECORDS)]:
        raise RuntimeError("the FC did not take the marker records")
    expected = [not 8 <= i < 8 + len(missions) for i in range(RECORDS)]
    bad = False
    print("  upload    records 0-7 (safehomes)  8-16 (missions)   # kept, . cleared")

    def show(name: str, kept: list[bool], note: str = "") -> None:
        text = "".join("#" if k else "." for k in kept)
        print(f"  {name:8}  {text[:8]:24} {text[8:]}{note}")

    show("expected", expected)
    for n in range(1, uploads + 1):
        upload(fc, missions, wp0_first, last_twice, early)
        kept = [r == marker(i) for i, r in enumerate(fc.approaches())]
        bad = bad or kept != expected
        show(str(n), kept, "" if kept == expected else "   WRONG")
    return bad


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    fc = Fc(sys.argv[1])
    if fc.request(MSP_ACTIVEBOXES)[0] & 1:
        print("The FC is armed; not touching it.")
        return 2
    print("Firmware built:", fc.request(MSP_BUILD_INFO).decode("ascii", "replace"))
    fc.reboot()
    stored = fc.approaches()
    bad = False
    try:
        for title, missions, uploads, how in (
            ("Round 1: one mission, waypoints 1 and 2 only", (2,), UPLOADS, {}),
            ("Round 2: the same again", (2,), UPLOADS, {}),
            ("Round 3: waypoint 0 sent before each upload", (2,), UPLOADS, {"wp0_first": True}),
            ("Round 4: three missions in one upload", (2, 2, 2), 3, {}),
            ("Round 5: nine missions in one upload", (1,) * 9, 1, {}),
            ("Round 6: one mission, last waypoint sent twice", (2,), 3, {"last_twice": True}),
            ("Round 7: three missions, each last twice", (2, 2, 2), 3, {"last_twice": True}),
            ("Round 8: two missions, waypoint 3 also before 2", (2, 2), 3, {"early": True}),
        ):
            print(title)
            bad = run_round(fc, missions, uploads, **how) or bad
    finally:
        fc.reboot()
        same = fc.approaches() == stored
        print("Stored approaches back after the last reboot:", "yes" if same else "NO")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
