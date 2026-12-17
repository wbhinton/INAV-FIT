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
    "FlightMode",
    "NavMode",
    "RcCommand",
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

    def channels(self) -> tuple[int, ...]:
        """CH1-CH16 in us, sticks clamped to 1000-2000."""
        ch = [LOW] * CHANNELS
        ch[ROLL], ch[PITCH] = _stick(self.roll), _stick(self.pitch)
        ch[THROTTLE], ch[YAW] = _stick(self.throttle), _stick(self.yaw)
        ch[ARM] = HIGH if self.arm else LOW
        ch[FLIGHT_MODE] = self.mode.value
        if self.nav is not None:
            ch[NAV_MODE_CHANNEL[self.nav]] = HIGH
        ch[FAILSAFE] = HIGH if self.failsafe else LOW
        return tuple(ch)
