"""Grade a landing run from truth (SYS-GRD-005, TC-003).

Reads a run directory written by ``pixi run takeoff --end land`` (``frames.csv``
and ``summary.json``) and checks the landing against an envelope:

| Check | Pass |
| --- | --- |
| final approach | track within ``approach_heading_deg`` of the runway, last ``approach_m`` |
| touchdown along | from ``before_aim_m`` before to ``past_aim_m`` past the aim point |
| touchdown across | within ``centreline_m`` of the centreline |
| sink, bank, heading at touchdown | under ``sink_ms``, ``bank_deg``, ``heading_deg`` |
| bounce | no rise above ``bounce_m`` after touchdown |
| rollout | stops on the runway surface |
| disarm | by INAV's landing detection within ``disarm_s`` of stopping |

The envelope numbers are TC-003's guesses (``docs/autoland.md``). The wind is
estimated from truth (ground velocity minus air velocity along the heading)
and reported, not graded. Pure functions plus a small CLI:
``pixi run grade-landing runs/takeoff-...``.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from harness.runway import distance_m

__all__ = [
    "GE99",
    "Check",
    "Envelope",
    "Grade",
    "Runway",
    "Sample",
    "along_across",
    "estimate_wind",
    "grade",
    "grade_run",
    "main",
]


@dataclass(frozen=True, slots=True)
class Runway:
    name: str
    threshold_a: tuple[float, float]  # lat, lon of the low-numbered end
    threshold_b: tuple[float, float]
    width_m: float
    aim: tuple[float, float]

    @property
    def length_m(self) -> float:
        return distance_m(*self.threshold_a, *self.threshold_b)

    @property
    def bearing_deg(self) -> float:
        return _bearing(self.threshold_a, self.threshold_b)


# X-Plane 12 apt.dat, GE99 Heaven's Landing; aim point from configs/inav/variants/autoland-ge99.txt
GE99 = Runway(
    name="GE99 05/23",
    threshold_a=(34.9089037, -83.4647627),
    threshold_b=(34.9195393, -83.4540447),
    width_m=15.24,
    aim=(34.9130632, -83.4605710),
)


@dataclass(frozen=True, slots=True)
class Envelope:
    approach_m: float = 200.0
    approach_heading_deg: float = 10.0  # D-065
    before_aim_m: float = 100.0
    past_aim_m: float = 300.0
    centreline_m: float = 5.0
    sink_ms: float = 2.0
    bank_deg: float = 5.0  # D-065
    heading_deg: float = 10.0
    bounce_m: float = 1.0
    disarm_s: float = 6.0  # D-065


@dataclass(frozen=True, slots=True)
class Sample:
    t_s: float
    lat: float
    lon: float
    agl_m: float
    tas_ms: float
    heading_deg: float
    vel_north_ms: float
    vel_east_ms: float


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    value: float
    limit: str
    passed: bool


def _bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def _wrap180(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


def along_across(runway: Runway, lat: float, lon: float) -> tuple[float, float]:
    """Metres past threshold A along the runway, and right of its centreline."""
    d = distance_m(*runway.threshold_a, lat, lon)
    if d < 1e-6:
        return 0.0, 0.0
    b = math.radians(_bearing(runway.threshold_a, (lat, lon)) - runway.bearing_deg)
    return d * math.cos(b), d * math.sin(b)


def estimate_wind(samples: Sequence[Sample], min_agl_m: float = 20.0) -> tuple[float, float]:
    """Mean wind (speed m/s, direction it blows FROM, deg) from airborne samples."""
    airborne = [s for s in samples if s.agl_m >= min_agl_m]
    if not airborne:
        return 0.0, 0.0
    we = sum(s.vel_east_ms - s.tas_ms * math.sin(math.radians(s.heading_deg)) for s in airborne)
    wn = sum(s.vel_north_ms - s.tas_ms * math.cos(math.radians(s.heading_deg)) for s in airborne)
    we, wn = we / len(airborne), wn / len(airborne)
    return math.hypot(we, wn), math.degrees(math.atan2(-we, -wn)) % 360.0


def grade(
    samples: Sequence[Sample],
    metrics: dict[str, float],
    runway: Runway = GE99,
    env: Envelope | None = None,
) -> tuple[list[Check], dict[str, float]]:
    """The checks, and the facts they were made from (direction, positions, wind)."""
    env = env or Envelope()
    checks: list[Check] = []
    facts: dict[str, float] = {}
    speed, from_deg = estimate_wind(samples)
    facts.update(wind_ms=speed, wind_from_deg=from_deg)
    if "touchdown_lat" not in metrics:
        checks.append(Check("touchdown", 0.0, "a touchdown", False))
        return checks, facts

    heading = metrics["touchdown_heading_deg"] % 360.0
    toward_b = abs(_wrap180(heading - runway.bearing_deg)) <= 90.0
    landing_dir = runway.bearing_deg if toward_b else (runway.bearing_deg + 180.0) % 360.0
    sign = 1.0 if toward_b else -1.0  # along-runway distances measured in the landing direction
    aim_along, _ = along_across(runway, *runway.aim)
    td_along, td_across = along_across(runway, metrics["touchdown_lat"], metrics["touchdown_lon"])
    facts.update(
        landing_direction_deg=landing_dir,
        touchdown_along_m=td_along,
        touchdown_across_m=td_across,
    )

    def add(name: str, value: float, limit: str, passed: bool) -> None:
        checks.append(Check(name, value, limit, passed))

    # Final approach: the track over the last approach_m of ground before touchdown.
    td_t = metrics.get("touchdown_t_s")
    before = [s for s in samples if td_t is None or s.t_s <= td_t]
    worst = 0.0
    if before:
        end = before[-1]
        for s in reversed(before):
            if distance_m(s.lat, s.lon, end.lat, end.lon) > env.approach_m:
                break
            if math.hypot(s.vel_north_ms, s.vel_east_ms) > 1.0:
                track = math.degrees(math.atan2(s.vel_east_ms, s.vel_north_ms)) % 360.0
                worst = max(worst, abs(_wrap180(track - landing_dir)))
    add("final approach track error (deg)", worst, f"<= {env.approach_heading_deg:.0f}",
        worst <= env.approach_heading_deg)  # fmt: skip

    past_aim = sign * (td_along - aim_along)
    add("touchdown past aim point (m)", past_aim,
        f"{-env.before_aim_m:.0f} to {env.past_aim_m:.0f}",
        -env.before_aim_m <= past_aim <= env.past_aim_m)  # fmt: skip
    add("touchdown off centreline (m)", abs(td_across), f"<= {env.centreline_m:.1f}",
        abs(td_across) <= env.centreline_m)  # fmt: skip
    sink = -metrics["touchdown_vs_ms"]
    add("sink at touchdown (m/s)", sink, f"< {env.sink_ms:.1f}", sink < env.sink_ms)
    bank = abs(metrics["touchdown_roll_deg"])
    add("bank at touchdown (deg)", bank, f"< {env.bank_deg:.0f}", bank < env.bank_deg)
    herr = abs(_wrap180(heading - landing_dir))
    add("heading off runway at touchdown (deg)", herr, f"< {env.heading_deg:.0f}",
        herr < env.heading_deg)  # fmt: skip
    bounce = metrics.get("bounce_max_agl_m", 0.0)
    add("bounce (m)", bounce, f"<= {env.bounce_m:.1f}", bounce <= env.bounce_m)

    if "stop_lat" in metrics:
        st_along, st_across = along_across(runway, metrics["stop_lat"], metrics["stop_lon"])
        facts.update(stop_along_m=st_along, stop_across_m=st_across)
        on = abs(st_across) <= runway.width_m / 2 and 0.0 <= st_along <= runway.length_m
        add("stop off centreline (m)", abs(st_across), f"<= {runway.width_m / 2:.1f}", on)
    else:
        add("stopped", 0.0, "stops", False)
    by_fc = metrics.get("disarmed_by_fc", 0.0) == 1.0
    after = metrics.get("disarm_after_stop_s", math.inf)
    add("FC disarm after stop (s)", after, f"<= {env.disarm_s:.0f}, by INAV",
        by_fc and after <= env.disarm_s)  # fmt: skip
    return checks, facts


def load_run(run: Path) -> tuple[list[Sample], dict[str, float]]:
    """The land-phase samples and the run's metrics."""
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    metrics: dict[str, float] = dict(summary.get("metrics", {}))
    samples: list[Sample] = []
    with (run / "frames.csv").open(newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("phase") != "land":
                continue
            try:
                samples.append(
                    Sample(
                        t_s=int(row["t_sched_ns"]) / 1e9,
                        lat=float(row["lat_deg"]),
                        lon=float(row["lon_deg"]),
                        agl_m=float(row["agl_m"]),
                        tas_ms=float(row["tas_ms"]),
                        heading_deg=float(row["heading_deg"]),
                        vel_north_ms=float(row["sent_vel_north_cms"]) / 100.0,
                        vel_east_ms=float(row["sent_vel_east_cms"]) / 100.0,
                    )
                )
            except (KeyError, ValueError):
                continue
    if samples and "touchdown_lat" in metrics:
        # Same rule as the run sequence: the first sample below 0.5 m AGL.
        td = next((s for s in samples if s.agl_m < 0.5), None)
        if td is not None:
            metrics["touchdown_t_s"] = td.t_s
    return samples, metrics


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def grade_run(run: Path) -> Grade | None:
    """Grade ``run``, write ``landing-grade.json``; None if it has no landing step."""
    samples, metrics = load_run(run)
    if not samples:
        return None
    checks, facts = grade(samples, metrics)
    result = Grade(all(c.passed for c in checks), checks, facts)
    out = {"verdict": "PASS" if result.passed else "FAIL", "checks": [asdict(c) for c in checks],
           "facts": facts, "runway": asdict(GE99), "envelope": asdict(Envelope())}  # fmt: skip
    (run / "landing-grade.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return result


def grade_landed(run: Path) -> Grade | None:
    """Only whether INAV landed and disarmed by itself (TC-008); None if it was never asked."""
    metrics = json.loads((run / "summary.json").read_text(encoding="utf-8")).get("metrics", {})
    if "disarmed_by_fc" not in metrics:
        return None
    by_fc = float(metrics["disarmed_by_fc"])
    check = Check("landed and disarmed by INAV", by_fc, "== 1", by_fc == 1.0)
    return Grade(check.passed, [check], {})


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade a landing run (TC-003, SYS-GRD-005).")
    parser.add_argument("run", type=Path, help="run directory, e.g. runs/takeoff-20261217-112601")
    args = parser.parse_args(argv)
    result = grade_run(args.run)
    if result is None:
        print(f"No landing in {args.run} (run with --end land).", file=sys.stderr)
        return 1
    facts = result.facts
    print(f"Runway {GE99.name}; landed toward {facts.get('landing_direction_deg', 0):.1f} deg;"
          f" wind {facts['wind_ms']:.1f} m/s from {facts['wind_from_deg']:.0f} deg")  # fmt: skip
    for c in result.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.name}: {c.value:.1f} ({c.limit})")
    print(f"Landing: {'PASS' if result.passed else 'FAIL'}")
    return 0 if result.passed else 2


if __name__ == "__main__":
    sys.exit(main())
