"""E0 slow-flight sweep: speed against throttle, and the stall speed at idle.

A test program for step 8 of the standard run sequence (``docs/autoland.md``,
E0). After T0 the harness takes the FC out of its nav mode into plain ANGLE
and flies like a pilot watching the aircraft from X-Plane truth:

- a constant-bank orbit (``orbit_bank_deg``, left) keeps it over the field;
- the pitch stick holds the MSL altitude it had at the start;
- the throttle steps down by ``step_us`` every ``step_s``, from ``start_us``
  to idle. Each step's last ``average_s`` give one point of the speed curve.

At idle the altitude hold raises the nose until the wing can no longer hold
altitude: the run records the lowest airspeed before that (the stall speed in
this bank) and recovers with wings level, nose slightly down and full
throttle until back at speed, then climbs until the sink stops. A departure
is: altitude ``max_alt_loss_m`` below target, or the bank
``max_bank_error_deg`` away from the orbit bank (a wing drop). Below
``floor_agl_m`` the program recovers at once.

Pure code, no I/O: ``step`` takes an observation and returns the transmitter
state, or ``None`` once it is finished. Stick signs as in ``harness.runway``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum

from harness.rc_map import LOW, MID, FlightMode, RcCommand, stick_for_angle
from harness.runway import Observation

__all__ = [
    "GlideConfig",
    "GlidePoint",
    "GlideSweep",
    "SlowFlight",
    "SlowFlightConfig",
    "SpeedPoint",
]


@dataclass(frozen=True, slots=True)
class SlowFlightConfig:
    start_us: float = 1600.0  # nav_fw_cruise_thr in the baseline
    step_us: float = 100.0
    step_s: float = 15.0
    average_s: float = 5.0
    orbit_bank_deg: float = -20.0  # negative = left; costs ~3 % on the stall speed
    alt_kp_deg_per_m: float = 1.5
    alt_ki_deg_per_m_s: float = 0.15
    vs_kd_deg_per_ms: float = 2.0
    min_pitch_deg: float = -10.0
    max_pitch_deg: float = 25.0
    max_pitch_angle_deg: float = 30.0  # stick full travel (INAV max_angle_inclination_pit)
    max_roll_angle_deg: float = 55.0
    max_alt_loss_m: float = 8.0
    max_bank_error_deg: float = 25.0
    floor_agl_m: float = 15.0
    settle_s: float = 8.0  # from POSHOLD's loiter bank into the orbit: no departure checks
    idle_timeout_s: float = 40.0  # at idle: stall by then, or stop
    recover_pitch_deg: float = -5.0  # until back at recovered_tas_ms
    recover_climb_pitch_deg: float = 10.0  # then climb until the sink stops
    recover_throttle_us: float = 1800.0
    recovered_tas_ms: float = 20.0
    recover_s: float = 5.0  # at least this long, and until climbing again
    recover_timeout_s: float = 20.0


@dataclass(frozen=True, slots=True)
class SpeedPoint:
    throttle_us: float
    tas_ms: float
    pitch_deg: float
    vs_ms: float
    alt_error_m: float


class _Stage(Enum):
    SWEEP = "sweep"
    RECOVER = "recover"
    DONE = "done"


@dataclass
class SlowFlight:
    config: SlowFlightConfig = field(default_factory=SlowFlightConfig)
    points: list[SpeedPoint] = field(default_factory=list)
    events: list[tuple[float, str]] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    _stage: _Stage = _Stage.SWEEP
    _target_alt: float | None = None
    _integral: float = 0.0
    _last_t: float | None = None
    _step: int = 0
    _window: list[Observation] = field(default_factory=list)
    _min_tas_idle: float = float("inf")
    _recover_t: float = 0.0

    def _throttle(self, step: int) -> float:
        c = self.config
        return max(LOW, c.start_us - step * c.step_us)

    def _pitch_us(self, nose_up_deg: float) -> float:
        return MID - stick_for_angle(nose_up_deg, self.config.max_pitch_angle_deg)

    def _roll_us(self, bank_right_deg: float) -> float:
        return MID + stick_for_angle(bank_right_deg, self.config.max_roll_angle_deg)

    def _command(self, throttle: float, pitch_deg: float, bank_deg: float) -> RcCommand:
        return RcCommand(
            arm=True,
            throttle=throttle,
            pitch=self._pitch_us(pitch_deg),
            roll=self._roll_us(bank_deg),
            mode=FlightMode.ANGLE,
        )

    def _recover(self, t_s: float, why: str) -> None:
        self.events.append((t_s, f"recover: {why}"))
        self._stage, self._recover_t = _Stage.RECOVER, t_s

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        """``t`` is seconds since T0. Returns None when finished."""
        c = self.config
        if self._stage is _Stage.DONE:
            return None
        if self._target_alt is None:
            self._target_alt = obs.elevation_m
            self.events.append((obs.t_s, f"slow flight: hold {obs.elevation_m:.0f} m MSL"))
        dt = 0.0 if self._last_t is None else max(0.0, obs.t_s - self._last_t)
        self._last_t = obs.t_s

        if self._stage is _Stage.RECOVER:
            elapsed = obs.t_s - self._recover_t
            if (elapsed >= c.recover_s and obs.tas_ms >= c.recovered_tas_ms and obs.vs_ms > 0) or (
                elapsed >= c.recover_timeout_s
            ):
                self.metrics["recovery_s"] = elapsed
                self.events.append((obs.t_s, f"recovered at {obs.tas_ms:.1f} m/s"))
                self._stage = _Stage.DONE
                return None
            fast = obs.tas_ms >= c.recovered_tas_ms
            pitch = c.recover_climb_pitch_deg if fast else c.recover_pitch_deg
            return self._command(c.recover_throttle_us, pitch, 0.0)

        if obs.agl_m < c.floor_agl_m:
            self._recover(obs.t_s, f"below the {c.floor_agl_m:.0f} m floor")
            return self._command(c.recover_throttle_us, c.recover_pitch_deg, 0.0)

        idle_step = math.ceil((c.start_us - LOW) / c.step_us)
        step = min(int(t // c.step_s), idle_step)
        if step != self._step:
            self._close_step()
            self._step = step
        throttle = self._throttle(step)
        alt_error = self._target_alt - obs.elevation_m
        at_idle = throttle <= LOW

        if at_idle:
            self._min_tas_idle = min(self._min_tas_idle, obs.tas_ms)
        departed = alt_error > c.max_alt_loss_m or (
            abs(obs.roll_deg - c.orbit_bank_deg) > c.max_bank_error_deg
        )
        if t >= c.settle_s and departed:
            what = "altitude lost" if alt_error > c.max_alt_loss_m else "wing drop"
            self.metrics["departure_throttle_us"] = throttle
            self.metrics["departure_tas_ms"] = obs.tas_ms
            if at_idle:
                self.metrics["stall_tas_ms"] = self._min_tas_idle
            self._recover(obs.t_s, f"{what} at {throttle:.0f} us, {obs.tas_ms:.1f} m/s")
            return self._command(c.recover_throttle_us, c.recover_pitch_deg, 0.0)
        if at_idle and t - idle_step * c.step_s > c.idle_timeout_s:
            self.metrics["idle_min_tas_ms"] = self._min_tas_idle
            self._recover(obs.t_s, f"no departure within {c.idle_timeout_s:.0f} s at idle")
            return self._command(c.recover_throttle_us, c.recover_pitch_deg, 0.0)

        self._window.append(obs)
        self._integral += alt_error * dt
        limit = c.max_pitch_deg / max(c.alt_ki_deg_per_m_s, 1e-9)
        self._integral = max(-limit, min(limit, self._integral))
        pitch = (
            c.alt_kp_deg_per_m * alt_error
            + c.alt_ki_deg_per_m_s * self._integral
            - c.vs_kd_deg_per_ms * obs.vs_ms
        )
        pitch = max(c.min_pitch_deg, min(c.max_pitch_deg, pitch))
        return self._command(throttle, pitch, c.orbit_bank_deg)

    def _close_step(self) -> None:
        """Average the end of the step that just finished into one speed point."""
        if not self._window or self._target_alt is None:
            return
        end = self._window[-1].t_s
        tail = [o for o in self._window if o.t_s >= end - self.config.average_s]
        n = len(tail)
        self.points.append(
            SpeedPoint(
                throttle_us=self._throttle(self._step),
                tas_ms=sum(o.tas_ms for o in tail) / n,
                pitch_deg=sum(o.pitch_deg for o in tail) / n,
                vs_ms=sum(o.vs_ms for o in tail) / n,
                alt_error_m=self._target_alt - sum(o.elevation_m for o in tail) / n,
            )
        )
        self._window.clear()


@dataclass(frozen=True, slots=True)
class GlideConfig:
    pitches_deg: tuple[float, ...] = (0.0, 3.0, 6.0, 9.0)  # nav_fw_land_glide_pitch candidates
    step_s: float = 10.0
    average_s: float = 4.0
    orbit_bank_deg: float = -20.0
    max_pitch_angle_deg: float = 30.0
    max_roll_angle_deg: float = 55.0
    min_tas_ms: float = 11.0  # E0: the wing mushes near 12.6-13 m/s in a 15 deg bank
    max_bank_error_deg: float = 25.0
    settle_s: float = 8.0
    floor_agl_m: float = 30.0
    recover_throttle_us: float = 1800.0
    recover_pitch_deg: float = -5.0
    recover_climb_pitch_deg: float = 10.0
    recovered_tas_ms: float = 20.0
    recover_s: float = 5.0
    recover_timeout_s: float = 20.0


@dataclass(frozen=True, slots=True)
class GlidePoint:
    pitch_cmd_deg: float
    tas_ms: float
    pitch_deg: float
    vs_ms: float
    glide_ratio: float  # horizontal distance per metre of height lost


@dataclass
class GlideSweep:
    """E0b: motor at idle, a fixed pitch per step, as INAV's landing glide.

    Each step holds one candidate ``nav_fw_land_glide_pitch`` for ``step_s``
    in a gentle orbit; its last ``average_s`` give the airspeed and sink the
    landing would touch down with. Recovers (full throttle, then climb) below
    ``floor_agl_m``, below ``min_tas_ms`` or on a wing drop, and at the end.
    """

    config: GlideConfig = field(default_factory=GlideConfig)
    points: list[GlidePoint] = field(default_factory=list)
    events: list[tuple[float, str]] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    _step: int = 0
    _window: list[Observation] = field(default_factory=list)
    _recover_t: float | None = None
    _done: bool = False

    def _command(self, throttle: float, pitch_deg: float, bank_deg: float) -> RcCommand:
        c = self.config
        return RcCommand(
            arm=True,
            throttle=throttle,
            pitch=MID - stick_for_angle(pitch_deg, c.max_pitch_angle_deg),
            roll=MID + stick_for_angle(bank_deg, c.max_roll_angle_deg),
            mode=FlightMode.ANGLE,
        )

    def _recover(self, obs: Observation, why: str) -> RcCommand:
        self.events.append((obs.t_s, f"recover: {why}"))
        self._recover_t = obs.t_s
        return self._command(self.config.recover_throttle_us, self.config.recover_pitch_deg, 0.0)

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        c = self.config
        if self._done:
            return None
        if self._recover_t is not None:
            elapsed = obs.t_s - self._recover_t
            if (elapsed >= c.recover_s and obs.tas_ms >= c.recovered_tas_ms and obs.vs_ms > 0) or (
                elapsed >= c.recover_timeout_s
            ):
                self.metrics["recovery_s"] = elapsed
                self.events.append((obs.t_s, f"recovered at {obs.tas_ms:.1f} m/s"))
                self._done = True
                return None
            fast = obs.tas_ms >= c.recovered_tas_ms
            pitch = c.recover_climb_pitch_deg if fast else c.recover_pitch_deg
            return self._command(c.recover_throttle_us, pitch, 0.0)
        step = int(t // c.step_s)
        if step != self._step:
            self._close_step()
            self._step = step
        if step >= len(c.pitches_deg):
            self.events.append((obs.t_s, "glide sweep done"))
            return self._recover(obs, "end of the sweep")
        if obs.agl_m < c.floor_agl_m:
            return self._recover(obs, f"below the {c.floor_agl_m:.0f} m floor")
        if t >= c.settle_s and (
            obs.tas_ms < c.min_tas_ms or abs(obs.roll_deg - c.orbit_bank_deg) > c.max_bank_error_deg
        ):
            self.metrics["departure_pitch_deg"] = c.pitches_deg[step]
            self.metrics["departure_tas_ms"] = obs.tas_ms
            return self._recover(obs, f"{obs.tas_ms:.1f} m/s, bank {obs.roll_deg:+.0f}")
        self._window.append(obs)
        return self._command(LOW, c.pitches_deg[step], c.orbit_bank_deg)

    def _close_step(self) -> None:
        if not self._window:
            return
        end = self._window[-1].t_s
        tail = [o for o in self._window if o.t_s >= end - self.config.average_s]
        n = len(tail)
        tas = sum(o.tas_ms for o in tail) / n
        vs = sum(o.vs_ms for o in tail) / n
        horizontal = math.sqrt(max(tas * tas - vs * vs, 0.0))
        self.points.append(
            GlidePoint(
                pitch_cmd_deg=self.config.pitches_deg[self._step],
                tas_ms=tas,
                pitch_deg=sum(o.pitch_deg for o in tail) / n,
                vs_ms=vs,
                glide_ratio=horizontal / -vs if vs < -0.05 else float("inf"),
            )
        )
        self._window.clear()
