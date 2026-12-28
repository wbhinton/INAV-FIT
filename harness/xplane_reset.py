"""Step 1 of the standard run sequence: put the aircraft back on the runway.

Sends X-Plane's ``sim/operation/reset_flight`` command ("Reset flight to
most recent start") over UDP, then waits until the aircraft is on the
ground and at rest (SYS-SCN-001, position part). It works from any state:
after a landing, after a crash, or in flight.

The reload drops X-Plane's UDP subscriptions, so the truth streams go silent
after the command. The reset resubscribes once a second until samples arrive
again. Measured on the bench (17 Dec 2026): from a glide at 30 m AGL the
aircraft came back exactly on its start spot, at rest.

X-Plane 11's command may choose the other end of the runway (28 Dec 2026, after a
flight that ended near it), so there the start is named instead: GE99 runway 05
(``PREL``, D-059).

The socket is anything with ``sendto``, ``recvfrom`` and ``settimeout``
(``bridge.xplane_truth.DatagramSocket``), so the logic is tested offline.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from bridge.xplane_truth import TruthSample
from bridge.xplane_udp import encode_cmnd, encode_prel
from harness.runway import distance_m

__all__ = ["GE99_05", "GE99_05_XP11", "RESET_COMMAND", "XP11_RESET", "ResetResult", "Start",
           "TruthSource", "at_rest_on_ground", "parse_start", "place_aircraft", "reset_flight",
           "start_error"]  # fmt: skip

RESET_COMMAND = "sim/operation/reset_flight"
XP11_RESET = encode_prel("GE99")  # its only runway, from the 05 end


@dataclass(frozen=True, slots=True)
class Start:
    """Where every run starts, and how far off X-Plane may put the aircraft."""

    lat: float
    lon: float
    heading_deg: float  # true
    max_distance_m: float = 5.0  # X-Plane's own spot repeats to the centimetre
    max_heading_deg: float = 5.0


GE99_05 = Start(34.909018, -83.464647, 39.6)  # X-Plane 12's start on GE99 runway 05
GE99_05_XP11 = Start(34.908945, -83.464700, 39.6)  # X-Plane 11's, 9 m further back (D-059)


def parse_start(text: str) -> Start | None:
    """``LAT,LON,HEADING`` -> Start; ``any`` -> None, no check."""
    if text == "any":
        return None
    lat, lon, heading = (float(v) for v in text.split(","))
    return Start(lat, lon, heading)


def _start_offsets(sample: TruthSample, start: Start) -> tuple[float, float]:
    """Metres and degrees off the start."""
    away = distance_m(start.lat, start.lon, sample.rpos.lat_deg, sample.rpos.lon_deg)
    return away, abs((sample.rpos.heading_deg - start.heading_deg + 180.0) % 360.0 - 180.0)


def start_error(sample: TruthSample, start: Start) -> str:
    """Why the aircraft is not at ``start``, or "". ``reset_flight`` goes back to
    the flight loaded in X-Plane, which may be another runway or a parking spot."""
    away, off = _start_offsets(sample, start)
    if away <= start.max_distance_m and off <= start.max_heading_deg:
        return ""
    heading = sample.rpos.heading_deg % 360.0
    return (f"aircraft {away:.0f} m from the start spot, heading {heading:.0f}"
            f" deg instead of {start.heading_deg:.0f}")  # fmt: skip


def place_aircraft(
    attempt: Callable[[], TruthSample | None],
    start: Start | None,
    tries: int = 3,
    margin_deg: float = 0.5,
) -> TruthSample | None:
    """Call ``attempt`` (reset X-Plane, return where the aircraft stands) again while the
    aircraft is on its spot but turned too far, up to ``tries`` times. X-Plane parks it 1 to
    6 deg off the runway heading, differently each time. Another place is another flight
    loaded: resetting does not cure that. ``margin_deg`` leaves room for it to turn a little
    before ``start_error`` decides. None if ``attempt`` failed."""
    sample = attempt()
    while sample is not None and start is not None and tries > 1:
        away, off = _start_offsets(sample, start)
        if away > start.max_distance_m or off <= start.max_heading_deg - margin_deg:
            break
        print(f"Parked at heading {sample.rpos.heading_deg % 360.0:.1f} deg: resetting again")
        tries -= 1
        sample = attempt()
    return sample


@dataclass(frozen=True, slots=True)
class ResetResult:
    ok: bool
    seconds: float
    sample: TruthSample | None
    reason: str = ""


def at_rest_on_ground(sample: TruthSample, max_agl_m: float = 2.0, max_gs_ms: float = 0.5) -> bool:
    return sample.rpos.agl_m < max_agl_m and sample.groundspeed_ms < max_gs_ms


class TruthSource(Protocol):
    """The part of ``TruthReader`` the reset uses."""

    def subscribe(self) -> None: ...

    def read(self, timeout_s: float) -> TruthSample | None: ...


def reset_flight(
    reader: TruthSource,
    send: Callable[[bytes], object],
    timeout_s: float = 60.0,
    settle_s: float = 2.0,
    start: tuple[float, float] | None = None,
    max_start_distance_m: float = 30.0,
    clock: Callable[[], float] = time.monotonic,
    request: bytes = encode_cmnd(RESET_COMMAND),
) -> ResetResult:
    """Reset the flight, resubscribe, and wait until the aircraft is at rest.

    ``send`` writes one datagram to X-Plane, ``request`` is the reset itself.
    With ``start`` (lat, lon) the aircraft must also come to rest within ``max_start_distance_m``
    of it.
    The aircraft must hold that state for ``settle_s``.
    """
    t0 = clock()
    send(request)
    next_subscribe = t0 + 1.0
    since: float | None = None
    last: TruthSample | None = None
    while (now := clock()) - t0 < timeout_s:
        if now >= next_subscribe:
            reader.subscribe()
            next_subscribe = now + 1.0
        sample = reader.read(0.2)
        if sample is None:
            since = None
            continue
        last = sample
        next_subscribe = now + 1.0  # streaming again: resubscribe only if it stops
        ok = at_rest_on_ground(sample)
        if ok and start is not None:
            ok = (
                distance_m(*start, sample.rpos.lat_deg, sample.rpos.lon_deg) <= max_start_distance_m
            )
        if not ok:
            since = None
        elif since is None:
            since = now
        elif now - since >= settle_s:
            return ResetResult(True, now - t0, sample)
    why = "no truth after the reset" if last is None else "aircraft not at rest at the start"
    return ResetResult(False, clock() - t0, last, why)
