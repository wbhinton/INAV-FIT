"""Offline tests of the standard run sequence (SYS-SCN-005, SYS-SCN-006, TC-002)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import pytest

from harness.rc_map import MID, NavMode, RcCommand
from harness.runway import (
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
    assert phases == [p.value for p in list(Phase)[1:]]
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
    assert cmd.pitch == pytest.approx(MID - 15 / 30 * 500)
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
