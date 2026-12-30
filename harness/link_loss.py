"""TC-101: cut the RC link in cruise and let INAV's failsafe bring the aircraft home.

A test program for step 8 of the standard run sequence (``harness.runway``,
``--program link-loss``). After T0 it:

1. holds the start mode (POSHOLD) until the aircraft heads within
   ``heading_tolerance_deg`` of ``outbound_heading_deg`` (a loiter lap passes
   every heading),
2. switches to NAV CRUISE, which holds that course, for ``cruise_s``, so the
   aircraft is well away from home and flying straight when the link goes,
3. turns the ESP32-S3's transmitter off (F-RC-01: no CRSF frames at all) and
   waits for the FC to report FAILSAFE and NAV RTH.

Then the program ends and the run sequence's landing step (``--end land``)
logs INAV's landing with the link still off (D-024): the receiver stays silent
until the run ends, so INAV's failsafe flies the RTH, the pattern and the
landing on its own. If the FC never reports failsafe, the link comes back and
the run disarms: a failed test, graded by ``harness.link_loss_grade``.

Pure logic, like the run sequence: no I/O and no clock of its own.
"""

from __future__ import annotations

from dataclasses import dataclass

from harness.rc_map import MID, FlightMode, NavMode, RcCommand
from harness.runway import Observation

__all__ = ["FAILSAFE_BOX", "SOARING_BOX", "LinkLoss", "LinkLossConfig"]

SOARING_BOX = 56  # active with NAV CRUISE in the soaring-motor-stop variant (TC-113)
FAILSAFE_BOX = 27  # INAV fc_msp_box.c: active while FLIGHT_MODE(FAILSAFE_MODE)


def _wrap180(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


@dataclass(frozen=True, slots=True)
class LinkLossConfig:
    # 220 deg is runway 05/23 flown backwards: from the POSHOLD loiter near
    # the 05 end the outbound leg passes over the runway and away from the
    # safehome, so RTH has to turn round and fly back.
    outbound_heading_deg: float = 220.0
    heading_tolerance_deg: float = 15.0
    heading_timeout_s: float = 120.0  # a POSHOLD lap takes about 25 s
    cruise_s: float = 20.0  # about 650 m at 32 m/s
    cruise_active_timeout_s: float = 3.0
    failsafe_timeout_s: float = 5.0  # after the cut: FAILSAFE and NAV RTH reported
    nav_throttle_us: float = MID
    require_box: int | None = None  # this mode must be active at the cut, else INVALID


class LinkLoss:
    """F-RC-01 in cruise. ``link_on`` tells the pilot whether to transmit."""

    def __init__(self, config: LinkLossConfig | None = None) -> None:
        self.config = config or LinkLossConfig()
        self.events: list[tuple[float, str]] = []
        self.metrics: dict[str, float] = {}
        self.link_on = True
        self.invalid_reason = ""
        self.end_action: str | None = None  # None: the run's own end action
        self._stage = "heading"
        self._stage_t = 0.0
        self._cut_t = 0.0

    def _command(self, nav: NavMode) -> RcCommand:
        return RcCommand(
            arm=True, throttle=self.config.nav_throttle_us, mode=FlightMode.ANGLE, nav=nav
        )

    def _invalid(self, reason: str) -> None:
        self.invalid_reason = reason

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        c = self.config
        modes = obs.active_modes or frozenset()
        if self._stage == "heading":
            off = _wrap180(obs.heading_deg - c.outbound_heading_deg)
            if abs(off) <= c.heading_tolerance_deg:
                self.events.append((obs.t_s, f"heading {obs.heading_deg:.0f}: NAV CRUISE outbound"))
                self._stage, self._stage_t = "cruise", t
                return self._command(NavMode.CRUISE)
            if t > c.heading_timeout_s:
                self._invalid(f"never headed {c.outbound_heading_deg:.0f} deg within "
                              f"{c.heading_timeout_s:.0f} s")  # fmt: skip
                return None
            return self._command(NavMode.POSHOLD)
        if self._stage == "cruise":
            since = t - self._stage_t
            if since > c.cruise_active_timeout_s and NavMode.CRUISE.value not in modes:
                self._invalid(f"FC not in NAV CRUISE {since:.1f} s after the switch")
                return None
            if since >= c.cruise_s:
                if c.require_box is not None and c.require_box not in modes:
                    self._invalid(f"mode {c.require_box} not active at the cut")
                    return None
                self.link_on = False
                self._cut_t = obs.t_s
                self.metrics.update(link_cut_s=t, link_cut_agl_m=obs.agl_m)
                msg = f"RC link cut at {obs.agl_m:.0f} m AGL, heading {obs.heading_deg:.0f}"
                self.events.append((obs.t_s, msg))
                self._stage = "cut"
            return self._command(NavMode.CRUISE)
        # "cut": nothing reaches the FC now; watch what it reports.
        since = obs.t_s - self._cut_t
        if FAILSAFE_BOX in modes and "failsafe_after_cut_s" not in self.metrics:
            self.metrics["failsafe_after_cut_s"] = since
            self.events.append((obs.t_s, f"FC in FAILSAFE {since:.2f} s after the cut"))
        if NavMode.RTH.value in modes and "rth_after_cut_s" not in self.metrics:
            self.metrics["rth_after_cut_s"] = since
            self.events.append((obs.t_s, f"FC in NAV RTH {since:.2f} s after the cut"))
        if "failsafe_after_cut_s" in self.metrics and "rth_after_cut_s" in self.metrics:
            return None  # the landing step takes over, link still off
        if since > c.failsafe_timeout_s:
            msg = f"no FAILSAFE and NAV RTH {c.failsafe_timeout_s:.0f} s after the cut: disarm"
            self.events.append((obs.t_s, msg))
            self.link_on = True
            self.end_action = "disarm"
            return None
        return self._command(NavMode.CRUISE)
