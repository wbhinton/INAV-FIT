"""PR-007: INAV's fixed-wing landing detector replayed over logged flights.

    pixi run python docs/problem-reports/repro/pr007_replay.py [runs]

Needs our run logs (runs/takeoff-*/frames.csv, not in git). It compares two rules
on every flight, whatever its GPS state, from 10 m above the ground on:

  attitude  no speed at all: level, steady attitude for 6 s
  patch     the rule of pr007-fix.patch: also airspeed under half the reference
            and steady to 1 m/s

Simplified: vertical speed is X-Plane's, not INAV's estimate; the airspeed is the
one sent to the FC; the patch's motor-off condition is left out, which can only
add triggers.
"""

from __future__ import annotations

import csv
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HOLD_S = 6.0  # 5 s plus nav_auto_disarm_delay
LOW_CMS = 750.0  # half of fw_reference_airspeed, 1500 by default
STEADY_CMS = 100.0

# time, lat, lon, elevation, AGL, roll and pitch (0.1 deg), mean rate (deg/s), airspeed, armed
Row = tuple[float, float, float, float, float, float, float, float, float, bool]


def load(path: Path) -> list[Row]:
    rows: list[Row] = []
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            if not r["lat_deg"]:
                continue
            rate = sum(abs(float(r[f"sent_gyro_{a}"] or 0)) for a in "xyz") / 16 / 3
            rows.append(
                (
                    int(r["t_sched_ns"]) / 1e9,
                    float(r["lat_deg"]),
                    float(r["lon_deg"]),
                    float(r["elevation_m"]),
                    float(r["agl_m"]),
                    float(r["fc_roll_ddeg"] or 0),
                    float(r["fc_pitch_ddeg"] or 0),
                    rate,
                    float(r["sent_airspeed_cms"] or 0),
                    r["fc_armed"] == "1",
                )
            )
    return rows


def speeds(rows: list[Row], i: int, half: int) -> tuple[float, float]:
    """True horizontal and vertical speed in m/s over 2 * half frames."""
    a, b = rows[max(0, i - half)], rows[min(len(rows) - 1, i + half)]
    dt = b[0] - a[0]
    if dt <= 0:
        return 0.0, 0.0
    north = (b[1] - a[1]) * 111320
    east = (b[2] - a[2]) * 111320 * math.cos(math.radians(a[1]))
    return math.hypot(north, east) / dt, (b[3] - a[3]) / dt


def first_trigger(rows: list[Row], start: int, use_airspeed: bool) -> int | None:
    datum: Row | None = None
    rate = 0.0
    for i in range(start, len(rows)):
        r = rows[i]
        rate += 0.1 * (r[7] - rate)
        low = not use_airspeed or r[8] < LOW_CMS
        if not (r[9] and rate < 2 and low and abs(speeds(rows, i, 10)[1]) < 0.5):
            datum = None if not r[9] else datum  # INAV keeps its datum over a gap
            continue
        if datum is None:
            datum = r
        elif (
            abs(r[5] - datum[5]) < 5
            and abs(r[6] - datum[6]) < 5
            and (not use_airspeed or abs(r[8] - datum[8]) < STEADY_CMS)
        ):
            if r[0] - datum[0] > HOLD_S:
                return i
        else:
            datum = None
    return None


def check(path: Path) -> tuple[str, bool, list[tuple[str, float, float] | None]] | None:
    """Name, whether it flew home without GPS, and each rule's first trigger."""
    try:
        rows = load(path)
    except KeyError:  # a log from before the columns existed
        return None
    start = next((i for i, r in enumerate(rows) if r[4] > 10), None)
    if start is None:
        return None
    top = max(range(len(rows)), key=lambda i: rows[i][4])
    down = next((i for i in range(top, len(rows)) if rows[i][4] < 0.3), None)
    stop = None
    if down is not None:
        stop = next((i for i in range(down, len(rows)) if speeds(rows, i, 25)[0] < 0.3), None)
    found: list[tuple[str, float, float] | None] = []
    for use_airspeed in (False, True):
        i = first_trigger(rows, start, use_airspeed)
        if i is None:
            found.append(None)
            continue
        where = "air" if down is None or i < down else "ground"
        zero = rows[stop if stop is not None else down if down is not None else 0][0]
        found.append((where, rows[i][0] - zero, speeds(rows, i, 25)[0]))
    return path.parent.name, (path.parent / "estimate-grade.json").exists(), found


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "runs")
    with ProcessPoolExecutor(8) as pool:
        flights = [r for r in pool.map(check, sorted(root.glob("takeoff-*/frames.csv"))) if r]
    print(f"{len(flights)} flights")
    for k, rule in enumerate(("attitude", "patch")):
        hits = [f[2][k] for f in flights if f[2][k]]
        air = sum(h[0] == "air" for h in hits if h)
        moving = sum(h[2] > 0.5 for h in hits if h)
        print(
            f"{rule:9} triggers {len(hits):3}, in the air {air:3}, moving over 0.5 m/s {moving:3}"
        )
    print("\nFlights home without GPS, patch rule (the log ends at INAV's own disarm):")
    for name, home, found in flights:
        if home and found[1]:
            print(f"  {name}  {found[1][0]}, {found[1][1]:.1f} s after the stop")
    return 0


if __name__ == "__main__":
    sys.exit(main())
