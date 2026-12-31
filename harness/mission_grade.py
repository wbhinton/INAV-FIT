"""Grade a waypoint mission run (TC-001, TC-005) from truth and the FC's nav status.

Reads a run directory written by ``pixi run takeoff --program mission`` (the
uploaded waypoints are in ``summary.json``) and checks:

| Check | Pass |
| --- | --- |
| finished | INAV reports the mission finished within the program's timeout |
| order | INAV flies to waypoints 1, 2, ... N in turn, none skipped |
| cross-track | under ``cross_track_m`` on every leg between waypoints |
| altitude | within ``alt_m`` of the waypoint altitude on every leg |
| bank | under ``bank_deg`` while the mission runs |
| floor | at least ``floor_agl_m`` above ground while the mission runs |

Legs are judged between ``leg_from`` and ``leg_to`` of their length, so the
turns at each waypoint (a fixed wing overshoots them) are left out. So is the
last leg from ``loiter_join_m`` before the final waypoint: INAV holds there,
and starts joining the loiter circle at its radius / tan 15 deg
(``navigation_fixedwing.c``; 550 m at 32 m/s and 35 deg of bank). On legs
shorter than ``min_leg_m`` the cross-track is recorded, not judged. Rows with
a sensor fault on, and ``recovery_s`` after one, are left out too: the fault
graders judge those (TC-201, TC-202). Relative waypoint altitudes are taken
above the truth elevation at arming, which is where INAV sets home.

A mission with a JUMP record (TC-009) must visit the waypoints in the order the
jumps give, lap after lap, and come within ``pass_m`` of each one before INAV
turns to the next: a waypoint INAV drops at once is a failure even if it was
the active one for a moment. The leg a jump flies is judged like the others.

Pure functions plus a small CLI: ``pixi run grade-mission runs/takeoff-...``.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from itertools import pairwise
from pathlib import Path

from harness.landing_grade import Check
from harness.mission import ACTIONS

__all__ = ["Envelope", "Grade", "Row", "Wp", "grade", "grade_run", "load_run", "main",
           "route", "visits"]  # fmt: skip

EARTH_RADIUS_M = 6371000.0


@dataclass(frozen=True, slots=True)
class Envelope:
    cross_track_m: float = 12.0  # TC-001, D-065
    alt_m: float = 5.0  # TC-001, D-065
    leg_from: float = 0.3
    leg_to: float = 0.9
    bank_deg: float = 40.0  # nav_fw_bank_angle 35 + margin, D-065
    floor_agl_m: float = 30.0
    recovery_s: float = 15.0
    overshoot_m: float = 60.0  # past a corner with a camera record (44 m at most without one)
    min_leg_m: float = 400.0  # shorter legs are all turn (150 m radius at each end)
    loiter_join_m: float = 600.0  # INAV leaves the last leg here to join its loiter
    pass_m: float = 250.0  # TC-009 (guess): INAV turns 185 m before a 90 deg corner


CAMERA_ACTIONS = (ACTIONS["SET_POI"], ACTIONS["SET_HEAD"])


@dataclass(frozen=True, slots=True)
class Wp:
    number: int
    lat: float
    lon: float
    alt_m: float
    relative: bool
    camera_next: bool = False  # a SET_POI or SET_HEAD record follows (TC-006)
    jump: tuple[int, int] | None = None  # a JUMP record follows: to waypoint, repeats (TC-009)


@dataclass(frozen=True, slots=True)
class Row:
    t_s: float
    phase: str
    stage: str
    lat: float
    lon: float
    elevation_m: float
    agl_m: float
    roll_deg: float
    wp_number: int
    faulted: bool


def _local(lat0: float, lon0: float, lat: float, lon: float) -> tuple[float, float]:
    """East and north metres of (lat, lon) from (lat0, lon0)."""
    north = math.radians(lat - lat0) * EARTH_RADIUS_M
    east = math.radians(lon - lon0) * EARTH_RADIUS_M * math.cos(math.radians(lat0))
    return east, north


def _distance(r: Row, w: Wp) -> float:
    return math.hypot(*_local(w.lat, w.lon, r.lat, r.lon))


def along_cross(a: Wp, b: Wp, lat: float, lon: float) -> tuple[float, float]:
    """Fraction along the leg a -> b, and signed cross-track metres (right positive)."""
    bx, by = _local(a.lat, a.lon, b.lat, b.lon)
    px, py = _local(a.lat, a.lon, lat, lon)
    length = math.hypot(bx, by)
    if length < 1.0:
        return 0.0, 0.0
    ux, uy = bx / length, by / length
    along = (px * ux + py * uy) / length
    cross = px * uy - py * ux
    return along, cross


def route(wps: Sequence[Wp]) -> list[int]:
    """The waypoint numbers in the order INAV should fly them, jumps included."""
    if any(w.jump is not None and w.jump[1] < 0 for w in wps):
        raise ValueError("a mission that jumps for ever never finishes")
    index = {w.number: i for i, w in enumerate(wps)}
    left = {w.number: w.jump[1] for w in wps if w.jump is not None}
    out: list[int] = []
    i = 0
    while i < len(wps):
        w = wps[i]
        out.append(w.number)
        i += 1
        if w.jump is not None:
            if left[w.number] > 0:
                left[w.number] -= 1
                i = index[w.jump[0]]
            else:
                left[w.number] = w.jump[1]  # INAV resets the counter for an outer loop
    return out


def visits(flying: Sequence[Row], numbers: Sequence[int]) -> list[list[Row]]:
    """The rows split where INAV turns to another waypoint; other records are left out."""
    out: list[list[Row]] = []
    for r in flying:
        if r.wp_number not in numbers:
            continue
        if not out or out[-1][-1].wp_number != r.wp_number:
            out.append([])
        out[-1].append(r)
    return out


def grade(
    rows: Sequence[Row], wps: Sequence[Wp], metrics: dict[str, float], env: Envelope | None = None
) -> tuple[list[Check], dict[str, float]]:
    env = env or Envelope()
    checks: list[Check] = []
    facts = {k: v for k, v in metrics.items() if k.startswith("mission_start_")}

    def add(name: str, value: float, limit: str, passed: bool) -> None:
        checks.append(Check(name, value, limit, passed))

    finished = metrics.get("mission_finished_s", math.inf)
    add("mission finished after T0 (s)", finished, "finished", math.isfinite(finished))
    arm = next((r for r in rows if r.phase == "arm"), None)
    home_m = arm.elevation_m if arm is not None else 0.0
    facts["home_elevation_m"] = home_m
    flying = [r for r in rows if r.phase == "test" and r.stage == "mission"]

    by_number = {w.number: w for w in wps}
    # INAV also reports SET_POI, SET_HEAD and JUMP records: visits() leaves them out.
    flown = visits(flying, list(by_number))
    order = [v[0].wp_number for v in flown]
    expected = route(wps)
    jumps = [(w, by_number[w.jump[0]]) for w in wps if w.jump is not None]
    in_order = order == expected[: len(order)] and len(order) == len(expected)
    limit = f"{len(expected)} in {len(jumps)} jump loop(s)" if jumps else f"{expected}"
    add("waypoints flown in order", float(len(order)), limit, in_order)
    if jumps:
        wrong = next((i for i, (a, b) in enumerate(zip(order, expected, strict=False)) if a != b),
                     min(len(order), len(expected)))  # fmt: skip
        facts["waypoints_right"] = float(wrong)
        closest = [min(_distance(r, by_number[v[0].wp_number]) for r in v) for v in flown]
        far = max(closest, default=math.inf)
        add("farthest any waypoint was passed (m)", far, f"<= {env.pass_m:.0f}",
            far <= env.pass_m)  # fmt: skip
        for i, d in enumerate(closest, 1):
            facts[f"visit_{i}_wp{flown[i - 1][0].wp_number}_m"] = d

    fault_end = [r.t_s for r in rows if r.faulted]
    last_fault = max(fault_end) if fault_end else -math.inf

    def clean(r: Row) -> bool:
        return not r.faulted and not (0 <= r.t_s - last_fault <= env.recovery_s)

    worst_cross = 0.0
    worst_alt = 0.0
    for a, b in [*pairwise(wps), *jumps]:
        target = b.alt_m + (home_m if b.relative else 0.0)
        if jumps:  # the same waypoint is reached from more than one side
            on_leg = [
                r
                for before, v in pairwise(flown)
                if (before[0].wp_number, v[0].wp_number) == (a.number, b.number)
                for r in v
                if clean(r)
            ]
        else:
            on_leg = [r for r in flying if r.wp_number == b.number and clean(r)]
        judged = 0
        leg_cross = 0.0
        for r in on_leg:
            along, cross = along_cross(a, b, r.lat, r.lon)
            joining = b is wps[-1] and _distance(r, b) <= env.loiter_join_m
            if env.leg_from <= along <= env.leg_to and not joining:
                judged += 1
                leg_cross = max(leg_cross, abs(cross))
                worst_alt = max(worst_alt, abs(r.elevation_m - target))
        facts[f"leg_{a.number}_{b.number}_rows"] = float(judged)
        facts[f"leg_{a.number}_{b.number}_cross_m"] = leg_cross
        if math.hypot(*_local(a.lat, a.lon, b.lat, b.lon)) >= env.min_leg_m:
            worst_cross = max(worst_cross, leg_cross)
    add("max cross-track on legs (m)", worst_cross, f"<= {env.cross_track_m:.0f}",
        worst_cross <= env.cross_track_m)  # fmt: skip
    add("max altitude error on legs (m)", worst_alt, f"<= {env.alt_m:.0f}",
        worst_alt <= env.alt_m)  # fmt: skip
    for a, b, c in zip(wps, wps[1:], wps[2:], strict=False):
        turning = [r for r in flying if r.wp_number in range(b.number, c.number + 1)]
        length = math.hypot(*_local(a.lat, a.lon, b.lat, b.lon))
        past = max(
            ((along_cross(a, b, r.lat, r.lon)[0] - 1.0) * length for r in turning),
            default=math.inf,
        )
        facts[f"past_wp{b.number}_m"] = past
        facts[f"nearest_wp{b.number}_m"] = min((_distance(r, b) for r in turning), default=math.inf)
        if b.camera_next:
            add(f"overshoot past waypoint {b.number} (m)", past,
                f"<= {env.overshoot_m:.0f}", past <= env.overshoot_m)  # fmt: skip
    bank = max((abs(r.roll_deg) for r in flying), default=0.0)
    add("max bank in the mission (deg)", bank, f"<= {env.bank_deg:.0f}", bank <= env.bank_deg)
    low = min((r.agl_m for r in flying), default=0.0)
    add("min AGL in the mission (m)", low, f">= {env.floor_agl_m:.0f}", low >= env.floor_agl_m)
    return checks, facts


def load_run(run: Path) -> tuple[list[Row], list[Wp], dict[str, float]]:
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    metrics: dict[str, float] = dict(summary.get("metrics", {}))
    records = (summary.get("mission") or {}).get("waypoints", [])
    before_camera = {int(w["number"]) - 1 for w in records if w.get("action") in CAMERA_ACTIONS}
    jump_after = {
        int(w["number"]) - 1: (int(w["p1"]), int(w["p2"]))
        for w in records
        if w.get("action") == ACTIONS["JUMP"]
    }
    wps = [
        Wp(
            int(w["number"]),
            float(w["lat"]),
            float(w["lon"]),
            float(w["alt_m"]),
            bool(w["relative"]),
            int(w["number"]) in before_camera,
            jump_after.get(int(w["number"])),
        )
        for w in records
        if w.get("geo", True)
    ]
    rows: list[Row] = []
    with (run / "frames.csv").open(newline="") as fh:
        for row in csv.DictReader(fh):
            try:
                rows.append(
                    Row(
                        t_s=int(row["t_sched_ns"]) / 1e9,
                        phase=row.get("phase", ""),
                        stage=row.get("program_stage", ""),
                        lat=float(row["lat_deg"]),
                        lon=float(row["lon_deg"]),
                        elevation_m=float(row["elevation_m"]),
                        agl_m=float(row["agl_m"]),
                        roll_deg=float(row["roll_deg"]),
                        wp_number=int(row.get("nav_wp_number") or -1),
                        faulted=bool(row.get("faults", "")),
                    )
                )
            except (KeyError, ValueError):
                continue
    return rows, wps, metrics


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def grade_run(run: Path) -> Grade | None:
    """Grade ``run``, write ``mission-grade.json``; None if it flew no mission."""
    rows, wps, metrics = load_run(run)
    if not wps or not any(r.stage == "mission" for r in rows):
        return None
    checks, facts = grade(rows, wps, metrics)
    result = Grade(all(c.passed for c in checks), checks, facts)
    out = {
        "verdict": "PASS" if result.passed else "FAIL",
        "checks": [asdict(c) for c in checks],
        "facts": facts,
        "envelope": asdict(Envelope()),
    }
    (run / "mission-grade.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade a waypoint mission run (TC-001, TC-005).")
    parser.add_argument("run", type=Path, help="run directory, e.g. runs/takeoff-20261218-100000")
    args = parser.parse_args(argv)
    out = grade_run(args.run)
    if out is None:
        print(f"No mission in {args.run} (run with --program mission).", file=sys.stderr)
        return 1
    for c in out.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.name}: {c.value:.2f} ({c.limit})")
    for k, v in out.facts.items():
        print(f"  {k}: {v:.2f}")
    print(f"Mission: {'PASS' if out.passed else 'FAIL'}")
    return 0 if out.passed else 2


if __name__ == "__main__":
    sys.exit(main())
