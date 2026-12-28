"""Offline tests of the wind layers (SYS-SCN-001, D-047)."""

from __future__ import annotations

import struct
from itertools import pairwise

import pytest

from bridge.xplane_udp import RREF_PATH_LEN
from harness import xplane_weather as wx
from harness.runway import RunwayConfig
from harness.xplane_weather import Udp11, Value, set_wind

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
    assert not down.ok and "X-Plane weather: timed out" in down.reason


class FakeXPlane11:
    """Answers RREF and obeys DREF as X-Plane 11 does: knots, one dataref per layer."""

    def __init__(self) -> None:
        self.t = 0.0
        self.refs = {"sim/weather/use_real_weather_bool": 1.0}
        self.queue: list[bytes] = []
        for i in range(3):
            self.refs[f"sim/weather/wind_altitude_msl_m[{i}]"] = 15240.0
            self.refs[f"sim/weather/wind_speed_kt[{i}]"] = 1.944
            self.refs[f"sim/weather/shear_speed_kt[{i}]"] = 3.0

    def sleep(self, seconds: float) -> None:
        self.t += seconds

    def sendto(self, data: bytes, address: tuple[str, int], /) -> int:
        if data[:4] == b"DREF":
            (value,) = struct.unpack_from("<f", data, 5)
            self.refs[data[9:].split(b"\0")[0].decode()] = value
        else:
            freq, index = struct.unpack_from("<ii", data, 5)
            name = data[13 : 13 + RREF_PATH_LEN].split(b"\0")[0].decode()
            if freq:
                if name == wx.AT_AIRCRAFT_11:  # m/s
                    value = self.refs[f"{name}[0]"] / wx.KT_PER_MS
                else:
                    value = self.refs.get(name, 0.0)
                self.queue.append(b"RREF," + struct.pack("<if", index, value))
        return len(data)

    def recvfrom(self, bufsize: int, /) -> tuple[bytes, tuple[str, int]]:
        if not self.queue:
            raise TimeoutError
        return self.queue.pop(0), ("127.0.0.1", 49000)

    def settimeout(self, value: float | None, /) -> None:
        pass

    def close(self) -> None:
        pass


def test_xplane_11_gets_the_same_layers_in_knots() -> None:
    xp = FakeXPlane11()
    api = Udp11(xp, ("127.0.0.1", 49000))
    result = set_wind(api, 5.0, 40.0, 830.0, clock=lambda: xp.t, sleep=xp.sleep, to_ground=True)
    assert result.ok and result.writes == 1
    assert xp.refs["sim/weather/wind_speed_kt[2]"] == pytest.approx(9.719, abs=0.001)
    assert xp.refs["sim/weather/wind_altitude_msl_m[0]"] == 910.0
    assert xp.refs["sim/weather/wind_direction_degt[1]"] == 40.0
    assert xp.refs["sim/weather/shear_speed_kt[0]"] == 0.0
    assert xp.refs["sim/weather/use_real_weather_bool"] == 0.0
    calm = set_wind(api, 0.0, 0.0, 830.0, clock=lambda: xp.t, sleep=xp.sleep)
    assert calm.ok and xp.refs["sim/weather/wind_speed_kt[0]"] == 0.0


@pytest.mark.parametrize("handover_m", [200.0])
def test_the_whole_wind_is_there_at_the_handover(handover_m: float) -> None:
    """The T0 check averages from the handover on, within the altitude tolerance."""
    assert handover_m - RunwayConfig().alt_tolerance_m > wx.FULL_ABOVE_M
