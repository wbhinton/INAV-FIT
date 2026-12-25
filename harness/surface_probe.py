"""Measure the X-Plane aircraft's control surfaces for actuator faults (D-030, TC-501).

``pixi run surface-probe`` with the aircraft loaded and at rest on the
runway (no FC or ESP32-S3 needed, nothing is sent to them): it takes the
joystick over, moves roll, pitch and yaw one at a time through -1, -0.5, 0,
0.5 and 1, holds each position ``--settle`` seconds, and reads every
candidate surface dataref (``bridge.surfaces.CANDIDATES``) over RREF. The
surfaces that move become ``configs/xplane/surfwing-surfaces.toml``, the map
``--actuator-fault`` jams one surface of. It prints the map so a person can
check it before the first jam. The NK FPV Surfwing V2 has no elevons: its
``.acf`` has ailerons on wings 8 and 9, elevators on 16 and 17 and a rudder on
18. The ``.acf`` counts 8 more wings in front than these datarefs do, so they
are ``aileron1_deg[0]`` and ``[1]``, ``elevator1_deg[8]`` and ``[9]`` and
``rudder1_deg[10]``, and surface 0 is the left aileron. X-Plane also reports
all three angles for every other wing of the model (0, 1, 8 to 11 and 16):
those entries are in the map too but move nothing, so never jam one.

Every candidate must answer before anything moves. X-Plane can drop requests
sent in a burst, so missing ones are asked for again, and the probe stops
without writing a map if some never answer: a map with a surface missing
would leave that surface unmoved during a jam (D-034).

Run it again whenever the aircraft model changes.
"""

from __future__ import annotations

import argparse
import socket
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from bridge.controls import ControlRatios, control_packets, release_packets
from bridge.surfaces import AXES, CANDIDATES, fit_surfaces
from bridge.xplane_udp import XPLANE_PORT, decode_rref, encode_rref_request

__all__ = ["DEFAULT_MAP", "main", "probe_plan", "subscribe"]

DEFAULT_MAP = Path("configs/xplane/surfwing-surfaces.toml")
INDEX_BASE = 900  # RREF client indices, clear of the truth reader's
RATIOS = (-1.0, -0.5, 0.0, 0.5, 1.0)
RATE_HZ = 20
BURST = 32  # requests of 413 bytes sent before reading replies


class UdpSocket(Protocol):
    def sendto(self, data: bytes, address: tuple[str, int], /) -> int: ...
    def recvfrom(self, bufsize: int, /) -> tuple[bytes, Any]: ...


def probe_plan() -> list[tuple[str, float, ControlRatios]]:
    """(axis, ratio, yoke) for every step, one axis moved at a time."""
    plan = []
    for axis in AXES:
        for r in RATIOS:
            yoke = ControlRatios(**{a: (r if a == axis else 0.0) for a in AXES}, throttle=0.0)
            plan.append((axis, r, yoke))
    return plan


def _receive(sock: UdpSocket, latest: dict[int, float]) -> None:
    """One reply into ``latest``, or nothing if none came in time."""
    try:
        data, _ = sock.recvfrom(65535)
        latest.update(decode_rref(data))
    except (TimeoutError, ValueError):
        pass


def subscribe(
    sock: UdpSocket, xplane: tuple[str, int], latest: dict[int, float], timeout_s: float = 10.0
) -> list[str]:
    """Ask for every candidate until each has answered; the ones that never did."""
    wanted = {INDEX_BASE + i: d for i, d in enumerate(CANDIDATES)}
    end = time.monotonic() + timeout_s
    while (missing := [i for i in wanted if i not in latest]) and time.monotonic() < end:
        for i in missing[:BURST]:
            sock.sendto(encode_rref_request(RATE_HZ, i, wanted[i]), xplane)
        # Long enough for a few frames; stop early once this burst is in.
        wait = time.monotonic() + 0.25
        while time.monotonic() < wait and any(i not in latest for i in missing[:BURST]):
            _receive(sock, latest)
    return [wanted[i] for i in missing]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure the aircraft's control surfaces.")
    parser.add_argument("--xplane-host", default="127.0.0.1")
    parser.add_argument("--settle", type=float, default=1.5, help="seconds per position")
    parser.add_argument("--aircraft", default="NK FPV Surfwing V2")
    parser.add_argument("--out", type=Path, default=DEFAULT_MAP)
    args = parser.parse_args(argv)
    xplane = (args.xplane_host, XPLANE_PORT)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 0))
    sock.settimeout(0.05)
    latest: dict[int, float] = {}
    samples = []
    try:
        missing = subscribe(sock, xplane, latest)
        if not latest:
            print("No RREF data from X-Plane. Is it running with a flight loaded?",
                  file=sys.stderr)  # fmt: skip
            return 1
        if missing:
            print(f"X-Plane did not report {len(missing)} of {len(CANDIDATES)} datarefs, "
                  f"first {missing[0]}. No map written.", file=sys.stderr)  # fmt: skip
            return 1
        for axis, ratio, yoke in probe_plan():
            end = time.monotonic() + args.settle
            while time.monotonic() < end:
                for packet in control_packets(yoke):
                    sock.sendto(packet, xplane)
                _receive(sock, latest)
            values = {CANDIDATES[i - INDEX_BASE]: v for i, v in latest.items()
                      if 0 <= i - INDEX_BASE < len(CANDIDATES)}  # fmt: skip
            samples.append((axis, ratio, values))
            print(f"{axis:5} {ratio:+.1f}: {sum(abs(v) > 0.5 for v in values.values())} moved")
    finally:
        for i, d in enumerate(CANDIDATES):
            sock.sendto(encode_rref_request(0, INDEX_BASE + i, d), xplane)
        for packet in release_packets():
            sock.sendto(packet, xplane)
        sock.close()
    surface_map = fit_surfaces(samples, aircraft=args.aircraft)
    if not surface_map.surfaces:
        print("No surface moved: check that X-Plane takes the joystick override.",
              file=sys.stderr)  # fmt: skip
        return 1
    for n, s in enumerate(surface_map.surfaces):
        print(f"[{n}] {s.dataref}: {s.offset:+.1f} deg + roll {s.k_roll:+.1f}"
              f" pitch {s.k_pitch:+.1f} yaw {s.k_yaw:+.1f},"
              f" travel {s.lo:+.1f} to {s.hi:+.1f}")  # fmt: skip
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(surface_map.to_toml(), encoding="utf-8")
    print(f"Map: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
