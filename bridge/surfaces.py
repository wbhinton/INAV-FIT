"""Actuator faults: one control surface jammed while the rest keep flying (F-ACT-01).

INAV returns mixer inputs, not servo positions, and X-Plane does the elevon
mixing from the yoke (``bridge/controls.py``). To jam one surface the bridge
takes the surfaces over (``override_control_surfaces``) and writes every
deflection itself, mixed from the yoke ratios with a :class:`SurfaceMap`
that ``pixi run surface-probe`` measures on the aircraft (D-030):

    deflection = offset + k_roll * roll + k_pitch * pitch + k_yaw * yaw,
    clamped to the travel the probe saw.

While a jam is on, one surface holds a fixed angle instead. When it ends the
override goes off and X-Plane mixes again. Faults are written
``jam@START+DURATION:SURFACE,DEG`` (``--actuator-fault``), with ``SURFACE``
the index in the map, timed from T0 like sensor faults.

This touches what the aircraft's servos do, not what its sensors report or
X-Plane's flight state (SYS-FLT-002 still holds). The map and the mixing are
pure and tested offline; the dataref names come from X-Plane 12's
``DataRefs.txt`` (``sim/flightmodel2/wing/*_deg``, one entry per wing
element) and which of them the Surfwing moves is exactly what the probe finds.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from bridge.controls import ControlRatios, control_packets
from bridge.xplane_udp import encode_dref

__all__ = [
    "AXES",
    "CANDIDATES",
    "OVERRIDE_SURFACES",
    "ActuatorFault",
    "ActuatorFaults",
    "Surface",
    "SurfaceMap",
    "fit_surfaces",
    "load_surface_map",
    "parse_actuator_fault",
]

OVERRIDE_SURFACES = "sim/operation/override/override_control_surfaces"
SURFACE_KINDS = ("aileron1", "aileron2", "elevator1", "elevator2", "rudder1", "rudder2")
WING_ELEMENTS = 48  # every wing X-Plane 12 has; the Surfwing's surfaces are on 8 to 18
CANDIDATES = tuple(
    f"sim/flightmodel2/wing/{kind}_deg[{i}]" for kind in SURFACE_KINDS for i in range(WING_ELEMENTS)
)
AXES = ("roll", "pitch", "yaw")


@dataclass(frozen=True, slots=True)
class Surface:
    dataref: str
    offset: float
    k_roll: float
    k_pitch: float
    k_yaw: float
    lo: float  # travel seen by the probe, deg
    hi: float

    def deflection(self, r: ControlRatios) -> float:
        deg = self.offset + self.k_roll * r.roll + self.k_pitch * r.pitch + self.k_yaw * r.yaw
        return min(self.hi, max(self.lo, deg))


@dataclass(frozen=True, slots=True)
class SurfaceMap:
    aircraft: str
    surfaces: tuple[Surface, ...]

    def to_toml(self) -> str:
        lines = [
            "# Control surfaces of the X-Plane aircraft, measured by pixi run surface-probe.",
            "# deflection (deg) = offset + k_roll * roll + k_pitch * pitch + k_yaw * yaw,",
            "# with yoke ratios in -1..1, clamped to lo..hi (bridge/surfaces.py, D-030).",
            f'aircraft = "{self.aircraft}"',
        ]
        for s in self.surfaces:
            lines += [
                "",
                "[[surface]]",
                f'dataref = "{s.dataref}"',
                *(f"{k} = {getattr(s, k):.3f}"
                  for k in ("offset", "k_roll", "k_pitch", "k_yaw", "lo", "hi")),
            ]  # fmt: skip
        return "\n".join(lines) + "\n"


def load_surface_map(path: Path) -> SurfaceMap:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    surfaces = tuple(
        Surface(str(s["dataref"]), *(float(s[k]) for k in
                ("offset", "k_roll", "k_pitch", "k_yaw", "lo", "hi")))
        for s in raw.get("surface", [])
    )  # fmt: skip
    if not surfaces:
        raise ValueError(f"{path}: no [[surface]] entries")
    return SurfaceMap(str(raw.get("aircraft", "?")), surfaces)


def _slope(points: Sequence[tuple[float, float]]) -> float:
    n = len(points)
    if n < 2:
        return 0.0
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    sxx = sum((x - mx) ** 2 for x, _ in points)
    return sum((x - mx) * (y - my) for x, y in points) / sxx if sxx else 0.0


def fit_surfaces(
    samples: Sequence[tuple[str, float, Mapping[str, float]]],
    aircraft: str = "?",
    min_travel_deg: float = 1.0,
) -> SurfaceMap:
    """A map from probe samples: (axis moved, its ratio, steady deflection per
    dataref). Each axis is moved alone, so each gain is a straight-line slope;
    the offset is the deflection with every axis centred. Datarefs that move
    less than ``min_travel_deg`` are not surfaces of this aircraft. Surfaces come
    in ``CANDIDATES`` order (by kind, then wing number)."""
    moved = {d for _, _, values in samples for d in values}
    datarefs = [d for d in CANDIDATES if d in moved]
    surfaces = []
    for d in datarefs:
        seen = [values[d] for _, _, values in samples if d in values]
        if max(seen) - min(seen) < min_travel_deg:
            continue
        gains = {
            axis: _slope([(ratio, values[d]) for a, ratio, values in samples
                          if a == axis and d in values])
            for axis in AXES
        }  # fmt: skip
        centred = [values[d] for _, ratio, values in samples if ratio == 0.0 and d in values]
        offset = sum(centred) / len(centred) if centred else 0.0
        surfaces.append(Surface(d, offset, gains["roll"], gains["pitch"], gains["yaw"],
                                min(seen), max(seen)))  # fmt: skip
    return SurfaceMap(aircraft, tuple(surfaces))


@dataclass(frozen=True, slots=True)
class ActuatorFault:
    kind: str  # "jam" (F-ACT-01)
    start_s: float
    duration_s: float
    surface: int
    deg: float

    def __post_init__(self) -> None:
        if self.kind != "jam":
            raise ValueError(f"unknown actuator fault {self.kind!r}; only jam")
        if self.start_s < 0 or self.duration_s <= 0:
            raise ValueError("fault start must be 0 or more and duration more than 0")
        if self.surface < 0:
            raise ValueError("surface index must be 0 or more")

    @property
    def name(self) -> str:
        return f"{self.kind}@{self.start_s:g}+{self.duration_s:g}:{self.surface},{self.deg:g}"

    def active(self, t_s: float) -> bool:
        return self.start_s <= t_s < self.start_s + self.duration_s


def parse_actuator_fault(text: str) -> ActuatorFault:
    """``jam@START+DURATION:SURFACE,DEG`` -> ActuatorFault."""
    try:
        head, _, args = text.partition(":")
        kind, _, timing = head.partition("@")
        start, _, duration = timing.partition("+")
        surface, deg = args.split(",")
        return ActuatorFault(kind.strip(), float(start), float(duration), int(surface), float(deg))
    except ValueError as exc:
        raise ValueError(
            f"bad actuator fault {text!r} (jam@START+DURATION:SURFACE,DEG): {exc}"
        ) from exc


@dataclass
class ActuatorFaults:
    """Control packets for each tick, with the surfaces taken over while a jam is on."""

    surface_map: SurfaceMap
    schedule: Sequence[ActuatorFault]
    active: tuple[ActuatorFault, ...] = ()
    _overridden: bool = field(default=False, repr=False)

    def __post_init__(self) -> None:
        for f in self.schedule:
            if f.surface >= len(self.surface_map.surfaces):
                raise ValueError(f"{f.name}: the map has {len(self.surface_map.surfaces)} surfaces")

    def set_time(self, t_from_t0_s: float | None) -> list[str]:
        now = (
            tuple(f for f in self.schedule if f.active(t_from_t0_s))
            if t_from_t0_s is not None
            else ()
        )
        changes = [
            f"actuator fault on: {f.name} ({self.surface_map.surfaces[f.surface].dataref})"
            for f in now
            if f not in self.active
        ]
        changes += [f"actuator fault off: {f.name}" for f in self.active if f not in now]
        self.active = now
        return changes

    @property
    def label(self) -> str:
        return "+".join(f.name for f in self.active)

    @property
    def readback(self) -> dict[int, str]:
        """Surfaces the schedule jams and their datarefs: the bridge logs what
        X-Plane reports for them, so the grader can tell a jam that did nothing."""
        return {f.surface: self.surface_map.surfaces[f.surface].dataref for f in self.schedule}

    def deflections(self, ratios: ControlRatios) -> list[tuple[str, float]]:
        jammed = {f.surface: f.deg for f in self.active}
        return [
            (s.dataref, jammed[i] if i in jammed else s.deflection(ratios))
            for i, s in enumerate(self.surface_map.surfaces)
        ]

    def packets(self, ratios: ControlRatios) -> list[bytes]:
        out = control_packets(ratios)
        if self.active:
            out.append(encode_dref(OVERRIDE_SURFACES, 1.0))
            out += [encode_dref(d, deg) for d, deg in self.deflections(ratios)]
            self._overridden = True
        elif self._overridden:
            out.append(encode_dref(OVERRIDE_SURFACES, 0.0))  # X-Plane mixes again
            self._overridden = False
        return out

    def release_packets(self) -> list[bytes]:
        return [encode_dref(OVERRIDE_SURFACES, 0.0)]
