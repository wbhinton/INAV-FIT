"""Grade an RC outage run (TC-102 to TC-106) from truth and the FC's reported modes.

Reads a run directory written by ``pixi run takeoff --program outage`` and
checks what INAV 10 should do with that outage (``harness.rc_outage``):

| Case | Check | Pass |
| --- | --- | --- |
| outage <= ``no_failsafe_max_ms`` | no failsafe | FAILSAFE never reported |
| | mode kept | NAV CRUISE reported in every status from the first outage to the end |
| | bank | under ``steady_bank_deg`` from the first outage to the end |
| outage >= ``failsafe_min_ms`` | failsafe | within ``failsafe_limit_s`` of the first outage |
| | RTH | NAV RTH within the same time |
| | held | still in FAILSAFE after ``recover_wait_s`` with the link back and sticks centred |
| | clears | FAILSAFE off within ``clear_limit_s`` of the stick moving |
| | control back | NAV CRUISE again within ``cruise_back_s`` of the clear |
| | transient | bank under ``bank_deg`` and pitch within ``pitch_deg`` for ``transient_s`` after |
| any | altitude | at least ``floor_agl_m`` above ground from the first outage to the end |

A run with another link fault (``--link-fault``, D-029) states its own
expectation in ``expect_failsafe``; "either" grades only the altitude. A flight
channel held out of range gets ``invalid_channel_hold_s`` more to fail safe:
INAV first holds its last good value that long (``MAX_INVALID_RX_PULSE_TIME``).

Between the two thresholds INAV may go either way (its 100 ms grid and the
ELRS slot timing decide), so the run records what happened and grades only
the altitude. The thresholds come from INAV 10 source: failsafe once no valid
RC data has been processed for 200 ms + ``failsafe_delay`` x 100 ms (700 ms),
checked every 100 ms, while RC data goes stale 100 ms after the last frame.

Pure functions plus a small CLI: ``pixi run grade-outage runs/takeoff-...``.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from harness.landing_grade import Check
from harness.rc_faults import parse_channel_fault

__all__ = [
    "Envelope",
    "Grade",
    "Row",
    "envelope_for",
    "expectation",
    "grade",
    "grade_run",
    "load_rows",
    "main",
]


@dataclass(frozen=True, slots=True)
class Envelope:
    # failsafe_delay = 5: no failsafe below 700 ms of missing data. The FC's gap
    # is the outage plus up to one or two ELRS slots, so 600 ms leaves margin.
    no_failsafe_max_ms: float = 600.0
    failsafe_min_ms: float = 950.0
    failsafe_limit_s: float = 1.0  # failsafe_delay + 0.5 s, as TC-101
    invalid_channel_hold_s: float = 0.3  # rx.c MAX_INVALID_RX_PULSE_TIME
    clear_limit_s: float = 1.0
    cruise_back_s: float = 2.0
    transient_s: float = 5.0
    bank_deg: float = 45.0  # nav_fw_bank_angle 35 + margin
    pitch_deg: float = 20.0
    steady_bank_deg: float = 20.0
    floor_agl_m: float = 30.0


@dataclass(frozen=True, slots=True)
class Row:
    t_s: float
    stage: str
    modes: frozenset[str]
    roll_deg: float
    pitch_deg: float
    agl_m: float


def expectation(outage_ms: float, env: Envelope | None = None) -> str:
    """``"none"``, ``"failsafe"`` or ``"either"`` for one outage of this length."""
    env = env or Envelope()
    if outage_ms <= env.no_failsafe_max_ms:
        return "none"
    if outage_ms >= env.failsafe_min_ms:
        return "failsafe"
    return "either"


def envelope_for(fault: str) -> Envelope:
    """The envelope for a run with this ``--link-fault`` ("" = plain outage)."""
    env = Envelope()
    if fault.startswith("set:") and parse_channel_fault(fault).invalid_flight_channel:
        limit = env.failsafe_limit_s + env.invalid_channel_hold_s
        return replace(env, failsafe_limit_s=limit)
    return env


def grade(
    rows: Sequence[Row], metrics: dict[str, float], env: Envelope | None = None
) -> tuple[list[Check], dict[str, float]]:
    """The checks, and the facts they were made from."""
    env = env or Envelope()
    checks: list[Check] = []
    facts: dict[str, float] = {}

    def add(name: str, value: float, limit: str, passed: bool) -> None:
        checks.append(Check(name, value, limit, passed))

    start = next((i for i, r in enumerate(rows) if r.stage == "outages"), None)
    if start is None:
        add("outage sent", 0.0, "an outage", False)
        return checks, facts
    after = rows[start:]
    outage_ms = metrics.get("outage_ms", 0.0)
    expect = expectation(outage_ms, env)
    if "expect_failsafe" in metrics:  # set by the run (--expect, or a link fault)
        expect = {0.0: "none", 1.0: "failsafe"}.get(metrics["expect_failsafe"], "either")
    entries = metrics.get("failsafe_entries", 0.0)
    facts.update(outage_ms=outage_ms, failsafe_entries=entries)
    facts["expect_failsafe"] = {"none": 0.0, "failsafe": 1.0, "either": 0.5}[expect]

    if expect == "none":
        add("failsafe entries", entries, "0", entries == 0)
        dropped = [r for r in after if r.modes and "NAV CRUISE" not in r.modes]
        add("statuses without NAV CRUISE", float(len(dropped)), "0", not dropped)
        bank = max((abs(r.roll_deg) for r in after), default=0.0)
        add("max bank from the first outage (deg)", bank, f"<= {env.steady_bank_deg:.0f}",
            bank <= env.steady_bank_deg)  # fmt: skip
    elif expect == "failsafe":
        limit = env.failsafe_limit_s
        for key, label in (("failsafe_after_cut_s", "failsafe"), ("rth_after_cut_s", "NAV RTH")):
            t = metrics.get(key, math.inf)
            add(f"{label} after the first outage (s)", t, f"<= {limit:.1f}", t <= limit)
        held = metrics.get("failsafe_held_with_centred_sticks", 0.0)
        add("failsafe held with the link back and sticks centred", held, "yes", held == 1.0)
        clear = metrics.get("failsafe_cleared_after_nudge_s", math.inf)
        add("failsafe cleared after the stick moved (s)", clear, f"<= {env.clear_limit_s:.1f}",
            clear <= env.clear_limit_s)  # fmt: skip
        back = metrics.get("cruise_back_after_settle_s", math.inf)
        add("NAV CRUISE after the clear (s)", back, f"<= {env.cruise_back_s:.1f}",
            back <= env.cruise_back_s)  # fmt: skip
        settle = next((i for i, r in enumerate(after) if r.stage == "settle"), None)
        if settle is not None:
            t0 = after[settle].t_s
            window = [r for r in after[settle:] if r.t_s - t0 <= env.transient_s]
            bank = max((abs(r.roll_deg) for r in window), default=0.0)
            pitch = max((abs(r.pitch_deg) for r in window), default=0.0)
            add(f"max bank {env.transient_s:.0f} s after the clear (deg)", bank,
                f"<= {env.bank_deg:.0f}", bank <= env.bank_deg)  # fmt: skip
            add(f"max pitch {env.transient_s:.0f} s after the clear (deg)", pitch,
                f"<= {env.pitch_deg:.0f}", pitch <= env.pitch_deg)  # fmt: skip
        else:
            add("control back after the failsafe", 0.0, "a settle stage", False)
    else:
        facts["failsafe_seen"] = 1.0 if entries else 0.0
    low = min((r.agl_m for r in after), default=0.0)
    add("min AGL from the first outage (m)", low, f">= {env.floor_agl_m:.0f}",
        low >= env.floor_agl_m)  # fmt: skip
    return checks, facts


def load_rows(run: Path) -> tuple[list[Row], dict[str, float]]:
    """Every frame of the test phase, and the run's metrics."""
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    metrics: dict[str, float] = dict(summary.get("metrics", {}))
    rows: list[Row] = []
    with (run / "frames.csv").open(newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("phase") != "test":
                continue
            try:
                rows.append(
                    Row(
                        t_s=int(row["t_sched_ns"]) / 1e9,
                        stage=row.get("program_stage", ""),
                        modes=frozenset(m for m in row.get("fc_modes", "").split("+") if m),
                        roll_deg=float(row["roll_deg"]),
                        pitch_deg=float(row["pitch_deg"]),
                        agl_m=float(row["agl_m"]),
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
    """Grade ``run``, write ``outage-grade.json``; None if it has no test phase."""
    rows, metrics = load_rows(run)
    if not rows:
        return None
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    env = envelope_for((summary.get("outage_config") or {}).get("fault") or "")
    checks, facts = grade(rows, metrics, env)
    result = Grade(all(c.passed for c in checks), checks, facts)
    out = {
        "verdict": "PASS" if result.passed else "FAIL",
        "checks": [asdict(c) for c in checks],
        "facts": facts,
        "envelope": asdict(env),
    }
    (run / "outage-grade.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade an RC outage run (TC-102 to TC-106).")
    parser.add_argument("run", type=Path, help="run directory, e.g. runs/takeoff-20261218-100000")
    args = parser.parse_args(argv)
    out = grade_run(args.run)
    if out is None:
        print(f"No test phase in {args.run} (run with --program outage).", file=sys.stderr)
        return 1
    for c in out.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.name}: {c.value:.2f} ({c.limit})")
    for k, v in out.facts.items():
        print(f"  {k}: {v:.2f}")
    print(f"Outage: {'PASS' if out.passed else 'FAIL'}")
    return 0 if out.passed else 2


if __name__ == "__main__":
    sys.exit(main())
