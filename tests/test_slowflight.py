"""Offline tests of the E0 slow-flight sweep (docs/autoland.md, TC-003 preparation)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import pytest

from harness.rc_map import MID, FlightMode, RcCommand, stick_for_angle
from harness.runway import Observation, Phase, RunwayConfig, RunwaySequence, Verdict
from harness.slowflight import GlideConfig, GlideSweep, SlowFlight, SlowFlightConfig

DT = 0.02
G = 9.81


@dataclass
class Glider:
    """A point-mass wing in ANGLE mode: attitude follows the sticks, lift needs
    angle of attack, which rises as speed falls; past the critical angle the
    wing stalls and drops."""

    alt: float = 900.0
    agl: float = 80.0
    tas: float = 31.0
    gamma: float = 0.0  # flight path angle, rad
    pitch: float = 2.0
    roll: float = -20.0
    stalled: bool = False
    t: float = 0.0
    cmds: list[RcCommand] = field(default_factory=list)

    def observe(self) -> Observation:
        return Observation(
            t_s=self.t, lat_deg=34.91, lon_deg=-83.46, agl_m=self.agl, tas_ms=self.tas,
            groundspeed_ms=self.tas, heading_deg=40.0, roll_deg=self.roll,
            pitch_deg=self.pitch, armed=True, yoke_roll=0.0, yoke_pitch=0.0, yoke_yaw=0.0,
            arming_flags=0, active_modes=frozenset({0, 1}), hitl=True,
            elevation_m=self.alt, vs_ms=self.tas * math.sin(self.gamma),
        )  # fmt: skip

    def advance(self, cmd: RcCommand) -> None:
        self.cmds.append(cmd)
        self.t += DT
        pitch_cmd = (MID - cmd.pitch) / 500 * 30
        self.pitch += (pitch_cmd - self.pitch) * DT / 0.3
        aoa = self.pitch - math.degrees(self.gamma)
        bank = math.radians(self.roll)
        aoa_needed = 2.0 * (25.0 / max(self.tas, 1.0)) ** 2 / max(math.cos(bank), 0.3)
        if not self.stalled and aoa_needed > 14.0:  # too slow for the wing to hold itself up
            self.stalled = True
        if self.stalled and self.tas > 16.0:
            self.stalled = False
        if self.stalled:
            self.gamma -= 0.6 * DT
            self.pitch = min(self.pitch, math.degrees(self.gamma) + 10.0)  # the nose drops
            self.roll -= 40.0 * DT  # wing drop
        else:
            roll_cmd = (cmd.roll - MID) / 500 * 55
            self.roll += (roll_cmd - self.roll) * DT / 0.3
            max_rate = 2.0 * G / max(self.tas, 1.0)  # pull-out limited to 2 g
            rate = math.radians(min(aoa, 14.0) - aoa_needed) * 1.5
            self.gamma += max(-max_rate, min(max_rate, rate)) * DT
        self.gamma = max(-1.2, min(1.2, self.gamma))
        thrust = 6.0 * (cmd.throttle - 1000) / 1000
        drag = 3.6 * (self.tas / 31.0) ** 2 + 0.01 * min(aoa_needed, 14.0) ** 2
        self.tas = max(0.0, self.tas + (thrust - drag - G * math.sin(self.gamma)) * DT)
        climb = self.tas * math.sin(self.gamma) * DT
        self.alt += climb
        self.agl += climb


def sweep(glider: Glider, config: SlowFlightConfig | None = None) -> SlowFlight:
    program = SlowFlight(config or SlowFlightConfig())
    t0 = glider.t
    while glider.t - t0 < 300:
        cmd = program.step(glider.observe(), glider.t - t0)
        if cmd is None:
            break
        glider.advance(cmd)
    return program


def test_sweep_finds_the_speed_curve_and_the_stall_then_recovers() -> None:
    glider = Glider()
    program = sweep(glider)
    throttles = [p.throttle_us for p in program.points]
    assert throttles[:4] == [1600, 1500, 1400, 1300]
    speeds = [p.tas_ms for p in program.points]
    assert speeds == sorted(speeds, reverse=True)  # less throttle, slower
    assert all(abs(p.alt_error_m) < 3.0 for p in program.points)  # altitude held
    assert 8.0 < program.metrics["departure_tas_ms"] < 14.0  # the toy's wing gives up near 9.4
    assert program.metrics["recovery_s"] < 15.0  # recovered on its own, not on the timeout
    assert glider.tas >= 20.0 and glider.observe().vs_ms > 0


def test_at_idle_the_stall_speed_is_recorded() -> None:
    glider = Glider()
    program = sweep(glider, SlowFlightConfig(start_us=1300.0, step_us=300.0))
    assert program.metrics["departure_throttle_us"] == 1000
    assert 8.0 < program.metrics["stall_tas_ms"] < 14.0
    assert all(c.mode is FlightMode.ANGLE and c.nav is None for c in glider.cmds)


def test_below_the_floor_it_recovers_at_once() -> None:
    glider = Glider(agl=12.0)
    program = sweep(glider)
    assert program.events[1][1].startswith("recover: below the 15 m floor")
    assert not program.points


def test_no_departure_checks_while_settling_from_the_loiter_bank() -> None:
    glider = Glider(roll=45.0)  # POSHOLD banked the other way
    program = sweep(glider, SlowFlightConfig(step_s=4.0))
    assert program.points and program.points[0].throttle_us == 1600


@dataclass
class Stub:
    seconds: float
    events: list[tuple[float, str]] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        self.metrics["ran_s"] = t
        if t >= self.seconds:
            return None
        return RcCommand(arm=True, throttle=1300)


def test_sequence_hands_step_8_to_the_program() -> None:
    seq = RunwaySequence(RunwayConfig(test_s=999.0), program=Stub(2.0))
    seq.phase, seq.t0_s, seq._phase_start = Phase.TEST, 10.0, 10.0
    glider = Glider()
    t = 10.0
    while seq.phase is Phase.TEST:
        glider.t = t
        cmd = seq.step(glider.observe())
        t += DT
    assert seq.verdict is Verdict.COMPLETE and seq.phase is Phase.END
    assert seq.metrics["ran_s"] >= 2.0
    assert cmd.throttle != 1300  # the finishing tick already hands back to the sequence


def test_stick_for_angle_inverts_inav_expo() -> None:
    # Bench, E0: a 36 % stick (182 us) held 14.5 deg of bank with a 55 deg maximum.
    assert stick_for_angle(14.8, 55.0) == pytest.approx(182.0, abs=1.0)
    for angle in (-30.0, -12.0, 0.0, 3.0, 29.0):
        x = stick_for_angle(angle, 30.0) / 500.0
        assert 30.0 * x * (0.7 + 0.3 * x * x) == pytest.approx(angle, abs=1e-6)
    assert stick_for_angle(90.0, 30.0) == 500.0  # beyond the maximum: full stick
    assert stick_for_angle(10.0, 30.0, expo=0.0) == pytest.approx(500.0 / 3)


def glide(glider: Glider, config: GlideConfig | None = None) -> GlideSweep:
    program = GlideSweep(config or GlideConfig())
    t0 = glider.t
    while glider.t - t0 < 200:
        cmd = program.step(glider.observe(), glider.t - t0)
        if cmd is None:
            break
        glider.advance(cmd)
    return program


def test_glide_sweep_measures_each_pitch_then_recovers() -> None:
    glider = Glider(agl=200.0)
    pitches = (-8.0, -6.0, -4.0)  # the toy wing glides nose down; the real one is E0b's question
    program = glide(glider, GlideConfig(pitches_deg=pitches))
    assert [p.pitch_cmd_deg for p in program.points] == list(pitches)
    assert all(p.vs_ms < 0 for p in program.points)  # gliding: motor at idle
    speeds = [p.tas_ms for p in program.points]
    assert speeds == sorted(speeds, reverse=True)  # nose up, slower
    assert program.events[-1][1].startswith("recovered")
    assert program.metrics["recovery_s"] < 15.0


def test_glide_sweep_recovers_when_too_slow() -> None:
    glider = Glider(agl=200.0)
    program = glide(glider)  # the toy cannot glide at +3 deg: it slows below 11 m/s
    assert program.metrics["departure_pitch_deg"] == 3.0
    assert program.metrics["departure_tas_ms"] < 11.0
    assert glider.tas >= 20.0


def test_glide_sweep_stops_at_the_floor() -> None:
    glider = Glider(agl=40.0)
    program = glide(glider)
    assert any("below the 30 m floor" in msg for _, msg in program.events)
