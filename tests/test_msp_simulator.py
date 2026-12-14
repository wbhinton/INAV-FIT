"""MSP_SIMULATOR v3 codec tests against hand-built byte strings (SYS-BRG-001).

Expected bytes are written field by field in the order INAV 10's
``readMspSimulatorValues`` reads them, independent of the codec's struct formats.
"""

import pytest

from bridge.msp_simulator import (
    MSP_SIMULATOR,
    SimFlag,
    SimulatorInput,
    decode_simulator_reply,
    decode_simulator_request,
    encode_simulator_request,
    encode_simulator_stop,
)


def le(value: int, size: int, *, signed: bool = True) -> bytes:
    return value.to_bytes(size, "little", signed=signed)


RC = (1000, 1500, 2000, 1100, 1200, 1300, 1400, 1600)

FULL = SimulatorInput(
    flags=SimFlag.ENABLE
    | SimFlag.HAS_NEW_GPS_DATA
    | SimFlag.USE_IMU
    | SimFlag.EXT_BATTERY_VOLTAGE
    | SimFlag.AIRSPEED,
    gps_fix=2,
    gps_sats=12,
    lat_e7=473_977_420,
    lon_e7=-1_224_194_155,
    alt_cm=12_345,
    ground_speed_cms=1_500,
    ground_course_ddeg=2_700,
    vel_north_cms=-100,
    vel_east_cms=1_497,
    vel_down_cms=-25,
    roll_ddeg=-150,
    pitch_ddeg=35,
    yaw_ddeg=2_700,
    acc_x_mg=12,
    acc_y_mg=-34,
    acc_z_mg=1_002,
    gyro_x=-16,
    gyro_y=32,
    gyro_z=800,
    baro_pa=101_325,
    mag_x=16_000,
    mag_y=-200,
    mag_z=300,
    vbat_dv=126,
    airspeed_cms=1_650,
    rangefinder_cm=0xFFFF,
    current=250,
    rc_us=RC,
    rssi=1023,
)

FULL_FLAGS = 0x0001 | 0x0010 | 0x0008 | 0x0020 | 0x0040  # = 0x0079

FULL_SENSORS = (
    le(2, 1) + le(12, 1)  # fix, sats
    + le(473_977_420, 4) + le(-1_224_194_155, 4) + le(12_345, 4)  # lat, lon, alt
    + le(1_500, 2) + le(2_700, 2)  # ground speed, course
    + le(-100, 2) + le(1_497, 2) + le(-25, 2)  # vel N, E, D
    + le(-150, 2) + le(35, 2) + le(2_700, 2)  # roll, pitch, yaw
    + le(12, 2) + le(-34, 2) + le(1_002, 2)  # acc
    + le(-16, 2) + le(32, 2) + le(800, 2)  # gyro
    + le(101_325, 4)  # baro
    + le(16_000, 2) + le(-200, 2) + le(300, 2)  # mag
)  # fmt: skip

FULL_TAIL = (
    le(0xFFFF, 2, signed=False)  # rangefinder: no reading
    + le(250, 2)  # current
    + b"".join(le(ch, 2) for ch in RC)
    + le(1023, 2)  # rssi
)

FULL_PAYLOAD = (
    bytes([3]) + le(FULL_FLAGS, 2)  # version, flags
    + FULL_SENSORS
    + le(126, 1)  # vbat (EXT_BATTERY_VOLTAGE)
    + le(1_650, 2)  # airspeed (AIRSPEED)
    + FULL_TAIL
)  # fmt: skip


def test_command_id() -> None:
    assert MSP_SIMULATOR == 0x201F


def test_flag_values_match_runtime_config() -> None:
    assert SimFlag.USE_IMU == 0x0008
    assert SimFlag.GPS_TIMEOUT == 0x0100
    assert SimFlag.PITOT_FAILURE == 0x0200
    assert SimFlag.FAILSAFE_TRIGGERED == 0x2000
    assert SimFlag.SITL_MODE == 0x4000


def test_encode_full_frame_matches_hand_built_bytes() -> None:
    assert encode_simulator_request(FULL) == FULL_PAYLOAD
    assert len(FULL_PAYLOAD) == 3 + 52 + 1 + 2 + 22


def test_decode_full_frame() -> None:
    assert decode_simulator_request(FULL_PAYLOAD) == FULL


def test_vbat_and_airspeed_omitted_when_flags_clear() -> None:
    frame = SimulatorInput(
        flags=SimFlag.ENABLE | SimFlag.HAS_NEW_GPS_DATA,
        **{k: getattr(FULL, k) for k in ("gps_fix", "gps_sats", "lat_e7", "lon_e7", "alt_cm")},
    )
    payload = encode_simulator_request(frame)
    assert len(payload) == 3 + 52 + 22
    assert decode_simulator_request(payload) == frame


@pytest.mark.parametrize("flag", [SimFlag.AIRSPEED, SimFlag.EXTENDED_FLAGS])
def test_airspeed_slot_present_for_either_flag(flag: SimFlag) -> None:
    payload = encode_simulator_request(SimulatorInput(flags=SimFlag.ENABLE | flag, airspeed_cms=7))
    assert len(payload) == 3 + 52 + 2 + 22
    assert payload[55:57] == le(7, 2)


def test_pitot_failure_flag_on_wire() -> None:
    payload = encode_simulator_request(SimulatorInput(flags=SimFlag.ENABLE | SimFlag.PITOT_FAILURE))
    assert payload[:3] == bytes([3, 0x01, 0x02])


def test_flags_without_enable_are_refused() -> None:
    # INAV reboots the FC when flags are non-zero but HITL_ENABLE is clear.
    with pytest.raises(ValueError, match="reboot"):
        encode_simulator_request(SimulatorInput(flags=SimFlag.HAS_NEW_GPS_DATA))


def test_stop_payload() -> None:
    assert encode_simulator_stop() == bytes([3, 0, 0])


def test_out_of_range_field_names_the_problem() -> None:
    with pytest.raises(ValueError, match="sensor field"):
        encode_simulator_request(SimulatorInput(gyro_x=40_000))
    with pytest.raises(ValueError, match="vbat_dv"):
        encode_simulator_request(
            SimulatorInput(flags=SimFlag.ENABLE | SimFlag.EXT_BATTERY_VOLTAGE, vbat_dv=300)
        )


def test_wrong_rc_channel_count_is_refused() -> None:
    with pytest.raises(ValueError, match="8 channels"):
        encode_simulator_request(SimulatorInput(rc_us=(1500,) * 4))


def test_request_fits_fc_receive_buffer() -> None:
    assert len(FULL_PAYLOAD) <= 192


def test_decode_rejects_trailing_bytes_and_wrong_version() -> None:
    with pytest.raises(ValueError, match="trailing"):
        decode_simulator_request(FULL_PAYLOAD + b"\x00")
    with pytest.raises(ValueError, match="version"):
        decode_simulator_request(bytes([2]) + FULL_PAYLOAD[1:])


def test_decode_reply_armed_airplane() -> None:
    payload = (
        le(-250, 2) + le(120, 2) + le(0, 2) + le(300, 2)  # roll, pitch, yaw, throttle
        + bytes([0x80 | 0x40 | 0x20 | 0x03])  # airplane, armed, OSD off, slot 3
        + le(-123_456, 4)  # debug[3]
        + le(-152, 2) + le(31, 2) + le(2_695, 2)  # FC attitude
        + b"\x01\x02"  # OSD bytes, kept raw
    )  # fmt: skip
    reply = decode_simulator_reply(payload)
    assert (reply.roll_cmd, reply.pitch_cmd, reply.yaw_cmd, reply.throttle_cmd) == (
        -250,
        120,
        0,
        300,
    )
    assert reply.debug_slot == 3
    assert reply.is_airplane and reply.armed and reply.osd_feature_off
    assert not reply.osd_type_unsupported
    assert reply.debug_value == -123_456
    assert (reply.roll_ddeg, reply.pitch_ddeg, reply.yaw_ddeg) == (-152, 31, 2_695)
    assert reply.osd == b"\x01\x02"


def test_decode_reply_disarmed_throttle() -> None:
    payload = le(0, 2) * 3 + le(-500, 2) + bytes([0x80]) + le(0, 4) + le(0, 2) * 3
    reply = decode_simulator_reply(payload)
    assert reply.throttle_cmd == -500
    assert not reply.armed
    assert reply.osd == b""


def test_decode_reply_too_short() -> None:
    with pytest.raises(ValueError, match="shorter"):
        decode_simulator_reply(bytes(18))
