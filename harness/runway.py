"""The standard run sequence: arm on the runway, take off, hand over, establish.

Steps 1 to 9 of the standard run sequence in ``docs/requirements.md``
(SYS-SCN-005, SYS-SCN-006, TC-002). The harness flies the takeoff through
the RC link as a pilot would, watching X-Plane truth; truth reaches the FC
only through the normal sensor path, and the sequence only moves sticks and
switches (``RcCommand``).

Pure logic: :meth:`RunwaySequence.step` takes one :class:`Observation` per
bridge tick and returns the transmitter state to hold. No I/O, no clock of
its own, so it is tested offline with scripted observations.

A gate that is missed ends the run as INVALID (the test never started) and
disarms. Numbers marked (guess) in the requirements are config values here,
to be tuned on the first flights (TC-002).

Stick conventions (INAV 10 ``pid.c``): in ANGLE the roll and pitch sticks
set an angle target, ``(us - 1500) / 500 * max_angle_inclination``, with a
positive pitch target meaning nose down, so nose-up is below 1500 us. The
control check (step 3b) confirms on the bench that each stick moves the
X-Plane control the right way before the aircraft rolls.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum

from harness.rc_map import LOW, MID, FlightMode, NavMode, RcCommand

__all__ = [
    "ARMING_BLOCKERS",
    "Observation",
    "Phase",
    "RunwayConfig",
    "RunwaySequence",
    "Verdict",
    "arming_blockers",
    "distance_m",
]

ANGLE_BOX = 1

# INAV 10 runtime_config.h: ARMING_DISABLED_ALL_FLAGS, bit -> CLI name.
ARMING_BLOCKERS: dict[int, str] = {
    6: "GEOZONE",
    7: "FS",
    8: "ANGLE",
    9: "CAL",
    10: "OVRLD",
    11: "NAV",
    12: "COMPASS",
    13: "ACC",
    14: "ARMSW",
    15: "HWFAIL",
    16: "BOXFS",
    18: "RX",
    19: "THR",
    20: "CLI",
    21: "CMS",
    22: "OSD",
    23: "ROLL/PITCH",
    24: "AUTOTRIM",
    25: "OOM",
    26: "SETTINGFAIL",
    27: "PWMOUT",
    28: "NOPREARM",
    29: "DSHOTBEEPER",
    30: "LANDED",
}
BLOCKER_MASK = sum(1 << bit for bit in ARMING_BLOCKERS)


def arming_blockers(flags: int) -> list[str]:
    """Names of the arming blockers set in ``flags``, as INAV's ``status`` prints them."""
    return [name for bit, name in ARMING_BLOCKERS.items() if flags >> bit & 1]


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine, spherical Earth)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6_371_000.0 * math.asin(math.sqrt(a))


def _wrap180(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


def _clamp(x: float, limit: float) -> float:
    return max(-limit, min(limit, x))


class Phase(Enum):
    PREARM = "prearm"
    ARM = "arm"
    CONTROL_CHECK = "control_check"
    TAKEOFF_ROLL = "takeoff_roll"
    CLIMB = "climb"
    HANDOVER = "handover"
    ESTABLISH = "establish"
    TEST = "test"
    END = "end"
    DONE = "done"


class Verdict(Enum):
    RUNNING = "RUNNING"
    COMPLETE = "COMPLETE"  # sequence ran to its end; grading is separate
    INVALID = "INVALID"  # a gate was missed: the test never started (SYS-SCN-006)


@dataclass(frozen=True, slots=True)
class Observation:
    """One bridge tick, as the sequence sees it."""

    t_s: float  # host clock, seconds
    lat_deg: float
    lon_deg: float
    agl_m: float
    tas_ms: float
    groundspeed_ms: float
    heading_deg: float
    roll_deg: float
    pitch_deg: float  # X-Plane sign: positive nose up
    armed: bool  # MSP_SIMULATOR reply, every tick
    yoke_roll: float  # X-Plane controls the FC drives: +1 right, pull, right rudder
    yoke_pitch: float
    yoke_yaw: float
    arming_flags: int | None  # MSP2_INAV_STATUS, polled; None until the first reply
    active_modes: frozenset[int] | None  # permanent box IDs; None if unknown
    hitl: bool | None


@dataclass(frozen=True, slots=True)
class RunwayConfig:
    """Sequence parameters. (guess) values come from the requirements, to tune in TC-002."""

    start_mode: NavMode = NavMode.POSHOLD
    prearm_timeout_s: float = 30.0
    ready_hold_s: float = 1.0  # arming gate must hold this long (status is polled)
    arm_timeout_s: float = 1.0  # TC-002: armed within 1 s
    # Control check: each stick half deflected for this long, then the X-Plane
    # control it drives must have moved at least ``check_min_ratio`` the right way.
    # A direction check: on the ground the yaw rate loop gave only +0.15 (first
    # flight, 17 Dec 2026), while pitch and roll saturate at +1.0.
    check_step_s: float = 0.6
    check_deflection_us: float = 250.0
    check_min_ratio: float = 0.05
    takeoff_throttle_us: float = 2000.0
    throttle_ramp_s: float = 1.0
    rotate_tas_ms: float = 14.0  # (guess)
    max_roll_distance_m: float = 300.0  # (guess)
    roll_timeout_s: float = 30.0
    max_heading_error_deg: float = 30.0  # on the runway: more means it left the runway
    yaw_us_per_deg: float = 20.0  # runway steering, yaw stick per degree of heading error
    yaw_limit_us: float = 300.0
    climb_pitch_deg: float = 15.0  # (guess)
    max_pitch_angle_deg: float = 30.0  # INAV max_angle_inclination_pit (default 300)
    max_roll_angle_deg: float = 55.0  # INAV max_angle_inclination_rll (baseline 550)
    bank_per_deg: float = 1.0  # climb heading hold: bank per degree of heading error
    max_climb_bank_deg: float = 20.0
    liftoff_agl_m: float = 1.0
    max_bank_after_liftoff_deg: float = 30.0  # TC-002
    handover_agl_m: float = 30.0  # (guess)
    climb_timeout_s: float = 40.0
    nav_throttle_us: float = MID  # at or below mid
    handover_timeout_s: float = 3.0
    at_rest_agl_m: float = 2.0  # start gate: on the ground
    ground_contact_agl_m: float = 0.5  # after liftoff: below this is ground contact
    alt_tolerance_m: float = 10.0
    # Not stalled, not diving. First flight (17 Dec 2026): POSHOLD loiters at
    # 30-33 m/s TAS with nav_fw_cruise_thr = 1600, so the guessed 10-30 was too tight.
    airspeed_band_ms: tuple[float, float] = (12.0, 40.0)
    establish_hold_s: float = 10.0  # (guess)
    establish_timeout_s: float = 90.0  # from arming (guess)
    test_s: float = 60.0  # fly this long after T0 (no fault schedule yet)
    disarm_timeout_s: float = 2.0


@dataclass
class _Check:
    name: str
    command: RcCommand
    axis: str  # Observation attribute that must go positive


@dataclass
class RunwaySequence:
    config: RunwayConfig = field(default_factory=RunwayConfig)
    phase: Phase = Phase.PREARM
    verdict: Verdict = Verdict.RUNNING
    reason: str = ""
    events: list[tuple[float, str]] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    t0_s: float | None = None
    _phase_start: float | None = None
    _ready_since: float | None = None
    _in_band_since: float | None = None
    _arm_t: float = 0.0
    _runway_heading: float = 0.0
    _start_pos: tuple[float, float] = (0.0, 0.0)
    _airborne: bool = False
    _checks_judged: int = 0
    _test_agl: float = 0.0
    _cmd: RcCommand = field(default_factory=RcCommand)

    @property
    def done(self) -> bool:
        return self.phase is Phase.DONE

    def step(self, obs: Observation) -> RcCommand:
        """Advance on one observation; return the transmitter state to hold."""
        if self._phase_start is None:
            self._phase_start = obs.t_s
            if obs.agl_m > self.config.at_rest_agl_m or obs.groundspeed_ms > 2.0:
                self._invalid(obs.t_s, f"not at rest on the ground (AGL {obs.agl_m:.1f} m)")
        handler = {
            Phase.PREARM: self._prearm,
            Phase.ARM: self._arm,
            Phase.CONTROL_CHECK: self._control_check,
            Phase.TAKEOFF_ROLL: self._takeoff_roll,
            Phase.CLIMB: self._climb,
            Phase.HANDOVER: self._handover,
            Phase.ESTABLISH: self._establish,
            Phase.TEST: self._test,
            Phase.END: self._end,
            Phase.DONE: self._done,
        }[self.phase]
        self._cmd = handler(obs, obs.t_s - self._phase_start)
        return self._cmd

    # --- helpers ---

    def _event(self, t_s: float, msg: str) -> None:
        self.events.append((t_s, msg))

    def _goto(self, t_s: float, phase: Phase) -> None:
        self._event(t_s, f"phase {self.phase.value} -> {phase.value}")
        self.phase = phase
        self._phase_start = t_s

    def abort(self, t_s: float, reason: str) -> None:
        """End the run as INVALID from outside (RC link watchdog, operator)."""
        if self.phase not in (Phase.END, Phase.DONE):
            self._invalid(t_s, reason)

    def _invalid(self, t_s: float, reason: str) -> None:
        if self.verdict is Verdict.RUNNING:
            self.verdict, self.reason = Verdict.INVALID, reason
            self._event(t_s, f"INVALID: {reason}")
        self._goto(t_s, Phase.END)

    def _distance(self, obs: Observation) -> float:
        return distance_m(*self._start_pos, obs.lat_deg, obs.lon_deg)

    def _heading_error(self, obs: Observation) -> float:
        return _wrap180(self._runway_heading - obs.heading_deg)

    def _pitch_us(self, nose_up_deg: float) -> float:
        # Nose-up is below 1500 us (positive INAV pitch target = nose down).
        return MID - nose_up_deg / self.config.max_pitch_angle_deg * 500.0

    def _roll_us(self, bank_right_deg: float) -> float:
        return MID + bank_right_deg / self.config.max_roll_angle_deg * 500.0

    def _airborne_checks(self, obs: Observation) -> bool:
        """After liftoff: no ground contact. Returns False if the run went INVALID."""
        if obs.agl_m < self.config.ground_contact_agl_m:
            self._invalid(obs.t_s, f"ground contact after liftoff (AGL {obs.agl_m:.1f} m)")
            return False
        return True

    # --- phases ---

    def _prearm(self, obs: Observation, t: float) -> RcCommand:
        """Step 1-2: safe defaults until the only thing between us and ARMED is the switch."""
        blockers = arming_blockers(obs.arming_flags) if obs.arming_flags is not None else ["?"]
        modes = obs.active_modes
        ready = (
            not blockers
            and obs.hitl is True
            and modes is not None
            and ANGLE_BOX in modes
            and not modes & {m.value for m in NavMode}
        )
        if ready:
            if self._ready_since is None:
                self._ready_since = obs.t_s
            if obs.t_s - self._ready_since >= self.config.ready_hold_s:
                self._event(obs.t_s, "ready to arm: no blockers, ANGLE, HITL")
                self._goto(obs.t_s, Phase.ARM)
        else:
            self._ready_since = None
            if t > self.config.prearm_timeout_s:
                why = ", ".join(blockers) if blockers else "no ANGLE/HITL or a nav mode active"
                self._invalid(obs.t_s, f"not ready to arm after {t:.0f} s: {why}")
        return RcCommand()

    def _arm(self, obs: Observation, t: float) -> RcCommand:
        """Step 3: CH5 high; ARMED within 1 s."""
        if obs.armed:
            self._arm_t = obs.t_s
            self.metrics["arm_latency_s"] = t
            self._event(obs.t_s, f"ARMED after {t:.2f} s")
            self._goto(obs.t_s, Phase.CONTROL_CHECK)
        elif t > self.config.arm_timeout_s:
            self._invalid(obs.t_s, f"not armed {t:.1f} s after the ARM switch")
        return RcCommand(arm=True)

    def _checks(self) -> list[_Check]:
        d = self.config.check_deflection_us
        return [
            _Check("pitch up", RcCommand(arm=True, pitch=MID - d), "yoke_pitch"),
            _Check("roll right", RcCommand(arm=True, roll=MID + d), "yoke_roll"),
            _Check("yaw right", RcCommand(arm=True, yaw=MID + d), "yoke_yaw"),
        ]

    def _control_check(self, obs: Observation, t: float) -> RcCommand:
        """Step 3b: each stick moves its X-Plane control the right way, throttle closed."""
        if not obs.armed:
            self._invalid(obs.t_s, "disarmed during the control check")
            return RcCommand()
        checks = self._checks()
        index = int(t // self.config.check_step_s)
        if self._checks_judged < index <= len(checks):
            # The previous step just ended: judge it on this observation.
            done = checks[index - 1]
            self._checks_judged = index
            value = float(getattr(obs, done.axis))
            self.metrics[f"check_{done.axis}"] = value
            if value < self.config.check_min_ratio:
                self._invalid(obs.t_s, f"control check: {done.name} gave {done.axis} {value:+.2f}")
                return RcCommand()
            self._event(obs.t_s, f"control check: {done.name} ok ({done.axis} {value:+.2f})")
        if index < len(checks):
            return checks[index].command
        if t >= (len(checks) + 1) * self.config.check_step_s:  # one step centred, then roll
            self._runway_heading = obs.heading_deg
            self._start_pos = (obs.lat_deg, obs.lon_deg)
            self._event(obs.t_s, f"brake release, runway heading {obs.heading_deg:.1f}")
            self._goto(obs.t_s, Phase.TAKEOFF_ROLL)
        return RcCommand(arm=True)

    def _takeoff_roll(self, obs: Observation, t: float) -> RcCommand:
        """Step 4: throttle up, yaw stick holds the runway heading, wings level."""
        c = self.config
        err = self._heading_error(obs)
        dist = self._distance(obs)
        if obs.tas_ms >= c.rotate_tas_ms:
            self.metrics["rotate_distance_m"] = dist
            self._event(obs.t_s, f"rotate at {obs.tas_ms:.1f} m/s after {dist:.0f} m")
            self._goto(obs.t_s, Phase.CLIMB)
        elif dist > c.max_roll_distance_m:
            self._invalid(obs.t_s, f"no rotation speed within {c.max_roll_distance_m:.0f} m")
        elif t > c.roll_timeout_s:
            self._invalid(obs.t_s, f"no rotation speed within {c.roll_timeout_s:.0f} s")
        elif abs(err) > c.max_heading_error_deg:
            self._invalid(obs.t_s, f"left the runway heading by {err:+.0f} deg")
        ramp = min(1.0, t / c.throttle_ramp_s) if c.throttle_ramp_s > 0 else 1.0
        throttle = LOW + (c.takeoff_throttle_us - LOW) * ramp
        yaw = MID + _clamp(c.yaw_us_per_deg * err, c.yaw_limit_us)
        return RcCommand(arm=True, throttle=throttle, yaw=yaw)

    def _climb(self, obs: Observation, t: float) -> RcCommand:
        """Step 5: climb angle on the pitch stick, roll stick holds the runway heading."""
        c = self.config
        if not self._airborne and obs.agl_m >= c.liftoff_agl_m:
            self._airborne = True
            self.metrics["liftoff_distance_m"] = self._distance(obs)
            self._event(obs.t_s, f"liftoff after {self.metrics['liftoff_distance_m']:.0f} m")
        if self._airborne:
            bank = abs(obs.roll_deg)
            self.metrics["max_bank_after_liftoff_deg"] = max(
                bank, self.metrics.get("max_bank_after_liftoff_deg", 0.0)
            )
            if bank > c.max_bank_after_liftoff_deg:
                self._invalid(obs.t_s, f"bank {obs.roll_deg:+.0f} deg after liftoff")
                return RcCommand()
            if not self._airborne_checks(obs):
                return RcCommand()
        if obs.agl_m >= c.handover_agl_m:
            self._test_agl = obs.agl_m
            self._event(obs.t_s, f"handover at {obs.agl_m:.0f} m AGL, {obs.tas_ms:.1f} m/s")
            self._goto(obs.t_s, Phase.HANDOVER)
        elif t > c.climb_timeout_s:
            self._invalid(
                obs.t_s, f"not at {c.handover_agl_m:.0f} m AGL within {c.climb_timeout_s:.0f} s"
            )
        bank = _clamp(c.bank_per_deg * self._heading_error(obs), c.max_climb_bank_deg)
        return RcCommand(
            arm=True,
            throttle=c.takeoff_throttle_us,
            pitch=self._pitch_us(c.climb_pitch_deg),
            roll=self._roll_us(bank),
        )

    def _nav_command(self) -> RcCommand:
        return RcCommand(
            arm=True,
            throttle=self.config.nav_throttle_us,
            mode=FlightMode.ANGLE,
            nav=self.config.start_mode,
        )

    def _mode_active(self, obs: Observation) -> bool:
        return obs.active_modes is not None and self.config.start_mode.value in obs.active_modes

    def _handover(self, obs: Observation, t: float) -> RcCommand:
        """Step 6: sticks centred, nav throttle, start mode on; FC reports the mode."""
        if not self._airborne_checks(obs):
            return RcCommand()
        if self._mode_active(obs):
            self._event(obs.t_s, f"FC in NAV {self.config.start_mode.name}")
            self._goto(obs.t_s, Phase.ESTABLISH)
        elif t > self.config.handover_timeout_s:
            self._invalid(obs.t_s, f"FC not in NAV {self.config.start_mode.name} after {t:.1f} s")
        return self._nav_command()

    def _establish(self, obs: Observation, t: float) -> RcCommand:
        """Step 7: mode on, altitude and airspeed in band for a while: that moment is T0."""
        c = self.config
        if not self._airborne_checks(obs):
            return RcCommand()
        lo, hi = c.airspeed_band_ms
        in_band = (
            self._mode_active(obs)
            and abs(obs.agl_m - self._test_agl) <= c.alt_tolerance_m
            and lo <= obs.tas_ms <= hi
        )
        if not in_band:
            self._in_band_since = None
        elif self._in_band_since is None:
            self._in_band_since = obs.t_s
        if self._in_band_since is not None and obs.t_s - self._in_band_since >= c.establish_hold_s:
            self.t0_s = obs.t_s
            self.metrics["established_after_arm_s"] = obs.t_s - self._arm_t
            self._event(obs.t_s, f"T0: established at {obs.agl_m:.0f} m AGL, {obs.tas_ms:.1f} m/s")
            self._goto(obs.t_s, Phase.TEST)
        elif obs.t_s - self._arm_t > c.establish_timeout_s:
            self._invalid(
                obs.t_s, f"not established within {c.establish_timeout_s:.0f} s of arming"
            )
        return self._nav_command()

    def _test(self, obs: Observation, t: float) -> RcCommand:
        """Step 8: no fault schedule yet; fly the start mode for ``test_s``."""
        if not self._airborne_checks(obs):
            return RcCommand()
        if t >= self.config.test_s:
            self.verdict = Verdict.COMPLETE
            self._event(obs.t_s, f"test time over ({t:.0f} s after T0)")
            self._goto(obs.t_s, Phase.END)
        return self._nav_command()

    def _end(self, obs: Observation, t: float) -> RcCommand:
        """Step 9: disarm and wait for the FC to report it."""
        if not obs.armed:
            self._event(obs.t_s, "disarmed")
            self._goto(obs.t_s, Phase.DONE)
        elif t > self.config.disarm_timeout_s:
            self._event(obs.t_s, "FC still armed after the disarm timeout")
            self._goto(obs.t_s, Phase.DONE)
        return RcCommand()

    def _done(self, obs: Observation, t: float) -> RcCommand:
        return RcCommand()
