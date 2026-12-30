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
from typing import Protocol

from bridge.fc_status import ARMING_BLOCKERS, arming_blockers
from harness.rc_map import LOW, MID, FlightMode, NavMode, RcCommand, stick_for_angle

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
FAILSAFE_BOX = 27
HOVER_ABOVE_HOME = 13  # navSystemStatus_State_e
LAND_IN_PROGRESS = 9
LAND_SETTLE = 11  # RTH circling above home before its landing (nav_rth_fs_landing_delay)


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
    GROUND = "ground"  # optional arming checks on the runway (TC-107)
    ARM = "arm"
    CONTROL_CHECK = "control_check"
    TAKEOFF_ROLL = "takeoff_roll"
    CLIMB = "climb"
    HANDOVER = "handover"
    ESTABLISH = "establish"
    TEST = "test"
    LAND = "land"
    END = "end"
    DONE = "done"


class Verdict(Enum):
    RUNNING = "RUNNING"
    COMPLETE = "COMPLETE"  # sequence ran to its end; grading is separate
    # a gate was missed, so the test never started (SYS-SCN-006), or the loop was
    # too slow to trust the result (SYS-BRG-003)
    INVALID = "INVALID"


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
    elevation_m: float = 0.0  # truth MSL altitude of the aircraft
    vs_ms: float = 0.0  # truth vertical speed, positive up
    vel_north_ms: float = 0.0  # truth ground velocity
    vel_east_ms: float = 0.0
    # MSP_NAV_STATUS, polled; -1 until the first reply
    nav_state: int = -1
    nav_wp_number: int = -1  # waypoint INAV is flying to, from 1
    nav_error: int = -1


@dataclass(frozen=True, slots=True)
class RunwayConfig:
    """Sequence parameters. (guess) values come from the requirements, to tune in TC-002."""

    start_mode: NavMode = NavMode.POSHOLD
    # After a failsafe landing INAV blocks arming (FS) until it has had 30 s of
    # good RC (failsafe.c, PERIOD_OF_30_SECONDS); 30 s here missed it by a hair
    # after every TC-101 run (suite first-hour, 17 Dec 2026).
    prearm_timeout_s: float = 45.0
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
    # Angles are ANGLE-mode targets after rc_expo (stick_for_angle). Before E0
    # (17 Dec 2026) the harness ignored expo; these keep TC-002's stick positions:
    # 12 deg = the old 15, 0.7 = expo's small-stick slope, 15 deg = the old 20.
    climb_pitch_deg: float = 12.0
    max_pitch_angle_deg: float = 30.0  # INAV max_angle_inclination_pit (default 300)
    max_roll_angle_deg: float = 55.0  # INAV max_angle_inclination_rll (baseline 550)
    bank_per_deg: float = 0.7  # climb heading hold: bank per degree of heading error
    max_climb_bank_deg: float = 15.0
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
    # Wind the test needs, speed and the true direction it blows from; None: any.
    # Measured from truth while establishing, and INVALID at T0 if it is not there:
    # setting it (D-047) is not proof that it blows. Calm (speed 0) has its own tolerance.
    wind: tuple[float, float] | None = None
    wind_tol_ms: float = 2.0
    wind_tol_deg: float = 30.0
    calm_ms: float = 1.0
    test_s: float = 60.0  # fly this long after T0 (no fault schedule yet)
    disarm_timeout_s: float = 5.0  # leaving failsafe first takes INAV up to a second
    rth_reselect_s: float = 1.0  # see _finish_test
    # Step 9 (SYS-SCN-007): "disarm" at once, or "land": NAV RTH with centred
    # sticks, so INAV flies its approach and disarms on landing detection.
    end_action: str = "disarm"
    rth_timeout_s: float = 3.0  # FC reports NAV RTH within this
    land_timeout_s: float = 420.0  # RTH to disarm; then the harness disarms (guess)
    stopped_gs_ms: float = 0.5
    # INAV may disarm a moment before that: a disarm below this speed counts as the stop
    disarm_stop_gs_ms: float = 1.0


def disarm_command() -> RcCommand:
    """ARM off with the roll stick moved.

    In failsafe INAV ignores the ARM switch until a stick is further from
    centre than ``failsafe_stick_threshold`` (default 50 us).
    """
    return RcCommand(roll=MID + 150)


class TestProgram(Protocol):
    """What step 8 flies after T0, in place of holding the start mode.

    A program may also have ``link_on`` (False: the pilot turns the
    transmitter off, an RC link fault), ``invalid_reason`` (non-empty when it
    ends: the run is INVALID), ``end_action`` (overrides the run's step 9
    when it is not None) and ``land_command`` (not None: INAV brings the aircraft
    down by itself, so the landing step holds this command instead of NAV RTH, and
    touching down is a landing, not a crash). The sequence reads them with
    ``getattr``.
    """

    events: list[tuple[float, str]]
    metrics: dict[str, float]

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        """``t`` is seconds since T0; None when the program is finished."""
        ...


@dataclass
class _Check:
    name: str
    command: RcCommand
    axis: str  # Observation attribute that must go positive


@dataclass
class RunwaySequence:
    config: RunwayConfig = field(default_factory=RunwayConfig)
    program: TestProgram | None = None
    # Runs on the runway once the FC is ready to arm, before step 3. When it
    # finishes the run ends (COMPLETE) unless ``fly_after_ground`` is set.
    ground: TestProgram | None = None
    fly_after_ground: bool = False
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
    _touchdown_t: float | None = None
    _stopped_t: float | None = None
    _cmd: RcCommand = field(default_factory=RcCommand)
    _ground_done: bool = False
    _reselect_rth: bool = False
    _wind_sum: tuple[float, float, int] = (0.0, 0.0, 0)  # east, north, samples

    @property
    def done(self) -> bool:
        return self.phase is Phase.DONE

    @property
    def link_on(self) -> bool:
        """Whether the transmitter should be on: a program may cut the link in
        steps 8 and 9; anywhere else, ending a run included, it is on, so the
        disarm reaches the FC."""
        if self.phase is Phase.GROUND and self.ground is not None:
            return bool(getattr(self.ground, "link_on", True))
        if self.program is None or self.phase not in (Phase.TEST, Phase.LAND):
            return True
        return bool(getattr(self.program, "link_on", True))

    def since_t0(self, now_s: float, landing: bool = False) -> float | None:
        """The clock timed faults run on: seconds after T0 in step 8, and with
        ``landing`` in the landing step too; None outside them."""
        phases = (Phase.TEST, Phase.LAND) if landing else (Phase.TEST,)
        return now_s - self.t0_s if self.phase in phases and self.t0_s is not None else None

    @property
    def _own_landing(self) -> RcCommand | None:
        cmd: RcCommand | None = getattr(self.program, "land_command", None)
        return cmd

    def step(self, obs: Observation) -> RcCommand:
        """Advance on one observation; return the transmitter state to hold."""
        if self._phase_start is None:
            self._phase_start = obs.t_s
            if obs.agl_m > self.config.at_rest_agl_m or obs.groundspeed_ms > 2.0:
                self._invalid(obs.t_s, f"not at rest on the ground (AGL {obs.agl_m:.1f} m)")
            elif obs.armed:  # left over from an aborted run; step 9 disarms it
                self._invalid(obs.t_s, "FC already armed at the start")
        handler = {
            Phase.PREARM: self._prearm,
            Phase.GROUND: self._ground,
            Phase.ARM: self._arm,
            Phase.CONTROL_CHECK: self._control_check,
            Phase.TAKEOFF_ROLL: self._takeoff_roll,
            Phase.CLIMB: self._climb,
            Phase.HANDOVER: self._handover,
            Phase.ESTABLISH: self._establish,
            Phase.TEST: self._test,
            Phase.LAND: self._land,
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

    def invalidate(self, reason: str) -> None:
        """Make a finished run INVALID: the rig was not fit to judge INAV, whatever
        the flight looked like. A run that is INVALID already keeps its first reason."""
        if self.verdict is not Verdict.INVALID:
            self.verdict, self.reason = Verdict.INVALID, reason
            self._event(self.events[-1][0] if self.events else 0.0, f"INVALID: {reason}")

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
        return MID - stick_for_angle(nose_up_deg, self.config.max_pitch_angle_deg)

    def _roll_us(self, bank_right_deg: float) -> float:
        return MID + stick_for_angle(bank_right_deg, self.config.max_roll_angle_deg)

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
        if obs.agl_m > self.config.at_rest_agl_m:
            self._invalid(obs.t_s, f"off the ground before arming (AGL {obs.agl_m:.1f} m)")
            return disarm_command()
        ready = (
            not blockers
            and not obs.armed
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
                if self.ground is not None and not self._ground_done:
                    self._goto(obs.t_s, Phase.GROUND)
                else:
                    self._goto(obs.t_s, Phase.ARM)
        else:
            self._ready_since = None
            if t > self.config.prearm_timeout_s:
                why = ", ".join(blockers) if blockers else "no ANGLE/HITL or a nav mode active"
                self._invalid(obs.t_s, f"not ready to arm after {t:.0f} s: {why}")
        return RcCommand()

    def _ground(self, obs: Observation, t: float) -> RcCommand:
        """Ground checks on the runway (TC-107), then the run ends or goes on to arm."""
        assert self.ground is not None
        seen = len(self.ground.events)
        cmd = self.ground.step(obs, t)
        self.events += self.ground.events[seen:]
        self.metrics.update(self.ground.metrics)
        if cmd is not None:
            return cmd
        self._ground_done = True
        self._ready_since = None
        if self.fly_after_ground:
            self._goto(obs.t_s, Phase.PREARM)
        else:
            self.verdict = Verdict.COMPLETE
            self._goto(obs.t_s, Phase.END)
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
        h = math.radians(obs.heading_deg)
        east, north, n = self._wind_sum
        self._wind_sum = (east + obs.vel_east_ms - obs.tas_ms * math.sin(h),
                          north + obs.vel_north_ms - obs.tas_ms * math.cos(h), n + 1)  # fmt: skip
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
            wrong = self._judge_wind()
            if wrong:
                self._invalid(obs.t_s, wrong)
                return self._nav_command()
            self._event(obs.t_s, f"T0: established at {obs.agl_m:.0f} m AGL, {obs.tas_ms:.1f} m/s")
            self._goto(obs.t_s, Phase.TEST)
        elif obs.t_s - self._arm_t > c.establish_timeout_s:
            self._invalid(
                obs.t_s, f"not established within {c.establish_timeout_s:.0f} s of arming"
            )
        return self._nav_command()

    def _judge_wind(self) -> str:
        """Record the mean wind since the handover; why it is not the wanted one, or ""."""
        c = self.config
        east, north, n = self._wind_sum
        speed = math.hypot(east, north) / n
        from_deg = math.degrees(math.atan2(-east, -north)) % 360.0
        self.metrics.update(wind_ms=speed, wind_from_deg=from_deg)
        if c.wind is None:
            return ""
        want, want_from = c.wind
        if want == 0.0:
            ok, wanted = speed <= c.calm_ms, "calm"
        else:
            ok = (abs(speed - want) <= c.wind_tol_ms
                  and abs(_wrap180(from_deg - want_from)) <= c.wind_tol_deg)  # fmt: skip
            wanted = f"{want:.0f} m/s from {want_from:.0f}"
        return "" if ok else f"wind {speed:.1f} m/s from {from_deg:.0f}, test needs {wanted}"

    def _test(self, obs: Observation, t: float) -> RcCommand:
        """Step 8: the test program, or else hold the start mode for ``test_s``."""
        if self._own_landing is not None and obs.agl_m < self.config.ground_contact_agl_m:
            self._event(obs.t_s, "on the ground before INAV reported a landing")
            self._goto(obs.t_s, Phase.LAND)
            return self._land(obs, 0.0)
        if not self._airborne_checks(obs):
            return RcCommand()
        if self.program is not None:
            seen = len(self.program.events)
            cmd = self.program.step(obs, t)
            self.events += self.program.events[seen:]
            self.metrics.update(self.program.metrics)
            if cmd is not None:
                return cmd
            reason = str(getattr(self.program, "invalid_reason", ""))
            if reason:
                self._invalid(obs.t_s, reason)
                return RcCommand()
            self._event(obs.t_s, f"test program finished ({t:.0f} s after T0)")
            return self._finish_test(obs)
        if t >= self.config.test_s:
            self._event(obs.t_s, f"test time over ({t:.0f} s after T0)")
            return self._finish_test(obs)
        return self._nav_command()

    def _finish_test(self, obs: Observation) -> RcCommand:
        action = getattr(self.program, "end_action", None) or self.config.end_action
        if action == "land":  # COMPLETE once the landing step ends
            self._goto(obs.t_s, Phase.LAND)
            if self._own_landing is not None:
                return self._own_landing
            # INAV's RTH in place of an interrupted mission ends in a loiter that
            # ignores the RTH switch (PR-003): leave RTH, then select it again.
            if obs.nav_state == HOVER_ABOVE_HOME:
                self._reselect_rth = True
                self._event(obs.t_s, "INAV loiters above home: leaving RTH to select it again")
                return self._nav_command()
            return self._land_command()
        self.verdict = Verdict.COMPLETE
        self._goto(obs.t_s, Phase.END)
        return self._nav_command()

    def _land_command(self) -> RcCommand:
        if self._own_landing is not None:
            return self._own_landing
        # Sticks centred: any roll or pitch input aborts INAV's landing.
        return RcCommand(arm=True, throttle=MID, mode=FlightMode.ANGLE, nav=NavMode.RTH)

    def _land(self, obs: Observation, t: float) -> RcCommand:
        """Step 9, landing: hold NAV RTH and let INAV land and disarm (SYS-SCN-007).

        Logs touchdown, bounce and rollout from truth for the grader (SYS-GRD-005).
        """
        c = self.config
        m = self.metrics
        if self._reselect_rth and t < c.rth_reselect_s:
            return self._nav_command()
        # Close to home INAV goes from RTH to its autoland, which is not mode
        # NAV RTH, faster than the modes are polled.
        in_rth = obs.nav_state == LAND_IN_PROGRESS or (
            obs.active_modes is not None and NavMode.RTH.value in obs.active_modes
        )
        if self._own_landing is None and t > c.rth_timeout_s and "rth_active_s" not in m:
            if in_rth:
                m["rth_active_s"] = t
            else:
                self._invalid(obs.t_s, f"FC not in NAV RTH {t:.1f} s after the switch")
                return RcCommand()
        if "rth_active_s" not in m and in_rth:
            m["rth_active_s"] = t
            self._event(obs.t_s, "FC in NAV RTH: INAV flies the landing")
        if not obs.armed:
            self._event(obs.t_s, "disarmed by the FC")
            m["disarmed_by_fc"] = 1.0
            m["land_time_s"] = t
            self.verdict = Verdict.COMPLETE
            if (
                self._touchdown_t is not None
                and self._stopped_t is None
                and obs.groundspeed_ms < c.disarm_stop_gs_ms
            ):
                self._mark_stopped(obs)
            if self._stopped_t is not None:
                m["disarm_after_stop_s"] = obs.t_s - self._stopped_t
            self._goto(obs.t_s, Phase.DONE)
            return RcCommand()
        if self._touchdown_t is None and obs.agl_m < c.ground_contact_agl_m:
            self._touchdown_t = obs.t_s
            m.update(
                touchdown_s=t,
                touchdown_lat=obs.lat_deg,
                touchdown_lon=obs.lon_deg,
                touchdown_tas_ms=obs.tas_ms,
                touchdown_gs_ms=obs.groundspeed_ms,
                touchdown_vs_ms=obs.vs_ms,
                touchdown_heading_deg=obs.heading_deg,
                touchdown_roll_deg=obs.roll_deg,
                touchdown_pitch_deg=obs.pitch_deg,
                bounce_max_agl_m=0.0,
            )
            self._event(
                obs.t_s,
                f"touchdown at {obs.groundspeed_ms:.1f} m/s ground speed, sink "
                f"{-obs.vs_ms:.1f} m/s, heading {obs.heading_deg:.0f}, bank {obs.roll_deg:+.0f}",
            )
        if self._touchdown_t is not None:
            m["bounce_max_agl_m"] = max(m["bounce_max_agl_m"], obs.agl_m)
            if self._stopped_t is None and obs.groundspeed_ms < c.stopped_gs_ms:
                self._mark_stopped(obs)
        if t > c.land_timeout_s:
            m["disarmed_by_fc"] = 0.0
            self.verdict = Verdict.COMPLETE  # graded as a failed landing, not INVALID
            self._event(obs.t_s, f"no FC disarm within {c.land_timeout_s:.0f} s: harness disarms")
            self._goto(obs.t_s, Phase.END)
            return RcCommand()
        return self._land_command()

    def _mark_stopped(self, obs: Observation) -> None:
        m = self.metrics
        self._stopped_t = obs.t_s
        m.update(stop_lat=obs.lat_deg, stop_lon=obs.lon_deg)
        m["rollout_m"] = distance_m(
            m["touchdown_lat"], m["touchdown_lon"], obs.lat_deg, obs.lon_deg
        )
        self._event(obs.t_s, f"stopped, {m['rollout_m']:.0f} m after touchdown")

    def _end(self, obs: Observation, t: float) -> RcCommand:
        """Step 9: disarm and wait for the FC to report it."""
        if not obs.armed:
            self._event(obs.t_s, "disarmed")
            self._goto(obs.t_s, Phase.DONE)
        elif t > self.config.disarm_timeout_s:
            self._event(obs.t_s, "FC still armed after the disarm timeout")
            self._goto(obs.t_s, Phase.DONE)
        elif obs.active_modes is not None and FAILSAFE_BOX in obs.active_modes:
            return disarm_command()
        return RcCommand()

    def _done(self, obs: Observation, t: float) -> RcCommand:
        return RcCommand()
