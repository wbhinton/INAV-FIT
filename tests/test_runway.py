"""Offline tests of the standard run sequence (SYS-SCN-005, SYS-SCN-006, TC-002)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import pytest

from harness.rc_map import MID, NavMode, RcCommand
from harness.runway import (
    FAILSAFE_BOX,
    HOVER_ABOVE_HOME,
    LAND_IN_PROGRESS,
    Observation,
    Phase,
    RunwayConfig,
    RunwaySequence,
    Verdict,
    arming_blockers,
    distance_m,
)

DT = 0.02  # 50 Hz, as the bridge
NAV_FLAG = 1 << 11  # ARMING_DISABLED_NAVIGATION_UNSAFE
FAST = RunwayConfig(establish_hold_s=2.0, test_s=3.0)


@dataclass
class ToyWing:
    """A crude aircraft and FC that react to the harness's sticks the right way."""

    pitch_sign: float = 1.0  # -1: a bridge or FC with the pitch axis reversed
    accel: float = 4.0  # m/s^2 at full throttle on the runway
    arming_flags: int = 0
    agl: float = 0.0
    tas: float = 0.0
    heading: float = 40.0
    lat: float = 34.9
    lon: float = -83.46
    roll: float = 0.0
    armed: bool = False
    nav: NavMode | None = None
    t: float = 0.0
    cmd: RcCommand = field(default_factory=RcCommand)

    def observe(self) -> Observation:
        modes = frozenset({0, 1} | ({self.nav.value} if self.nav else set()))
        return Observation(
            t_s=self.t,
            lat_deg=self.lat,
            lon_deg=self.lon,
            agl_m=self.agl,
            tas_ms=self.tas,
            groundspeed_ms=self.tas,
            heading_deg=self.heading,
            roll_deg=self.roll,
            pitch_deg=0.0,
            armed=self.armed,
            yoke_roll=(self.cmd.roll - MID) / 250,
            yoke_pitch=self.pitch_sign * (MID - self.cmd.pitch) / 250,
            yoke_yaw=(self.cmd.yaw - MID) / 250,
            arming_flags=self.arming_flags,
            active_modes=modes,
            hitl=True,
        )

    def advance(self, cmd: RcCommand) -> None:
        self.cmd = cmd
        self.t += DT
        self.armed = cmd.arm and not self.arming_flags
        self.nav = cmd.nav if self.armed else None
        if not self.armed:
            return
        if self.nav is not None:
            self.tas += (18.0 - self.tas) * 0.05
            return
        thrust = (cmd.throttle - 1000) / 1000
        self.tas += self.accel * thrust * DT
        climb = self.pitch_sign * (MID - cmd.pitch) / 500 * 30  # nose-up degrees
        if self.tas > 12 and climb > 0:
            self.agl += self.tas * math.sin(math.radians(climb)) * DT
        self.lat += self.tas * DT * math.cos(math.radians(self.heading)) / 111_195
        self.lon += self.tas * DT * math.sin(math.radians(self.heading)) / 91_000


def fly(seq: RunwaySequence, wing: ToyWing, seconds: float = 200.0) -> RunwaySequence:
    while not seq.done and wing.t < seconds:
        wing.advance(seq.step(wing.observe()))
    return seq


def test_full_sequence_completes_and_disarms() -> None:
    wing = ToyWing()
    seq = fly(RunwaySequence(FAST), wing)
    assert seq.verdict is Verdict.COMPLETE, seq.events
    assert seq.done and not wing.armed
    assert seq.t0_s is not None
    phases = [msg.split("-> ")[1] for _, msg in seq.events if msg.startswith("phase")]
    assert phases == [p.value for p in list(Phase)[1:] if p not in (Phase.LAND, Phase.GROUND)]
    m = seq.metrics
    assert m["arm_latency_s"] <= 1.0
    assert m["liftoff_distance_m"] > m["rotate_distance_m"] > 0
    assert m["established_after_arm_s"] < 90
    assert all(m[f"check_{axis}"] > 0.05 for axis in ("yoke_pitch", "yoke_roll", "yoke_yaw"))


def test_nav_switch_comes_on_only_at_handover() -> None:
    wing = ToyWing()
    seq = RunwaySequence(FAST)
    while seq.phase is not Phase.HANDOVER:
        cmd = seq.step(wing.observe())
        assert cmd.nav is None
        wing.advance(cmd)
    assert seq.step(wing.observe()).nav is NavMode.POSHOLD


def test_climb_holds_pitch_up_and_full_throttle() -> None:
    wing = ToyWing()
    seq = RunwaySequence(FAST)
    while seq.phase is not Phase.CLIMB:
        wing.advance(seq.step(wing.observe()))
    cmd = seq.step(wing.observe())
    assert cmd.pitch == pytest.approx(MID - 15 / 30 * 500, abs=10)  # TC-002's stick, after expo
    assert cmd.throttle == 2000 and cmd.arm


def test_runway_steering_turns_toward_the_runway_heading() -> None:
    wing = ToyWing()
    seq = RunwaySequence(FAST)
    while seq.phase is not Phase.TAKEOFF_ROLL:
        wing.advance(seq.step(wing.observe()))
    wing.heading += 5.0  # drifted right of the runway heading
    assert seq.step(wing.observe()).yaw == pytest.approx(MID - 100)


def test_arming_blocker_times_out_as_invalid() -> None:
    wing = ToyWing(arming_flags=NAV_FLAG)
    seq = fly(RunwaySequence(replace(FAST, prearm_timeout_s=2.0)), wing)
    assert seq.verdict is Verdict.INVALID
    assert "NAV" in seq.reason
    assert seq.done


def test_reversed_pitch_fails_the_control_check_before_the_roll() -> None:
    wing = ToyWing(pitch_sign=-1.0)
    seq = fly(RunwaySequence(FAST), wing)
    assert seq.verdict is Verdict.INVALID
    assert "control check: pitch up" in seq.reason
    assert wing.tas == 0.0  # never opened the throttle


def test_no_rotation_speed_within_the_distance_is_invalid() -> None:
    wing = ToyWing(accel=0.3)
    seq = fly(RunwaySequence(replace(FAST, max_roll_distance_m=50.0)), wing)
    assert seq.verdict is Verdict.INVALID
    assert "within 50 m" in seq.reason or "within 30 s" in seq.reason


def test_must_start_at_rest_on_the_ground() -> None:
    wing = ToyWing(agl=40.0)
    seq = fly(RunwaySequence(FAST), wing)
    assert seq.verdict is Verdict.INVALID
    assert "not at rest" in seq.reason


def test_abort_disarms_and_finishes() -> None:
    wing = ToyWing()
    seq = RunwaySequence(FAST)
    while seq.phase is not Phase.TAKEOFF_ROLL:
        wing.advance(seq.step(wing.observe()))
    seq.abort(wing.t, "ESP32 watchdog")
    assert seq.verdict is Verdict.INVALID and seq.reason == "ESP32 watchdog"
    cmd = seq.step(wing.observe())
    assert not cmd.arm and cmd.throttle == 1000
    fly(seq, wing)
    assert seq.done


def test_arming_blocker_names_and_distance() -> None:
    assert arming_blockers(NAV_FLAG | 1 << 18 | 1 << 2) == ["NAV", "RX"]  # ARMED bit ignored
    assert distance_m(34.0, -83.0, 35.0, -83.0) == pytest.approx(111_195, rel=1e-3)


def landing_obs(
    t: float, agl: float, gs: float, armed: bool = True, rth: bool = True
) -> Observation:
    modes = frozenset({0, 1, NavMode.RTH.value} if rth else {0, 1})
    return Observation(
        t_s=t, lat_deg=34.9130 + gs * 1e-6 * t, lon_deg=-83.4605, agl_m=agl, tas_ms=gs,
        groundspeed_ms=gs, heading_deg=40.0, roll_deg=2.0, pitch_deg=1.0, armed=armed,
        yoke_roll=0.0, yoke_pitch=0.0, yoke_yaw=0.0, arming_flags=0, active_modes=modes,
        hitl=True, vs_ms=-1.5 if agl > 0 else 0.0,
    )  # fmt: skip


def landing_sequence(**kw: float | str) -> RunwaySequence:
    seq = RunwaySequence(replace(FAST, end_action="land", **kw))  # type: ignore[arg-type]
    seq.phase, seq._phase_start = Phase.LAND, 0.0
    return seq


def test_land_holds_rth_with_centred_sticks_and_logs_the_touchdown() -> None:
    seq = landing_sequence()
    script = (
        [(t, max(0.0, 50 - t), 18.0) for t in range(0, 50)]  # pattern and glide
        + [(50.5, 0.3, 16.0), (51, 0.6, 15.0), (52, 0.0, 10.0), (55, 0.0, 3.0), (58, 0.0, 0.2)]
    )
    for t, agl, gs in script:
        cmd = seq.step(landing_obs(t, agl, gs))
        assert cmd.nav is NavMode.RTH and cmd.arm
        assert (cmd.roll, cmd.pitch, cmd.yaw) == (MID, MID, MID)  # no stick: no landing abort
    seq.step(landing_obs(62.0, 0.0, 0.0, armed=False))
    m = seq.metrics
    assert seq.done and seq.verdict is Verdict.COMPLETE
    assert m["disarmed_by_fc"] == 1.0
    assert m["touchdown_gs_ms"] == 16.0  # first tick below 0.5 m
    assert m["bounce_max_agl_m"] == pytest.approx(0.6)
    assert m["disarm_after_stop_s"] == pytest.approx(4.0)
    assert m["rollout_m"] > 0


@pytest.mark.parametrize(("gs", "counts"), [(0.52, True), (5.0, False)])
def test_an_fc_disarm_at_walking_pace_is_the_stop_but_not_one_while_rolling(
    gs: float, counts: bool
) -> None:
    seq = landing_sequence()
    for t, agl, speed in [(0.0, 20.0, 18.0), (1.0, 0.0, 16.0), (5.0, 0.0, max(gs, 0.6))]:
        seq.step(landing_obs(t, agl, speed))
    seq.step(landing_obs(5.1, 0.0, gs, armed=False))
    m = seq.metrics
    assert m["disarmed_by_fc"] == 1.0
    assert ("stop_lat" in m) is counts
    assert m.get("disarm_after_stop_s") == (0.0 if counts else None)


def test_land_without_an_fc_disarm_times_out_and_the_harness_disarms() -> None:
    seq = landing_sequence(land_timeout_s=10.0)
    for t in range(0, 12):
        seq.step(landing_obs(float(t), 0.0, 0.0))
    assert seq.phase is Phase.END and seq.metrics["disarmed_by_fc"] == 0.0
    assert seq.verdict is Verdict.COMPLETE
    assert seq.step(landing_obs(12.0, 0.0, 0.0)).arm is False


def test_land_is_invalid_if_rth_never_engages() -> None:
    seq = landing_sequence()
    for t in (0.0, 1.0, 2.0, 3.5):
        seq.step(landing_obs(t, 30.0, 25.0, rth=False))
    assert seq.verdict is Verdict.INVALID and "NAV RTH" in seq.reason


def test_disarm_is_still_the_default_end() -> None:
    wing = ToyWing()
    seq = fly(RunwaySequence(FAST), wing)
    assert seq.verdict is Verdict.COMPLETE and not wing.armed
    assert "land" not in [msg.split("-> ")[-1] for _, msg in seq.events]


def test_an_fc_armed_at_the_start_is_invalid_and_gets_disarmed() -> None:
    """18 Dec 2026: an FC left armed flew a whole "TC-001" run in failsafe RTH."""
    wing = ToyWing(armed=True)
    seq = RunwaySequence(FAST)
    cmd = seq.step(wing.observe())
    assert seq.verdict is Verdict.INVALID and "already armed" in seq.reason
    assert not cmd.arm
    # In failsafe INAV ignores the ARM switch until a stick moves over 50 us.
    failsafe = replace(wing.observe(), active_modes=frozenset({1, FAILSAFE_BOX}))
    cmd = seq.step(failsafe)
    assert not cmd.arm and abs(cmd.roll - MID) > 50
    wing.armed = False
    seq.step(wing.observe())
    assert seq.done


def test_leaving_the_ground_before_arming_is_invalid() -> None:
    wing = ToyWing(arming_flags=NAV_FLAG)
    seq = RunwaySequence(FAST)
    seq.step(wing.observe())
    wing.agl = 12.0
    seq.step(wing.observe())
    assert seq.verdict is Verdict.INVALID and "before arming" in seq.reason


def test_landing_leaves_the_rth_loiter_before_selecting_rth() -> None:
    """INAV's RTH loiter above home ignores the RTH switch (PR-003)."""
    seq = RunwaySequence(replace(FAST, end_action="land"), phase=Phase.TEST)
    wing = ToyWing(agl=100.0, tas=30.0, armed=True, nav=NavMode.RTH)
    seq._phase_start = 0.0
    seen = []
    for i in range(80):
        wing.t = FAST.test_s + i * DT
        seen.append(seq.step(replace(wing.observe(), nav_state=HOVER_ABOVE_HOME)).nav)
    assert seq.phase is Phase.LAND and seq.verdict is Verdict.RUNNING
    assert seen[0] is NavMode.POSHOLD and seen[-1] is NavMode.RTH
    assert seen.count(NavMode.POSHOLD) == pytest.approx(50, abs=2)


def test_autoland_counts_as_rth_when_the_landing_starts_at_once() -> None:
    seq = RunwaySequence(FAST, phase=Phase.LAND)
    seq._phase_start = 0.0  # already flying
    wing = ToyWing(agl=100.0, tas=30.0, armed=True)
    for i in range(250):  # 5 s, past rth_timeout_s; mode NAV RTH never seen
        wing.t = i * DT
        seq.step(replace(wing.observe(), nav_state=LAND_IN_PROGRESS))
    assert seq.phase is Phase.LAND and seq.verdict is Verdict.RUNNING
    assert "rth_active_s" in seq.metrics


def test_a_slow_loop_makes_a_completed_run_invalid() -> None:
    """SYS-BRG-003: the flight looked fine, but the rig was not fit to judge it."""
    seq = RunwaySequence(FAST)
    seq.verdict = Verdict.COMPLETE
    seq.invalidate("slow loop: only 33 of 50 frames answered in 1 s")
    assert seq.verdict is Verdict.INVALID
    assert "33 of 50" in seq.reason and "33 of 50" in seq.events[-1][1]


def test_a_slow_loop_does_not_hide_the_first_reason() -> None:
    seq = RunwaySequence(FAST)
    seq.abort(1.0, "bridge aborted: FC did not reply for 25 frames")
    seq.invalidate("slow loop")
    assert "did not reply" in seq.reason
