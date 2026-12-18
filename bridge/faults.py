"""Sensor faults: pure transforms on the frames the bridge sends (SYS-FLT-001, SYS-FLT-002).

A fault changes the ``SimulatorInput`` the FC receives, never X-Plane truth,
so the truth log always shows what really happened. Each fault has a start
and a duration in seconds after T0, the moment the run sequence calls the
aircraft established (SYS-SCN-006), and one of these kinds:

| Kind | Fault | What the FC receives |
| --- | --- | --- |
| ``gps-loss`` | F-GPS-01 | fix 0 and 0 satellites (INAV skips the rest of the GPS block) |
| ``gps-timeout`` | F-GPS-01 | the ``HITL_GPS_TIMEOUT`` flag: INAV marks the GPS as lost |
| ``gps-jump`` | F-GPS-02 | the GPS position moved ``north_m``, ``east_m`` |
| ``pitot-fail`` | F-PIT-03 | the ``HITL_PITOT_FAILURE`` flag: INAV stops taking airspeed |
| ``pitot-freeze`` | F-PIT-01 | the airspeed held at its value when the fault starts |

Written ``KIND@START+DURATION`` with optional ``:ARGS``, e.g. ``gps-loss@40+30``
or ``gps-jump@20+5:50,0`` (``--fault`` on ``pixi run takeoff``). Faults end
by themselves: after ``START + DURATION`` the frames are nominal again on the
next tick (SYS-FLT-004).

INAV 10 facts (``fc_msp.c``, ``io/gps.c``, ``sensors/pitotmeter.c``): with
``HITL_GPS_TIMEOUT`` the FC clears ``SENSOR_GPS`` and may estimate a fix;
with ``HITL_PITOT_FAILURE`` it stops updating airspeed and reports the pitot
UNHEALTHY in ``MSP_SENSOR_STATUS`` 500 ms later.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from bridge.msp_simulator import SimFlag, SimulatorInput
from bridge.sensors import SensorConfig, SensorEncoder
from bridge.xplane_truth import TruthSample

__all__ = ["KINDS", "FaultInjector", "FaultSpec", "FaultingEncoder", "apply_faults", "parse_fault"]

KINDS = {
    "gps-loss": "F-GPS-01",
    "gps-timeout": "F-GPS-01",
    "gps-jump": "F-GPS-02",
    "pitot-fail": "F-PIT-03",
    "pitot-freeze": "F-PIT-01",
}
EARTH_RADIUS_M = 6371000.0


@dataclass(frozen=True, slots=True)
class FaultSpec:
    kind: str
    start_s: float  # after T0
    duration_s: float
    args: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown fault {self.kind!r}; one of {', '.join(KINDS)}")
        if self.start_s < 0 or self.duration_s <= 0:
            raise ValueError("fault start must be 0 or more and duration more than 0")
        if self.kind == "gps-jump" and len(self.args) != 2:
            raise ValueError("gps-jump needs :north_m,east_m")

    @property
    def name(self) -> str:
        suffix = ":" + ",".join(f"{a:g}" for a in self.args) if self.args else ""
        return f"{self.kind}@{self.start_s:g}+{self.duration_s:g}{suffix}"

    def active(self, t_s: float) -> bool:
        return self.start_s <= t_s < self.start_s + self.duration_s


def parse_fault(text: str) -> FaultSpec:
    """``KIND@START+DURATION[:ARGS]`` -> FaultSpec."""
    try:
        head, _, args = text.partition(":")
        kind, _, timing = head.partition("@")
        start, _, duration = timing.partition("+")
        values = tuple(float(a) for a in args.split(",")) if args else ()
        return FaultSpec(kind.strip(), float(start), float(duration), values)
    except ValueError as exc:
        raise ValueError(f"bad fault {text!r} (KIND@START+DURATION[:ARGS]): {exc}") from exc


@dataclass
class _State:
    frozen_airspeed_cms: int | None = None


def apply_faults(
    frame: SimulatorInput, active: Sequence[FaultSpec], state: _State | None = None
) -> SimulatorInput:
    """The frame the FC receives with ``active`` faults applied. Pure but for
    ``state``, which holds a frozen airspeed between calls."""
    state = state if state is not None else _State()
    out = frame
    kinds = {f.kind for f in active}
    if "pitot-freeze" not in kinds:
        state.frozen_airspeed_cms = None
    for f in active:
        if f.kind == "gps-loss":
            out = replace(out, gps_fix=0, gps_sats=0)
        elif f.kind == "gps-timeout":
            out = replace(out, flags=out.flags | SimFlag.GPS_TIMEOUT)
        elif f.kind == "gps-jump":
            north, east = f.args
            lat = out.lat_e7 / 1e7
            dlat = math.degrees(north / EARTH_RADIUS_M)
            dlon = math.degrees(east / (EARTH_RADIUS_M * math.cos(math.radians(lat))))
            out = replace(out, lat_e7=out.lat_e7 + round(dlat * 1e7),
                          lon_e7=out.lon_e7 + round(dlon * 1e7))  # fmt: skip
        elif f.kind == "pitot-fail":
            out = replace(out, flags=out.flags | SimFlag.PITOT_FAILURE)
        elif f.kind == "pitot-freeze":
            if state.frozen_airspeed_cms is None:
                state.frozen_airspeed_cms = frame.airspeed_cms
            out = replace(out, airspeed_cms=state.frozen_airspeed_cms)
    return out


@dataclass
class FaultInjector:
    """Holds the schedule; :meth:`set_time` decides which faults are on."""

    schedule: Sequence[FaultSpec] = ()
    active: tuple[FaultSpec, ...] = ()
    _state: _State = field(default_factory=_State)

    def set_time(self, t_from_t0_s: float | None) -> list[str]:
        """Faults on at this time (None: before T0, none). Returns start and end messages."""
        now = (
            tuple(f for f in self.schedule if f.active(t_from_t0_s))
            if t_from_t0_s is not None
            else ()
        )
        changes = [f"fault on: {f.name} ({KINDS[f.kind]})" for f in now if f not in self.active]
        changes += [f"fault off: {f.name}" for f in self.active if f not in now]
        if not any(f.kind == "pitot-freeze" for f in now):
            self._state.frozen_airspeed_cms = None  # the next freeze takes a fresh value
        self.active = now
        return changes

    def apply(self, frame: SimulatorInput) -> SimulatorInput:
        return apply_faults(frame, self.active, self._state) if self.active else frame

    @property
    def label(self) -> str:
        return "+".join(f.kind for f in self.active)


class FaultingEncoder:
    """A ``SensorEncoder`` whose frames pass through a ``FaultInjector``."""

    def __init__(self, encoder: SensorEncoder, injector: FaultInjector) -> None:
        self._encoder = encoder
        self.injector = injector

    @property
    def config(self) -> SensorConfig:
        return self._encoder.config

    def encode(self, truth: TruthSample) -> SimulatorInput:
        return self.injector.apply(self._encoder.encode(truth))
