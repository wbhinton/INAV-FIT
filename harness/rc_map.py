"""The fixed RC channel map, as harness commands (CLAUDE.md, ``00-base-hitl.txt``).

CH1-4 AETR sticks; CH5 ARM; CH6 low ANGLE / mid ACRO / high MANUAL; CH7 NAV
RTH; CH8 NAV WP; CH9 NAV POSHOLD; CH10 NAV CRUISE; CH11 NAV ALTHOLD; CH12
FAILSAFE; CH13-16 spare. Switch values are 1000, 1500 and 2000 us: ELRS
Hybrid and Wide carry all three exactly (``esp32-rx/README.md``), and they sit
well inside the ``aux`` ranges (900-1300 and 1700-2100).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

__all__ = [
    "CHANNELS",
    "HIGH",
    "LOW",
    "MID",
    "NAV_MODE_CHANNEL",
    "RC_EXPO",
    "FlightMode",
    "NavMode",
    "RcCommand",
    "stick_for_angle",
]

CHANNELS = 16
LOW, MID, HIGH = 1000, 1500, 2000
STICK_MIN, STICK_MAX = 1000, 2000

# 0-based channel indices
ROLL, PITCH, THROTTLE, YAW = 0, 1, 2, 3  # AETR
ARM, FLIGHT_MODE, FAILSAFE = 4, 5, 11


class FlightMode(Enum):
    """CH6 positions."""

    ANGLE = LOW
    ACRO = MID
    MANUAL = HIGH


class NavMode(Enum):
    """Nav switches, by the permanent box ID INAV reports for them (``fc_msp_box.c``)."""

    RTH = 10
    WP = 28
    POSHOLD = 11
    CRUISE = 53
    ALTHOLD = 3


NAV_MODE_CHANNEL = {
    NavMode.RTH: 6,
    NavMode.WP: 7,
    NavMode.POSHOLD: 8,
    NavMode.CRUISE: 9,
    NavMode.ALTHOLD: 10,
}


RC_EXPO = 0.30  # baseline rc_expo = 30, on roll and pitch


def stick_for_angle(angle_deg: float, max_angle_deg: float, expo: float = RC_EXPO) -> float:
    """Stick offset from centre (us, signed like ``angle_deg``) that makes ANGLE
    mode target ``angle_deg``, for an FC with ``max_angle_deg`` at full stick.

    INAV applies expo before the angle: target = max * x * (1 - e + e * x^2)
    for stick fraction x. Measured on the bench (E0, 17 Dec 2026): a 36 %
    stick held 14.5 deg of bank with a 55 deg maximum, as the formula gives.
    """
    y = min(1.0, abs(angle_deg) / max_angle_deg)
    x = y
    for _ in range(20):  # Newton on x*(1-e+e*x^2) = y; monotonic for 0 <= e <= 1
        f = x * (1.0 - expo + expo * x * x) - y
        x -= f / (1.0 - expo + 3.0 * expo * x * x)
        x = min(1.0, max(0.0, x))
    return x * 500.0 if angle_deg >= 0 else -x * 500.0


def _stick(us: float) -> int:
    return round(min(STICK_MAX, max(STICK_MIN, us)))


@dataclass(frozen=True, slots=True)
class RcCommand:
    """What the harness pilot holds on the transmitter. Sticks in us.

    The defaults are the safe state (test RX-A4): disarmed, throttle low,
    sticks centred, ANGLE, every nav switch and FAILSAFE off.
    """

    roll: float = MID
    pitch: float = MID
    yaw: float = MID
    throttle: float = LOW
    arm: bool = False
    mode: FlightMode = FlightMode.ANGLE
    nav: NavMode | None = None
    failsafe: bool = False
    extra_nav: tuple[NavMode, ...] = ()  # more nav switches on at once (mode priority, RX-C3)

    def channels(self) -> tuple[int, ...]:
        """CH1-CH16 in us, sticks clamped to 1000-2000."""
        ch = [LOW] * CHANNELS
        ch[ROLL], ch[PITCH] = _stick(self.roll), _stick(self.pitch)
        ch[THROTTLE], ch[YAW] = _stick(self.throttle), _stick(self.yaw)
        ch[ARM] = HIGH if self.arm else LOW
        ch[FLIGHT_MODE] = self.mode.value
        for nav in (self.nav, *self.extra_nav):
            if nav is not None:
                ch[NAV_MODE_CHANNEL[nav]] = HIGH
        ch[FAILSAFE] = HIGH if self.failsafe else LOW
        return tuple(ch)
