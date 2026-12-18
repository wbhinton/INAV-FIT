"""Grade an arming or flight-mode run (TC-107, TC-108) from its step results.

``harness.mode_tests`` judges each step while the run flies (the FC's own
reports: armed, arming blockers, active modes) and the run stores the
results in ``summary.json`` under ``mode_results``. This grader turns them
into checks: every judged step must pass, and steps marked "recorded" are
listed as facts only, because INAV's behaviour there is not known yet (mode
priority with MANUAL, in-flight rearm on a fixed wing).

``pixi run grade-modes runs/takeoff-...``
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from harness.landing_grade import Check

__all__ = ["Grade", "grade", "grade_run", "main"]


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def grade(results: Sequence[dict[str, Any]], expected_steps: int) -> Grade:
    checks: list[Check] = []
    facts: dict[str, float] = {}
    for r in results:
        name = f"{r['catalog']} {r['name']} (s)"
        if r.get("judged", True):
            checks.append(Check(name, float(r["seconds"]), "expected state", bool(r["passed"])))
        else:
            facts[f"recorded: {name}"] = float(r["seconds"]) if r["passed"] else -1.0
    ran = len(results)
    checks.append(Check("steps run", float(ran), f"== {expected_steps}", ran == expected_steps))
    return Grade(all(c.passed for c in checks), checks, facts)


def grade_run(run: Path) -> Grade | None:
    """Grade ``run``, write ``mode-grade.json``; None if it ran no steps."""
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    results = summary.get("mode_results") or []
    if not results:
        return None
    out = grade(results, int(summary.get("mode_steps", len(results))))
    (run / "mode-grade.json").write_text(
        json.dumps(
            {
                "verdict": "PASS" if out.passed else "FAIL",
                "checks": [asdict(c) for c in out.checks],
                "facts": out.facts,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade an arming or mode run (TC-107, TC-108).")
    parser.add_argument("run", type=Path, help="run directory, e.g. runs/takeoff-20261218-100000")
    args = parser.parse_args(argv)
    out = grade_run(args.run)
    if out is None:
        print(f"No mode steps in {args.run} (--ground-checks or --program modes).",
              file=sys.stderr)  # fmt: skip
        return 1
    for c in out.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.name}: {c.value:.2f} ({c.limit})")
    for k, v in out.facts.items():
        print(f"  ----  {k}: {v:.2f}")
    print("PASS" if out.passed else "FAIL")
    return 0 if out.passed else 2


if __name__ == "__main__":
    sys.exit(main())
