"""Offline tests of the wind layers (SYS-SCN-001, D-047)."""

from __future__ import annotations

from itertools import pairwise

import pytest

from harness import xplane_weather as wx
from harness.runway import RunwayConfig
from harness.xplane_weather import Value, set_wind

PRESET: dict[str, Value] = {
    wx.ALTITUDE: [938.3, 1243.1, 1752.8, 4789.7],
    wx.SPEED: [5.1, 5.1, 5.4, -0.5],
    wx.DIRECTION: [304.9, 310.0, 310.7, 0.0],
    wx.SHEAR: [1.0, 0.0, 0.0, 0.0],
    wx.TURBULENCE: [0.0, 2.0, 0.0, 0.0],
    wx.AT_ONCE: 0.0,
}


class FakeXPlane:
    """Holds what is written; puts the preset weather back at ``reload_at``."""

    def __init__(self, reload_at: float = -1.0, down_until: float = 0.0) -> None:
        self.t = 0.0
        self.refs = dict(PRESET)
        self.reload_at = reload_at
        self.down_until = down_until
        self.read_only = False

    def sleep(self, seconds: float) -> None:
        if self.t < self.reload_at <= self.t + seconds:
            self.refs = dict(PRESET)
        self.t += seconds

    def get(self, name: str) -> Value:
        if self.t < self.down_until:
            raise OSError("timed out")
        if name == wx.AT_AIRCRAFT:
            speeds = self.refs[wx.SPEED]
            assert isinstance(speeds, list)
            return speeds[0]  # standing below the lowest layer
        return self.refs[name]

    def put(self, name: str, value: Value) -> None:
        if not self.read_only:
            self.refs[name] = value


def run(xp: FakeXPlane, speed: float = 5.0, from_deg: float = 310.0) -> wx.WindResult:
    return set_wind(xp, speed, from_deg, 819.0, clock=lambda: xp.t, sleep=xp.sleep)


def test_calm_on_the_runway_and_wind_above() -> None:
    xp = FakeXPlane()
    result = run(xp)
    assert result.ok and result.writes == 1
    assert xp.refs[wx.ALTITUDE] == [899.0, 959.0, 1959.0, 4789.7]
    assert xp.refs[wx.SPEED] == [0.0, 5.0, 5.0, -0.5]
    assert xp.refs[wx.DIRECTION] == [310.0, 310.0, 310.0, 0.0]
    assert xp.refs[wx.SHEAR] == xp.refs[wx.TURBULENCE] == [0.0] * 4
    assert xp.refs[wx.AT_ONCE] == 1
    assert all(a < b for a, b in pairwise(result.altitudes_msl_m))


def test_a_wind_to_the_ground_fills_the_lowest_layer_too() -> None:
    xp = FakeXPlane()
    result = set_wind(xp, 5.0, 40.0, 819.0, clock=lambda: xp.t, sleep=xp.sleep, to_ground=True)
    assert result.ok and result.speeds_ms == (5.0, 5.0, 5.0)
    assert xp.refs[wx.SPEED] == [5.0, 5.0, 5.0, -0.5]
    assert xp.refs[wx.DIRECTION] == [40.0, 40.0, 40.0, 0.0]


def test_calm_means_calm_at_every_height() -> None:
    xp = FakeXPlane()
    assert run(xp, 0.0, 0.0).ok
    assert xp.refs[wx.SPEED] == [0.0, 0.0, 0.0, -0.5]


def test_the_layers_are_written_again_when_the_reset_undoes_them() -> None:
    """Seen on 23 Dec 2026: the preset came back 3.4 s after the reset."""
    xp = FakeXPlane(reload_at=3.4)
    result = run(xp)
    assert result.ok and result.writes == 2
    assert result.seconds >= 3.4 + 5.0  # held for the full time after the second write


def test_a_stalled_web_api_is_retried() -> None:
    assert run(FakeXPlane(down_until=4.0)).ok


def test_failures_say_why() -> None:
    deaf = FakeXPlane()
    deaf.read_only = True
    assert (run(deaf).ok, run(deaf).reason) == (False, "X-Plane did not keep the wind layers")
    down = run(FakeXPlane(down_until=1e9))
    assert not down.ok and "Web API: timed out" in down.reason


@pytest.mark.parametrize("handover_m", [200.0])
def test_the_whole_wind_is_there_at_the_handover(handover_m: float) -> None:
    """The T0 check averages from the handover on, within the altitude tolerance."""
    assert handover_m - RunwayConfig().alt_tolerance_m > wx.FULL_ABOVE_M
