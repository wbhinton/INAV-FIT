"""Grade an RC link loss run (TC-101, F-RC-01) from truth and the FC's reported modes.

Reads a run directory written by ``pixi run takeoff --program link-loss --end
land`` and checks the part of the run between the cut and the start of INAV's
landing pattern (option (a), D-024):

| Check | Pass |
| --- | --- |
| failsafe | FC reports FAILSAFE within ``failsafe_delay`` x 0.1 s + 0.5 s of the cut |
| RTH | FC reports NAV RTH within the same time |
| heading home | course within ``home_heading_deg`` of the target, ``home_s`` after failsafe |
| bank | under ``bank_deg`` from the cut to the landing pattern |
| altitude | at least ``floor_agl_m`` above ground from the cut to the landing pattern |
| landed | INAV landed and disarmed by itself (``disarmed_by_fc``) |

The landing pattern starts at the first ``nav_state`` 9 (LAND_IN_PROGRESS)
after the cut: INAV reports its wind loiter and pattern that way. The landing
itself is graded by ``harness.landing_grade`` (TC-003). Mode times are as
seen by the bridge's status polls, so each is late by up to ``MODE_POLL_S``
(10 polls a second alternating two commands in link-loss runs), reported as
``mode_poll_s``.

Pure functions plus a small CLI: ``pixi run grade-link-loss runs/takeoff-...``.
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

from harness.landing_grade import GE99, Check, _bearing, _wrap180
from harness.runway import distance_m

__all__ = ["MODE_POLL_S", "Envelope", "Grade", "Row", "grade", "grade_run", "load_rows", "main"]

LAND_IN_PROGRESS = 9  # INAV navSystemStatus_State_e
MODE_POLL_S = 0.2  # MSP2_INAV_STATUS every other poll at fc_poll_hz = 10 (harness.takeoff)


@dataclass(frozen=True, slots=True)
class Envelope:
    failsafe_delay_s: float = 0.5  # failsafe_delay = 5 (10-nav-default.txt), in 0.1 s
    failsafe_margin_s: float = 0.5
    home_heading_deg: float = 30.0
    home_s: float = 10.0
    home_radius_m: float = 100.0  # this close to the target counts as heading home
    bank_deg: float = 45.0
    floor_agl_m: float = 30.0


@dataclass(frozen=True, slots=True)
class Row:
    t_s: float
    link: bool
    modes: frozenset[str]
    nav_state: int
    lat: float
    lon: float
    agl_m: float
    roll_deg: float
    vel_north_ms: float
    vel_east_ms: float


def grade(
    rows: Sequence[Row],
    metrics: dict[str, float],
    target: tuple[float, float] = GE99.aim,
    env: Envelope | None = None,
) -> tuple[list[Check], dict[str, float]]:
    """The checks, and the facts they were made from."""
    env = env or Envelope()
    checks: list[Check] = []
    facts: dict[str, float] = {}

    def add(name: str, value: float, limit: str, passed: bool) -> None:
        checks.append(Check(name, value, limit, passed))

    cut = next((i for i, r in enumerate(rows) if not r.link), None)
    if cut is None:
        add("link cut", 0.0, "a cut", False)
        return checks, facts
    t_cut = rows[cut].t_s
    after = rows[cut:]
    facts["cut_distance_to_target_m"] = distance_m(rows[cut].lat, rows[cut].lon, *target)

    def first(pred_name: str) -> float | None:
        return next((r.t_s - t_cut for r in after if pred_name in r.modes), None)

    limit_s = env.failsafe_delay_s + env.failsafe_margin_s
    facts["mode_poll_s"] = MODE_POLL_S
    for name, label in (("FAILSAFE", "failsafe"), ("NAV RTH", "NAV RTH")):
        t = first(name)
        add(f"{label} after cut (s)", math.inf if t is None else t, f"<= {limit_s:.1f}",
            t is not None and t <= limit_s)  # fmt: skip
    t_fs = first("FAILSAFE")

    land = next((i for i, r in enumerate(after) if r.nav_state == LAND_IN_PROGRESS), None)
    rth_part = after if land is None else after[:land]
    if land is not None:
        facts["landing_pattern_after_cut_s"] = after[land].t_s - t_cut

    home_t: float | None = None
    if t_fs is not None:
        for r in after:
            since = r.t_s - t_cut - t_fs
            if since < 0:
                continue
            if since > env.home_s:
                break
            close = distance_m(r.lat, r.lon, *target) <= env.home_radius_m
            speed = math.hypot(r.vel_north_ms, r.vel_east_ms)
            if close or (speed > 1.0 and _home_error(r, target) <= env.home_heading_deg):
                home_t = since
                break
    add("heading home after failsafe (s)", math.inf if home_t is None else home_t,
        f"<= {env.home_s:.0f} (course within {env.home_heading_deg:.0f} deg)",
        home_t is not None)  # fmt: skip

    bank = max((abs(r.roll_deg) for r in rth_part), default=0.0)
    add("max bank, cut to landing pattern (deg)", bank, f"<= {env.bank_deg:.0f}",
        bank <= env.bank_deg)  # fmt: skip
    low = min((r.agl_m for r in rth_part), default=0.0)
    add("min AGL, cut to landing pattern (m)", low, f">= {env.floor_agl_m:.0f}",
        low >= env.floor_agl_m)  # fmt: skip
    by_fc = metrics.get("disarmed_by_fc", 0.0) == 1.0
    add("landed and disarmed by INAV", 1.0 if by_fc else 0.0, "yes", by_fc)
    return checks, facts


def _home_error(r: Row, target: tuple[float, float]) -> float:
    course = math.degrees(math.atan2(r.vel_east_ms, r.vel_north_ms)) % 360.0
    return abs(_wrap180(course - _bearing((r.lat, r.lon), target)))


def load_rows(run: Path) -> tuple[list[Row], dict[str, float]]:
    """Every frame from the test phase on, and the run's metrics."""
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    metrics: dict[str, float] = dict(summary.get("metrics", {}))
    rows: list[Row] = []
    with (run / "frames.csv").open(newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("phase") not in ("test", "land", "end", "done"):
                continue
            try:
                rows.append(
                    Row(
                        t_s=int(row["t_sched_ns"]) / 1e9,
                        link=row.get("rc_link", "1") != "0",
                        modes=frozenset(m for m in row.get("fc_modes", "").split("+") if m),
                        nav_state=int(row["nav_state"] or -1),
                        lat=float(row["lat_deg"]),
                        lon=float(row["lon_deg"]),
                        agl_m=float(row["agl_m"]),
                        roll_deg=float(row["roll_deg"]),
                        vel_north_ms=float(row["sent_vel_north_cms"]) / 100.0,
                        vel_east_ms=float(row["sent_vel_east_cms"]) / 100.0,
                    )
                )
            except (KeyError, ValueError):
                continue
    return rows, metrics


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def grade_run(run: Path) -> Grade | None:
    """Grade ``run``, write ``link-loss-grade.json``; None if it has no test phase."""
    rows, metrics = load_rows(run)
    if not rows:
        return None
    checks, facts = grade(rows, metrics)
    result = Grade(all(c.passed for c in checks), checks, facts)
    out = {
        "verdict": "PASS" if result.passed else "FAIL",
        "checks": [asdict(c) for c in checks],
        "facts": facts,
        "envelope": asdict(Envelope()),
    }
    (run / "link-loss-grade.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade an RC link loss run (TC-101).")
    parser.add_argument("run", type=Path, help="run directory, e.g. runs/takeoff-20261217-160000")
    args = parser.parse_args(argv)
    out = grade_run(args.run)
    if out is None:
        print(f"No test phase in {args.run} (run with --program link-loss).", file=sys.stderr)
        return 1
    for c in out.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.name}: {c.value:.2f} ({c.limit})")
    for k, v in out.facts.items():
        print(f"  {k}: {v:.1f}")
    print(f"TC-101: {'PASS' if out.passed else 'FAIL'}")
    return 0 if out.passed else 2


if __name__ == "__main__":
    sys.exit(main())
