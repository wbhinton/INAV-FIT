"""``MSP_SIMULATOR`` (0x201F) payload codec, simulator protocol v3.

Mirrors INAV 10 ``src/main/fc/fc_msp.c`` (``mspProcessSimulatorCommand``,
``readMspSimulatorValues``) and the flags in ``src/main/fc/runtime_config.h``
on the ``maintenance-10.x`` branch. Supports SYS-BRG-001.

All fields are in the FC's wire units (integers); conversion from X-Plane's
physical units happens elsewhere. All multi-byte fields are little-endian.

Request layout (host to FC), in read order::

    version u8 (=3) | flags u16
    gps_fix u8 | gps_sats u8 | lat i32 (1e-7 deg) | lon i32 (1e-7 deg)
    alt i32 (cm) | ground_speed i16 (cm/s) | ground_course i16 (0.1 deg)
    vel_north i16 | vel_east i16 | vel_down i16 (cm/s)
    roll i16 | pitch i16 | yaw i16 (0.1 deg)       ignored with HITL_USE_IMU
    acc x,y,z i16 (1/1000 g)
    gyro x,y,z i16 (1/16 deg/s)
    baro i32 (Pa)
    mag x,y,z i16 (FC divides by 20)
    vbat u8 (0.1 V)              only if HITL_EXT_BATTERY_VOLTAGE
    airspeed u16 (cm/s)          only if HITL_AIRSPEED or HITL_EXTENDED_FLAGS
    rangefinder u16 (cm, 0xFFFF = no reading)
    current u16                  (units not yet verified)
    rc[8] u16 (us) | rssi u16    used only with HITL_SIM_RC_INPUT

The GPS, attitude, rangefinder, current and RC blocks are always on the wire;
the FC skips them when the matching flag or sensor is off. The vbat and
airspeed fields are not: their presence follows the flags.

Reply layout (FC to host)::

    roll, pitch, yaw, throttle i16 (stabilized mixer inputs; throttle -500 when disarmed)
    debug_info u8 (bits 0-2 slot, 4 OSD type unsupported, 5 OSD feature off,
                   6 armed, 7 airplane)
    debug_value i32 (debug[slot])
    roll, pitch, yaw i16 (FC attitude, 0.1 deg)
    OSD data (variable, kept raw)
"""

from __future__ import annotations

import enum
import struct
from dataclasses import dataclass, field

__all__ = [
    "MSP_SIMULATOR",
    "SIMULATOR_PROTOCOL_V3",
    "SIM_RC_CHANNELS",
    "SimFlag",
    "SimulatorInput",
    "SimulatorReply",
    "decode_simulator_reply",
    "decode_simulator_request",
    "encode_simulator_request",
    "encode_simulator_stop",
]

MSP_SIMULATOR = 0x201F
SIMULATOR_PROTOCOL_V3 = 3
SIM_RC_CHANNELS = 8  # HITL_SIM_MAX_RC_INPUTS


class SimFlag(enum.IntFlag):
    """``simulatorFlags_t`` from ``runtime_config.h``."""

    NONE = 0
    ENABLE = 1 << 0
    SIMULATE_BATTERY = 1 << 1
    MUTE_BEEPER = 1 << 2
    USE_IMU = 1 << 3
    HAS_NEW_GPS_DATA = 1 << 4
    EXT_BATTERY_VOLTAGE = 1 << 5
    AIRSPEED = 1 << 6
    EXTENDED_FLAGS = 1 << 7
    GPS_TIMEOUT = 1 << 8
    PITOT_FAILURE = 1 << 9
    CURRENT_SENSOR = 1 << 10
    SIM_RC_INPUT = 1 << 11
    RANGEFINDER = 1 << 12
    FAILSAFE_TRIGGERED = 1 << 13
    SITL_MODE = 1 << 14


@dataclass(frozen=True, slots=True)
class SimulatorInput:
    """One host-to-FC sensor frame, in wire units."""

    flags: SimFlag = SimFlag.ENABLE
    gps_fix: int = 0  # 0 = no fix, 1 = 2D, 2 = 3D
    gps_sats: int = 0
    lat_e7: int = 0
    lon_e7: int = 0
    alt_cm: int = 0
    ground_speed_cms: int = 0
    ground_course_ddeg: int = 0
    vel_north_cms: int = 0
    vel_east_cms: int = 0
    vel_down_cms: int = 0
    roll_ddeg: int = 0
    pitch_ddeg: int = 0
    yaw_ddeg: int = 0
    acc_x_mg: int = 0
    acc_y_mg: int = 0
    acc_z_mg: int = 0
    gyro_x: int = 0  # 1/16 deg/s
    gyro_y: int = 0
    gyro_z: int = 0
    baro_pa: int = 0
    mag_x: int = 0
    mag_y: int = 0
    mag_z: int = 0
    vbat_dv: int = 0  # sent only with EXT_BATTERY_VOLTAGE
    airspeed_cms: int = 0  # sent only with AIRSPEED or EXTENDED_FLAGS
    rangefinder_cm: int = 0xFFFF
    current: int = 0
    rc_us: tuple[int, ...] = field(default=(1500,) * SIM_RC_CHANNELS)
    rssi: int = 0


@dataclass(frozen=True, slots=True)
class SimulatorReply:
    """One FC-to-host reply, in wire units."""

    roll_cmd: int
    pitch_cmd: int
    yaw_cmd: int
    throttle_cmd: int
    debug_slot: int
    osd_type_unsupported: bool
    osd_feature_off: bool
    armed: bool
    is_airplane: bool
    debug_value: int
    roll_ddeg: int
    pitch_ddeg: int
    yaw_ddeg: int
    osd: bytes


_HEAD = struct.Struct("<BH")
_SENSORS = struct.Struct(
    "<BB"  # gps fix, sats
    "iii"  # lat, lon, alt
    "hh"  # ground speed, course
    "hhh"  # vel NED
    "hhh"  # attitude
    "hhh"  # acc
    "hhh"  # gyro
    "i"  # baro
    "hhh"  # mag
)
_VBAT = struct.Struct("<B")
_AIRSPEED = struct.Struct("<H")
_V3_TAIL = struct.Struct(f"<HH{SIM_RC_CHANNELS}HH")  # rangefinder, current, rc, rssi
_REPLY = struct.Struct("<hhhhBihhh")

_SENSOR_FIELDS = (
    "gps_fix", "gps_sats", "lat_e7", "lon_e7", "alt_cm",
    "ground_speed_cms", "ground_course_ddeg",
    "vel_north_cms", "vel_east_cms", "vel_down_cms",
    "roll_ddeg", "pitch_ddeg", "yaw_ddeg",
    "acc_x_mg", "acc_y_mg", "acc_z_mg",
    "gyro_x", "gyro_y", "gyro_z",
    "baro_pa",
    "mag_x", "mag_y", "mag_z",
)  # fmt: skip


def _has_vbat(flags: SimFlag) -> bool:
    return SimFlag.EXT_BATTERY_VOLTAGE in flags


def _has_airspeed(flags: SimFlag) -> bool:
    return bool(flags & (SimFlag.AIRSPEED | SimFlag.EXTENDED_FLAGS))


def _pack(fmt: struct.Struct, name: str, *values: int) -> bytes:
    try:
        return fmt.pack(*values)
    except struct.error as exc:
        raise ValueError(f"{name} out of range for its wire type: {values}") from exc


def encode_simulator_request(frame: SimulatorInput) -> bytes:
    """Encode a v3 ``MSP_SIMULATOR`` request payload.

    Refuses a frame with flags set but ``ENABLE`` clear: INAV reboots the FC
    on that. Use :func:`encode_simulator_stop` to leave HITL mode.
    """
    flags = SimFlag(frame.flags)
    if SimFlag.ENABLE not in flags:
        raise ValueError(
            "flags without SimFlag.ENABLE make INAV reboot the FC; "
            "use encode_simulator_stop() to leave HITL mode"
        )
    if len(frame.rc_us) != SIM_RC_CHANNELS:
        raise ValueError(f"rc_us needs {SIM_RC_CHANNELS} channels, got {len(frame.rc_us)}")

    parts = [
        _pack(_HEAD, "flags", SIMULATOR_PROTOCOL_V3, flags),
        _pack(_SENSORS, "sensor field", *(getattr(frame, n) for n in _SENSOR_FIELDS)),
    ]
    if _has_vbat(flags):
        parts.append(_pack(_VBAT, "vbat_dv", frame.vbat_dv))
    if _has_airspeed(flags):
        parts.append(_pack(_AIRSPEED, "airspeed_cms", frame.airspeed_cms))
    parts.append(
        _pack(
            _V3_TAIL,
            "rangefinder/current/rc/rssi",
            frame.rangefinder_cm,
            frame.current,
            *frame.rc_us,
            frame.rssi,
        )
    )
    return b"".join(parts)


def encode_simulator_stop() -> bytes:
    """Payload that makes INAV leave HITL mode and disarm (flags = 0)."""
    return _HEAD.pack(SIMULATOR_PROTOCOL_V3, 0)


def decode_simulator_request(payload: bytes) -> SimulatorInput:
    """Decode a full v3 request payload (for logs, replay and tests)."""
    version, raw_flags = _HEAD.unpack_from(payload, 0)
    if version != SIMULATOR_PROTOCOL_V3:
        raise ValueError(f"unsupported simulator protocol version {version}")
    flags = SimFlag(raw_flags)
    offset = _HEAD.size
    values = dict(zip(_SENSOR_FIELDS, _SENSORS.unpack_from(payload, offset), strict=True))
    offset += _SENSORS.size
    if _has_vbat(flags):
        (values["vbat_dv"],) = _VBAT.unpack_from(payload, offset)
        offset += _VBAT.size
    if _has_airspeed(flags):
        (values["airspeed_cms"],) = _AIRSPEED.unpack_from(payload, offset)
        offset += _AIRSPEED.size
    tail = _V3_TAIL.unpack_from(payload, offset)
    offset += _V3_TAIL.size
    if offset != len(payload):
        raise ValueError(f"{len(payload) - offset} unexpected trailing bytes")
    return SimulatorInput(
        flags=flags,
        rangefinder_cm=tail[0],
        current=tail[1],
        rc_us=tuple(tail[2 : 2 + SIM_RC_CHANNELS]),
        rssi=tail[-1],
        **values,
    )


def decode_simulator_reply(payload: bytes) -> SimulatorReply:
    """Decode the FC's reply to ``MSP_SIMULATOR``."""
    if len(payload) < _REPLY.size:
        raise ValueError(f"reply of {len(payload)} bytes is shorter than {_REPLY.size}")
    roll, pitch, yaw, thr, info, debug, a_roll, a_pitch, a_yaw = _REPLY.unpack_from(payload)
    return SimulatorReply(
        roll_cmd=roll,
        pitch_cmd=pitch,
        yaw_cmd=yaw,
        throttle_cmd=thr,
        debug_slot=info & 0x07,
        osd_type_unsupported=bool(info & 0x10),
        osd_feature_off=bool(info & 0x20),
        armed=bool(info & 0x40),
        is_airplane=bool(info & 0x80),
        debug_value=debug,
        roll_ddeg=a_roll,
        pitch_ddeg=a_pitch,
        yaw_ddeg=a_yaw,
        osd=bytes(payload[_REPLY.size :]),
    )
