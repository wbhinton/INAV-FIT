"""Offline tests of TC-101: the link-loss program, its grader (SYS-GRD-002) and
how the run sequence hands it to the landing step (SYS-SCN-007, D-024)."""

from __future__ import annotations

import csv
import json
import math
from dataclasses import replace
from pathlib import Path

import pytest

from harness.landing_grade import GE99
from harness.link_loss import FAILSAFE_BOX, LinkLoss, LinkLossConfig
from harness.link_loss_grade import Envelope, Row, grade, grade_run
from harness.rc_map import NavMode
from harness.runway import Observation, Phase, RunwayConfig, RunwaySequence, Verdict

CFG = LinkLossConfig(cruise_s=5.0)


def obs(t: float, heading: float = 100.0, modes: set[int] | None = None,
        armed: bool = True, agl: float = 60.0) -> Observation:  # fmt: skip
    return Observation(
        t_s=t, lat_deg=34.90, lon_deg=-83.47, agl_m=agl, tas_ms=32.0, groundspeed_ms=32.0,
        heading_deg=heading, roll_deg=0.0, pitch_deg=0.0, armed=armed, yoke_roll=0.0,
        yoke_pitch=0.0, yoke_yaw=0.0, arming_flags=0,
        active_modes=frozenset({0, 1} | (modes if modes is not None else {NavMode.POSHOLD.value})),
        hitl=True,
    )  # fmt: skip


def in_test(program: LinkLoss) -> RunwaySequence:
    seq = RunwaySequence(RunwayConfig(end_action="land"), program=program)
    seq.phase, seq._phase_start = Phase.TEST, 0.0
    return seq


def test_waits_for_the_outbound_heading_then_cruises_and_cuts() -> None:
    prog = LinkLoss(CFG)
    seq = in_test(prog)
    cmd = seq.step(obs(1.0, heading=100.0))
    assert cmd.nav is NavMode.POSHOLD and seq.link_on
    cmd = seq.step(obs(2.0, heading=225.0))  # within 15 deg of 220
    assert cmd.nav is NavMode.CRUISE
    for t in (3.0, 5.0, 6.9):
        seq.step(obs(t, heading=220.0, modes={NavMode.CRUISE.value}))
        assert seq.link_on
    seq.step(obs(7.0, heading=220.0, modes={NavMode.CRUISE.value}))
    assert not seq.link_on and prog.metrics["link_cut_s"] == 7.0


def cut_sequence() -> tuple[LinkLoss, RunwaySequence]:
    prog = LinkLoss(CFG)
    seq = in_test(prog)
    seq.step(obs(0.0, heading=220.0))
    seq.step(obs(5.0, heading=220.0, modes={NavMode.CRUISE.value}))
    assert not seq.link_on
    return prog, seq


def test_failsafe_and_rth_hand_over_to_the_landing_with_the_link_still_off() -> None:
    prog, seq = cut_sequence()
    seq.step(obs(5.4, modes={NavMode.CRUISE.value}))
    seq.step(obs(5.8, modes={FAILSAFE_BOX}))
    assert seq.phase is Phase.TEST
    seq.step(obs(6.0, modes={FAILSAFE_BOX, NavMode.RTH.value}))
    assert seq.phase is Phase.LAND and not seq.link_on
    assert math.isclose(prog.metrics["failsafe_after_cut_s"], 0.8)
    assert math.isclose(prog.metrics["rth_after_cut_s"], 1.0)
    seq.step(obs(6.1, modes={FAILSAFE_BOX, NavMode.RTH.value}))  # the landing step sees RTH
    seq.step(obs(200.0, modes={FAILSAFE_BOX}, armed=False, agl=0.0))  # INAV landed and disarmed
    assert seq.done and seq.verdict is Verdict.COMPLETE
    assert seq.metrics["disarmed_by_fc"] == 1.0


def test_no_failsafe_brings_the_link_back_and_disarms() -> None:
    _, seq = cut_sequence()
    seq.step(obs(10.5, modes={NavMode.CRUISE.value}))
    assert seq.phase is Phase.END and seq.link_on  # the disarm must reach the FC
    assert seq.verdict is Verdict.COMPLETE  # a failed test, not an invalid one


def test_cruise_that_never_engages_is_invalid() -> None:
    prog = LinkLoss(CFG)
    seq = in_test(prog)
    seq.step(obs(0.0, heading=220.0))
    seq.step(obs(4.0, heading=220.0))  # still POSHOLD only, 4 s after the switch
    assert seq.verdict is Verdict.INVALID and seq.phase is Phase.END and seq.link_on


def test_never_heading_outbound_is_invalid() -> None:
    prog = LinkLoss(replace(CFG, heading_timeout_s=10.0))
    seq = in_test(prog)
    seq.step(obs(11.0, heading=40.0))
    assert seq.verdict is Verdict.INVALID


def test_runs_without_a_program_keep_the_link_on() -> None:
    seq = RunwaySequence(RunwayConfig(end_action="land"))
    seq.phase = Phase.LAND
    assert seq.link_on


# --- grader ---

HOME = GE99.aim


def rows_for(fs_at: float = 0.8, turn_s: float = 6.0, min_agl: float = 55.0,
             max_bank: float = 35.0, rth: bool = True, turn_bank: float = 30.0,
             ) -> list[Row]:  # fmt: skip
    """Cut at t=10 flying away from home (course 220, home at 40), turn back over turn_s."""
    out = []
    for i in range(0, 600):
        t = i * 0.1
        link = t < 10.0
        modes = {"ANGLE", "NAV CRUISE"}
        since_fs = t - 10.0 - fs_at
        if not link and since_fs >= 0:
            modes = {"ANGLE", "FAILSAFE"} | ({"NAV RTH"} if rth else set())
        turned = min(1.0, max(0.0, since_fs / turn_s)) if since_fs >= 0 else 0.0
        bank = max_bank if 15 < t < 16 else (turn_bank if 0 < turned < 1 else 5.0)
        course = math.radians(220.0 - 180.0 * turned)
        lat = HOME[0] - 0.01 + i * 1e-6
        lon = HOME[1] - 0.01
        out.append(Row(t, link, frozenset(modes), 9 if t > 50 else 2, lat, lon,
                       min_agl if t > 20 else 60.0, bank,
                       32 * math.cos(course), 32 * math.sin(course)))  # fmt: skip
    return out


def by_name(checks: list) -> dict[str, bool]:  # type: ignore[type-arg]
    return {c.name.split(" (")[0]: c.passed for c in checks}


def test_a_good_failsafe_rth_passes() -> None:
    checks, facts = grade(rows_for(), {"disarmed_by_fc": 1.0})
    assert all(c.passed for c in checks), checks
    assert facts["landing_pattern_after_cut_s"] > 39


def test_slow_failsafe_steep_bank_low_altitude_and_no_landing_fail() -> None:
    checks, _ = grade(rows_for(fs_at=1.4, max_bank=50.0, min_agl=25.0), {"disarmed_by_fc": 0.0})
    result = by_name(checks)
    assert not result["failsafe after cut"]
    assert not result["max bank, cut to hold or landing pattern"]
    assert not result["min AGL, cut to landing pattern"]
    assert not result["landed and disarmed by INAV"]
    assert result["heading home after failsafe"]


def test_slow_turn_home_and_missing_rth_fail() -> None:
    # 180 deg at 32 m/s and 35 deg bank: 12 s for the 150 deg to within 30, plus 5.
    checks, facts = grade(rows_for(turn_s=30.0, rth=False), {"disarmed_by_fc": 1.0})
    result = by_name(checks)
    assert result["turn toward home after failsafe"]
    assert not result["heading home after failsafe"]
    assert not result["NAV RTH after cut"]
    assert facts["turn_rate_at_nav_bank_dps"] == pytest.approx(12.3, abs=0.2)


def test_a_turn_at_the_bank_limit_passes_and_no_turn_fails() -> None:
    checks, _ = grade(rows_for(turn_s=14.0), {"disarmed_by_fc": 1.0})
    assert by_name(checks)["heading home after failsafe"]
    checks, _ = grade(rows_for(turn_s=14.0, turn_bank=8.0), {"disarmed_by_fc": 1.0})
    assert not by_name(checks)["turn toward home after failsafe"]


def test_the_floor_stops_at_the_landing_pattern() -> None:
    rows = rows_for()
    rows = [replace(r, agl_m=5.0) if r.t_s > 51 else r for r in rows]  # final approach
    checks, _ = grade(rows, {"disarmed_by_fc": 1.0}, env=Envelope())
    assert by_name(checks)["min AGL, cut to landing pattern"]


def test_the_bank_check_stops_at_the_hold_above_home() -> None:
    # D-042: INAV banks past 45 deg entering the failsafe hold (nav state 11).
    rows = [replace(r, nav_state=11) if 40 < r.t_s <= 50 else r for r in rows_for()]
    rows = [replace(r, roll_deg=46.0) if 41 < r.t_s < 42 else r for r in rows]
    checks, facts = grade(rows, {"disarmed_by_fc": 1.0})
    assert all(c.passed for c in checks), checks
    assert facts["max_bank_hold_to_landing_pattern_deg"] == 46.0
    assert facts["hold_after_cut_s"] == pytest.approx(30.1)
    # Before the hold a steep bank still fails, and so does the floor in the hold.
    rows = [replace(r, roll_deg=46.0) if 39 < r.t_s < 40 else r for r in rows]
    rows = [replace(r, agl_m=20.0) if 45 < r.t_s < 46 else r for r in rows]
    result = by_name(grade(rows, {"disarmed_by_fc": 1.0})[0])
    assert not result["max bank, cut to hold or landing pattern"]
    assert not result["min AGL, cut to landing pattern"]


def test_no_cut_fails() -> None:
    rows = [replace(r, link=True) for r in rows_for()]
    checks, _ = grade(rows, {})
    assert [c.name for c in checks] == ["link cut"] and not checks[0].passed


def test_grade_run_reads_a_run_directory(tmp_path: Path) -> None:
    rows = rows_for()
    with (tmp_path / "frames.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        header = "t_sched_ns phase rc_link fc_modes nav_state lat_deg lon_deg agl_m roll_deg"
        header += " sent_vel_north_cms sent_vel_east_cms"
        w.writerow(header.split())
        w.writerow([0, "climb", 1, "ANGLE", 0, 0, 0, 1, 0, 0, 0])  # before T0: ignored
        for r in rows:
            w.writerow([round(r.t_s * 1e9), "test" if r.link else "land", int(r.link),
                        "+".join(sorted(r.modes)), r.nav_state, r.lat, r.lon, r.agl_m,
                        r.roll_deg, r.vel_north_ms * 100, r.vel_east_ms * 100])  # fmt: skip
    (tmp_path / "summary.json").write_text(json.dumps({"metrics": {"disarmed_by_fc": 1.0}}))
    result = grade_run(tmp_path)
    assert result is not None and result.passed
    saved = json.loads((tmp_path / "link-loss-grade.json").read_text())
    assert saved["verdict"] == "PASS"
