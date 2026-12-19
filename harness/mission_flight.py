"""Fly an uploaded waypoint mission in NAV WP (TC-001; TC-201 and TC-202 fault it).

A test program for step 8 of the standard run sequence (``harness.runway``,
``--program mission``). The mission was uploaded and read back before arming
(``harness.mission``, SYS-SCN-002). After T0 it:

1. switches NAV WP on, sticks centred, and waits for the FC to report it,
2. logs each waypoint INAV turns to (``MSP_NAV_STATUS`` active waypoint),
3. ends ``hold_after_s`` after INAV reports the mission finished (nav error
   FINISH: INAV then loiters at the last waypoint), after ``rth_loiter_s`` of
   INAV loitering above home instead (it gave up the mission, PR-003), or after
   ``mission_timeout_s`` (a test result, graded by ``harness.mission_grade``).

The run's own step 9 follows: disarm, or RTH and INAV's landing (``--end land``).
Pure logic: no I/O and no clock of its own.
"""

from __future__ import annotations

from dataclasses import dataclass

from harness.rc_map import MID, FlightMode, NavMode, RcCommand
from harness.runway import HOVER_ABOVE_HOME, Observation

__all__ = ["NAV_ERROR_FINISH", "MissionConfig", "MissionFlight"]

NAV_ERROR_FINISH = 4  # navSystemStatus_Error_e: MW_NAV_ERROR_FINISH


@dataclass(frozen=True, slots=True)
class MissionConfig:
    wp_active_timeout_s: float = 3.0
    mission_timeout_s: float = 300.0  # the TC-001 box is about 3 km: 100 s at 32 m/s
    hold_after_s: float = 10.0
    rth_loiter_s: float = 10.0  # INAV loitering above home instead (PR-003)
    nav_throttle_us: float = MID


class MissionFlight:
    """NAV WP until the mission is finished."""

    def __init__(self, config: MissionConfig | None = None) -> None:
        self.config = config or MissionConfig()
        self.events: list[tuple[float, str]] = []
        self.metrics: dict[str, float] = {}
        self.invalid_reason = ""
        self.end_action: str | None = None
        self.stage = "mission"
        self._wp = -1
        self._finished_t: float | None = None
        self._loiter_t: float | None = None

    def _command(self) -> RcCommand:
        return RcCommand(
            arm=True, throttle=self.config.nav_throttle_us, mode=FlightMode.ANGLE, nav=NavMode.WP
        )

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        c = self.config
        modes = obs.active_modes or frozenset()
        wp_on = NavMode.WP.value in modes
        if "wp_active_s" not in self.metrics:
            if wp_on:
                self.metrics["wp_active_s"] = t
                self.events.append((obs.t_s, "FC in NAV WP"))
            elif t > c.wp_active_timeout_s:
                self.invalid_reason = f"FC not in NAV WP {t:.1f} s after the switch"
                return None
            return self._command()
        if obs.nav_wp_number > 0 and obs.nav_wp_number != self._wp:
            self._wp = obs.nav_wp_number
            self.metrics[f"wp{self._wp}_target_s"] = t
            self.events.append((obs.t_s, f"INAV flying to waypoint {self._wp}"))
        if self._finished_t is None and obs.nav_error == NAV_ERROR_FINISH:
            self._finished_t = t
            self.metrics["mission_finished_s"] = t
            self.stage = "finished"
            self.events.append((obs.t_s, f"mission finished {t:.0f} s after T0"))
        if self._finished_t is None and obs.nav_state == HOVER_ABOVE_HOME:
            if self._loiter_t is None:
                self._loiter_t = t
            elif t - self._loiter_t >= c.rth_loiter_s:
                self.metrics["mission_finished_s"] = float("inf")
                self.events.append((obs.t_s, "INAV gave up the mission: RTH, loitering above home"))
                return None
        else:
            self._loiter_t = None
        if self._finished_t is not None and t - self._finished_t >= c.hold_after_s:
            return None
        if self._finished_t is None and t > c.mission_timeout_s:
            self.metrics["mission_finished_s"] = float("inf")
            self.events.append(
                (obs.t_s, f"mission not finished {c.mission_timeout_s:.0f} s after T0")
            )
            return None
        return self._command()
