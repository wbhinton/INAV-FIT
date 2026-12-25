"""Grade a flight home without GPS, on INAV's position estimate (TC-205, TC-206).

``harness.fault_grade`` judges a GPS loss by what INAV does once GPS is back.
This grader judges where the aircraft really is while GPS is still out, from
truth, for a loss long enough to fly home in (``gps-fix-estimation``, D-041):

| Check | Pass |
| --- | --- |
| fault on | every frame of the loss was sent with the fault on |
| RTH | FC in NAV RTH within ``rth_s`` of the loss |
| reached the hold | INAV circles above home (its own belief) before GPS returns |
| true distance | within ``home_radius_m`` of the safehome, from the start of the hold on |
| altitude | within ``alt_m`` of the altitude at the loss |
| bank | under ``bank_deg`` up to the hold above home (or ``after_s`` past the loss) |
| floor | at least ``floor_agl_m`` above ground |

All of these stop where INAV starts its landing pattern, which has to bank and
descend. The distance and altitude checks also stop when GPS returns. The bank check
ends where the hold starts, as in TC-101 (D-042): INAV banks past 45 deg in that
loiter with GPS too. The bank in the hold is recorded as a fact.

A loss that never ends (``gps-loss@40+end``, TC-206) is judged on the landing too:

| Check | Pass |
| --- | --- |
| touchdown | on the paved runway: between its ends and its edges (D-046) |
| sink | under ``sink_ms`` at touchdown |
| disarmed | by INAV once the aircraft has stopped, not earlier and not by the time limit |

The wind is not judged here: a run flown with ``--wind`` is INVALID at T0 if the
wind is wrong (``harness.runway``). The numbers are guesses (``docs/requirements.md``).

Pure functions plus a small CLI: ``pixi run grade-estimate runs/takeoff-...``.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from bridge.faults import FaultSpec
from harness.fault_grade import Row, _returning, load_run
from harness.landing_grade import GE99, Check, along_across
from harness.runway import HOVER_ABOVE_HOME, LAND_IN_PROGRESS, LAND_SETTLE, distance_m

__all__ = ["Envelope", "Grade", "grade", "grade_run", "main"]

LOSS_KINDS = ("gps-loss", "gps-timeout")
HOLD = (LAND_SETTLE, HOVER_ABOVE_HOME)


@dataclass(frozen=True, slots=True)
class Envelope:
    rth_s: float = 15.0
    home_radius_m: float = 300.0  # TC-201's 200 m plus 100 m of drift
    alt_m: float = 20.0
    bank_deg: float = 45.0
    after_s: float = 30.0
    floor_agl_m: float = 30.0
    sink_ms: float = 3.0
    edge_s: float = 0.2  # row times and the fault clock differ by a few frames


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def grade(
    rows: Sequence[Row],
    loss: FaultSpec,
    metrics: Mapping[str, float],
    env: Envelope | None = None,
    home: tuple[float, float] = GE99.aim,  # safehome 0 (autoland-ge99.txt)
) -> tuple[list[Check], dict[str, float]]:
    """``rows`` are the test and landing rows; ``metrics`` the run sequence's."""
    env = env or Envelope()
    checks: list[Check] = []
    facts = {k: metrics[k] for k in ("wind_ms", "wind_from_deg") if k in metrics}
    start, stop = loss.start_s, loss.start_s + loss.duration_s
    endless = math.isinf(stop)

    def add(name: str, value: float, limit: str, passed: bool) -> None:
        checks.append(Check(name, value, limit, passed))

    def away(r: Row) -> float:
        return distance_m(r.lat, r.lon, *home)

    end_t = rows[-1].t_s if rows else 0.0
    needed = start if endless else stop
    if end_t < needed:
        add("run reached the end of the loss (s)", end_t, f">= {needed:.0f}", False)
        return checks, facts

    # An endless loss lasts to touchdown: after INAV's disarm the run is over.
    down = next((r.t_s for r in rows if r.landing and r.agl_m < 0.5), end_t)
    lost_until = min(stop, down)
    landing = next((r.t_s for r in rows if r.t_s >= start and r.nav_state == LAND_IN_PROGRESS),
                   math.inf)  # fmt: skip
    clean = sum(loss.kind not in r.faults for r in rows
                if start + env.edge_s <= r.t_s <= lost_until - env.edge_s)  # fmt: skip
    add("frames of the loss sent without the fault", float(clean), "== 0", clean == 0)

    rth = next((r.t_s - start for r in rows if r.t_s >= start and _returning(r)), math.inf)
    add("NAV RTH after the loss (s)", rth, f"<= {env.rth_s:.0f}", rth <= env.rth_s)

    out = [r for r in rows if start <= r.t_s <= lost_until and r.t_s < landing]
    hold = next((r.t_s for r in out if r.nav_state in HOLD), math.inf)
    add("hold above home reached without GPS (s after the loss)", hold - start,
        "before GPS returns" if not endless else "reached", math.isfinite(hold))  # fmt: skip
    held = [r for r in out if r.t_s >= hold]
    far = max((away(r) for r in held), default=math.inf)
    add("max true distance from the safehome in the hold (m)", far,
        f"<= {env.home_radius_m:.0f}", far <= env.home_radius_m)  # fmt: skip

    ref = out[0].elevation_m if out else 0.0
    drift = max((abs(r.elevation_m - ref) for r in out), default=math.inf)
    add("altitude change without GPS (m)", drift, f"<= {env.alt_m:.0f}", drift <= env.alt_m)
    flown = [r for r in rows if start <= r.t_s < landing]
    banked = [r for r in flown if r.t_s <= stop + env.after_s and r.t_s <= down]
    bank = max((abs(r.roll_deg) for r in banked if r.t_s < hold), default=math.inf)
    add("max bank, loss to the hold (deg)", bank, f"<= {env.bank_deg:.0f}", bank <= env.bank_deg)
    low = min((r.agl_m for r in flown), default=0.0)
    add("min AGL before the landing pattern (m)", low, f">= {env.floor_agl_m:.0f}",
        low >= env.floor_agl_m)  # fmt: skip

    if out:
        facts["true distance at the loss (m)"] = away(out[0])
        facts["true distance, farthest without GPS (m)"] = max(away(r) for r in out)
    if held:
        facts["true distance when the hold starts (m)"] = away(held[0])
        facts["true distance at the end of the hold or loss (m)"] = away(held[-1])
        facts["max bank in the hold (deg)"] = max(abs(r.roll_deg) for r in banked if r.t_s >= hold)
    facts["flown without GPS (s)"] = lost_until - start
    if endless:
        touched = "touchdown_lat" in metrics
        along = across = math.inf
        if touched:
            spot = (metrics["touchdown_lat"], metrics["touchdown_lon"])
            facts["touchdown from the safehome (m)"] = distance_m(*spot, *home)
            along, across = along_across(GE99, *spot)
            facts["touchdown right of the centreline (m)"] = across
            facts["touchdown heading (deg)"] = metrics["touchdown_heading_deg"]
        add("touchdown past the 05 threshold (m)", along, f"0 to {GE99.length_m:.0f}",
            0.0 <= along <= GE99.length_m)  # fmt: skip
        half = GE99.width_m / 2
        add("touchdown off the centreline (m)", abs(across), f"<= {half:.1f}", abs(across) <= half)
        sink = -metrics["touchdown_vs_ms"] if touched else math.inf
        add("sink at touchdown (m/s)", sink, f"< {env.sink_ms:.1f}", sink < env.sink_ms)
        by_fc = metrics.get("disarmed_by_fc", 0.0)
        add("disarmed by INAV", by_fc, "== 1", by_fc == 1.0)
        if by_fc == 1.0:  # the sequence notes the stop, or a disarm at walking pace, as stop_lat
            stopped = float("stop_lat" in metrics)
            add("stopped before the disarm", stopped, "== 1", stopped == 1.0)
    return checks, facts


def grade_run(run: Path) -> Grade | None:
    """Grade ``run``, write ``estimate-grade.json``; None unless it has one GPS loss."""
    rows, faults, _ = load_run(run)
    losses = [f for f in faults if f.kind in LOSS_KINDS]
    if len(losses) != 1 or not rows:
        return None
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    checks, facts = grade(rows, losses[0], summary.get("metrics", {}))
    result = Grade(all(c.passed for c in checks), checks, facts)
    out = {
        "verdict": "PASS" if result.passed else "FAIL",
        "checks": [asdict(c) for c in checks],
        "facts": facts,
        "envelope": asdict(Envelope()),
    }
    (run / "estimate-grade.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade a return without GPS (TC-205, TC-206).")
    parser.add_argument("run", type=Path, help="run directory, e.g. runs/takeoff-20261218-100000")
    args = parser.parse_args(argv)
    out = grade_run(args.run)
    if out is None:
        print(f"No single gps-loss or gps-timeout fault in {args.run}.", file=sys.stderr)
        return 1
    for c in out.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.name}: {c.value:.2f} ({c.limit})")
    for k, v in out.facts.items():
        print(f"  {k}: {v:.2f}")
    print(f"Estimate: {'PASS' if out.passed else 'FAIL'}")
    return 0 if out.passed else 2


if __name__ == "__main__":
    sys.exit(main())
