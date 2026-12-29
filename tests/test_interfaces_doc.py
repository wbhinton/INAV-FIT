"""docs/interfaces.md agrees with the code (SYS-DOC-002)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bridge import controls, fc_status, surfaces, xplane_truth
from bridge.msp import MSP_FC_MAX_REQUEST_PAYLOAD, encode_request
from bridge.msp_simulator import (
    MSP_SIMULATOR,
    SimFlag,
    SimulatorInput,
    encode_simulator_request,
)
from bridge.run import BridgeConfig
from bridge.xplane_udp import XPLANE_PORT, encode_dref
from harness import mission, xplane_reset, xplane_weather

DOC = Path("docs/interfaces.md").read_text(encoding="utf-8")


def test_request_sizes() -> None:
    def size(flags: SimFlag) -> int:
        return len(encode_simulator_request(SimulatorInput(flags=flags)))

    plain = size(SimFlag.ENABLE)
    air = size(SimFlag.ENABLE | SimFlag.AIRSPEED)
    battery = size(SimFlag.ENABLE | SimFlag.AIRSPEED | SimFlag.EXT_BATTERY_VOLTAGE)
    assert f"{plain} bytes of payload, {air} with airspeed, {battery} with battery" in DOC
    assert f"{len(encode_request(MSP_SIMULATOR))} bytes around the payload" in DOC
    assert f"payload over {MSP_FC_MAX_REQUEST_PAYLOAD} bytes" in DOC


def test_flag_bits() -> None:
    rows = re.findall(r"^\| `([A-Z_]+)` \| (\d+) \|", DOC, re.MULTILINE)
    assert len(rows) == 9
    for name, bit in rows:
        assert SimFlag[name].value == 1 << int(bit), name


def test_msp_commands() -> None:
    rows = re.findall(r"`(MSP2?_[A-Z_]+)` \((0x[0-9A-F]+|\d+)\)", DOC)
    known = {**vars(fc_status), **vars(mission), "MSP_SIMULATOR": MSP_SIMULATOR}
    assert len(rows) >= 10
    for name, number in rows:
        assert known[name] == int(number, 0), name


@pytest.mark.parametrize(
    "dataref",
    [
        *(path for _, path in xplane_truth.DATAREFS),
        controls.OVERRIDE_JOYSTICK,
        controls.ROLL,
        controls.PITCH,
        controls.YAW,
        controls.THROTTLE,
        controls.PARKING_BRAKE,
        surfaces.OVERRIDE_SURFACES,
        xplane_reset.RESET_COMMAND,
        xplane_weather.REGION,
    ],
)
def test_dataref_is_listed(dataref: str) -> None:
    assert f"`{dataref}`" in DOC


def test_ports_and_rates() -> None:
    config = BridgeConfig()
    assert f"UDP, port {XPLANE_PORT}" in DOC
    assert f"HTTP, port {xplane_weather.WEB_API_PORT}" in DOC
    assert f"({len(encode_dref('a', 0.0))} in all)" in DOC
    assert f"| Loop | {config.rate_hz:.0f} Hz" in DOC
    assert f"{config.fc_poll_hz:.0f} per second by default" in DOC
    assert f"No reply for {config.fc_timeout_s} s" in DOC
    assert f"No truth for {config.truth_timeout_s} s" in DOC
