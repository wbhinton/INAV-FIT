"""PR-004: uploading missions over MSP clears INAV's autoland approaches.

Standalone: needs Python 3.12, pyserial and a flight controller on USB, no
simulator and none of the INAV-FIT code.

    python pr004_approach_wipe.py COM11

Each round reboots the FC, writes a marker into all 17 approach records,
uploads the same two-waypoint mission ten times and prints which records are
still there after each upload. Everything stays in the FC's memory: nothing is
saved, and the last reboot brings the stored settings back (checked).

Exit code: 0 if no upload touched a record of a safehome or of a mission that
was not uploaded, 1 if one did, 2 if the test could not run.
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
        self.ser = serial.Serial(port, 115200, timeout=1.0)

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
                self.ser = serial.Serial(self.port, 115200, timeout=1.0)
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


def upload(fc: Fc, wp0_first: bool) -> None:
    if wp0_first:
        fc.request(MSP_SET_WP, bytes(21))
    for number, flag in ((1, 0), (2, FLAG_LAST)):
        wp = (number, 1, 349100000 + number * 10000, -834600000, 5000, 0, 0, 0, flag)
        fc.request(MSP_SET_WP, struct.pack("<BBiiihhhB", *wp))


def run_round(fc: Fc, wp0_first: bool) -> bool:
    """One round from a fresh boot; whether a record was lost that should not be."""
    fc.reboot()
    for i in range(RECORDS):
        fc.request(MSP2_INAV_SET_FW_APPROACH, marker(i))
    if fc.approaches() != [marker(i) for i in range(RECORDS)]:
        raise RuntimeError("the FC did not take the marker records")
    print("  upload  records 0-7 (safehomes)  8-16 (missions)   # kept, . cleared")
    bad = False
    for n in range(1, UPLOADS + 1):
        upload(fc, wp0_first)
        kept = [r == marker(i) for i, r in enumerate(fc.approaches())]
        # The uploaded mission is mission 1, so only its own record, 8, may go.
        bad = bad or not all(k for i, k in enumerate(kept) if i != 8)
        text = "".join("#" if k else "." for k in kept)
        print(f"  {n:6}  {text[:8]:24} {text[8:]}")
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
        for title, wp0 in (
            ("Round 1: waypoints 1 and 2 only", False),
            ("Round 2: the same again", False),
            ("Round 3: waypoint 0 sent before each upload", True),
        ):
            print(title)
            bad = run_round(fc, wp0) or bad
    finally:
        fc.reboot()
        same = fc.approaches() == stored
        print("Stored approaches back after the last reboot:", "yes" if same else "NO")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
