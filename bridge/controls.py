"""Apply the FC's stabilized outputs to X-Plane's controls.

INAV returns mixer inputs (roll, pitch, yaw, throttle in -500..500), not
servo positions, so the aircraft model does the elevon mixing. Following
XITL (``SimData::sendToXPlane_HITL``, commit 26fa5a7; decision D-014) they
drive the joystick datarefs under ``override_joystick``:

=====================  ==========================================  ==========
Dataref                Value                                       Range
=====================  ==========================================  ==========
yoke_roll_ratio        roll / 500                                  -1..1
yoke_pitch_ratio       -pitch / 500                                -1..1
yoke_heading_ratio     -yaw / 500                                  -1..1
throttle_ratio_all     (throttle + 500) / 1000                     0..1
=====================  ==========================================  ==========

Observed on the bench with XITL flying INAV 10 cruise: throttle ratio 0.588
(FC throttle 88, about 1588 us against ``nav_fw_cruise_thr = 1600``).

Unlike XITL, :func:`release_packets` hands the controls back to X-Plane.
"""

from __future__ import annotations

from dataclasses import dataclass

from bridge.msp_simulator import SimulatorReply
from bridge.xplane_udp import encode_dref

__all__ = [
    "OVERRIDE_JOYSTICK",
    "PARKING_BRAKE",
    "PITCH",
    "ROLL",
    "THROTTLE",
    "YAW",
    "ControlRatios",
    "control_packets",
    "ratios_from_reply",
    "release_packets",
]

OVERRIDE_JOYSTICK = "sim/operation/override/override_joystick"
ROLL = "sim/joystick/yoke_roll_ratio"
PITCH = "sim/joystick/yoke_pitch_ratio"
YAW = "sim/joystick/yoke_heading_ratio"
THROTTLE = "sim/cockpit2/engine/actuators/throttle_ratio_all"
PARKING_BRAKE = "sim/flightmodel/controls/parkbrake"

FC_INPUT_RANGE = 500.0


@dataclass(frozen=True, slots=True)
class ControlRatios:
    """X-Plane control positions: roll, pitch, yaw in -1..1, throttle in 0..1."""

    roll: float
    pitch: float
    yaw: float
    throttle: float


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def ratios_from_reply(reply: SimulatorReply) -> ControlRatios:
    """Map one MSP_SIMULATOR reply to control positions (clamped)."""
    return ControlRatios(
        roll=_clamp(reply.roll_cmd / FC_INPUT_RANGE, -1.0, 1.0),
        pitch=_clamp(-reply.pitch_cmd / FC_INPUT_RANGE, -1.0, 1.0),
        yaw=_clamp(-reply.yaw_cmd / FC_INPUT_RANGE, -1.0, 1.0),
        throttle=_clamp((reply.throttle_cmd + FC_INPUT_RANGE) / (2 * FC_INPUT_RANGE), 0.0, 1.0),
    )


def control_packets(ratios: ControlRatios) -> list[bytes]:
    """DREF packets for one frame. The override is re-sent every frame, as XITL
    does, so a flight reload in X-Plane cannot silently drop it."""
    return [
        encode_dref(OVERRIDE_JOYSTICK, 1.0),
        encode_dref(ROLL, ratios.roll),
        encode_dref(PITCH, ratios.pitch),
        encode_dref(YAW, ratios.yaw),
        encode_dref(THROTTLE, ratios.throttle),
    ]


def release_packets() -> list[bytes]:
    """Centre the stick, close the throttle, then give control back to X-Plane."""
    return [
        *control_packets(ControlRatios(0.0, 0.0, 0.0, 0.0))[1:],
        encode_dref(OVERRIDE_JOYSTICK, 0.0),
    ]
