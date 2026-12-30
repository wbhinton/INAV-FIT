"""Fly an uploaded waypoint mission in NAV WP (TC-001, TC-005; TC-201 and TC-202 fault it).

A test program for step 8 of the standard run sequence (``harness.runway``,
``--program mission``). The mission was uploaded and read back before arming
(``harness.mission``, SYS-SCN-002). After T0 it:

0. with ``start = "aligned"`` (TC-001), waits in the loiter (stage ``align``)
   until the aircraft heads for waypoint 1 within ``align_deg``. Started in a
   turn, INAV overshoots its bank (PR-002): ``"turning"`` (TC-005) flies that
   case, and makes the run INVALID if waypoint 1 is less than
   ``turning_min_deg`` off. ``"now"`` starts at T0 whatever the heading,
1. switches NAV WP on, sticks centred, and waits for the FC to report it,
2. logs each waypoint INAV turns to (``MSP_NAV_STATUS`` active waypoint),
3. ends ``hold_after_s`` after INAV reports the mission finished (nav error
   FINISH: INAV then loiters at the last waypoint), after ``rth_loiter_s`` of
   INAV loitering above home instead (it gave up the mission, PR-003), when
   INAV starts landing there, or after
   ``mission_timeout_s`` (a test result, graded by ``harness.mission_grade``).

With ``fault_endless`` (TC-206) INAV has to end the flight without GPS: the program
keeps NAV WP switched on throughout, so no switch helps INAV, ends when INAV
starts its landing, and hands the landing step the same command to hold.

The run's own step 9 follows: disarm, or RTH and INAV's landing (``--end land``).
Pure logic: no I/O and no clock of its own.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from harness.landing_grade import _bearing, _wrap180
from harness.rc_map import MID, FlightMode, NavMode, RcCommand
from harness.runway import HOVER_ABOVE_HOME, LAND_IN_PROGRESS, LAND_SETTLE, Observation

__all__ = ["NAV_ERROR_FINISH", "MissionConfig", "MissionFlight"]

NAV_ERROR_FINISH = 4  # navSystemStatus_Error_e: MW_NAV_ERROR_FINISH


@dataclass(frozen=True, slots=True)
class MissionConfig:
    wp_active_timeout_s: float = 3.0
    mission_timeout_s: float = 300.0  # the TC-001 box is about 3 km: 100 s at 32 m/s
    hold_after_s: float = 10.0
    rth_loiter_s: float = 10.0  # INAV loitering above home instead (PR-003)
    # A return home does not end the test before this: the fault may still be on.
    earliest_rth_end_s: float = 0.0
    fault_endless: bool = False  # a fault that never ends
    nav_throttle_us: float = MID
    start: str = "now"  # "aligned", "turning" or "now"
    # INAV flies no arc with waypoint 1 within 30 deg of the course (PR-002). The
    # loiter turns 12 deg/s, so 10 leaves over 1 s for the switch to take effect.
    align_deg: float = 10.0
    align_timeout_s: float = 60.0  # a loiter circle takes about 30 s
    turning_min_deg: float = 60.0
    # A pilot touching the roll stick in the mission: (start, duration, us), seconds after T0.
    stick: tuple[float, float, float] | None = None


class MissionFlight:
    """NAV WP until the mission is finished."""

    def __init__(self, config: MissionConfig | None = None,
                 first_wp: tuple[float, float] | None = None) -> None:  # fmt: skip
        self.config = config or MissionConfig()
        if self.config.start != "now" and first_wp is None:
            raise ValueError(f"start {self.config.start!r} needs the first waypoint")
        self._first_wp = first_wp
        self._start_t: float | None = None
        self.events: list[tuple[float, str]] = []
        self.metrics: dict[str, float] = {}
        self.invalid_reason = ""
        self.end_action: str | None = None
        self.stage = "mission"
        self._wp = -1
        self._finished_t: float | None = None
        self._loiter_t: float | None = None

    def _command(self, t: float | None = None) -> RcCommand:
        stick = self.config.stick
        held = stick is not None and t is not None and stick[0] <= t < stick[0] + stick[1]
        return RcCommand(
            arm=True,
            throttle=self.config.nav_throttle_us,
            mode=FlightMode.ANGLE,
            nav=NavMode.WP,
            roll=stick[2] if stick is not None and held else MID,
        )

    @property
    def land_command(self) -> RcCommand | None:
        """What the landing step holds instead of NAV RTH, or None."""
        return self._command() if self.config.fault_endless else None

    def _begin(self, obs: Observation, t: float) -> bool:
        """Whether to switch NAV WP on now; sets ``invalid_reason`` if the start is wrong."""
        c = self.config
        if self._first_wp is not None:
            here = (obs.lat_deg, obs.lon_deg)
            off = _wrap180(_bearing(here, self._first_wp) - obs.heading_deg)
            if c.start == "aligned" and abs(off) > c.align_deg:
                self.stage = "align"
                if t > c.align_timeout_s:
                    self.invalid_reason = f"not heading for waypoint 1 in {t:.0f} s of loiter"
                return False
            self.metrics["mission_start_off_deg"] = off
            if c.start == "turning" and abs(off) < c.turning_min_deg:
                self.invalid_reason = f"waypoint 1 only {abs(off):.0f} deg off the heading"
                return False
            self.events.append((obs.t_s, f"mission start, waypoint 1 {off:+.0f} deg off"))
        self.stage = "mission"
        self._start_t = t
        self.metrics["mission_start_s"] = t
        return True

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        c = self.config
        if self._start_t is None and not self._begin(obs, t):
            if self.invalid_reason:
                return None
            return replace(self._command(), nav=NavMode.POSHOLD)
        start = self._start_t or 0.0
        modes = obs.active_modes or frozenset()
        wp_on = NavMode.WP.value in modes
        if "wp_active_s" not in self.metrics:
            if wp_on:
                self.metrics["wp_active_s"] = t
                self.events.append((obs.t_s, "FC in NAV WP"))
            elif t - start > c.wp_active_timeout_s:
                self.invalid_reason = f"FC not in NAV WP {t - start:.1f} s after the switch"
                return None
            return self._command(t)
        if obs.nav_wp_number > 0 and obs.nav_wp_number != self._wp:
            self._wp = obs.nav_wp_number
            self.metrics[f"wp{self._wp}_target_s"] = t
            self.events.append((obs.t_s, f"INAV flying to waypoint {self._wp}"))
        if self._finished_t is None and obs.nav_error == NAV_ERROR_FINISH:
            self._finished_t = t
            self.metrics["mission_finished_s"] = t
            self.stage = "finished"
            self.events.append((obs.t_s, f"mission finished {t:.0f} s after T0"))
        if self._finished_t is None and obs.nav_state in (
            HOVER_ABOVE_HOME,
            LAND_SETTLE,
            LAND_IN_PROGRESS,
        ):
            if self._loiter_t is None:
                self._loiter_t = t
            landing = obs.nav_state == LAND_IN_PROGRESS
            if c.fault_endless:
                over = landing
            else:
                over = t >= c.earliest_rth_end_s and (
                    landing or t - self._loiter_t >= c.rth_loiter_s
                )
            if over:
                self.metrics["mission_finished_s"] = float("inf")
                what = "landing" if landing else "loitering above home"
                self.events.append((obs.t_s, f"INAV gave up the mission: RTH, {what}"))
                return None
        else:
            self._loiter_t = None
        if self._finished_t is not None and t - self._finished_t >= c.hold_after_s:
            return None
        if self._finished_t is None and t - start > c.mission_timeout_s:
            self.metrics["mission_finished_s"] = float("inf")
            self.events.append(
                (obs.t_s, f"mission not finished {c.mission_timeout_s:.0f} s after its start")
            )
            return None
        return self._command(t)
