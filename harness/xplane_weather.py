"""Step 1, weather part: the wind a test needs, set after the runway reset (D-047).

X-Plane's wind comes in layers. For ``--wind SPEED,FROM`` the lowest one is calm
and the next ones carry the wind, so the aircraft takes off and lands in still
air and flies the test, from the handover at 200 m AGL up, in the wind:

| Height above the runway | Wind |
| --- | --- |
| up to ``CALM_BELOW_M`` | none |
| ``CALM_BELOW_M`` to ``FULL_ABOVE_M`` | rising (X-Plane blends the two layers) |
| above | SPEED from FROM, no gusts, no turbulence |

With ``--wind-to-ground`` all three layers carry the wind (D-048): for winds along
the runway only. X-Plane itself still slows it near the ground.

``--wind 0`` makes every layer calm. ``reset_flight`` brings the loaded flight's
own weather back a few seconds later, so the layers are written after the reset
and must then stay put for ``hold_s``; if X-Plane undoes them they are written
again. The run sequence still measures the wind at T0 and ends the run INVALID if
it is wrong (D-044).

Uses X-Plane's Web API (port 8086, X-Plane's own PC only). ``WebApi`` is the thin
HTTP part; ``set_wind`` takes anything with ``get`` and ``put``, so it is tested
offline.
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

__all__ = ["CALM_BELOW_M", "FULL_ABOVE_M", "WebApi", "WindResult", "set_wind"]

CALM_BELOW_M = 80.0
FULL_ABOVE_M = 140.0  # below the 200 m handover, so the loiter to T0 measures all of it
WEB_API_PORT = 8086

REGION = "sim/weather/region/"
ALTITUDE = REGION + "wind_altitude_msl_m"
SPEED = REGION + "wind_speed_msc"
DIRECTION = REGION + "wind_direction_degt"
SHEAR = REGION + "shear_speed_msc"
TURBULENCE = REGION + "turbulence"
AT_ONCE = REGION + "update_immediately"  # else X-Plane takes up to 60 s
AT_AIRCRAFT = "sim/weather/aircraft/wind_now_speed_msc"

Value = float | list[float]


class Datarefs(Protocol):
    def get(self, name: str) -> Value: ...

    def put(self, name: str, value: Value) -> None: ...


class WebApi:
    """Read and write datarefs through X-Plane's REST API. Errors are ``OSError``."""

    def __init__(self, host: str = "127.0.0.1", timeout_s: float = 3.0) -> None:
        self._base = f"http://{host}:{WEB_API_PORT}/api/v2/datarefs"
        self._timeout_s = timeout_s
        self._ids: dict[str, int] = {}  # fixed for one X-Plane session

    def _request(self, url: str, body: object = None) -> dict[str, object]:
        request = urllib.request.Request(
            url,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            method="GET" if body is None else "PATCH",
        )
        with urllib.request.urlopen(request, timeout=self._timeout_s) as response:
            text = response.read()
        reply: dict[str, object] = json.loads(text) if text else {}
        return reply

    def _url(self, name: str) -> str:
        if name not in self._ids:
            found = self._request(f"{self._base}?{urllib.parse.urlencode({'filter[name]': name})}")
            data = found.get("data")
            if not isinstance(data, list) or not data:
                raise OSError(f"X-Plane has no dataref {name}")
            self._ids[name] = int(data[0]["id"])
        return f"{self._base}/{self._ids[name]}/value"

    def get(self, name: str) -> Value:
        data = self._request(self._url(name)).get("data")
        if isinstance(data, list):
            return [float(v) for v in data]
        if isinstance(data, int | float):
            return float(data)
        raise OSError(f"X-Plane sent no value for {name}")

    def put(self, name: str, value: Value) -> None:
        self._request(self._url(name), {"data": value})


@dataclass(frozen=True, slots=True)
class WindResult:
    ok: bool
    seconds: float
    writes: int  # more than 1: X-Plane put its own weather back in between
    altitudes_msl_m: tuple[float, ...] = ()
    speeds_ms: tuple[float, ...] = ()
    from_deg: float = 0.0
    reason: str = ""


def _layers(api: Datarefs, name: str) -> list[float]:
    value = api.get(name)
    if not isinstance(value, list) or len(value) < 3:
        raise OSError(f"{name} is not a list of layers")
    return value


def _same(a: Sequence[float], b: Sequence[float], tolerance: float) -> bool:
    return all(abs(x - y) <= tolerance for x, y in zip(a, b, strict=False))


def set_wind(
    api: Datarefs,
    speed_ms: float,
    from_deg: float,
    ground_msl_m: float,
    timeout_s: float = 30.0,
    hold_s: float = 5.0,
    calm_ms: float = 0.3,
    to_ground: bool = False,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> WindResult:
    """Write the layers and wait until they have held for ``hold_s`` and, unless
    the wind goes ``to_ground``, the air is still (under ``calm_ms``) at the aircraft."""
    base = ground_msl_m + CALM_BELOW_M
    full = ground_msl_m + FULL_ABOVE_M
    altitudes = (base, full, full + 1000.0)
    speeds = (speed_ms if to_ground else 0.0, speed_ms, speed_ms)
    calm_here = not to_ground or speed_ms == 0.0
    directions = (from_deg,) * 3
    t0 = clock()
    since: float | None = None
    writes = 0
    why = ""

    def result(ok: bool, reason: str = "") -> WindResult:
        return WindResult(ok, clock() - t0, writes, altitudes, speeds, from_deg, reason)

    while clock() - t0 < timeout_s:
        try:
            there = (
                _same(altitudes, _layers(api, ALTITUDE), 1.0)
                and _same(speeds, _layers(api, SPEED), 0.05)
                and (speed_ms == 0.0 or _same(directions, _layers(api, DIRECTION), 0.5))
            )
            if not there:
                since, why = None, "X-Plane did not keep the wind layers"
                api.put(AT_ONCE, 1)
                for name, low in ((ALTITUDE, altitudes), (SPEED, speeds), (DIRECTION, directions)):
                    api.put(name, [*low, *_layers(api, name)[3:]])
                for name in (SHEAR, TURBULENCE):
                    api.put(name, [0.0] * len(_layers(api, name)))
                writes += 1
            else:
                here = api.get(AT_AIRCRAFT)
                if not isinstance(here, float) or (calm_here and here > calm_ms):
                    since, why = None, f"wind at the aircraft is {here} m/s, not calm"
                elif since is None:
                    since = clock()
                elif clock() - since >= hold_s:
                    return result(True)
        except (OSError, ValueError) as exc:  # the API can stall while a flight loads
            since, why = None, f"X-Plane Web API: {exc}"
        sleep(0.2)
    return result(False, why)
