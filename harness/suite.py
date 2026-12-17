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

Run: ``pixi run suite suites/first-hour.toml --port COM11 --rx-port COM3``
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

from harness import landing_grade, link_loss_grade

__all__ = ["Entry", "RunResult", "Suite", "load_suite", "main", "run_suite", "write_reports"]

GRADERS: dict[str, Callable[[Path], landing_grade.Grade | link_loss_grade.Grade | None]] = {
    "landing": landing_grade.grade_run,
    "link-loss": link_loss_grade.grade_run,
}
LOGS_LINE = re.compile(r"^Logs: (.+)$", re.MULTILINE)
# harness.takeoff exit codes
EXIT_COMPLETE, EXIT_ERROR, EXIT_INVALID = 0, 1, 3


@dataclass(frozen=True, slots=True)
class Entry:
    test: str
    repeat: int
    args: tuple[str, ...]
    graders: tuple[str, ...] = ()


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
    metrics: dict[str, float] = field(default_factory=dict)


def load_suite(path: Path) -> Suite:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    head = data.get("suite", {})
    entries = []
    for i, raw in enumerate(data.get("run", [])):
        graders = tuple(raw.get("graders", ()))
        unknown = [g for g in graders if g not in GRADERS]
        if unknown or "test" not in raw:
            raise ValueError(f"run {i + 1}: needs 'test'; unknown graders {unknown}")
        entries.append(Entry(raw["test"], int(raw.get("repeat", 1)),
                             tuple(str(a) for a in raw.get("args", ())), graders))  # fmt: skip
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
    if result.exit_code == EXIT_INVALID or result.verdict == "INVALID":
        result.outcome = "INVALID"
        return
    if result.exit_code != EXIT_COMPLETE:
        result.outcome = "ERROR"
        return
    for name in entry.graders:
        grade = GRADERS[name](run_dir)
        if grade is None:
            result.failed_checks.append(f"{name}: nothing to grade")
            continue
        result.failed_checks += [f"{name}: {c.name} {c.value:.1f} ({c.limit})"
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
            result = RunResult(entry.test, i)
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


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, check=False,
                              timeout=10).stdout.strip()  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return "?"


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
                         "reason", "failed_checks", "run_dir", *keys])  # fmt: skip
        for r in results:
            writer.writerow([r.test, r.index, r.outcome, r.exit_code, f"{r.seconds:.0f}",
                             r.verdict, r.reason, " | ".join(r.failed_checks), r.run_dir,
                             *(f"{r.metrics[k]:.3f}" if k in r.metrics else ""
                               for k in keys)])  # fmt: skip
    lines = [f"# Suite {suite.name}", ""]
    lines += [f"- {k}: {v}" for k, v in context.items()]
    if stopped:
        lines += [f"- **Stopped early:** {stopped}"]
    lines += [
        "",
        "| Test | Runs | PASS | FAIL | INVALID | ERROR |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for entry in suite.entries:
        rs = [r for r in results if r.test == entry.test]
        counts = [sum(r.outcome == o for r in rs) for o in ("PASS", "FAIL", "INVALID", "ERROR")]
        lines.append(f"| {entry.test} | {len(rs)} of {entry.repeat} | "
                     + " | ".join(str(c) for c in counts) + " |")  # fmt: skip
    lines += [
        "",
        "| # | Test | Outcome | Time | Run | Why |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for n, r in enumerate(results, 1):
        why = "; ".join(([r.reason] if r.reason else []) + r.failed_checks)
        lines.append(f"| {n} | {r.test} {r.index} | {r.outcome} | {r.seconds:.0f} s | "
                     f"`{Path(r.run_dir).name if r.run_dir else '-'}` | {why} |")  # fmt: skip
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a test suite unattended (SYS-SCN-008).")
    parser.add_argument("suite", type=Path, help="suite file, e.g. suites/first-hour.toml")
    parser.add_argument("--port", required=True, help="FC COM port, e.g. COM11")
    parser.add_argument("--rx-port", required=True, help="ESP32-S3 COM port, e.g. COM3")
    parser.add_argument("--out", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)
    suite = load_suite(args.suite)
    out_dir = args.out / f"suite-{suite.name}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(args.suite, out_dir / args.suite.name)
    applied = sorted(Path("configs/applied").glob("*.txt"), key=lambda p: p.stat().st_mtime)
    dirty = " (uncommitted changes)" if _git("status", "--porcelain") else ""
    context = {
        "started": datetime.now().isoformat(timespec="seconds"),
        "harness commit": _git("rev-parse", "--short", "HEAD") + dirty,
        "last FC config applied": applied[-1].name if applied else "?",
    }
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
