"""Turn X-Plane truth into MSP_SIMULATOR sensor frames.

Axis, sign and scale conventions follow the INAV-X-Plane-XITL plugin
(MIT, Scavanger/INAV-X-Plane-XITL commit 26fa5a7, ``SimData::sendToINAV_HITL``),
so the FC sees the same data it already flies with under XITL (decision D-014),
except NED velocity, which is the real one by default (D-015):

==============  =========================================  ======================
Field           Source                                     Wire value
==============  =========================================  ======================
lat, lon        RPOS (double, deg)                         deg * 1e7
alt             RPOS elevation MSL (m)                     cm
ground speed    ``position/groundspeed`` (m/s)             cm/s
ground course   ``position/hpath`` (deg)                   0.1 deg, 0..3599
vel N, E, D     RPOS world velocity, or zero (XITL)        cm/s
roll            RPOS roll (deg, right wing down +)         0.1 deg
pitch           RPOS pitch (deg, nose up +)                -0.1 deg (nose up -)
yaw             RPOS true heading (deg)                    0.1 deg, 0..3599
acc x, y, z     ``g_axil``, ``g_side``, ``g_nrml`` (g)     -x, +y, +z in 1/1000 g
gyro x, y, z    RPOS P, Q, R (rad/s)                       +P, -Q, -R in 1/16 deg/s
baro            ``barometer_current_pas`` (Pa)             Pa
airspeed        ``position/true_airspeed`` (m/s)           cm/s
==============  =========================================  ======================

Like XITL, GPS fields refresh at 5 Hz and ``HAS_NEW_GPS_DATA`` is set only
on those frames; everything else is sent every frame. The magnetometer
reports magnetic north as a unit vector rotated into the body frame by the
aircraft attitude, scaled by 16000, exactly as XITL computes it (yaw
negated, conj(q) * v * q; INAV ignores it unless ``mag_hardware`` is set).
Battery voltage is simulated only when ``battery_dv`` is set; current,
rangefinder and RC input are not.

Pure code: it is tested offline and fault transforms (SYS-FLT-002) will sit
between this encoder and the MSP link.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass
from typing import NamedTuple

from bridge.msp_simulator import SimFlag, SimulatorInput
from bridge.xplane_truth import TruthSample

__all__ = [
    "GPS_FIX_3D",
    "SensorConfig",
    "SensorEncoder",
    "VelNedMode",
    "mag_body",
    "round_half_away",
]

GPS_FIX_3D = 2
INT16_MIN, INT16_MAX = -32768, 32767


class VelNedMode(enum.Enum):
    """What to send in the GPS NED velocity fields."""

    TRUE = "true"  # X-Plane world velocity rotated to north/east/down (D-015)
    ZERO = "zero"  # XITL behaviour; INAV's position estimate drifts by
    # hundreds of metres in nav modes (flight A, 14 Dec 2026)


@dataclass(frozen=True, slots=True)
class SensorConfig:
    """Choices about what the simulated sensors report."""

    use_imu: bool = False  # True: INAV runs its own AHRS (needed for IMU faults)
    airspeed: bool = True  # report airspeed (pitot_hardware = MSP, D-053)
    gps_rate_hz: float = 5.0
    gps_sats: int = 12
    vel_ned: VelNedMode = VelNedMode.TRUE
    mag: bool = True  # False sends zeros, which INAV reads as a compass failure
    mute_beeper: bool = True
    # Battery voltage to report in 0.1 V (1-255), or 0: not simulated. INAV uses
    # it only with ``feature VBAT`` (``configs/inav/variants/battery-sim.txt``).
    battery_dv: int = 0

    def __post_init__(self) -> None:
        if not 0 <= self.battery_dv <= 255:
            raise ValueError("battery_dv must be 0 (off) or 1-255 (0.1 V)")


class _Gps(NamedTuple):
    gps_fix: int
    gps_sats: int
    lat_e7: int
    lon_e7: int
    alt_cm: int
    ground_speed_cms: int
    ground_course_ddeg: int
    vel_north_cms: int
    vel_east_cms: int
    vel_down_cms: int


def round_half_away(x: float) -> int:
    """Round like C's ``round()``: halves go away from zero."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def _int16(x: float) -> int:
    return max(INT16_MIN, min(INT16_MAX, round_half_away(x)))


def _quat_from_euler_deg(roll: float, pitch: float, yaw: float) -> tuple[float, ...]:
    """XITL ``computeQuaternionFromEuler``: roll-pitch-yaw in degrees, yaw negated."""
    hr, hp, hy = (math.radians(a) * 0.5 for a in (roll, pitch, -yaw))
    cr, sr = math.cos(hr), math.sin(hr)
    cp, sp = math.cos(hp), math.sin(hp)
    cy, sy = math.cos(hy), math.sin(hy)
    return (
        cr * cp * cy + sr * sp * sy,
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
    )


def _qmul(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, float, float, float]:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    )


def mag_body(roll_deg: float, pitch_deg: float, heading_deg: float) -> tuple[float, float, float]:
    """North unit vector in the body frame, as XITL's ``transformVectorEarthToBody``."""
    q = _quat_from_euler_deg(roll_deg, pitch_deg, heading_deg)
    conj = (q[0], -q[1], -q[2], -q[3])
    north = (0.0, 1.0, -0.0, 0.0)  # pure quaternion of (1, 0, 0) with y negated (NED to NEU)
    _, x, y, z = _qmul(_qmul(conj, north), q)
    return x, y, z


def _decideg_0_3599(deg: float) -> int:
    return round_half_away(deg * 10) % 3600


class SensorEncoder:
    """Build one ``SimulatorInput`` per truth sample.

    Stateful only for the GPS rate: GPS fields are refreshed when at least
    one GPS period has passed (by the sample's host time) and held between.
    """

    def __init__(self, config: SensorConfig | None = None) -> None:
        self.config = config or SensorConfig()
        if self.config.gps_rate_hz <= 0:
            raise ValueError("gps_rate_hz must be positive")
        self._gps_period_ns = round(1e9 / self.config.gps_rate_hz)
        self._last_gps_ns: int | None = None
        self._gps: _Gps | None = None

    def encode(self, truth: TruthSample) -> SimulatorInput:
        """Convert one truth sample; raises ``ValueError`` if it is incomplete."""
        missing = [
            name
            for name in ("tas_ms", "g_normal", "g_axial", "g_side", "baro_pa", "groundspeed_ms")
            if math.isnan(getattr(truth, name))
        ]
        if missing or math.isnan(truth.track_deg):
            raise ValueError(f"truth sample has no RREF values yet: {missing or ['track_deg']}")

        cfg = self.config
        new_gps = (
            self._last_gps_ns is None or truth.host_ns - self._last_gps_ns >= self._gps_period_ns
        )
        if new_gps or self._gps is None:
            self._last_gps_ns = truth.host_ns
            self._gps = self._gps_fields(truth)
        gps = self._gps

        flags = SimFlag.ENABLE
        if cfg.mute_beeper:
            flags |= SimFlag.MUTE_BEEPER
        if cfg.use_imu:
            flags |= SimFlag.USE_IMU
        if cfg.airspeed:
            flags |= SimFlag.AIRSPEED
        if new_gps:
            flags |= SimFlag.HAS_NEW_GPS_DATA
        if cfg.battery_dv:
            flags |= SimFlag.SIMULATE_BATTERY | SimFlag.EXT_BATTERY_VOLTAGE

        r = truth.rpos
        deg_s = math.degrees
        mx, my, mz = (
            mag_body(r.roll_deg, r.pitch_deg, r.heading_deg) if cfg.mag else (0.0, 0.0, 0.0)
        )
        return SimulatorInput(
            flags=flags,
            gps_fix=gps.gps_fix,
            gps_sats=gps.gps_sats,
            lat_e7=gps.lat_e7,
            lon_e7=gps.lon_e7,
            alt_cm=gps.alt_cm,
            ground_speed_cms=gps.ground_speed_cms,
            ground_course_ddeg=gps.ground_course_ddeg,
            vel_north_cms=gps.vel_north_cms,
            vel_east_cms=gps.vel_east_cms,
            vel_down_cms=gps.vel_down_cms,
            roll_ddeg=_int16(r.roll_deg * 10),
            pitch_ddeg=_int16(-r.pitch_deg * 10),
            yaw_ddeg=_decideg_0_3599(r.heading_deg),
            acc_x_mg=_int16(-truth.g_axial * 1000),
            acc_y_mg=_int16(truth.g_side * 1000),
            acc_z_mg=_int16(truth.g_normal * 1000),
            gyro_x=_int16(deg_s(r.p_rad_s) * 16),
            gyro_y=_int16(-deg_s(r.q_rad_s) * 16),
            gyro_z=_int16(-deg_s(r.r_rad_s) * 16),
            baro_pa=round_half_away(truth.baro_pa),
            mag_x=_int16(mx * 16000),
            mag_y=_int16(my * 16000),
            mag_z=_int16(mz * 16000),
            airspeed_cms=max(0, min(0xFFFF, round_half_away(truth.tas_ms * 100))),
            vbat_dv=cfg.battery_dv,
        )

    def _gps_fields(self, truth: TruthSample) -> _Gps:
        r = truth.rpos
        if self.config.vel_ned is VelNedMode.TRUE:
            north, east, down = -r.vel_south_ms, r.vel_east_ms, -r.vel_up_ms
        else:
            north = east = down = 0.0
        return _Gps(
            gps_fix=GPS_FIX_3D,
            gps_sats=self.config.gps_sats,
            lat_e7=round_half_away(r.lat_deg * 1e7),
            lon_e7=round_half_away(r.lon_deg * 1e7),
            alt_cm=round_half_away(r.elevation_m * 100),
            ground_speed_cms=_int16(truth.groundspeed_ms * 100),
            ground_course_ddeg=_decideg_0_3599(truth.track_deg),
            vel_north_cms=_int16(north * 100),
            vel_east_cms=_int16(east * 100),
            vel_down_cms=_int16(down * 100),
        )
