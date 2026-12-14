"""FC output to X-Plane control tests (DREF format and XITL mapping)."""

import struct

import pytest

from bridge.controls import (
    OVERRIDE_JOYSTICK,
    PITCH,
    ROLL,
    THROTTLE,
    YAW,
    ControlRatios,
    control_packets,
    ratios_from_reply,
    release_packets,
)
from bridge.msp_simulator import SimulatorReply
from bridge.xplane_udp import encode_dref


def reply(roll: int = 0, pitch: int = 0, yaw: int = 0, throttle: int = -500) -> SimulatorReply:
    return SimulatorReply(
        roll_cmd=roll,
        pitch_cmd=pitch,
        yaw_cmd=yaw,
        throttle_cmd=throttle,
        debug_slot=0,
        osd_type_unsupported=False,
        osd_feature_off=False,
        armed=True,
        is_airplane=True,
        debug_value=0,
        roll_ddeg=0,
        pitch_ddeg=0,
        yaw_ddeg=0,
        osd=b"",
    )


def decode_dref(packet: bytes) -> tuple[str, float]:
    value = struct.unpack_from("<f", packet, 5)[0]
    path = packet[9:].split(b"\x00", 1)[0].decode()
    return path, value


def test_dref_layout_matches_x_plane_doc() -> None:
    packet = encode_dref("sim/time/paused", 1.0)
    assert len(packet) == 509
    assert packet[:5] == b"DREF\x00"
    assert packet[5:9] == struct.pack("<f", 1.0)
    path = b"sim/time/paused"
    assert packet[9 : 9 + len(path)] == path
    assert packet[9 + len(path)] == 0
    assert packet[10 + len(path) :] == b" " * (500 - len(path) - 1)


def test_dref_rejects_long_path() -> None:
    with pytest.raises(ValueError):
        encode_dref("x" * 500, 0.0)


def test_mapping_signs_and_scale() -> None:
    r = ratios_from_reply(reply(roll=250, pitch=100, yaw=-50, throttle=88))
    assert r == ControlRatios(roll=0.5, pitch=-0.2, yaw=0.1, throttle=0.588)


def test_disarmed_throttle_is_closed() -> None:
    assert ratios_from_reply(reply(throttle=-500)).throttle == 0.0


def test_mapping_clamps() -> None:
    r = ratios_from_reply(reply(roll=900, pitch=-900, yaw=600, throttle=700))
    assert r == ControlRatios(roll=1.0, pitch=1.0, yaw=-1.0, throttle=1.0)


def test_control_packets_order_and_values() -> None:
    packets = control_packets(ControlRatios(roll=0.5, pitch=-0.25, yaw=0.0, throttle=0.75))
    assert [decode_dref(p) for p in packets] == [
        (OVERRIDE_JOYSTICK, 1.0),
        (ROLL, 0.5),
        (PITCH, -0.25),
        (YAW, 0.0),
        (THROTTLE, 0.75),
    ]


def test_release_centres_then_drops_override() -> None:
    assert [decode_dref(p) for p in release_packets()] == [
        (ROLL, 0.0),
        (PITCH, 0.0),
        (YAW, 0.0),
        (THROTTLE, 0.0),
        (OVERRIDE_JOYSTICK, 0.0),
    ]
