"""Step 1 of the standard run sequence: put the aircraft back on the runway.

Sends X-Plane's ``sim/operation/reset_flight`` command ("Reset flight to
most recent start") over UDP, then waits until the aircraft is on the
ground and at rest (SYS-SCN-001, position part). It works from any state:
after a landing, after a crash, or in flight.

The reload drops X-Plane's UDP subscriptions, so the truth streams go silent
after the command. The reset resubscribes once a second until samples arrive
again. Measured on the bench (17 Dec 2026): from a glide at 30 m AGL the
aircraft came back exactly on its start spot, at rest.

The socket is anything with ``sendto``, ``recvfrom`` and ``settimeout``
(``bridge.xplane_truth.DatagramSocket``), so the logic is tested offline.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from bridge.xplane_truth import TruthSample
from bridge.xplane_udp import encode_cmnd
from harness.runway import distance_m

__all__ = ["RESET_COMMAND", "ResetResult", "TruthSource", "at_rest_on_ground", "reset_flight"]

RESET_COMMAND = "sim/operation/reset_flight"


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
) -> ResetResult:
    """Reset the flight, resubscribe, and wait until the aircraft is at rest.

    ``send`` writes one datagram to X-Plane. With ``start`` (lat, lon) the
    aircraft must also come to rest within ``max_start_distance_m`` of it.
    The aircraft must hold that state for ``settle_s``.
    """
    t0 = clock()
    send(encode_cmnd(RESET_COMMAND))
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
