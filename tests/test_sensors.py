"""Truth-to-sensor conversion tests (SYS-BRG-001, SYS-BRG-004).

Expected values are worked by hand from the conventions table in
``bridge/sensors.py`` (XITL ``SimData::sendToINAV_HITL``).
"""

import math
from dataclasses import replace

import pytest

from bridge.msp_simulator import SimFlag, decode_simulator_request, encode_simulator_request
from bridge.sensors import SensorConfig, SensorEncoder, VelNedMode, mag_body, round_half_away
from bridge.xplane_truth import TruthSample
from bridge.xplane_udp import Rpos

RPOS = Rpos(
    lon_deg=-83.4581860,
    lat_deg=34.9154256,
    elevation_m=612.25,
    agl_m=40.0,
    pitch_deg=2.0,
    heading_deg=270.04,
    roll_deg=-10.0,
    vel_east_ms=-15.0,
    vel_up_ms=0.5,
    vel_south_ms=0.25,
    p_rad_s=0.1,
    q_rad_s=-0.25,
    r_rad_s=0.5,
)

TRUTH = TruthSample(
    host_ns=1_000_000_000,
    rpos=RPOS,
    tas_ms=17.5,
    ias_kt=33.0,
    g_normal=1.0,
    g_axial=-0.05,
    g_side=0.02,
    baro_pa=92_636.4,
    groundspeed_ms=15.004,
    track_deg=359.96,
    sim_time_s=120.0,
    paused=0.0,
)


def test_round_half_away_matches_c_round() -> None:
    assert [round_half_away(x) for x in (0.5, 1.5, 2.5, -0.5, -2.5, 2.4999)] == [1, 2, 3, -1, -3, 2]


def test_encode_hand_worked_frame() -> None:
    frame = SensorEncoder().encode(TRUTH)
    assert frame.flags == (
        SimFlag.ENABLE | SimFlag.MUTE_BEEPER | SimFlag.AIRSPEED | SimFlag.HAS_NEW_GPS_DATA
    )
    # GPS
    assert (frame.gps_fix, frame.gps_sats) == (2, 12)
    assert (frame.lat_e7, frame.lon_e7, frame.alt_cm) == (349_154_256, -834_581_860, 61_225)
    assert frame.ground_speed_cms == 1500  # 15.004 m/s
    assert frame.ground_course_ddeg == 0  # 359.96 deg rounds to 3600, wraps to 0
    # Velocity, D-015 default: X-Plane x east, y up, z south; NED = (-south, east, -up)
    assert (frame.vel_north_cms, frame.vel_east_cms, frame.vel_down_cms) == (-25, -1500, -50)
    # Attitude: roll as is, pitch negated, yaw 0..3599
    assert (frame.roll_ddeg, frame.pitch_ddeg, frame.yaw_ddeg) == (-100, -20, 2700)
    # Accelerometer: x negated, milli-g
    assert (frame.acc_x_mg, frame.acc_y_mg, frame.acc_z_mg) == (50, 20, 1000)
    # Gyro: P, -Q, -R in 1/16 deg/s. 0.1 rad/s = 5.7296 deg/s -> 91.67;
    # 0.25 rad/s = 14.3239 deg/s -> 229.18; 0.5 rad/s = 28.6479 deg/s -> 458.37
    assert (frame.gyro_x, frame.gyro_y, frame.gyro_z) == (92, 229, -458)
    assert frame.baro_pa == 92_636
    assert frame.airspeed_cms == 1750
    # Heading 270, roll -10, pitch 2: north is off the right wing (y negative).
    assert frame.mag_y < -15_000


def test_zero_ned_velocity_option_reproduces_xitl() -> None:
    # The default sends real velocity (hand-worked above); ZERO sends what XITL does.
    enc = SensorEncoder(SensorConfig(vel_ned=VelNedMode.ZERO))
    frame = enc.encode(TRUTH)
    assert (frame.vel_north_cms, frame.vel_east_cms, frame.vel_down_cms) == (0, 0, 0)


def test_flags_follow_config() -> None:
    frame = SensorEncoder(SensorConfig(use_imu=True, airspeed=False, mute_beeper=False)).encode(
        TRUTH
    )
    assert frame.flags == SimFlag.ENABLE | SimFlag.USE_IMU | SimFlag.HAS_NEW_GPS_DATA


def test_gps_refreshes_at_5_hz_and_holds_between() -> None:
    enc = SensorEncoder()
    first = enc.encode(TRUTH)
    moved = replace(TRUTH, rpos=replace(RPOS, lat_deg=35.0, roll_deg=5.0))

    held = enc.encode(replace(moved, host_ns=TRUTH.host_ns + 100_000_000))
    assert SimFlag.HAS_NEW_GPS_DATA not in held.flags
    assert held.lat_e7 == first.lat_e7  # GPS held
    assert held.roll_ddeg == 50  # attitude every frame

    fresh = enc.encode(replace(moved, host_ns=TRUTH.host_ns + 200_000_000))
    assert SimFlag.HAS_NEW_GPS_DATA in fresh.flags
    assert fresh.lat_e7 == 350_000_000


def test_values_clamp_to_wire_types() -> None:
    wild = replace(
        TRUTH, g_normal=40.0, tas_ms=-3.0, rpos=replace(RPOS, p_rad_s=100.0, heading_deg=-0.04)
    )
    frame = SensorEncoder().encode(wild)
    assert frame.acc_z_mg == 32767
    assert frame.gyro_x == 32767
    assert frame.airspeed_cms == 0
    assert frame.yaw_ddeg == 0  # -0.4 rounds to 0


def test_negative_heading_wraps() -> None:
    frame = SensorEncoder().encode(replace(TRUTH, rpos=replace(RPOS, heading_deg=-90.0)))
    assert frame.yaw_ddeg == 2700


def test_incomplete_truth_is_refused() -> None:
    with pytest.raises(ValueError, match="no RREF"):
        SensorEncoder().encode(replace(TRUTH, baro_pa=math.nan))


def test_frame_encodes_to_valid_wire_payload() -> None:
    frame = SensorEncoder().encode(TRUTH)
    payload = encode_simulator_request(frame)
    assert len(payload) == 3 + 52 + 2 + 22  # airspeed slot, no vbat
    assert decode_simulator_request(payload) == frame


def test_bad_gps_rate_is_refused() -> None:
    with pytest.raises(ValueError):
        SensorEncoder(SensorConfig(gps_rate_hz=0))


@pytest.mark.parametrize(
    ("roll", "pitch", "heading", "expected"),
    [
        (0, 0, 0, (16000, 0, 0)),  # facing north: north straight ahead
        (0, 0, 90, (0, 16000, 0)),  # facing east: north off the left wing
        (0, 0, 180, (-16000, 0, 0)),
        (0, 0, 270, (0, -16000, 0)),
        (0, 10, 0, (15757, 0, 2778)),  # cos 10 deg, sin 10 deg
        (30, 0, 90, (0, 13856, -8000)),  # cos 30 deg, -sin 30 deg
    ],
)
def test_mag_matches_xitl_rotation(
    roll: float, pitch: float, heading: float, expected: tuple[int, int, int]
) -> None:
    x, y, z = mag_body(roll, pitch, heading)
    assert tuple(round_half_away(v * 16000) for v in (x, y, z)) == expected


def test_mag_off_sends_zeros() -> None:
    frame = SensorEncoder(SensorConfig(mag=False)).encode(TRUTH)
    assert (frame.mag_x, frame.mag_y, frame.mag_z) == (0, 0, 0)
