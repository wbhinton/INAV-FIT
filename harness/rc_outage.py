"""RC link outages in cruise: threshold sweep, flapping link, recovery (TC-102 to TC-106).

A test program for step 8 of the standard run sequence (``harness.runway``,
``--program outage``). Unlike TC-101 (``harness.link_loss``), which turns the
transmitter off for good, this program asks the ESP32-S3 for timed outages
(``OUTAGE <ms>``): in the ELRS profile nothing gets through on the air link
for that long, and the receiver model decides what the FC sees (D-019). Then
it brings control back the way a pilot would. After T0 it:

1. holds the start mode (POSHOLD) until the aircraft heads within
   ``heading_tolerance_deg`` of ``outbound_heading_deg``,
2. switches to NAV CRUISE for ``cruise_s``,
3. sends ``count`` outages of ``outage_ms``, each ``gap_ms`` after the end of
   the one before (``count`` > 1: a flapping link, F-RC-02),
4. watches for ``watch_s`` after the last outage for FAILSAFE and NAV RTH,
5. if INAV entered failsafe: holds centred sticks for ``recover_wait_s``
   with the link back. INAV 10 keeps a failsafe RTH until the sticks move
   (``failsafe_stick_threshold``, 50 us summed over roll, pitch and yaw, in
   ``failsafe.c``), so failsafe should still be on. Then it moves the roll
   stick ``nudge_us`` off centre until FAILSAFE clears,
6. holds NAV CRUISE, sticks centred, for ``settle_s`` and finishes.

With ``fault`` set, each "outage" is another link fault held for
``outage_ms`` (D-029): an ESP32-S3 fault command (``DROP <permille> <seed>``,
``BURST <enter> <exit> <seed>``, ``CORRUPT <permille> <seed>``; ``CLEAR``
ends it), or a fault in the channel values the harness sends
(``harness.rc_faults``: ``set:CH:US``, ``glitch:...``, ``noise:...``,
``swap:A:B``), applied by the pilot through :meth:`RcOutage.transform_channels`.
``expect`` tells the grader whether INAV should fail safe: ``auto`` decides
from the length for plain outages and invalid flight channels.

INAV 10 timing (``rx/rx.c``, ``flight/failsafe.c``): RC data is stale 100 ms
after the last frame and the failsafe link goes down once no valid data has
been processed for 200 ms + ``failsafe_delay`` x 100 ms (700 ms with the
baseline's 5), checked on a 100 ms grid. A gap shorter than 700 ms never
starts failsafe; one over about 800 ms always does. ``harness.outage_grade``
holds the expectations.

Pure logic, like the run sequence: no I/O and no clock of its own. The
program asks for ESP32-S3 commands through ``rx_commands``; the pilot sends
them. ``rc_fault`` is True while an outage is meant to be on, and ``stage``
names the current step; both are logged per tick.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from harness.link_loss import FAILSAFE_BOX
from harness.rc_faults import ChannelFault, parse_channel_fault
from harness.rc_map import MID, FlightMode, NavMode, RcCommand
from harness.runway import Observation

__all__ = ["EXPECT", "RX_FAULT_COMMANDS", "OutageConfig", "RcOutage"]

RX_FAULT_COMMANDS = ("DROP", "BURST", "CORRUPT")  # ESP32-S3 faults that CLEAR ends
EXPECT = {"none": 0.0, "failsafe": 1.0, "either": 0.5}  # grader codes; "auto" = by length
RX_MIN_US, RX_MAX_US = 885, 2115  # INAV rx_min_usec / rx_max_usec defaults


def _wrap180(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


@dataclass(frozen=True, slots=True)
class OutageConfig:
    outbound_heading_deg: float = 220.0  # as TC-101: away from the safehome
    heading_tolerance_deg: float = 15.0
    heading_timeout_s: float = 120.0
    cruise_s: float = 10.0
    cruise_active_timeout_s: float = 3.0
    outage_ms: int = 1000
    count: int = 1
    gap_ms: int = 2000  # link on between outages
    watch_s: float = 1.5  # after the last outage: failsafe would show by now
    recover_wait_s: float = 5.0  # link back, sticks centred
    nudge_us: float = 150.0  # roll stick off centre; above failsafe_stick_threshold (50)
    clear_timeout_s: float = 3.0
    settle_s: float = 10.0
    nav_throttle_us: float = MID
    fault: str = ""  # "" = OUTAGE; else an ESP32-S3 fault command or a channel fault
    expect: str = "auto"  # none, failsafe, either, or auto

    def __post_init__(self) -> None:
        if self.expect != "auto" and self.expect not in EXPECT:
            raise ValueError(f"expect must be auto or one of {', '.join(EXPECT)}")
        if self.fault and self.fault.split()[0] not in RX_FAULT_COMMANDS:
            parse_channel_fault(self.fault)  # raises on a bad one
        if not 1 <= self.outage_ms <= 60000:
            raise ValueError("outage_ms must be 1 to 60000 (the ESP32-S3 OUTAGE limit)")
        if self.count < 1 or self.gap_ms < 0:
            raise ValueError("count must be 1 or more and gap_ms 0 or more")


class RcOutage:
    """Timed RC outages in NAV CRUISE; ``rx_commands`` go to the ESP32-S3."""

    def __init__(self, config: OutageConfig | None = None) -> None:
        self.config = config or OutageConfig()
        self.events: list[tuple[float, str]] = []
        self.metrics: dict[str, float] = {
            "outage_ms": float(self.config.outage_ms),
            "outage_count": float(self.config.count),
        }
        self.rx_commands: list[str] = []
        self.invalid_reason = ""
        self.end_action: str | None = None
        self.stage = "heading"
        self._stage_t = 0.0
        self._first_cut_s = 0.0  # host time of the first outage
        self._sent = 0  # outages sent
        self._next_s = 0.0  # host time of the next outage
        self._last_end_s = 0.0  # host time the last outage is meant to end
        self._in_failsafe = False
        self._fault_on = False
        c = self.config
        self._rx_fault = bool(c.fault) and c.fault.split()[0] in RX_FAULT_COMMANDS
        self._channel_fault: ChannelFault | None = (
            parse_channel_fault(c.fault) if c.fault and not self._rx_fault else None
        )
        expect = c.expect if c.expect != "auto" else self._auto_expect()
        if expect != "auto":
            self.metrics["expect_failsafe"] = EXPECT[expect]
        seed = self._seed()
        if seed is not None:
            self.metrics["fault_seed"] = float(seed)  # SYS-FLT-003

    def _auto_expect(self) -> str:
        """``auto``: plain outages are graded by length; so is a flight channel held
        outside INAV's valid range, which makes every frame invalid."""
        f = self._channel_fault
        invalid_stick = (
            f is not None and f.kind == "set" and f.args[0] <= 4
            and not RX_MIN_US <= f.args[1] <= RX_MAX_US
        )  # fmt: skip
        if not self.config.fault or invalid_stick:
            return "auto"
        return "either"

    def _seed(self) -> int | None:
        if self._rx_fault:
            return int(self.config.fault.split()[-1])
        return self._channel_fault.seed if self._channel_fault is not None else None

    @property
    def channel_fault(self) -> ChannelFault | None:
        return self._channel_fault

    def transform_channels(self, channels: Sequence[int], now_ms: float) -> tuple[int, ...]:
        """The channels to send while a channel fault is on (the pilot calls this)."""
        if self._channel_fault is None or not self._fault_on:
            return tuple(channels)
        return self._channel_fault.apply(channels, now_ms)

    @property
    def rc_fault(self) -> bool:
        """True while an outage is meant to be on (logged per tick)."""
        return self._fault_on

    def _command(self, nav: NavMode, roll: float = MID) -> RcCommand:
        return RcCommand(
            roll=roll,
            arm=True,
            throttle=self.config.nav_throttle_us,
            mode=FlightMode.ANGLE,
            nav=nav,
        )

    def _goto(self, stage: str, t: float, obs: Observation, msg: str) -> None:
        self.events.append((obs.t_s, msg))
        self.stage, self._stage_t = stage, t

    def _watch_failsafe(self, obs: Observation) -> None:
        """Note every FAILSAFE entry and exit, timed from the first outage."""
        modes = obs.active_modes or frozenset()
        now_fs = FAILSAFE_BOX in modes
        since = obs.t_s - self._first_cut_s
        if now_fs and not self._in_failsafe:
            self.metrics["failsafe_entries"] = self.metrics.get("failsafe_entries", 0.0) + 1
            self.metrics.setdefault("failsafe_after_cut_s", since)
            self.events.append((obs.t_s, f"FC in FAILSAFE {since:.2f} s after the first outage"))
        if not now_fs and self._in_failsafe:
            self.events.append(
                (obs.t_s, f"FC out of FAILSAFE {since:.2f} s after the first outage")
            )
        if NavMode.RTH.value in modes and "rth_after_cut_s" not in self.metrics:
            self.metrics["rth_after_cut_s"] = since
            self.events.append((obs.t_s, f"FC in NAV RTH {since:.2f} s after the first outage"))
        self._in_failsafe = now_fs

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        c = self.config
        modes = obs.active_modes or frozenset()
        if self.stage == "heading":
            off = _wrap180(obs.heading_deg - c.outbound_heading_deg)
            if abs(off) <= c.heading_tolerance_deg:
                self._goto("cruise", t, obs, f"heading {obs.heading_deg:.0f}: NAV CRUISE outbound")
                return self._command(NavMode.CRUISE)
            if t > c.heading_timeout_s:
                self.invalid_reason = (
                    f"never headed {c.outbound_heading_deg:.0f} deg"
                    f" within {c.heading_timeout_s:.0f} s"
                )
                return None
            return self._command(NavMode.POSHOLD)

        if self.stage == "cruise":
            since = t - self._stage_t
            if since > c.cruise_active_timeout_s and NavMode.CRUISE.value not in modes:
                self.invalid_reason = f"FC not in NAV CRUISE {since:.1f} s after the switch"
                return None
            if since >= c.cruise_s:
                self.stage, self._stage_t = "outages", t
                self._first_cut_s = self._next_s = obs.t_s
                self.metrics.update(first_outage_s=t, first_outage_agl_m=obs.agl_m)
            else:
                return self._command(NavMode.CRUISE)

        if self.stage == "outages":
            self._watch_failsafe(obs)
            if self._sent < c.count and obs.t_s >= self._next_s:
                if self._rx_fault:
                    self.rx_commands.append(c.fault)
                elif self._channel_fault is not None:
                    self._channel_fault.reset()
                else:
                    self.rx_commands.append(f"OUTAGE {c.outage_ms}")
                self._sent += 1
                self._fault_on = True
                self._last_end_s = obs.t_s + c.outage_ms / 1000.0
                self._next_s = self._last_end_s + c.gap_ms / 1000.0
                self.events.append(
                    (obs.t_s, f"{c.fault or 'outage'} {self._sent} of {c.count}: {c.outage_ms} ms, "
                              f"{obs.agl_m:.0f} m AGL, heading {obs.heading_deg:.0f}")
                )  # fmt: skip
            if self._fault_on and obs.t_s >= self._last_end_s:
                self._fault_on = False
                if self._rx_fault:
                    self.rx_commands.append("CLEAR")
            if self._sent >= c.count and obs.t_s >= self._last_end_s:
                self.metrics["link_back_after_cut_s"] = obs.t_s - self._first_cut_s
                self._goto("watch", t, obs, "last outage over")
            return self._command(NavMode.CRUISE)

        self._watch_failsafe(obs)
        since = t - self._stage_t
        if self.stage == "watch":
            if since < c.watch_s:
                return self._command(NavMode.CRUISE)
            if "failsafe_after_cut_s" in self.metrics and self._in_failsafe:
                self._goto("recover_wait", t, obs, "failsafe on, link back: sticks centred")
            else:
                self._goto("settle", t, obs, "no failsafe now: hold NAV CRUISE")
            return self._command(NavMode.CRUISE)

        if self.stage == "recover_wait":
            if not self._in_failsafe:
                self.metrics["failsafe_held_with_centred_sticks"] = 0.0
                self.metrics["failsafe_cleared_after_link_back_s"] = (
                    obs.t_s - self._first_cut_s - self.metrics["link_back_after_cut_s"]
                )
                self._goto("settle", t, obs, "FAILSAFE cleared with centred sticks")
                return self._command(NavMode.CRUISE)
            if since >= c.recover_wait_s:
                self.metrics["failsafe_held_with_centred_sticks"] = 1.0
                self._goto("nudge", t, obs, f"still in FAILSAFE: roll stick +{c.nudge_us:.0f} us")
                return self._command(NavMode.CRUISE, roll=MID + c.nudge_us)
            return self._command(NavMode.CRUISE)

        if self.stage == "nudge":
            if not self._in_failsafe:
                self.metrics["failsafe_cleared_after_nudge_s"] = since
                self._goto(
                    "settle", t, obs, f"FAILSAFE cleared {since:.2f} s after the stick moved"
                )
                return self._command(NavMode.CRUISE)
            if since > c.clear_timeout_s:
                self.events.append(
                    (obs.t_s, f"FAILSAFE still on {since:.1f} s after the stick moved")
                )
                self.metrics["failsafe_cleared_after_nudge_s"] = float("inf")
                self.end_action = "disarm"
                return None
            return self._command(NavMode.CRUISE, roll=MID + c.nudge_us)

        # "settle": centred sticks, NAV CRUISE switch on, watch the FC take it back.
        if NavMode.CRUISE.value in modes and "cruise_back_after_settle_s" not in self.metrics:
            self.metrics["cruise_back_after_settle_s"] = since
        if since >= c.settle_s:
            self.events.append((obs.t_s, f"settled {since:.0f} s"))
            return None
        return self._command(NavMode.CRUISE)
