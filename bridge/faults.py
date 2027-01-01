"""Sensor faults: pure transforms on the frames the bridge sends (SYS-FLT-001, SYS-FLT-002).

A fault changes the ``SimulatorInput`` the FC receives, never X-Plane truth,
so the truth log always shows what really happened. Each fault has a start
and a duration in seconds after T0, the moment the run sequence calls the
aircraft established (SYS-SCN-006), and one of these kinds:

| Kind | Fault | What the FC receives |
| --- | --- | --- |
| ``gps-loss`` | F-GPS-01 | fix 0 and 0 satellites (INAV skips the rest of the GPS block) |
| ``gps-timeout`` | F-GPS-01 | no GPS data, and the ``HITL_GPS_TIMEOUT`` flag: a silent module |
| ``gps-jump`` | F-GPS-02 | the GPS position moved ``north_m``, ``east_m`` |
| ``pitot-fail`` | F-PIT-03 | the ``HITL_PITOT_FAILURE`` flag: INAV stops taking airspeed |
| ``pitot-freeze`` | F-PIT-01 | the airspeed held at its value when the fault starts |
| ``pitot-drain`` | F-PIT-02 | airspeed scaled down to 0 over ``ramp_s`` (icing), then 0 |
| ``gps-drift`` | F-GPS-03 | position walks away at ``speed_ms`` towards ``bearing_deg``; the |
|  |  | NED velocity carries the same drift, as a consistent spoofer's would |
| ``gps-sats`` | F-GPS-04 | ``sats`` satellites, fix kept (INAV needs ``gps_min_sats``, 6) |
| ``baro-freeze`` | F-BAR-01 | the air pressure held at its value when the fault starts |
| ``bat-sag`` | F-PWR-01 | battery ramps to ``volts`` over ``ramp_s`` (needs ``battery_dv``) |
| ``gyro-drift`` | F-IMU-01 | gyro bias growing ``x,y,z`` deg/s per minute (``HITL_USE_IMU``) |
| ``acc-bias`` | F-IMU-02 | accelerometer offset ``x,y,z`` milli-g (``HITL_USE_IMU``) |

Written ``KIND@START+DURATION`` with optional ``:ARGS``, e.g. ``gps-loss@40+30``
or ``gps-jump@20+5:50,0`` (``--fault`` on ``pixi run takeoff``). IMU axes are the
FC's body axes as sent (x roll right, y pitch, z yaw; ``bridge/sensors.py``). Faults end
by themselves: after ``START + DURATION`` the frames are nominal again on the
next tick (SYS-FLT-004).

INAV 10 facts (``fc_msp.c``, ``io/gps.c``, ``sensors/pitotmeter.c``): with
``HITL_GPS_TIMEOUT`` the FC clears ``SENSOR_GPS`` and may estimate a fix, but still
navigates on any GPS data it is sent, so the new-data flag is cleared too;
with ``HITL_PITOT_FAILURE`` it stops updating airspeed and reports the pitot
UNHEALTHY in ``MSP_SENSOR_STATUS`` 500 ms later.
"""

from __future__ import annotations

import math
from collections.abc import Sequence, Set
from dataclasses import dataclass, field, replace

from bridge.msp_simulator import SimFlag, SimulatorInput
from bridge.sensors import SensorConfig, SensorEncoder
from bridge.xplane_truth import TruthSample

__all__ = [
    "ARGS",
    "IMU_KINDS",
    "KINDS",
    "FaultInjector",
    "FaultSpec",
    "FaultingEncoder",
    "apply_faults",
    "parse_fault",
]

KINDS = {
    "gps-loss": "F-GPS-01",
    "gps-timeout": "F-GPS-01",
    "gps-jump": "F-GPS-02",
    "pitot-fail": "F-PIT-03",
    "pitot-freeze": "F-PIT-01",
    "pitot-drain": "F-PIT-02",
    "gps-drift": "F-GPS-03",
    "gps-sats": "F-GPS-04",
    "baro-freeze": "F-BAR-01",
    "bat-sag": "F-PWR-01",
    "gyro-drift": "F-IMU-01",
    "acc-bias": "F-IMU-02",
}
ARGS = {  # kind -> argument names
    "gps-jump": ("north_m", "east_m"),
    "pitot-drain": ("ramp_s",),
    "gps-drift": ("speed_ms", "bearing_deg"),
    "gps-sats": ("sats",),
    "bat-sag": ("volts", "ramp_s"),
    "gyro-drift": ("x", "y", "z"),
    "acc-bias": ("x", "y", "z"),
}
IMU_KINDS = frozenset({"gyro-drift", "acc-bias"})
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
        names = ARGS.get(self.kind, ())
        if len(self.args) != len(names):
            want = ":" + ",".join(names) if names else "no arguments"
            raise ValueError(f"{self.kind} needs {want}")
        if self.kind in ("pitot-drain", "bat-sag") and self.args[-1] <= 0:
            raise ValueError(f"{self.kind}: ramp_s must be more than 0")
        if self.kind == "gps-sats" and not 0 <= self.args[0] <= 50:
            raise ValueError("gps-sats: sats must be 0 to 50")
        if self.kind == "bat-sag" and not 0 < self.args[0] <= 25.5:
            raise ValueError("bat-sag: volts must be 0.1 to 25.5")

    @property
    def name(self) -> str:
        suffix = ":" + ",".join(f"{a:g}" for a in self.args) if self.args else ""
        length = "end" if self.endless else f"{self.duration_s:g}"
        return f"{self.kind}@{self.start_s:g}+{length}{suffix}"

    @property
    def endless(self) -> bool:
        """Stays on to the end of the run, landing included (``+end``)."""
        return math.isinf(self.duration_s)

    def active(self, t_s: float) -> bool:
        return self.start_s <= t_s < self.start_s + self.duration_s


def parse_fault(text: str) -> FaultSpec:
    """``KIND@START+DURATION[:ARGS]`` -> FaultSpec; DURATION ``end`` lasts to the end."""
    try:
        head, _, args = text.partition(":")
        kind, _, timing = head.partition("@")
        start, _, duration = timing.partition("+")
        values = tuple(float(a) for a in args.split(",")) if args else ()
        length = math.inf if duration.strip() == "end" else float(duration)
        return FaultSpec(kind.strip(), float(start), length, values)
    except ValueError as exc:
        raise ValueError(f"bad fault {text!r} (KIND@START+DURATION[:ARGS]): {exc}") from exc


@dataclass
class _State:
    frozen_airspeed_cms: int | None = None
    frozen_baro_pa: int | None = None

    def release(self, kinds: Set[str]) -> None:
        """Forget the values of freezes that are over: the next one takes a fresh value."""
        if "pitot-freeze" not in kinds:
            self.frozen_airspeed_cms = None
        if "baro-freeze" not in kinds:
            self.frozen_baro_pa = None


def _offset(lat_e7: int, lon_e7: int, north_m: float, east_m: float) -> tuple[int, int]:
    lat = lat_e7 / 1e7
    dlat = math.degrees(north_m / EARTH_RADIUS_M)
    dlon = math.degrees(east_m / (EARTH_RADIUS_M * math.cos(math.radians(lat))))
    return lat_e7 + round(dlat * 1e7), lon_e7 + round(dlon * 1e7)


def _i16(x: float) -> int:
    return max(-32768, min(32767, round(x)))


def apply_faults(
    frame: SimulatorInput,
    active: Sequence[FaultSpec],
    state: _State | None = None,
    t_s: float | None = None,
) -> SimulatorInput:
    """The frame the FC receives with ``active`` faults applied at ``t_s``
    seconds after T0 (None: at each fault's start). Pure but for ``state``,
    which holds frozen readings between calls."""
    state = state if state is not None else _State()
    out = frame
    state.release({f.kind for f in active})
    for f in active:
        if f.kind == "gps-loss":
            out = replace(out, gps_fix=0, gps_sats=0)
        elif f.kind == "gps-timeout":
            silent = out.flags & ~SimFlag.HAS_NEW_GPS_DATA
            out = replace(out, flags=silent | SimFlag.GPS_TIMEOUT)
        elif f.kind == "gps-jump":
            lat_e7, lon_e7 = _offset(out.lat_e7, out.lon_e7, *f.args)
            out = replace(out, lat_e7=lat_e7, lon_e7=lon_e7)
        elif f.kind == "pitot-fail":
            out = replace(out, flags=out.flags | SimFlag.PITOT_FAILURE)
        elif f.kind == "pitot-freeze":
            if state.frozen_airspeed_cms is None:
                state.frozen_airspeed_cms = frame.airspeed_cms
            out = replace(out, airspeed_cms=state.frozen_airspeed_cms)
        elif f.kind == "baro-freeze":
            if state.frozen_baro_pa is None:
                state.frozen_baro_pa = frame.baro_pa
            out = replace(out, baro_pa=state.frozen_baro_pa)
        else:
            out = _ramped(out, f, max(0.0, (t_s if t_s is not None else f.start_s) - f.start_s))
    return out


def _ramped(out: SimulatorInput, f: FaultSpec, elapsed_s: float) -> SimulatorInput:
    """Faults that depend on the time since they started."""
    if f.kind == "pitot-drain":
        scale = max(0.0, 1.0 - elapsed_s / f.args[0])
        return replace(out, airspeed_cms=round(out.airspeed_cms * scale))
    if f.kind == "gps-drift":
        speed, bearing = f.args
        b = math.radians(bearing)
        vn, ve = speed * math.cos(b), speed * math.sin(b)
        lat_e7, lon_e7 = _offset(out.lat_e7, out.lon_e7, vn * elapsed_s, ve * elapsed_s)
        return replace(out, lat_e7=lat_e7, lon_e7=lon_e7,
                       vel_north_cms=_i16(out.vel_north_cms + vn * 100),
                       vel_east_cms=_i16(out.vel_east_cms + ve * 100))  # fmt: skip
    if f.kind == "gps-sats":
        return replace(out, gps_sats=int(f.args[0]))
    if f.kind == "bat-sag":
        volts, ramp = f.args
        frac = min(1.0, elapsed_s / ramp)
        dv = out.vbat_dv + (volts * 10 - out.vbat_dv) * frac
        return replace(out, vbat_dv=max(1, min(255, round(dv))))
    if f.kind == "gyro-drift":
        k = elapsed_s / 60.0 * 16.0  # deg/s per minute -> 1/16 deg/s
        x, y, z = f.args
        return replace(out, gyro_x=_i16(out.gyro_x + x * k), gyro_y=_i16(out.gyro_y + y * k),
                       gyro_z=_i16(out.gyro_z + z * k))  # fmt: skip
    if f.kind == "acc-bias":
        x, y, z = f.args
        return replace(out, acc_x_mg=_i16(out.acc_x_mg + x), acc_y_mg=_i16(out.acc_y_mg + y),
                       acc_z_mg=_i16(out.acc_z_mg + z))  # fmt: skip
    return out


@dataclass
class FaultInjector:
    """Holds the schedule; :meth:`set_time` decides which faults are on."""

    schedule: Sequence[FaultSpec] = ()
    active: tuple[FaultSpec, ...] = ()
    t_s: float | None = None  # seconds after T0, from the last set_time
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
        self._state.release({f.kind for f in now})
        self.active = now
        self.t_s = t_from_t0_s
        return changes

    def apply(self, frame: SimulatorInput) -> SimulatorInput:
        if not self.active:
            return frame
        return apply_faults(frame, self.active, self._state, self.t_s)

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
