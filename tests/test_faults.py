"""Offline tests of the sensor-fault layer (SYS-FLT-001 to SYS-FLT-004) and the
bridge's sensor-health polling."""

from __future__ import annotations

import math

import pytest

from bridge.faults import FaultingEncoder, FaultInjector, FaultSpec, apply_faults, parse_fault
from bridge.fc_status import decode_sensor_status
from bridge.msp_simulator import SimFlag, SimulatorInput
from bridge.run import BridgeConfig, run_bridge
from bridge.sensors import SensorEncoder
from bridge.serial_link import MspSerialLink
from bridge.xplane_truth import TruthReader
from tests.fake_fc import FakeFc
from tests.test_run import StreamingXPlane

FRAME = SimulatorInput(
    flags=SimFlag.ENABLE | SimFlag.AIRSPEED | SimFlag.HAS_NEW_GPS_DATA,
    gps_fix=2, gps_sats=12, lat_e7=349130632, lon_e7=-834605710, alt_cm=81890,
    airspeed_cms=3100,
)  # fmt: skip


def test_parse_round_trips_and_refuses_nonsense() -> None:
    f = parse_fault("gps-jump@25+5:32,-38")
    assert f == FaultSpec("gps-jump", 25.0, 5.0, (32.0, -38.0))
    assert parse_fault(f.name) == f
    assert parse_fault("pitot-fail@15+30").name == "pitot-fail@15+30"
    for bad in ("gps-melt@1+2", "pitot-fail@15", "gps-jump@1+2", "gps-loss@-1+2", "x"):
        with pytest.raises(ValueError):
            parse_fault(bad)


def test_gps_loss_sends_no_fix_and_no_satellites() -> None:
    out = apply_faults(FRAME, [FaultSpec("gps-loss", 0, 1)])
    assert (out.gps_fix, out.gps_sats) == (0, 0)
    assert out.flags == FRAME.flags and out.airspeed_cms == 3100


def test_flags_for_gps_timeout_and_pitot_failure() -> None:
    out = apply_faults(FRAME, [FaultSpec("gps-timeout", 0, 1), FaultSpec("pitot-fail", 0, 1)])
    assert out.flags & SimFlag.GPS_TIMEOUT and out.flags & SimFlag.PITOT_FAILURE
    assert out.gps_fix == 2 and out.airspeed_cms == 3100  # the data itself is untouched


def test_gps_jump_moves_the_position_by_metres() -> None:
    out = apply_faults(FRAME, [FaultSpec("gps-jump", 0, 1, (30.0, -40.0))])
    north = math.radians((out.lat_e7 - FRAME.lat_e7) / 1e7) * 6371000.0
    east = (math.radians((out.lon_e7 - FRAME.lon_e7) / 1e7) * 6371000.0
            * math.cos(math.radians(FRAME.lat_e7 / 1e7)))  # fmt: skip
    assert north == pytest.approx(30.0, abs=0.02)
    assert east == pytest.approx(-40.0, abs=0.02)


def test_pitot_freeze_holds_the_first_value_until_it_ends() -> None:
    inj = FaultInjector(schedule=(FaultSpec("pitot-freeze", 10, 5),))
    inj.set_time(10.0)
    assert inj.apply(FRAME).airspeed_cms == 3100
    assert inj.apply(SimulatorInput(airspeed_cms=2500)).airspeed_cms == 3100
    inj.set_time(15.0)  # over: nominal at once (SYS-FLT-004)
    assert inj.apply(SimulatorInput(airspeed_cms=2500)).airspeed_cms == 2500
    inj.set_time(10.5)  # a second window freezes the new value
    assert inj.apply(SimulatorInput(airspeed_cms=2400)).airspeed_cms == 2400


def test_injector_timing_is_from_t0_and_reports_changes() -> None:
    inj = FaultInjector(schedule=(FaultSpec("gps-loss", 5, 2), FaultSpec("pitot-fail", 6, 10)))
    assert inj.set_time(None) == [] and inj.apply(FRAME) is FRAME
    assert inj.set_time(4.99) == []
    assert inj.set_time(5.0) == ["fault on: gps-loss@5+2 (F-GPS-01)"]
    assert inj.set_time(6.0) == ["fault on: pitot-fail@6+10 (F-PIT-03)"]
    assert inj.label == "gps-loss+pitot-fail"
    assert inj.set_time(7.0) == ["fault off: gps-loss@5+2"]
    assert inj.set_time(None) == ["fault off: pitot-fail@6+10"]  # the test phase ended
    assert inj.label == ""


def test_sensor_status_decodes() -> None:
    s = decode_sensor_status(bytes([0, 1, 1, 0, 1, 1, 0, 3, 0]))
    assert (s.healthy, s.gps, s.pitot) == (0, 1, 3)
    with pytest.raises(ValueError):
        decode_sensor_status(bytes(8))


def test_bridge_sends_faulted_frames_and_logs_sensor_health() -> None:
    fc = FakeFc()
    fc.sensors = bytes([0, 1, 1, 0, 1, 1, 0, 3, 0])
    xp = StreamingXPlane()
    inj = FaultInjector(schedule=(FaultSpec("gps-loss", 0, 100),))
    inj.set_time(1.0)
    rows: list[dict[str, int | float | str]] = []
    config = BridgeConfig(rate_hz=100, duration_s=0.4, status_every_s=100, fc_poll_hz=40,
                          sensor_status_poll=True)  # fmt: skip
    result = run_bridge(MspSerialLink(fc), TruthReader(xp), xp, ("127.0.0.1", 49000),
                        FaultingEncoder(SensorEncoder(), inj), config, rows, log=False)  # fmt: skip
    assert result.missing == 0
    assert fc.last_request is not None and fc.last_request.gps_fix == 0
    assert rows[-1]["sent_gps_fix"] == 0 and rows[-1]["sent_gps_sats"] == 0
    assert fc.sensor_requests >= 2
    assert rows[-1]["hw_pitot"] == 3 and rows[-1]["hw_healthy"] == 0
    assert any("FC sensors: healthy 0 gps 1 pitot 3" in e for e in result.events)


def test_nav_poll_every_sets_the_status_share() -> None:
    fc = FakeFc()
    xp = StreamingXPlane()
    config = BridgeConfig(rate_hz=100, duration_s=0.8, status_every_s=100, fc_poll_hz=50,
                          nav_poll_every=4)  # fmt: skip
    run_bridge(MspSerialLink(fc), TruthReader(xp), xp, ("127.0.0.1", 49000), SensorEncoder(),
               config, [], log=False)  # fmt: skip
    assert fc.sensor_requests == 0
    assert fc.status_requests >= 30  # 40 polls: 30 MSP2_INAV_STATUS, 10 MSP_NAV_STATUS
