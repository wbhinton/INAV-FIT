"""The FC's own view of its state: flight modes, arming flags and nav state.

Polled over MSP alongside the simulator frames, so each run's log shows what
INAV believed it was doing (SYS-GRD-002). Layouts checked against INAV
``maintenance-10.x``: ``fc_msp.c`` (``MSP2_INAV_STATUS``, ``MSP_NAV_STATUS``,
``MSP_BOXIDS``), ``fc_msp_box.c`` (box table, ``packBoxModeFlags``) and
``navigation.h`` (``navSystemStatus_*`` enums).

Mode bits in ``MSP2_INAV_STATUS`` are indexed by position in the FC's
active-box list, not by box ID, so the list from ``MSP_BOXIDS`` (one
permanent ID per active box) is needed to name them.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = [
    "ARMING_BLOCKERS",
    "BATTERY_STATES",
    "BLOCKER_MASK",
    "BOX_NAMES",
    "HW_SENSOR_STATES",
    "MSP2_INAV_AIR_SPEED",
    "MSP2_INAV_ANALOG",
    "MSP2_INAV_STATUS",
    "MSP_ALTITUDE",
    "MSP_BOXIDS",
    "MSP_NAV_STATUS",
    "MSP_SENSOR_STATUS",
    "NAV_ERRORS",
    "NAV_MODES",
    "NAV_STATES",
    "BatteryStatus",
    "FcStatus",
    "NavStatus",
    "SensorStatus",
    "arming_blockers",
    "decode_air_speed",
    "decode_altitude",
    "decode_analog",
    "decode_box_ids",
    "decode_inav_status",
    "decode_nav_status",
    "decode_sensor_status",
]

MSP_BOXIDS = 119
MSP_NAV_STATUS = 121
MSP2_INAV_STATUS = 0x2000

ARMED = 1 << 2
SIMULATOR_MODE_HITL = 1 << 4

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


# Permanent box IDs (fc_msp_box.c) for the modes a test cares about.
BOX_NAMES: dict[int, str] = {
    0: "ARM",
    1: "ANGLE",
    2: "HORIZON",
    3: "NAV ALTHOLD",
    5: "HEADING HOLD",
    10: "NAV RTH",
    11: "NAV POSHOLD",
    12: "MANUAL",
    27: "FAILSAFE",
    28: "NAV WP",
    29: "AIR MODE",
    35: "TURN ASSIST",
    36: "NAV LAUNCH",
    37: "SERVO AUTOTRIM",
    45: "NAV COURSE HOLD",
    51: "PREARM",
    53: "NAV CRUISE",
    54: "AUTO LEVEL TRIM",
    56: "SOARING",
    64: "ANGLE HOLD",
}

NAV_MODES = {0: "NONE", 1: "HOLD", 2: "RTH", 3: "NAV", 15: "EMERG"}
NAV_STATES = (
    "NONE",
    "RTH_START",
    "RTH_ENROUTE",
    "HOLD_INFINIT",
    "HOLD_TIMED",
    "WP_ENROUTE",
    "PROCESS_NEXT",
    "DO_JUMP",
    "LAND_START",
    "LAND_IN_PROGRESS",
    "LANDED",
    "LAND_SETTLE",
    "LAND_START_DESCENT",
    "HOVER_ABOVE_HOME",
    "EMERGENCY_LANDING",
    "RTH_CLIMB",
)
NAV_ERRORS = (
    "NONE",
    "TOOFAR",
    "SPOILED_GPS",
    "WP_CRC",
    "FINISH",
    "TIMEWAIT",
    "INVALID_JUMP",
    "INVALID_DATA",
    "WAIT_FOR_RTH_ALT",
    "GPS_FIX_LOST",
    "DISARMED",
    "LANDING",
)

_STABILISATION_BOXES = frozenset({1, 2, 12, 64})  # ANGLE, HORIZON, MANUAL, ANGLE HOLD
_STATUS_HEAD = struct.Struct("<HHHHBI")  # cycle, i2c errors, sensors, load, profiles, arming


@dataclass(frozen=True, slots=True)
class FcStatus:
    """``MSP2_INAV_STATUS``, decoded."""

    cycle_time_us: int
    sensors: int
    cpu_load_pct: int
    arming_flags: int
    active_boxes: frozenset[int]  # permanent box IDs; empty if box IDs unknown
    mode_mask: int  # raw bits, indexed by active-box position
    boxes_known: bool = False  # box IDs were given, so modes can be named

    @property
    def armed(self) -> bool:
        return bool(self.arming_flags & ARMED)

    @property
    def hitl(self) -> bool:
        return bool(self.arming_flags & SIMULATOR_MODE_HITL)

    def modes(self) -> str:
        """Active modes as text, e.g. ``"ANGLE+NAV RTH"`` (ARM left out).

        INAV has no ACRO box: with mode names known and none of ANGLE,
        HORIZON, MANUAL or ANGLE HOLD active, the FC is in ACRO.
        """
        names = sorted(BOX_NAMES.get(b, f"BOX{b}") for b in self.active_boxes if b != 0)
        if self.boxes_known and not self.active_boxes & _STABILISATION_BOXES:
            names.insert(0, "ACRO")
        return "+".join(names) if names else "-"


@dataclass(frozen=True, slots=True)
class NavStatus:
    """``MSP_NAV_STATUS``, decoded."""

    mode: int
    state: int
    wp_action: int
    wp_number: int
    error: int
    heading_hold_target: int
    # navDesiredHeading, centidegrees. Not a live guidance course in
    # fixed-wing RTH: it held the same values across two different flights.
    desired_heading_cdeg: int

    def describe(self) -> str:
        mode = NAV_MODES.get(self.mode, str(self.mode))
        state = NAV_STATES[self.state] if self.state < len(NAV_STATES) else str(self.state)
        text = f"{mode}/{state}"
        if self.error:
            err = NAV_ERRORS[self.error] if self.error < len(NAV_ERRORS) else str(self.error)
            text += f" err {err}"
        return text


def decode_box_ids(payload: bytes) -> tuple[int, ...]:
    """``MSP_BOXIDS``: one permanent ID per active box, in bit order."""
    return tuple(payload)


def decode_inav_status(payload: bytes, box_ids: Sequence[int] = ()) -> FcStatus:
    """Decode ``MSP2_INAV_STATUS``; name mode bits with ``box_ids`` if given."""
    if len(payload) < _STATUS_HEAD.size + 1:
        raise ValueError(f"MSP2_INAV_STATUS payload too short: {len(payload)} bytes")
    cycle, _i2c, sensors, load, _profiles, arming = _STATUS_HEAD.unpack_from(payload)
    # The box bitmask runs from the header to the last byte (the mixer profile).
    mask = int.from_bytes(payload[_STATUS_HEAD.size : -1], "little")
    active = frozenset(pid for i, pid in enumerate(box_ids) if mask >> i & 1)
    return FcStatus(cycle, sensors, load, arming, active, mask, bool(box_ids))


def decode_nav_status(payload: bytes) -> NavStatus:
    """Decode ``MSP_NAV_STATUS`` (9 bytes)."""
    if len(payload) < 9:
        raise ValueError(f"MSP_NAV_STATUS payload too short: {len(payload)} bytes")
    return NavStatus(*struct.unpack_from("<BBBBBHH", payload))


MSP_SENSOR_STATUS = 151
# hardwareSensorStatus_e (sensors/diagnostics.h)
HW_SENSOR_STATES = ("NONE", "OK", "UNAVAILABLE", "UNHEALTHY")


@dataclass(frozen=True, slots=True)
class SensorStatus:
    """``MSP_SENSOR_STATUS``: overall health, then one ``HW_SENSOR_*`` per sensor.

    A sensor is healthy at NONE (0, not selected) or OK (1). A HITL pitot
    failure (``HITL_PITOT_FAILURE``) shows as UNHEALTHY (3) 500 ms after the
    last reading (``PITOT_HARDWARE_TIMEOUT_MS``, ``pitotmeter.c``).
    """

    healthy: int
    gyro: int
    acc: int
    mag: int
    baro: int
    gps: int
    rangefinder: int
    pitot: int
    opflow: int


def decode_sensor_status(payload: bytes) -> SensorStatus:
    """Decode ``MSP_SENSOR_STATUS`` (9 bytes, ``fc_msp.c``)."""
    if len(payload) < 9:
        raise ValueError(f"MSP_SENSOR_STATUS payload too short: {len(payload)} bytes")
    return SensorStatus(*payload[:9])


MSP2_INAV_AIR_SPEED = 0x2009


def decode_air_speed(payload: bytes) -> int:
    """``MSP2_INAV_AIR_SPEED``: the airspeed INAV flies on, cm/s (u32). That is
    the pitot's, or INAV's own GPS and wind estimate once its blocked-pitot check
    has rejected a hardware pitot (``getAirspeedEstimate``, ``pitotmeter.c``)."""
    if len(payload) < 4:
        raise ValueError(f"MSP2_INAV_AIR_SPEED payload too short: {len(payload)} bytes")
    return int.from_bytes(payload[:4], "little")


MSP_ALTITUDE = 109


def decode_altitude(payload: bytes) -> tuple[int, int]:
    """``MSP_ALTITUDE``: INAV's estimated height and its barometer's, both cm (i32).
    They have different zero points, and the climb rate between them is not used."""
    if len(payload) < 10:
        raise ValueError(f"MSP_ALTITUDE payload too short: {len(payload)} bytes")
    estimate, _, baro = struct.unpack_from("<ihi", payload)
    return estimate, baro


MSP2_INAV_ANALOG = 0x2002
# batteryState_e (sensors/battery.h)
BATTERY_STATES = ("OK", "WARNING", "CRITICAL", "NOT_PRESENT")


@dataclass(frozen=True, slots=True)
class BatteryStatus:
    """``MSP2_INAV_ANALOG``: battery state (``BATTERY_STATES``), cells and voltage.

    With ``feature VBAT`` and the ``HITL_SIMULATE_BATTERY`` flag the voltage is
    the one the bridge sends (``battery.c``); without them INAV reads the ADC,
    about 0 V on USB power, and reports NOT_PRESENT.
    """

    state: int
    cells: int
    voltage_cv: int  # 0.01 V

    @property
    def state_name(self) -> str:
        return BATTERY_STATES[self.state] if self.state < len(BATTERY_STATES) else "?"


def decode_analog(payload: bytes) -> BatteryStatus:
    """Decode the start of ``MSP2_INAV_ANALOG`` (``fc_msp.c``): flags u8, vbat u16."""
    if len(payload) < 3:
        raise ValueError(f"MSP2_INAV_ANALOG payload too short: {len(payload)} bytes")
    flags = payload[0]
    return BatteryStatus((flags >> 2) & 0x3, flags >> 4, int.from_bytes(payload[1:3], "little"))
