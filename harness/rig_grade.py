"""Grade a rig self-check run (TC-000): is the test rig itself fit to judge INAV?

The run is a standard takeoff, 60 s of level flight in NAV CRUISE and a disarm,
with no fault. Judged over the test phase of ``frames.csv``:

| Check | Requirement |
| --- | --- |
| Loop rate in the slowest 5 s at least 50 Hz | SYS-BRG-001 |
| No frame without an FC reply | SYS-BRG-001 |
| FC roll, pitch and heading within 2 deg of X-Plane truth | SYS-BRG-001 |
| Every frame's timestamps in order: truth, send, reply | SYS-BRG-002 |
| Test phase long enough, level, clear of the ground; FC disarmed at the end | SYS-SCN-003 |

Loop latency (send to reply) and jitter (send time against schedule) are
recorded as facts; no limit is set for them yet.

Limit of the attitude check: without ``--use-imu`` INAV takes its attitude
from our frames, so the check shows that encoding, signs and frame pairing are
right, not that INAV's own attitude estimate works. That is TC-004.

``pixi run python -m harness.rig_grade runs/takeoff-...``
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from harness.landing_grade import Check

__all__ = ["Envelope", "Frame", "Grade", "grade", "grade_run", "main", "slowest_rate_hz"]


@dataclass(frozen=True, slots=True)
class Envelope:
    rate_hz: float = 50.0
    rate_tolerance_hz: float = 0.1  # timer jitter at the ends of a window
    window_s: float = 5.0
    attitude_err_deg: float = 2.0
    test_s: float = 60.0
    test_tolerance_s: float = 0.5
    level_bank_deg: float = 10.0  # guess: NAV CRUISE holding a course in calm air
    floor_agl_m: float = 30.0


@dataclass(frozen=True, slots=True)
class Frame:
    """One answered frame of the test phase; attitudes in X-Plane's signs."""

    tick: int
    sched_ns: int
    truth_ns: int
    send_ns: int
    reply_ns: int
    agl_m: float
    roll_deg: float
    pitch_deg: float
    heading_deg: float
    fc_roll_deg: float
    fc_pitch_deg: float
    fc_heading_deg: float


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def _angle_err(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def slowest_rate_hz(send_ns: Sequence[int], window_s: float) -> float:
    """Lowest frame rate over any ``window_s`` of the run (0 if the run is shorter)."""
    window_ns = window_s * 1e9
    slowest = float("inf")
    start = 0
    for end in range(len(send_ns)):
        # Shortest span of at least window_s that ends at this frame.
        while start + 1 < end and send_ns[end] - send_ns[start + 1] >= window_ns:
            start += 1
        span = send_ns[end] - send_ns[start]
        if span >= window_ns:
            slowest = min(slowest, (end - start) * 1e9 / span)
    return slowest if slowest != float("inf") else 0.0


def grade(frames: Sequence[Frame], disarmed: bool, env: Envelope | None = None) -> Grade:
    env = env or Envelope()
    if not frames:
        raise ValueError("no frames to grade")
    checks: list[Check] = []

    def add(name: str, value: float, limit: str, passed: bool) -> None:
        checks.append(Check(name, value, limit, passed))

    first, last = frames[0], frames[-1]
    rate = slowest_rate_hz([f.send_ns for f in frames], env.window_s)
    add(f"loop rate, slowest {env.window_s:.0f} s (Hz)", rate, f">= {env.rate_hz:.0f}",
        rate >= env.rate_hz - env.rate_tolerance_hz)  # fmt: skip
    # The bridge logs answered frames only: a missing reply is a gap in the ticks.
    missing = last.tick - first.tick + 1 - len(frames)
    add("frames without a reply", float(missing), "== 0", missing == 0)
    for axis, err in (
        ("roll", max(_angle_err(f.fc_roll_deg, f.roll_deg) for f in frames)),
        ("pitch", max(_angle_err(f.fc_pitch_deg, f.pitch_deg) for f in frames)),
        ("heading", max(_angle_err(f.fc_heading_deg, f.heading_deg) for f in frames)),
    ):
        add(f"max FC {axis} error (deg)", err, f"<= {env.attitude_err_deg:.0f}",
            err <= env.attitude_err_deg)  # fmt: skip
    disordered = sum(not f.truth_ns <= f.send_ns <= f.reply_ns for f in frames)
    disordered += sum(b.send_ns <= a.send_ns for a, b in itertools.pairwise(frames))
    add("timestamps out of order", float(disordered), "== 0", disordered == 0)
    length = (last.sched_ns - first.sched_ns) / 1e9
    add("test phase (s)", length, f">= {env.test_s:.0f}",
        length >= env.test_s - env.test_tolerance_s)  # fmt: skip
    bank = max(abs(f.roll_deg) for f in frames)
    add("max bank, level flight (deg)", bank, f"<= {env.level_bank_deg:.0f}",
        bank <= env.level_bank_deg)  # fmt: skip
    agl = min(f.agl_m for f in frames)
    add("min AGL (m)", agl, f">= {env.floor_agl_m:.0f}", agl >= env.floor_agl_m)
    add("FC disarmed at the end", float(disarmed), "== 1", disarmed)

    latency = sorted((f.reply_ns - f.send_ns) / 1e6 for f in frames)
    jitter = sorted((f.send_ns - f.sched_ns) / 1e6 for f in frames)
    p99 = int(0.99 * (len(frames) - 1))
    facts = {
        "frames": float(len(frames)),
        "latency_p50_ms": latency[len(latency) // 2],
        "latency_p99_ms": latency[p99],
        "latency_max_ms": latency[-1],
        "send_after_schedule_p99_ms": jitter[p99],
        "send_after_schedule_max_ms": jitter[-1],
    }
    return Grade(all(c.passed for c in checks), checks, facts)


def load_frames(run: Path) -> list[Frame]:
    """The test phase of ``run``."""
    with (run / "frames.csv").open(newline="", encoding="utf-8") as fh:
        return [
            Frame(
                tick=int(row["tick"]),
                sched_ns=int(row["t_sched_ns"]),
                truth_ns=int(row["t_truth_ns"]),
                send_ns=int(row["t_send_ns"]),
                reply_ns=int(row["t_reply_ns"]),
                agl_m=float(row["agl_m"]),
                roll_deg=float(row["roll_deg"]),
                pitch_deg=float(row["pitch_deg"]),
                heading_deg=float(row["heading_deg"]),
                fc_roll_deg=float(row["fc_roll_ddeg"]) / 10.0,
                fc_pitch_deg=-float(row["fc_pitch_ddeg"]) / 10.0,  # INAV: nose down positive
                fc_heading_deg=float(row["fc_yaw_ddeg"]) / 10.0,
            )
            for row in csv.DictReader(fh)
            if row["phase"] == "test"
        ]


def grade_run(run: Path) -> Grade | None:
    """Grade ``run``, write ``rig-grade.json``; None if it has no test phase."""
    frames = load_frames(run)
    if not frames:
        return None
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    out = grade(frames, disarmed=bool(summary.get("disarmed", False)))
    (run / "rig-grade.json").write_text(
        json.dumps(
            {
                "verdict": "PASS" if out.passed else "FAIL",
                "checks": [asdict(c) for c in out.checks],
                "facts": out.facts,
                "envelope": asdict(Envelope()),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade a rig self-check run (TC-000).")
    parser.add_argument("run", type=Path, help="run directory, e.g. runs/takeoff-20261221-180000")
    args = parser.parse_args(argv)
    out = grade_run(args.run)
    if out is None:
        print(f"No test phase in {args.run}.", file=sys.stderr)
        return 1
    for c in out.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.name}: {c.value:.2f} ({c.limit})")
    for k, v in out.facts.items():
        print(f"  ----  {k}: {v:.2f}")
    print(f"Rig: {'PASS' if out.passed else 'FAIL'}")
    return 0 if out.passed else 2


if __name__ == "__main__":
    sys.exit(main())
