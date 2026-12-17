"""Offline tests of the X-Plane runway reset (SYS-SCN-001)."""

from __future__ import annotations

from dataclasses import replace

from bridge.xplane_truth import TruthSample
from bridge.xplane_udp import Rpos
from harness.xplane_reset import RESET_COMMAND, reset_flight

REST = TruthSample(
    host_ns=0,
    rpos=Rpos(-83.4646471, 34.9090183, 819.0, 0.0, -2.4, 39.4, 0.5, 0, 0, 0, 0, 0, 0),
    tas_ms=0.5, ias_kt=0.0, g_normal=1.0, g_axial=0.0, g_side=0.0, baro_pa=91_000.0,
    groundspeed_ms=0.0, track_deg=39.4, sim_time_s=1.0, paused=0.0,
)  # fmt: skip
FLYING = replace(REST, rpos=replace(REST.rpos, agl_m=30.0), groundspeed_ms=30.0)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class FakeXPlane:
    """Silent for ``reload_s`` after the reset command, and only streams again
    once resubscribed; then reports ``after`` samples."""

    def __init__(self, clock: Clock, reload_s: float = 5.0, after: TruthSample = REST) -> None:
        self.clock = clock
        self.reload_s = reload_s
        self.after = after
        self.sent: list[bytes] = []
        self.reset_at: float | None = None
        self.subscribed = False
        self.subscriptions = 0

    def send(self, packet: bytes) -> None:
        self.sent.append(packet)
        if RESET_COMMAND.encode() in packet:
            self.reset_at, self.subscribed = self.clock.t, False

    def subscribe(self) -> None:
        self.subscriptions += 1
        if self.reset_at is not None and self.clock.t - self.reset_at >= self.reload_s:
            self.subscribed = True

    def read(self, timeout_s: float) -> TruthSample | None:
        self.clock.t += timeout_s
        return self.after if self.subscribed else None


def test_reset_resubscribes_after_the_reload_and_waits_for_rest() -> None:
    clock = Clock()
    xp = FakeXPlane(clock)
    result = reset_flight(xp, xp.send, clock=clock)
    assert result.ok, result.reason
    assert xp.sent[0] == b"CMND\x00sim/operation/reset_flight\x00"
    assert 7.0 <= result.seconds <= 9.0  # 5 s reload, next subscribe, 2 s settle
    assert xp.subscriptions <= 7  # once a second while silent, not every read


def test_reset_fails_if_the_aircraft_never_comes_to_rest() -> None:
    clock = Clock()
    xp = FakeXPlane(clock, after=FLYING)
    result = reset_flight(xp, xp.send, timeout_s=15.0, clock=clock)
    assert not result.ok and "not at rest" in result.reason


def test_reset_fails_without_truth() -> None:
    clock = Clock()
    xp = FakeXPlane(clock, reload_s=1e9)
    result = reset_flight(xp, xp.send, timeout_s=5.0, clock=clock)
    assert not result.ok and result.reason == "no truth after the reset"


def test_reset_checks_the_start_position_when_given() -> None:
    clock = Clock()
    xp = FakeXPlane(clock)
    far = (34.92, -83.45)  # about 1.5 km away
    result = reset_flight(xp, xp.send, timeout_s=15.0, start=far, clock=clock)
    assert not result.ok
    clock2 = Clock()
    xp2 = FakeXPlane(clock2)
    assert reset_flight(xp2, xp2.send, start=(34.9090183, -83.4646471), clock=clock2).ok
