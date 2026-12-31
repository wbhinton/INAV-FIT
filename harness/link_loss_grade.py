"""Grade an RC link loss run (TC-101, F-RC-01) from truth and the FC's reported modes.

Reads a run directory written by ``pixi run takeoff --program link-loss --end
land`` and checks the part of the run between the cut and the start of INAV's
landing pattern (option (a), D-024):

| Check | Pass |
| --- | --- |
| failsafe | FC reports FAILSAFE within ``failsafe_delay`` x 0.1 s + 0.5 s of the cut |
| RTH | FC reports NAV RTH within the same time |
| turn starts | banked ``turn_bank_deg`` toward the target within ``turn_start_s`` of failsafe |
| heading home | course within ``home_heading_deg`` of the target in the time a turn at |
| | ``nav_bank_deg`` needs, plus ``turn_margin_s`` (D-024) |
| bank | under ``bank_deg`` from the cut to the hold above home or the landing |
| | pattern, whichever comes first (D-042) |
| altitude | at least ``floor_agl_m`` above ground from the cut to the landing pattern |
| landed | INAV landed and disarmed by itself (``disarmed_by_fc``) |

The landing pattern starts at the first ``nav_state`` 9 (LAND_IN_PROGRESS)
after the cut: INAV reports its wind loiter and pattern that way. The landing
itself is graded by ``harness.landing_grade`` (TC-003). A failsafe RTH that
holds above home first (``nav_rth_fs_landing_delay``, D-041) reports nav state
11 (LAND_SETTLE) or 13 (HOVER_ABOVE_HOME): the bank check ends there, because
INAV banks past 45 deg entering that loiter (45.6 to 46.2 deg, suite
``g1-20261221-162032``), and its bank is recorded as a fact. Mode times are as
seen by the bridge's status polls, so each is late by up to ``MODE_POLL_S``
(0.1 s in runs that record ``mode_poll_s``, 0.2 s in older ones), reported as
``mode_poll_s``.

Pure functions plus a small CLI: ``pixi run grade-link-loss runs/takeoff-...``.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from harness.landing_grade import GE99, Check, _bearing, _wrap180
from harness.runway import HOVER_ABOVE_HOME, LAND_SETTLE, distance_m

__all__ = ["MODE_POLL_S", "Envelope", "Grade", "Row", "grade", "grade_run", "load_rows", "main"]

LAND_IN_PROGRESS = 9  # INAV navSystemStatus_State_e
HOLD_STATES = (LAND_SETTLE, HOVER_ABOVE_HOME, LAND_IN_PROGRESS)  # the bank check ends here
MODE_POLL_S = 0.2  # runs that do not record mode_poll_s; newer link runs record 0.1


@dataclass(frozen=True, slots=True)
class Envelope:
    failsafe_delay_s: float = 0.5  # failsafe_delay = 5 (10-nav-default.txt), in 0.1 s
    failsafe_margin_s: float = 0.5
    home_heading_deg: float = 30.0
    home_radius_m: float = 100.0  # this close to the target counts as heading home
    # The turn home is timed against the turn INAV may fly, not a fixed time:
    # the first TC-101 flight (runs/takeoff-20261217-154401) needed a 140 deg
    # turn, 11.4 s at nav_fw_bank_angle = 35 deg and 32 m/s, and took 13.7 s.
    turn_start_s: float = 1.0  # D-065
    turn_bank_deg: float = 20.0
    nav_bank_deg: float = 35.0  # nav_fw_bank_angle (10-nav-default.txt)
    turn_margin_s: float = 5.0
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
    facts["mode_poll_s"] = metrics.get("mode_poll_s", MODE_POLL_S)
    for name, label in (("FAILSAFE", "failsafe"), ("NAV RTH", "NAV RTH")):
        t = first(name)
        add(f"{label} after cut (s)", math.inf if t is None else t, f"<= {limit_s:.1f}",
            t is not None and t <= limit_s)  # fmt: skip
    t_fs = first("FAILSAFE")

    land = next((i for i, r in enumerate(after) if r.nav_state == LAND_IN_PROGRESS), None)
    rth_part = after if land is None else after[:land]
    if land is not None:
        facts["landing_pattern_after_cut_s"] = after[land].t_s - t_cut

    if t_fs is not None:
        _turn_checks(after[next(i for i, r in enumerate(after) if r.t_s - t_cut >= t_fs):],
                     target, env, add, facts)  # fmt: skip
    else:
        add("turn toward home after failsafe (s)", math.inf, "a failsafe", False)
        add("heading home after failsafe (s)", math.inf, "a failsafe", False)

    hold = next((i for i, r in enumerate(after) if r.nav_state in HOLD_STATES), None)
    return_part = after if hold is None else after[:hold]
    if hold is not None and after[hold].nav_state != LAND_IN_PROGRESS:
        facts["hold_after_cut_s"] = after[hold].t_s - t_cut
        facts["max_bank_hold_to_landing_pattern_deg"] = max(
            (abs(r.roll_deg) for r in after[hold:land]), default=0.0
        )
    bank = max((abs(r.roll_deg) for r in return_part), default=0.0)
    add("max bank, cut to hold or landing pattern (deg)", bank, f"<= {env.bank_deg:.0f}",
        bank <= env.bank_deg)  # fmt: skip
    low = min((r.agl_m for r in rth_part), default=0.0)
    add("min AGL, cut to landing pattern (m)", low, f">= {env.floor_agl_m:.0f}",
        low >= env.floor_agl_m)  # fmt: skip
    by_fc = metrics.get("disarmed_by_fc", 0.0) == 1.0
    add("landed and disarmed by INAV", 1.0 if by_fc else 0.0, "yes", by_fc)
    return checks, facts


def _home_error(r: Row, target: tuple[float, float]) -> float:
    """Signed: positive when the target lies to the right of the course."""
    course = math.degrees(math.atan2(r.vel_east_ms, r.vel_north_ms)) % 360.0
    return _wrap180(_bearing((r.lat, r.lon), target) - course)


def _turn_checks(
    rows: Sequence[Row],
    target: tuple[float, float],
    env: Envelope,
    add: Callable[[str, float, str, bool], None],
    facts: dict[str, float],
) -> None:
    """Rows start at failsafe. The turn must start promptly and take no longer
    than a turn at INAV's bank limit would, plus a margin."""
    if not rows:
        return
    t0 = rows[0].t_s
    err0 = _home_error(rows[0], target)
    speed = max(math.hypot(rows[0].vel_north_ms, rows[0].vel_east_ms), 1.0)
    rate = math.degrees(9.81 * math.tan(math.radians(env.nav_bank_deg)) / speed)  # deg/s
    allowed = max(0.0, abs(err0) - env.home_heading_deg) / rate + env.turn_margin_s
    facts.update(home_error_at_failsafe_deg=err0, turn_rate_at_nav_bank_dps=rate)

    def heading_home(r: Row) -> bool:
        close = distance_m(r.lat, r.lon, *target) <= env.home_radius_m
        return close or abs(_home_error(r, target)) <= env.home_heading_deg

    start: float | None = None
    for r in rows:
        if r.t_s - t0 > env.turn_start_s:
            break
        err = _home_error(r, target)
        # Either way round is fine when the target is nearly behind.
        right_way = abs(err) > 150.0 or (r.roll_deg > 0) == (err > 0)
        if heading_home(r) or (right_way and abs(r.roll_deg) >= env.turn_bank_deg):
            start = r.t_s - t0
            break
    add("turn toward home after failsafe (s)", math.inf if start is None else start,
        f"<= {env.turn_start_s:.0f} (bank {env.turn_bank_deg:.0f} deg the right way)",
        start is not None)  # fmt: skip
    home = next((r.t_s - t0 for r in rows if heading_home(r)), None)
    add("heading home after failsafe (s)", math.inf if home is None else home,
        f"<= {allowed:.1f} ({abs(err0):.0f} deg turn at {env.nav_bank_deg:.0f} deg bank"
        f" + {env.turn_margin_s:.0f} s)",
        home is not None and home <= allowed)  # fmt: skip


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
