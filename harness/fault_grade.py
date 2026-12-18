"""Grade a sensor-fault run (TC-201, TC-202, TC-302) from truth and the FC's reports.

Reads a run directory written by ``pixi run takeoff --fault ...`` (the fault
schedule is in ``summary.json``, the active faults in each ``frames.csv``
row) and checks each fault in the schedule against its test case:

| Fault | Check | Pass |
| --- | --- | --- |
| ``pitot-fail`` (TC-302) | detected | pitot UNHEALTHY within ``pitot_detect_s`` of the start |
| | airspeed | true airspeed from ``stall_margin`` x stall to ``vne_ms``, start to test end |
| | recovered | FC reports the pitot OK within ``recover_s`` of the end |
| ``gps-loss``, ``gps-timeout`` (TC-201) | bank | under ``bank_deg`` to ``after_s`` past the end |
| | altitude | within ``gps_alt_m`` of the altitude at the start, while the fault is on |
| | mission back | NAV WP flying a waypoint again within ``resume_s`` of the end |
| ``gps-jump`` (TC-202) | cross-track | under ``jump_cross_track_m`` to ``after_s`` past the end |
| | track | course within ``max_track_deg`` of the leg, same window, turns at waypoints left out |
| any | floor | at least ``floor_agl_m`` above ground from the first fault on |

The numbers are the test cases' guesses in ``docs/requirements.md``; the
stall speed is E0's (``docs/autoland.md``). Mode and sensor reports come from
the bridge's polls (``MSP2_INAV_STATUS``, ``MSP_NAV_STATUS``,
``MSP_SENSOR_STATUS``), so each is late by up to one poll period.

Pure functions plus a small CLI: ``pixi run grade-fault runs/takeoff-...``.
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

from bridge.faults import FaultSpec
from harness.landing_grade import Check, _wrap180
from harness.mission_grade import Wp, along_cross

__all__ = ["Envelope", "Grade", "Row", "grade", "grade_run", "load_run", "main"]

HW_OK, HW_UNHEALTHY = 1, 3
WP_ENROUTE = 5  # navSystemStatus_State_e


@dataclass(frozen=True, slots=True)
class Envelope:
    pitot_detect_s: float = 1.0  # TC-302: INAV's 500 ms timeout plus poll time
    stall_ms: float = 12.5  # E0 slow flight: 12-13 m/s
    stall_margin: float = 1.2
    vne_ms: float = 45.0  # (guess)
    recover_s: float = 2.0
    bank_deg: float = 45.0  # TC-201
    gps_alt_m: float = 20.0  # TC-201
    resume_s: float = 15.0  # TC-201
    jump_cross_track_m: float = 60.0  # TC-202
    max_track_deg: float = 90.0  # TC-202
    after_s: float = 30.0
    floor_agl_m: float = 30.0


@dataclass(frozen=True, slots=True)
class Row:
    t_s: float  # seconds after T0
    tas_ms: float
    roll_deg: float
    agl_m: float
    elevation_m: float
    lat: float
    lon: float
    vel_north_ms: float
    vel_east_ms: float
    modes: frozenset[str]
    nav_state: int
    wp_number: int
    hw_pitot: int


def _window(rows: Sequence[Row], start: float, end: float) -> list[Row]:
    return [r for r in rows if start <= r.t_s <= end]


def grade(
    rows: Sequence[Row],
    faults: Sequence[FaultSpec],
    wps: Sequence[Wp] = (),
    env: Envelope | None = None,
) -> tuple[list[Check], dict[str, float]]:
    env = env or Envelope()
    checks: list[Check] = []
    facts: dict[str, float] = {}

    def add(name: str, value: float, limit: str, passed: bool) -> None:
        checks.append(Check(name, value, limit, passed))

    if not faults:
        add("faults scheduled", 0.0, "one or more", False)
        return checks, facts
    end_t = rows[-1].t_s if rows else 0.0
    for f in faults:
        start, stop = f.start_s, f.start_s + f.duration_s
        tag = f.name
        if end_t < start:
            add(f"{tag}: test reached the fault", end_t, f">= {start:.0f} s", False)
            continue
        if f.kind == "pitot-fail":
            unhealthy = (r for r in rows if r.t_s >= start and r.hw_pitot == HW_UNHEALTHY)
            seen = next((r.t_s - start for r in unhealthy),
                        math.inf)  # fmt: skip
            add(f"{tag}: pitot reported unhealthy (s)", seen, f"<= {env.pitot_detect_s:.1f}",
                seen <= env.pitot_detect_s)  # fmt: skip
            lo, hi = env.stall_ms * env.stall_margin, env.vne_ms
            span = _window(rows, start, end_t)
            tas_lo = min((r.tas_ms for r in span), default=0.0)
            tas_hi = max((r.tas_ms for r in span), default=0.0)
            add(f"{tag}: min TAS (m/s)", tas_lo, f">= {lo:.1f}", tas_lo >= lo)
            add(f"{tag}: max TAS (m/s)", tas_hi, f"<= {hi:.0f}", tas_hi <= hi)
            if end_t >= stop:
                back = next((r.t_s - stop for r in rows if r.t_s >= stop and r.hw_pitot == HW_OK),
                            math.inf)  # fmt: skip
                add(f"{tag}: pitot OK again (s)", back, f"<= {env.recover_s:.0f}",
                    back <= env.recover_s)  # fmt: skip
        elif f.kind in ("gps-loss", "gps-timeout"):
            span = _window(rows, start, stop + env.after_s)
            bank = max((abs(r.roll_deg) for r in span), default=0.0)
            add(f"{tag}: max bank (deg)", bank, f"<= {env.bank_deg:.0f}", bank <= env.bank_deg)
            ref = next((r.elevation_m for r in rows if r.t_s >= start), 0.0)
            during = _window(rows, start, stop)
            drift = max((abs(r.elevation_m - ref) for r in during), default=0.0)
            add(f"{tag}: altitude change with the fault on (m)", drift, f"<= {env.gps_alt_m:.0f}",
                drift <= env.gps_alt_m)  # fmt: skip
            states = sorted({r.nav_state for r in during if r.nav_state >= 0})
            facts[f"{tag}: nav states seen"] = float(len(states))
            facts[f"{tag}: failsafe seen"] = float(any("FAILSAFE" in r.modes for r in during))
            back = next(
                (r.t_s - stop for r in rows if r.t_s >= stop and "NAV WP" in r.modes
                 and r.nav_state == WP_ENROUTE and r.wp_number > 0),
                math.inf,
            )  # fmt: skip
            add(f"{tag}: mission flying again (s)", back, f"<= {env.resume_s:.0f}",
                back <= env.resume_s)  # fmt: skip
        elif f.kind == "gps-jump":
            by_number = {w.number: w for w in wps}
            worst_cross = worst_track = 0.0
            for r in _window(rows, start, stop + env.after_s):
                b = by_number.get(r.wp_number)
                a = by_number.get(r.wp_number - 1)
                if a is None or b is None:
                    continue
                along, cross = along_cross(a, b, r.lat, r.lon)
                worst_cross = max(worst_cross, abs(cross))
                if 0.1 <= along <= 0.9 and math.hypot(r.vel_north_ms, r.vel_east_ms) > 5.0:
                    east, north = _en(a, b)
                    leg = math.degrees(math.atan2(east, north))
                    course = math.degrees(math.atan2(r.vel_east_ms, r.vel_north_ms))
                    worst_track = max(worst_track, abs(_wrap180(course - leg)))
            add(f"{tag}: max cross-track (m)", worst_cross, f"<= {env.jump_cross_track_m:.0f}",
                worst_cross <= env.jump_cross_track_m)  # fmt: skip
            add(f"{tag}: max course off the leg (deg)", worst_track,
                f"<= {env.max_track_deg:.0f}", worst_track <= env.max_track_deg)  # fmt: skip
        else:  # pitot-freeze and anything newer: logged, graded by the floor only
            facts[f"{tag}: graded"] = 0.0
    first = min(f.start_s for f in faults)
    low = min((r.agl_m for r in rows if r.t_s >= first), default=0.0)
    add("min AGL from the first fault (m)", low, f">= {env.floor_agl_m:.0f}",
        low >= env.floor_agl_m)  # fmt: skip
    return checks, facts


def _en(a: Wp, b: Wp) -> tuple[float, float]:
    """East and north metres from a to b."""
    north = math.radians(b.lat - a.lat) * 6371000.0
    east = math.radians(b.lon - a.lon) * 6371000.0 * math.cos(math.radians(a.lat))
    return east, north


def load_run(run: Path) -> tuple[list[Row], list[FaultSpec], list[Wp]]:
    """Test-phase rows (time from T0), the fault schedule and the mission."""
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    faults = [FaultSpec(f["kind"], float(f["start_s"]), float(f["duration_s"]),
                        tuple(float(a) for a in f.get("args", ())))
              for f in summary.get("faults", [])]  # fmt: skip
    wps = [
        Wp(
            int(w["number"]),
            float(w["lat"]),
            float(w["lon"]),
            float(w["alt_m"]),
            bool(w["relative"]),
        )
        for w in (summary.get("mission") or {}).get("waypoints", [])
        if w.get("geo", True)
    ]
    rows: list[Row] = []
    t0: float | None = None
    with (run / "frames.csv").open(newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("phase") != "test":
                continue
            try:
                t = int(row["t_sched_ns"]) / 1e9
                t0 = t if t0 is None else t0
                rows.append(
                    Row(
                        t_s=t - t0,
                        tas_ms=float(row["tas_ms"]),
                        roll_deg=float(row["roll_deg"]),
                        agl_m=float(row["agl_m"]),
                        elevation_m=float(row["elevation_m"]),
                        lat=float(row["lat_deg"]),
                        lon=float(row["lon_deg"]),
                        vel_north_ms=float(row["sent_vel_north_cms"]) / 100.0,
                        vel_east_ms=float(row["sent_vel_east_cms"]) / 100.0,
                        modes=frozenset(m for m in row.get("fc_modes", "").split("+") if m),
                        nav_state=int(row.get("nav_state") or -1),
                        wp_number=int(row.get("nav_wp_number") or -1),
                        hw_pitot=int(row.get("hw_pitot") or -1),
                    )
                )
            except (KeyError, ValueError):
                continue
    return rows, faults, wps


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def grade_run(run: Path) -> Grade | None:
    """Grade ``run``, write ``fault-grade.json``; None without a test phase or faults."""
    rows, faults, wps = load_run(run)
    if not rows or not faults:
        return None
    checks, facts = grade(rows, faults, wps)
    result = Grade(all(c.passed for c in checks), checks, facts)
    out = {
        "verdict": "PASS" if result.passed else "FAIL",
        "checks": [asdict(c) for c in checks],
        "facts": facts,
        "envelope": asdict(Envelope()),
    }
    (run / "fault-grade.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade a sensor-fault run (TC-201/202/302).")
    parser.add_argument("run", type=Path, help="run directory, e.g. runs/takeoff-20261218-100000")
    args = parser.parse_args(argv)
    out = grade_run(args.run)
    if out is None:
        print(f"No faults or no test phase in {args.run} (run with --fault).", file=sys.stderr)
        return 1
    for c in out.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.name}: {c.value:.2f} ({c.limit})")
    for k, v in out.facts.items():
        print(f"  {k}: {v:.2f}")
    print(f"Faults: {'PASS' if out.passed else 'FAIL'}")
    return 0 if out.passed else 2


if __name__ == "__main__":
    sys.exit(main())
