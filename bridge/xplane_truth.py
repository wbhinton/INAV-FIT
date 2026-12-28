"""Read aircraft truth from X-Plane 11 or 12 over UDP, timestamped on the host clock.

One UDP socket subscribes to RPOS (position, attitude, velocity, rates, as
doubles for lat/lon/elevation) and a few RREF datarefs (airspeed, g-loads,
pressure, sim time, pause). Each RPOS packet becomes one ``TruthSample``
carrying the latest RREF values and the ``perf_counter_ns`` time it arrived,
the same clock the MSP link uses (SYS-BRG-002, SYS-BRG-004).

The socket is anything with ``sendto``, ``recvfrom`` and ``settimeout``,
so the reader is tested offline against a fake X-Plane.

X-Plane 11 has the air pressure under another name, in inHg (D-059). Both are asked
for; a dataref the running version does not have reads 0.

Live check: ``pixi run truth-log --seconds 10``
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import socket
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Protocol, Self

from bridge.link_stats import summarize
from bridge.xplane_udp import (
    XPLANE_PORT,
    Rpos,
    decode_rpos,
    decode_rref,
    encode_rpos_request,
    encode_rref_request,
    packet_kind,
)

__all__ = [
    "DATAREFS",
    "DatagramSocket",
    "TruthReader",
    "TruthSample",
    "main",
    "read_datarefs",
    "xplane_version",
]

#: (field name, dataref). Field order is the RREF index.
DATAREFS: tuple[tuple[str, str], ...] = (
    ("tas_ms", "sim/flightmodel/position/true_airspeed"),
    ("ias_kt", "sim/flightmodel/position/indicated_airspeed"),
    ("g_normal", "sim/flightmodel/forces/g_nrml"),
    ("g_axial", "sim/flightmodel/forces/g_axil"),
    ("g_side", "sim/flightmodel/forces/g_side"),
    ("baro_pa", "sim/weather/aircraft/barometer_current_pas"),
    ("groundspeed_ms", "sim/flightmodel/position/groundspeed"),
    ("track_deg", "sim/flightmodel/position/hpath"),
    ("sim_time_s", "sim/time/total_running_time_sec"),
    ("paused", "sim/time/paused"),
)
BARO_INDEX = [name for name, _ in DATAREFS].index("baro_pa")
XP11_BARO_INHG = "sim/weather/barometer_current_inhg"
PA_PER_INHG = 3386.389
VERSION_DATAREF = "sim/version/xplane_internal_version"  # 115501 is 11.55r2


class DatagramSocket(Protocol):
    """The part of ``socket.socket`` the reader uses."""

    def sendto(self, data: bytes, address: tuple[str, int], /) -> int: ...

    def recvfrom(self, bufsize: int, /) -> tuple[bytes, tuple[str, int]]: ...

    def settimeout(self, value: float | None, /) -> None: ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class TruthSample:
    """X-Plane's aircraft state at one frame, with host receive time.

    RREF values are the latest received, so they may be one frame older
    than the RPOS fields; ``nan`` until the first RREF packet arrives.
    """

    host_ns: int
    rpos: Rpos
    tas_ms: float
    ias_kt: float
    g_normal: float
    g_axial: float
    g_side: float
    baro_pa: float
    groundspeed_ms: float
    track_deg: float
    sim_time_s: float
    paused: float


class TruthReader:
    """Subscribe to X-Plane truth and turn packets into ``TruthSample``s."""

    def __init__(
        self,
        sock: DatagramSocket,
        xplane: tuple[str, int] = ("127.0.0.1", XPLANE_PORT),
        rate_hz: int = 100,
        extra: Sequence[str] = (),
    ) -> None:
        self._sock = sock
        self._xplane = xplane
        self._rate_hz = rate_hz
        # More datarefs to stream, read with ``extra_value`` (jammed surfaces, TC-501).
        self._datarefs = (*(d for _, d in DATAREFS), *extra, XP11_BARO_INHG)
        self._rref = [float("nan")] * len(self._datarefs)
        self.packets = 0
        self.bad_packets = 0
        self.unreachable = 0

    def subscribe(self) -> None:
        """Start the RPOS and RREF streams."""
        self._send_requests(self._rate_hz)

    def unsubscribe(self) -> None:
        """Stop the streams (rate 0)."""
        self._send_requests(0)

    def _send_requests(self, rate: int) -> None:
        self._sock.sendto(encode_rpos_request(rate), self._xplane)
        for index, dataref in enumerate(self._datarefs):
            self._sock.sendto(encode_rref_request(rate, index, dataref), self._xplane)

    def extra_value(self, dataref: str) -> float:
        """Latest value of an ``extra`` dataref; ``nan`` until X-Plane sends one."""
        return self._rref[self._datarefs.index(dataref, len(DATAREFS))]

    def read(self, timeout_s: float) -> TruthSample | None:
        """Return the next sample, or ``None`` if no RPOS arrives in time."""
        deadline = time.perf_counter() + timeout_s
        while (remaining := deadline - time.perf_counter()) > 0:
            self._sock.settimeout(remaining)
            try:
                packet, _ = self._sock.recvfrom(2048)
            except TimeoutError:
                return None
            except ConnectionResetError:
                # Windows reports ICMP port-unreachable here: X-Plane not listening yet.
                self.unreachable += 1
                continue
            now = time.perf_counter_ns()
            self.packets += 1
            sample = self._handle(packet, now)
            if sample is not None:
                return sample
        return None

    def drain(self) -> TruthSample | None:
        """Read every packet already queued, without waiting; return the newest
        sample among them, or ``None`` if no RPOS was waiting."""
        newest: TruthSample | None = None
        self._sock.settimeout(0.0)
        while True:
            try:
                packet, _ = self._sock.recvfrom(2048)
            except (BlockingIOError, TimeoutError):
                return newest
            except ConnectionResetError:
                self.unreachable += 1
                continue
            self.packets += 1
            sample = self._handle(packet, time.perf_counter_ns())
            if sample is not None:
                newest = sample

    def _handle(self, packet: bytes, now: int) -> TruthSample | None:
        try:
            kind = packet_kind(packet)
            if kind == "RREF":
                for index, value in decode_rref(packet):
                    if 0 <= index < len(self._rref):
                        self._rref[index] = value
                return None
            if kind == "RPOS":
                values = self._rref[: len(DATAREFS)]
                if not values[BARO_INDEX] > 0.0:  # X-Plane 11, or nothing yet
                    values[BARO_INDEX] = self._rref[-1] * PA_PER_INHG
                return TruthSample(now, decode_rpos(packet), *values)
        except ValueError:
            pass
        self.bad_packets += 1
        return None

    def close(self) -> None:
        self._sock.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            self.unsubscribe()
        finally:
            self.close()


def read_datarefs(
    sock: DatagramSocket, xplane: tuple[str, int], names: Sequence[str], timeout_s: float = 2.0
) -> list[float]:
    """Read each dataref once. ``OSError`` if X-Plane does not send them all in time.
    A name X-Plane does not know reads 0."""
    got: dict[int, float] = {}
    deadline = time.perf_counter() + timeout_s
    try:
        for index, name in enumerate(names):
            sock.sendto(encode_rref_request(20, index, name), xplane)
        while len(got) < len(names):
            if (remaining := deadline - time.perf_counter()) <= 0:
                raise OSError("X-Plane sent no values")
            sock.settimeout(remaining)
            packet, _ = sock.recvfrom(2048)
            if packet_kind(packet) == "RREF":
                got.update((i, v) for i, v in decode_rref(packet) if 0 <= i < len(names))
    finally:
        for index, name in enumerate(names):
            sock.sendto(encode_rref_request(0, index, name), xplane)
    return [got[i] for i in range(len(names))]


def xplane_version(sock: DatagramSocket, xplane: tuple[str, int]) -> int:
    """X-Plane's build number, e.g. 115501 for 11.55r2."""
    return round(read_datarefs(sock, xplane, [VERSION_DATAREF])[0])


def sample_row(sample: TruthSample) -> dict[str, float | int]:
    """Flatten a sample into one CSV row."""
    row: dict[str, float | int] = {"host_ns": sample.host_ns}
    row.update(asdict(sample.rpos))
    for f in fields(TruthSample):
        if f.name not in ("host_ns", "rpos"):
            row[f.name] = getattr(sample, f.name)
    return row


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Log X-Plane truth over UDP.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=XPLANE_PORT)
    parser.add_argument("--rate", type=int, default=100, help="packets per second requested")
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--out", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 0))
    samples: list[TruthSample] = []
    with TruthReader(sock, (args.host, args.port), args.rate) as reader:
        reader.subscribe()
        first = reader.read(2.0)
        if first is None:
            print(
                f"No RPOS from X-Plane at {args.host}:{args.port} within 2 s. "
                "Is X-Plane running with a flight loaded (not in the menus)?",
                file=sys.stderr,
            )
            return 2
        samples.append(first)
        end = time.perf_counter_ns() + int(args.seconds * 1e9)
        while time.perf_counter_ns() < end:
            sample = reader.read(1.0)
            if sample is None:
                print("X-Plane stopped sending for 1 s.", file=sys.stderr)
                break
            samples.append(sample)
        stats = {
            "packets": reader.packets,
            "bad_packets": reader.bad_packets,
            "unreachable": reader.unreachable,
        }

    span_s = (samples[-1].host_ns - samples[0].host_ns) / 1e9
    gaps = [b.host_ns - a.host_ns for a, b in itertools.pairwise(samples)]
    gap_us = summarize(gaps) if gaps else None
    last = samples[-1]
    print(f"{len(samples)} RPOS samples in {span_s:.2f} s = {(len(samples) - 1) / span_s:.1f} Hz")
    if gap_us:
        print(
            f"Gap between samples (ms): p50 {gap_us.p50 / 1000:.1f}, p99 {gap_us.p99 / 1000:.1f}, "
            f"max {gap_us.max / 1000:.1f}"
        )
    print(f"Packets: {stats}")
    r = last.rpos
    print(
        f"Last: lat {r.lat_deg:.7f} lon {r.lon_deg:.7f} elev {r.elevation_m:.1f} m "
        f"AGL {r.agl_m:.1f} m | pitch {r.pitch_deg:.1f} roll {r.roll_deg:.1f} "
        f"hdg {r.heading_deg:.1f} | TAS {last.tas_ms:.1f} m/s IAS {last.ias_kt:.1f} kt | "
        f"g {last.g_normal:.2f} | baro {last.baro_pa:.0f} Pa | paused {last.paused:.0f}"
    )

    out_dir: Path = args.out / f"truth-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [sample_row(s) for s in samples]
    with (out_dir / "truth.csv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "samples": len(samples),
        "span_s": span_s,
        "gap_us": asdict(gap_us) if gap_us else None,
        **stats,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Logs: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
