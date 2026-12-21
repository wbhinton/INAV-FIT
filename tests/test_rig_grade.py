"""TC-000 grader: a good rig run passes, and each known-bad run fails on its own check."""

from __future__ import annotations

import csv
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from harness.rig_grade import Frame, grade, grade_run, slowest_rate_hz

PERIOD_NS = 20_000_000


def frame(i: int) -> Frame:
    t = i * PERIOD_NS
    return Frame(tick=i, sched_ns=t, truth_ns=t + 100_000, send_ns=t + 400_000,
                 reply_ns=t + 6_000_000, agl_m=200.0, roll_deg=1.0, pitch_deg=2.0,
                 heading_deg=359.99, fc_roll_deg=1.0, fc_pitch_deg=2.0,
                 fc_heading_deg=0.0)  # fmt: skip


def good() -> list[Frame]:
    return [frame(i) for i in range(3001)]


def failed(frames: list[Frame], disarmed: bool = True) -> list[str]:
    return [c.name for c in grade(frames, disarmed).checks if not c.passed]


def test_a_good_run_passes() -> None:
    out = grade(good(), disarmed=True)
    assert out.passed, out.checks
    assert out.facts["latency_max_ms"] == pytest.approx(5.6)


def test_a_missing_reply_fails() -> None:
    frames = good()
    del frames[1000]
    assert "frames without a reply" in failed(frames)


def test_a_slow_stretch_fails_although_the_average_is_fine() -> None:
    # 6 s at 45 Hz in a 60 s run; the ticks stay complete.
    late = 0
    frames = []
    for f in good():
        if 1000 <= f.tick < 1270:
            late += 2_222_222
        frames.append(replace(f, sched_ns=f.sched_ns + late, truth_ns=f.truth_ns + late,
                              send_ns=f.send_ns + late, reply_ns=f.reply_ns + late))  # fmt: skip
    assert failed(frames) == ["loop rate, slowest 5 s (Hz)"]


Change = Callable[[Frame], Frame]


@pytest.mark.parametrize(
    ("change", "name"),
    [
        (lambda f: replace(f, fc_roll_deg=-1.1), "max FC roll error (deg)"),
        (lambda f: replace(f, fc_pitch_deg=-2.0), "max FC pitch error (deg)"),
        (lambda f: replace(f, fc_heading_deg=3.0), "max FC heading error (deg)"),
        (lambda f: replace(f, roll_deg=30.0, fc_roll_deg=30.0), "max bank, level flight (deg)"),
        (lambda f: replace(f, agl_m=20.0), "min AGL (m)"),
        (lambda f: replace(f, truth_ns=f.send_ns + 1), "timestamps out of order"),
    ],
)
def test_one_bad_frame_fails_its_check(change: Change, name: str) -> None:
    frames = good()
    frames[1500] = change(frames[1500])
    assert failed(frames) == [name]


def test_a_short_run_and_an_armed_end_fail() -> None:
    assert failed(good()[:2000]) == ["test phase (s)"]
    assert failed(good(), disarmed=False) == ["FC disarmed at the end"]


def test_slowest_rate_needs_a_full_window() -> None:
    assert slowest_rate_hz([0, PERIOD_NS], 5.0) == 0.0


def write_run(run: Path, phase: str) -> None:
    cols = {"tick": "tick", "t_sched_ns": "sched_ns", "t_truth_ns": "truth_ns",
            "t_send_ns": "send_ns", "t_reply_ns": "reply_ns", "agl_m": "agl_m",
            "roll_deg": "roll_deg", "pitch_deg": "pitch_deg",
            "heading_deg": "heading_deg"}  # fmt: skip
    with (run / "frames.csv").open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow([*cols, "fc_roll_ddeg", "fc_pitch_ddeg", "fc_yaw_ddeg", "phase"])
        for f in good():
            out.writerow([*(getattr(f, a) for a in cols.values()), 10, -20, 0, phase])
    (run / "summary.json").write_text(json.dumps({"disarmed": True}), encoding="utf-8")


def test_grade_run_reads_inavs_units_and_signs(tmp_path: Path) -> None:
    write_run(tmp_path, "test")
    out = grade_run(tmp_path)
    assert out is not None and out.passed, out
    saved = json.loads((tmp_path / "rig-grade.json").read_text(encoding="utf-8"))
    assert saved["verdict"] == "PASS"


def test_nothing_to_grade_without_a_test_phase(tmp_path: Path) -> None:
    write_run(tmp_path, "climb")
    assert grade_run(tmp_path) is None
