"""Measure the X-Plane aircraft's control surfaces for actuator faults (D-030, TC-501).

``pixi run surface-probe`` with the aircraft loaded and at rest on the
runway (no FC or ESP32-S3 needed, nothing is sent to them): it takes the
joystick over, moves roll, pitch and yaw one at a time through -1, -0.5, 0,
0.5 and 1, holds each position ``--settle`` seconds, and reads every
candidate surface dataref (``bridge.surfaces.CANDIDATES``) over RREF. The
surfaces that move become ``configs/xplane/surfwing-surfaces.toml``, the map
``--actuator-fault`` jams one surface of. It prints the map so a person can
check it before the first jam: the Surfwing should show two elevons, each
with roll and pitch gains of opposite and equal sign.

Run it again whenever the aircraft model changes.
"""

from __future__ import annotations

import argparse
import socket
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from bridge.controls import ControlRatios, control_packets, release_packets
from bridge.surfaces import AXES, CANDIDATES, fit_surfaces
from bridge.xplane_udp import XPLANE_PORT, decode_rref, encode_rref_request

__all__ = ["DEFAULT_MAP", "main", "probe_plan"]

DEFAULT_MAP = Path("configs/xplane/surfwing-surfaces.toml")
INDEX_BASE = 900  # RREF client indices, clear of the truth reader's
RATIOS = (-1.0, -0.5, 0.0, 0.5, 1.0)


def probe_plan() -> list[tuple[str, float, ControlRatios]]:
    """(axis, ratio, yoke) for every step, one axis moved at a time."""
    plan = []
    for axis in AXES:
        for r in RATIOS:
            yoke = ControlRatios(**{a: (r if a == axis else 0.0) for a in AXES}, throttle=0.0)
            plan.append((axis, r, yoke))
    return plan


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
        for i, d in enumerate(CANDIDATES):
            sock.sendto(encode_rref_request(20, INDEX_BASE + i, d), xplane)
        for axis, ratio, yoke in probe_plan():
            end = time.monotonic() + args.settle
            while time.monotonic() < end:
                for packet in control_packets(yoke):
                    sock.sendto(packet, xplane)
                try:
                    data, _ = sock.recvfrom(4096)
                    for index, value in decode_rref(data):
                        latest[index] = value
                except (TimeoutError, ValueError):
                    pass
            if not latest:
                print("No RREF data from X-Plane. Is it running with a flight loaded?",
                      file=sys.stderr)  # fmt: skip
                return 1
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
