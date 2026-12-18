"""Offline tests of the RC outage program and its grader (TC-102 to TC-106)."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import pytest

from harness.link_loss import FAILSAFE_BOX
from harness.outage_grade import Envelope, Row, expectation, grade, grade_run
from harness.rc_map import MID, NavMode
from harness.rc_outage import OutageConfig, RcOutage
from harness.runway import Observation, Phase, RunwayConfig, RunwaySequence, Verdict

CRUISE = {NavMode.CRUISE.value}
FS = {NavMode.CRUISE.value, FAILSAFE_BOX, NavMode.RTH.value}


def obs(t: float, heading: float = 220.0, modes: set[int] | None = None) -> Observation:
    return Observation(
        t_s=t, lat_deg=34.90, lon_deg=-83.47, agl_m=60.0, tas_ms=32.0, groundspeed_ms=32.0,
        heading_deg=heading, roll_deg=0.0, pitch_deg=0.0, armed=True, yoke_roll=0.0,
        yoke_pitch=0.0, yoke_yaw=0.0, arming_flags=0,
        active_modes=frozenset({0, 1} | (modes if modes is not None else {NavMode.POSHOLD.value})),
        hitl=True,
    )  # fmt: skip


def in_test(program: RcOutage) -> RunwaySequence:
    seq = RunwaySequence(RunwayConfig(), program=program)
    seq.phase, seq._phase_start = Phase.TEST, 0.0
    return seq


def to_outage(prog: RcOutage, seq: RunwaySequence) -> float:
    """Heading, then 10 s of cruise; returns the time of the first outage."""
    seq.step(obs(0.0, heading=100.0))
    seq.step(obs(1.0))
    for t in (2.0, 5.0, 10.0):
        seq.step(obs(t, modes=CRUISE))
    seq.step(obs(11.0, modes=CRUISE))
    assert prog.stage == "outages"
    return 11.0


def test_config_is_checked() -> None:
    with pytest.raises(ValueError):
        OutageConfig(outage_ms=0)
    with pytest.raises(ValueError):
        OutageConfig(count=0)


def test_long_outage_failsafe_held_until_the_stick_moves() -> None:
    prog = RcOutage(OutageConfig(outage_ms=8000))
    seq = in_test(prog)
    t0 = to_outage(prog, seq)
    assert prog.rx_commands == ["OUTAGE 8000"] and prog.rc_fault
    seq.step(obs(t0 + 0.5, modes=CRUISE))
    seq.step(obs(t0 + 0.9, modes=FS))  # INAV fails safe, RTH
    assert prog.metrics["failsafe_after_cut_s"] == pytest.approx(0.9)
    assert prog.metrics["rth_after_cut_s"] == pytest.approx(0.9)
    seq.step(obs(t0 + 8.0, modes=FS))  # link back
    assert not prog.rc_fault and prog.stage == "watch"
    seq.step(obs(t0 + 9.6, modes=FS))
    assert prog.stage == "recover_wait"
    cmd = seq.step(obs(t0 + 12.0, modes=FS))
    assert cmd.roll == MID  # sticks centred while waiting
    cmd = seq.step(obs(t0 + 14.7, modes=FS))  # 5 s with the link back: still failsafe
    assert prog.stage == "nudge" and cmd.roll == MID + 150
    assert prog.metrics["failsafe_held_with_centred_sticks"] == 1.0
    seq.step(obs(t0 + 15.0, modes=CRUISE))  # cleared
    assert prog.metrics["failsafe_cleared_after_nudge_s"] == pytest.approx(0.3)
    assert prog.stage == "settle"
    cmd = seq.step(obs(t0 + 15.1, modes=CRUISE))
    assert cmd.roll == MID and cmd.nav is NavMode.CRUISE
    seq.step(obs(t0 + 25.2, modes=CRUISE))
    assert seq.phase is Phase.END and seq.verdict is Verdict.COMPLETE
    assert prog.metrics["cruise_back_after_settle_s"] == pytest.approx(0.1)


def test_short_outage_without_failsafe_settles() -> None:
    prog = RcOutage(OutageConfig(outage_ms=300))
    seq = in_test(prog)
    t0 = to_outage(prog, seq)
    seq.step(obs(t0 + 0.3, modes=CRUISE))
    assert prog.stage == "watch" and not prog.rc_fault
    seq.step(obs(t0 + 1.9, modes=CRUISE))
    assert prog.stage == "settle"
    assert "failsafe_after_cut_s" not in prog.metrics


def test_flapping_link_sends_each_outage_after_its_gap() -> None:
    prog = RcOutage(OutageConfig(outage_ms=600, count=3, gap_ms=400))
    seq = in_test(prog)
    t0 = to_outage(prog, seq)
    sent = [0.0] if prog.rx_commands else []
    prog.rx_commands.clear()
    for tick in range(1, 200):  # 20 ms ticks
        seq.step(obs(t0 + tick / 50, modes=CRUISE))
        if prog.rx_commands:
            sent.append(tick / 50)
            prog.rx_commands.clear()
    assert sent == [0.0, 1.0, 2.0]  # each starts 600 + 400 ms after the one before
    assert prog.stage in ("watch", "settle")


def test_failsafe_that_clears_by_itself_is_noted() -> None:
    prog = RcOutage(OutageConfig(outage_ms=1500))
    seq = in_test(prog)
    t0 = to_outage(prog, seq)
    seq.step(obs(t0 + 0.8, modes=FS))
    seq.step(obs(t0 + 1.5, modes=FS))
    seq.step(obs(t0 + 3.0, modes=FS))
    assert prog.stage == "recover_wait"
    seq.step(obs(t0 + 3.5, modes=CRUISE))  # no stick needed: a finding for the grader
    assert prog.metrics["failsafe_held_with_centred_sticks"] == 0.0
    assert prog.stage == "settle"


def test_expectations_follow_inav_thresholds() -> None:
    assert [expectation(ms) for ms in (300, 600, 700, 800, 950, 1500)] == [
        "none", "none", "either", "either", "failsafe", "failsafe"]  # fmt: skip


def rows(stages: list[tuple[float, str, set[str], float]]) -> list[Row]:
    return [Row(t, stage, frozenset(m), roll, 0.0, 60.0) for t, stage, m, roll in stages]


def test_grade_short_outage() -> None:
    r = rows([(0.0, "cruise", {"NAV CRUISE"}, 0.0), (1.0, "outages", {"NAV CRUISE"}, 5.0),
              (2.0, "settle", {"NAV CRUISE"}, 3.0)])  # fmt: skip
    checks, _ = grade(r, {"outage_ms": 300.0})
    assert all(c.passed for c in checks)
    checks, _ = grade(r, {"outage_ms": 300.0, "failsafe_entries": 1.0})
    assert not checks[0].passed


def test_grade_long_outage() -> None:
    r = rows([(0.0, "outages", {"NAV CRUISE"}, 0.0), (9.0, "settle", {"NAV CRUISE"}, 30.0),
              (12.0, "settle", {"NAV CRUISE"}, 5.0)])  # fmt: skip
    m = {"outage_ms": 8000.0, "failsafe_after_cut_s": 0.85, "rth_after_cut_s": 0.85,
         "failsafe_held_with_centred_sticks": 1.0, "failsafe_cleared_after_nudge_s": 0.3,
         "cruise_back_after_settle_s": 0.1}  # fmt: skip
    checks, _ = grade(r, m)
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]
    checks, _ = grade(r, {**m, "failsafe_after_cut_s": 1.4})
    assert [c.name for c in checks if not c.passed] == ["failsafe after the first outage (s)"]
    checks, _ = grade(r, {k: v for k, v in m.items() if k != "failsafe_cleared_after_nudge_s"})
    assert any(math.isinf(c.value) and not c.passed for c in checks)


def test_grade_boundary_records_only() -> None:
    r = rows([(0.0, "outages", {"NAV CRUISE", "FAILSAFE"}, 0.0)])
    checks, facts = grade(r, {"outage_ms": 750.0, "failsafe_entries": 1.0}, Envelope())
    assert [c.name for c in checks] == ["min AGL from the first outage (m)"]
    assert facts["failsafe_seen"] == 1.0


def test_grade_run_reads_a_run_directory(tmp_path: Path) -> None:
    (tmp_path / "summary.json").write_text(json.dumps({"metrics": {"outage_ms": 300.0}}))
    with (tmp_path / "frames.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_sched_ns", "phase", "program_stage", "fc_modes", "roll_deg", "pitch_deg",
                    "agl_m"])  # fmt: skip
        w.writerow([1_000_000_000, "test", "outages", "ANGLE+NAV CRUISE", 2.0, 0.0, 61.0])
        w.writerow([2_000_000_000, "test", "settle", "ANGLE+NAV CRUISE", 1.0, 0.0, 61.0])
    out = grade_run(tmp_path)
    assert out is not None and out.passed
    assert (tmp_path / "outage-grade.json").exists()
