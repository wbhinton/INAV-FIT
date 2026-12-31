"""Run a suite of test runs unattended and summarise them (SYS-SCN-008, STK-001).

A suite file (TOML, ``suites/*.toml``) lists test entries; each runs
``harness.takeoff`` ``repeat`` times with its arguments, then grades the run
with the graders it names. One FC configuration for the whole suite: the
runner never writes to the FC (D-017); apply the configuration first.

```toml
[suite]
name = "first-hour"

[[run]]
test = "TC-003"
repeat = 5
args = ["--test-seconds", "15", "--end", "land"]
graders = ["landing"]
```

Each run is a separate process with a time limit, so one hung run cannot
stop the suite. Outcomes:

| Outcome | Meaning |
| --- | --- |
| PASS | the run sequence was COMPLETE and every grader passed |
| FAIL | COMPLETE, but a grader failed: a test result |
| INVALID | the aircraft never got established: the test never started |
| ERROR | the rig failed (exit 1, time limit, no run directory) |

After ``max_rig_errors`` ERRORs in a row the suite stops, since the rig needs
a person (PR-001: a hung FC needs a USB replug). Everything goes to
``runs/suite-<name>-<timestamp>/``: the suite file, one log per run,
``results.csv`` and ``summary.md``.

Run: ``pixi run suite suites/first-hour.toml --port COM11 --rx-port COM10``
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from harness import (
    autotune,
    ceiling,
    estimate_grade,
    fault_grade,
    geofence,
    landing_grade,
    link_loss_grade,
    mission_grade,
    mode_grade,
    outage_grade,
    rig_grade,
)
from harness.provenance import compare_diffs, harness_commit, last_applied_config
from harness.suite_text import ABOUT, FlightSafety, flight_detail, flight_safety

__all__ = ["Entry", "RunResult", "Suite", "load_suite", "main", "run_suite", "wait_for_fc",
           "write_reports"]  # fmt: skip


class _Grade(Protocol):
    @property
    def checks(self) -> Sequence[landing_grade.Check]: ...


GRADERS: dict[str, Callable[[Path], _Grade | None]] = {
    "landing": landing_grade.grade_run,
    "landed": landing_grade.grade_landed,
    "link-loss": link_loss_grade.grade_run,
    "outage": outage_grade.grade_run,
    "mission": mission_grade.grade_run,
    "fault": fault_grade.grade_run,
    "estimate": estimate_grade.grade_run,
    "modes": mode_grade.grade_run,
    "rig": rig_grade.grade_run,
    "autotune": autotune.grade_run,
    "geofence": geofence.grade_run,
    "ceiling": ceiling.grade_run,
}
LOGS_LINE = re.compile(r"^Logs: (.+)$", re.MULTILINE)
# harness.takeoff exit codes
EXIT_COMPLETE, EXIT_ERROR, EXIT_INVALID = 0, 1, 3
# In summary.md, all above this heading is for reading, the table below for looking up (STK-006).
EVERY_RUN = "## Every run"


@dataclass(frozen=True, slots=True)
class Entry:
    test: str
    repeat: int
    args: tuple[str, ...]
    graders: tuple[str, ...] = ()  # decide PASS or FAIL
    report: tuple[str, ...] = ()  # run and reported, not counted (TC-101's landing, D-024)


@dataclass(frozen=True, slots=True)
class Suite:
    name: str
    entries: tuple[Entry, ...]
    run_timeout_s: float = 900.0
    max_rig_errors: int = 2


@dataclass(slots=True)
class RunResult:
    test: str
    index: int  # 1-based within its entry
    outcome: str = "ERROR"
    exit_code: int | None = None
    seconds: float = 0.0
    run_dir: str = ""
    verdict: str = ""  # the run sequence's: COMPLETE or INVALID
    reason: str = ""
    failed_checks: list[str] = field(default_factory=list)
    noted_checks: list[str] = field(default_factory=list)  # failed in report-only graders
    metrics: dict[str, float] = field(default_factory=dict)
    detail: str = ""  # what this flight did beyond its test's description
    safety: FlightSafety | None = None  # None: never reached the test


def load_suite(path: Path) -> Suite:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    head = data.get("suite", {})
    # Shared by every run, before its own: a run can override them (the last one wins).
    shared = tuple(str(a) for a in head.get("args", ()))
    entries = []
    for i, raw in enumerate(data.get("run", [])):
        graders = tuple(raw.get("graders", ()))
        report = tuple(raw.get("report", ()))
        unknown = [g for g in graders + report if g not in GRADERS]
        if unknown or "test" not in raw:
            raise ValueError(f"run {i + 1}: needs 'test'; unknown graders {unknown}")
        entries.append(Entry(raw["test"], int(raw.get("repeat", 1)),
                             shared + tuple(str(a) for a in raw.get("args", ())), graders,
                             report))  # fmt: skip
    if not entries:
        raise ValueError(f"{path}: no [[run]] entries")
    return Suite(
        name=str(head.get("name", path.stem)),
        entries=tuple(entries),
        run_timeout_s=float(head.get("run_timeout_s", 900.0)),
        max_rig_errors=int(head.get("max_rig_errors", 2)),
    )


# (argv, log file, timeout) -> exit code, or None on the time limit
Launcher = Callable[[Sequence[str], Path, float], int | None]


def subprocess_launcher(argv: Sequence[str], log: Path, timeout_s: float) -> int | None:
    with log.open("w", encoding="utf-8") as fh:
        try:
            return subprocess.run(argv, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout_s,
                                  check=False).returncode  # fmt: skip
        except subprocess.TimeoutExpired:
            fh.write(f"\nsuite: time limit ({timeout_s:.0f} s) reached, run killed\n")
            return None


def _judge(result: RunResult, entry: Entry, run_dir: Path) -> None:
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    result.verdict = str(summary.get("verdict", ""))
    result.reason = str(summary.get("reason", ""))
    result.metrics = {k: float(v) for k, v in summary.get("metrics", {}).items()}
    result.safety = flight_safety(run_dir)
    if result.exit_code == EXIT_INVALID or result.verdict == "INVALID":
        result.outcome = "INVALID"
        return
    if result.exit_code != EXIT_COMPLETE:
        result.outcome = "ERROR"
        return
    for name in entry.graders + entry.report:
        into = result.failed_checks if name in entry.graders else result.noted_checks
        grade = GRADERS[name](run_dir)
        if grade is None:
            into.append(f"{name}: nothing to grade")
            continue
        into += [f"{name}: {c.name} {c.value:.1f} ({c.limit})"
                 for c in grade.checks if not c.passed]  # fmt: skip
    result.outcome = "FAIL" if result.failed_checks else "PASS"


def run_suite(
    suite: Suite,
    takeoff_args: Sequence[str],
    out_dir: Path,
    launch: Launcher = subprocess_launcher,
    clock: Callable[[], float] = time.monotonic,
    echo: Callable[[str], None] = print,
) -> tuple[list[RunResult], str]:
    """Run every entry; returns the results and why the suite stopped early ("" if not)."""
    results: list[RunResult] = []
    rig_errors = 0
    total = sum(e.repeat for e in suite.entries)
    n = 0
    for entry in suite.entries:
        for i in range(1, entry.repeat + 1):
            n += 1
            result = RunResult(entry.test, i, detail=flight_detail(entry.args))
            log = out_dir / f"run-{n:02d}-{entry.test}.log"
            note = f"suite {suite.name}: {entry.test} run {i} of {entry.repeat}"
            argv = [sys.executable, "-m", "harness.takeoff", *takeoff_args, *entry.args,
                    "--note", note]  # fmt: skip
            echo(f"[{n}/{total}] {entry.test} run {i}/{entry.repeat} ...")
            start = clock()
            result.exit_code = launch(argv, log, suite.run_timeout_s)
            result.seconds = clock() - start
            text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
            match = LOGS_LINE.findall(text)
            run_dir = Path(match[-1].strip()) if match else None
            if run_dir is not None and (run_dir / "summary.json").exists():
                result.run_dir = str(run_dir)
                _judge(result, entry, run_dir)
            if result.exit_code is None:
                result.reason = result.reason or f"time limit {suite.run_timeout_s:.0f} s"
                result.outcome = "ERROR"
            results.append(result)
            echo(f"    {result.outcome} in {result.seconds:.0f} s"
                 + (f": {result.reason}" if result.reason else "")
                 + "".join(f"\n      {c}" for c in result.failed_checks))  # fmt: skip
            rig_errors = rig_errors + 1 if result.outcome == "ERROR" else 0
            if rig_errors >= suite.max_rig_errors:
                return results, f"{rig_errors} rig errors in a row: the rig needs a person"
    return results, ""


def wait_for_fc(
    ask: Callable[[], object],
    timeout_s: float = 30.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Call ``ask`` until it stops raising: the FC answers MSP again after a reboot.

    The first call waits 2 s, as the old USB port can still open before the FC
    drops it."""
    end = clock() + timeout_s
    sleep(2.0)
    while True:
        try:
            ask()
            return True
        except (OSError, RuntimeError):  # SerialException is an OSError
            if clock() >= end:
                return False
            sleep(0.5)


def _ask_fc(port: str) -> None:
    from bridge.serial_link import MspSerialLink, identify_fc  # needs pyserial and the FC
    from harness.set_rx import _open

    with MspSerialLink(_open(port, wait_s=0.0)) as link:
        identify_fc(link)


def _safety_line(results: Sequence[RunResult]) -> str:
    """Did the aircraft stay safe? In one or two sentences, from X-Plane truth."""
    flown = [(n, r.safety) for n, r in enumerate(results, 1) if r.safety is not None]
    if not flown:
        return "No run reached the test in the air."
    hit = [str(n) for n, s in flown if s.hit_ground]
    low_n, low = min(flown, key=lambda f: f[1].min_agl_m)
    bank_n, bank = max(flown, key=lambda f: f[1].max_bank_deg)
    ground = (
        f"**The aircraft hit the ground in run {', '.join(hit)}.**"
        if hit
        else f"No ground contact in the {len(flown)} flights that reached the test."
    )
    return (
        f"{ground} Lowest height {low.min_agl_m:.0f} m (run {low_n}), steepest bank"
        f" {bank.max_bank_deg:.0f} deg (run {bank_n}), before any landing."
    )


def write_reports(
    out_dir: Path,
    suite: Suite,
    results: Sequence[RunResult],
    stopped: str,
    context: Mapping[str, str],
) -> None:
    keys = sorted({k for r in results for k in r.metrics})
    with (out_dir / "results.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["test", "index", "outcome", "exit_code", "seconds", "verdict",
                         "reason", "failed_checks", "noted_checks", "run_dir",
                         "detail", "min_agl_m", "max_bank_deg",
                         *keys])  # fmt: skip
        for r in results:
            writer.writerow([r.test, r.index, r.outcome, r.exit_code, f"{r.seconds:.0f}",
                             r.verdict, r.reason, " | ".join(r.failed_checks),
                             " | ".join(r.noted_checks), r.run_dir, r.detail,
                             f"{r.safety.min_agl_m:.1f}" if r.safety else "",
                             f"{r.safety.max_bank_deg:.1f}" if r.safety else "",
                             *(f"{r.metrics[k]:.3f}" if k in r.metrics else ""
                               for k in keys)])  # fmt: skip
    planned_runs = sum(e.repeat for e in suite.entries)
    passed = sum(r.outcome == "PASS" for r in results)
    lines = [f"# Suite {suite.name}", "", f"**{passed} of {planned_runs} runs passed.** "
             + _safety_line(results), ""]  # fmt: skip
    lines += [f"- {k}: {v}" for k, v in context.items()]
    if stopped:
        lines += [f"- **Stopped early:** {stopped}"]
    lines += [
        "",
        "| Test | Runs | PASS | FAIL | INVALID | ERROR | What was flown |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    planned: dict[str, int] = {}  # a test can have several entries
    for entry in suite.entries:
        planned[entry.test] = planned.get(entry.test, 0) + entry.repeat
    for test, repeat in planned.items():
        rs = [r for r in results if r.test == test]
        counts = [sum(r.outcome == o for r in rs) for o in ("PASS", "FAIL", "INVALID", "ERROR")]
        lines.append(f"| {test} | {len(rs)} of {repeat} | "
                     + " | ".join(str(c) for c in counts)
                     + f" | {ABOUT.get(test, '?')} |")  # fmt: skip
    lines += ["", "## Runs that did not pass", ""]
    bad = [(n, r) for n, r in enumerate(results, 1) if r.outcome != "PASS"]
    for n, r in bad:
        what = "; ".join(([r.reason] if r.reason else []) + r.failed_checks) or "no reason logged"
        flight = f"{r.detail}: " if r.detail else ""
        lines.append(f"- **Run {n}, {r.test}: {r.outcome}.** {flight}{what}")
    if not bad:
        lines.append("None.")
    if bad:
        lines += ["", "FAIL: INAV missed a limit. INVALID or ERROR: the rig or the start went"
                  " wrong, so the run says nothing about INAV."]  # fmt: skip
    lines += [
        "",
        EVERY_RUN,
        "",
        "| # | Test | Flight | Outcome | Lowest | Bank | Time | Run | Why |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for n, r in enumerate(results, 1):
        why = "; ".join(([r.reason] if r.reason else []) + r.failed_checks
                        + [f"(not counted) {c}" for c in r.noted_checks])  # fmt: skip
        low = f"{r.safety.min_agl_m:.0f} m" if r.safety else "-"
        bank = f"{r.safety.max_bank_deg:.0f} deg" if r.safety else "-"
        lines.append(f"| {n} | {r.test} {r.index} | {r.detail or '-'} | {r.outcome} | {low} | "
                     f"{bank} | {r.seconds:.0f} s | "
                     f"`{Path(r.run_dir).name if r.run_dir else '-'}` | {why} |")  # fmt: skip
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a test suite unattended (SYS-SCN-008).")
    parser.add_argument("suite", type=Path, help="suite file, e.g. suites/first-hour.toml")
    parser.add_argument("--port", required=True, help="FC COM port, e.g. COM11")
    parser.add_argument("--rx-port", required=True, help="ESP32-S3 COM port, e.g. COM10")
    parser.add_argument("--out", type=Path, default=Path("runs"))
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="read diff all from the FC first and stop unless it matches the newest"
        " configs/applied snapshot (SYS-CFG-002; leaving the CLI reboots the FC)",
    )
    args = parser.parse_args(argv)
    suite = load_suite(args.suite)
    out_dir = args.out / f"suite-{suite.name}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(args.suite, out_dir / args.suite.name)
    applied = last_applied_config()
    context = {
        "started": datetime.now().isoformat(timespec="seconds"),
        "harness commit": harness_commit(),
        "last FC config applied": applied.name if applied else "?",
    }
    if args.check_config:
        if applied is None:
            print("No configs/applied snapshot to compare with.", file=sys.stderr)
            return 1
        from harness.apply_config import read_diff_all  # needs pyserial and the FC

        diff = read_diff_all(args.port)
        (out_dir / "diff-all.txt").write_text(diff.replace("\r", "") + "\n", encoding="utf-8")
        mismatch = compare_diffs(applied.read_text(encoding="utf-8"), diff)
        if mismatch:
            print(f"FC config differs from {applied.name} (- expected, + on the FC):",
                  file=sys.stderr)  # fmt: skip
            for line in mismatch:
                print(f"  {line}", file=sys.stderr)
            print("Apply the config (pixi run apply-config) or pick the right snapshot.",
                  file=sys.stderr)  # fmt: skip
            return 1
        context["FC config check"] = f"diff all matches {applied.name} (diff-all.txt)"
        print(f"FC config matches {applied.name}; waiting for the FC to reboot after the CLI.")
        if not wait_for_fc(lambda: _ask_fc(args.port)):
            print(f"The FC on {args.port} did not come back after the CLI.", file=sys.stderr)
            return 1
    print(f"Suite {suite.name}: {sum(e.repeat for e in suite.entries)} runs -> {out_dir}")
    results, stopped = run_suite(suite, ["--port", args.port, "--rx-port", args.rx_port], out_dir)
    context["finished"] = datetime.now().isoformat(timespec="seconds")
    write_reports(out_dir, suite, results, stopped, context)
    if stopped:
        print(f"Stopped early: {stopped}")
    print(f"Summary: {out_dir / 'summary.md'}")
    return 0 if not stopped and all(r.outcome == "PASS" for r in results) else 2


if __name__ == "__main__":
    sys.exit(main())
