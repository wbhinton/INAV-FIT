"""Offline tests of the actuator-fault layer (F-ACT-01, TC-501, D-030)."""

from __future__ import annotations

import struct
import time
from pathlib import Path

import pytest

from bridge.controls import OVERRIDE_JOYSTICK, ControlRatios
from bridge.surfaces import (
    CANDIDATES,
    OVERRIDE_SURFACES,
    ActuatorFaults,
    Surface,
    fit_surfaces,
    load_surface_map,
    parse_actuator_fault,
)
from bridge.xplane_udp import encode_dref
from harness.surface_probe import probe_plan, subscribe

LEFT, RIGHT = CANDIDATES[0], CANDIDATES[1]


def elevon_samples(noise: float = 0.0) -> list[tuple[str, float, dict[str, float]]]:
    """A flying wing: each elevon is 20 deg per unit pitch, +-15 deg per unit roll."""
    out = []
    for axis, ratio, yoke in probe_plan():
        left = 20 * yoke.pitch + 15 * yoke.roll + noise
        right = 20 * yoke.pitch - 15 * yoke.roll - noise
        values = {d: 0.0 for d in CANDIDATES}
        values[LEFT], values[RIGHT] = left, right
        out.append((axis, ratio, values))
    return out


def test_probe_plan_moves_one_axis_at_a_time() -> None:
    plan = probe_plan()
    assert len(plan) == 15
    for axis, ratio, yoke in plan:
        moved = {a for a in ("roll", "pitch", "yaw") if getattr(yoke, a) != 0.0}
        assert moved == ({axis} if ratio else set())


def test_fit_finds_the_two_elevons() -> None:
    m = fit_surfaces(elevon_samples(), aircraft="wing")
    assert [s.dataref for s in m.surfaces] == sorted([LEFT, RIGHT])
    left = next(s for s in m.surfaces if s.dataref == LEFT)
    assert left.k_pitch == pytest.approx(20) and left.k_roll == pytest.approx(15)
    assert left.k_yaw == pytest.approx(0) and left.offset == pytest.approx(0)
    assert (left.lo, left.hi) == (pytest.approx(-20), pytest.approx(20))


def test_candidates_cover_the_surfwing() -> None:
    """Its .acf has ailerons on wings 8 and 9, elevators on 16 and 17, a rudder on 18."""
    surfwing = [f"sim/flightmodel2/wing/{s}" for s in (
        "aileron1_deg[8]", "aileron1_deg[9]", "elevator1_deg[16]", "elevator1_deg[17]",
        "rudder1_deg[18]")]  # fmt: skip
    assert set(surfwing) <= set(CANDIDATES)
    samples = [(axis, ratio, {d: 10 * ratio for d in reversed(surfwing)})
               for axis, ratio, _ in probe_plan()]  # fmt: skip
    assert [s.dataref for s in fit_surfaces(samples).surfaces] == surfwing


class LossyXPlane:
    """Answers RREF requests, but drops every third and never knows ``unknown``."""

    def __init__(self, unknown: str = "") -> None:
        self.unknown = unknown.encode()
        self.requests = 0
        self.queue: list[bytes] = []

    def sendto(self, data: bytes, address: tuple[str, int], /) -> int:
        self.requests += 1
        _, index = struct.unpack_from("<ii", data, 5)
        dataref = data[13:].split(b"\0")[0]
        if self.requests % 3 and dataref != self.unknown:
            self.queue.append(b"RREF," + struct.pack("<if", index, 1.0))
        return len(data)

    def recvfrom(self, bufsize: int, /) -> tuple[bytes, tuple[str, int]]:
        if not self.queue:
            time.sleep(0.005)
            raise TimeoutError
        return self.queue.pop(0), ("127.0.0.1", 49000)


def test_probe_asks_again_for_dropped_requests() -> None:
    latest: dict[int, float] = {}
    assert subscribe(LossyXPlane(), ("127.0.0.1", 49000), latest) == []
    assert len(latest) == len(CANDIDATES)


def test_probe_names_datarefs_that_never_answer() -> None:
    # The last candidate, so every other one is asked for within the time limit.
    xplane = LossyXPlane(unknown=CANDIDATES[-1])
    assert CANDIDATES[-1] in subscribe(xplane, ("127.0.0.1", 49000), {}, timeout_s=0.3)


def test_map_round_trips_through_toml(tmp_path: Path) -> None:
    m = fit_surfaces(elevon_samples(), aircraft="wing")
    path = tmp_path / "map.toml"
    path.write_text(m.to_toml(), encoding="utf-8")
    back = load_surface_map(path)
    assert back.aircraft == "wing" and len(back.surfaces) == 2
    assert back.surfaces[0].k_pitch == pytest.approx(m.surfaces[0].k_pitch, abs=1e-3)
    (tmp_path / "empty.toml").write_text('aircraft = "x"\n')
    with pytest.raises(ValueError):
        load_surface_map(tmp_path / "empty.toml")


def test_deflection_mixes_and_clamps() -> None:
    s = Surface("d", 1.0, 15.0, 20.0, 0.0, -20.0, 20.0)
    assert s.deflection(ControlRatios(0.2, 0.5, 0.0, 0.5)) == pytest.approx(14.0)
    assert s.deflection(ControlRatios(1.0, 1.0, 0.0, 0.5)) == 20.0


def test_jam_holds_one_surface_and_overrides_only_while_on() -> None:
    m = fit_surfaces(elevon_samples())
    faults = ActuatorFaults(m, [parse_actuator_fault("jam@10+5:0,5")])
    r = ControlRatios(0.0, 0.5, 0.0, 0.6)
    plain = faults.packets(r)
    assert encode_dref(OVERRIDE_SURFACES, 1.0) not in plain
    assert encode_dref(OVERRIDE_JOYSTICK, 1.0) in plain
    assert faults.set_time(10.0) == [f"actuator fault on: jam@10+5:0,5 ({m.surfaces[0].dataref})"]
    on = faults.packets(r)
    assert encode_dref(OVERRIDE_SURFACES, 1.0) in on
    assert encode_dref(m.surfaces[0].dataref, 5.0) in on
    assert encode_dref(m.surfaces[1].dataref, 10.0) in on  # the other elevon still mixes
    faults.set_time(15.0)
    off = faults.packets(r)
    assert encode_dref(OVERRIDE_SURFACES, 0.0) in off
    assert encode_dref(OVERRIDE_SURFACES, 0.0) not in faults.packets(r)  # sent once


def test_bad_actuator_faults_are_refused() -> None:
    for bad in ("jam@10+5:0", "flutter@1+2:0,5", "jam@-1+2:0,5", "jam@1+0:0,5", "jam@1+2:-1,5"):
        with pytest.raises(ValueError):
            parse_actuator_fault(bad)
    with pytest.raises(ValueError, match="2 surfaces"):
        ActuatorFaults(fit_surfaces(elevon_samples()), [parse_actuator_fault("jam@1+2:2,5")])


def test_fault_grader_judges_a_jam() -> None:
    from dataclasses import replace

    from harness.fault_grade import Jam, grade
    from tests.test_mission import frow

    jam = Jam("jam@20+30:0,5", 20.0, 30.0, 0, 5.0)
    rows = [replace(frow(t), roll_deg=30.0 if 20 <= t < 50 else 5.0,
                    elevation_m=899.0 - (20.0 if t >= 30 else 0.0),
                    surface_deg={0: 5.0 if 20 <= t < 50 else -2.0}) for t in range(90)]  # fmt: skip
    checks, _ = grade(rows, [], jams=[jam])
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]
    rolled = [replace(r, roll_deg=70.0) if r.t_s == 40 else r for r in rows]
    failed = [c.name for c in grade(rolled, [], jams=[jam])[0] if not c.passed]
    assert failed == ["jam@20+30:0,5: max bank (deg)"]


def test_fault_grader_fails_a_jam_that_did_nothing() -> None:
    from dataclasses import replace

    from harness.fault_grade import Jam, grade
    from tests.test_mission import frow

    jam = Jam("jam@20+30:0,5", 20.0, 30.0, 0, 5.0)
    name = "jam@20+30:0,5: surface off the jam angle (deg)"
    still_mixing = [replace(frow(t), surface_deg={0: -2.0}) for t in range(90)]
    let_go_early = [replace(frow(t), surface_deg={0: 5.0 if t < 40 else 0.0}) for t in range(90)]
    no_reading = [replace(frow(t), surface_deg={0: float("nan")}) for t in range(90)]
    not_logged = [frow(t) for t in range(90)]
    for rows in (still_mixing, let_go_early, no_reading, not_logged):
        assert [c.name for c in grade(rows, [], jams=[jam])[0] if not c.passed] == [name]


def test_bridge_logs_the_surface_angle_xplane_reports(tmp_path: Path) -> None:
    """From the RREF request to the graded row: what X-Plane says, not what we sent."""
    import json
    import struct

    from bridge.run import BridgeConfig, run_bridge, save_run
    from bridge.sensors import SensorEncoder
    from bridge.serial_link import MspSerialLink
    from bridge.xplane_truth import DATAREFS, TruthReader
    from harness.fault_grade import load_run
    from tests.fake_fc import FakeFc
    from tests.test_run import StreamingXPlane

    class SurfaceXPlane(StreamingXPlane):
        """Also streams 3.25 deg for the first extra dataref, whatever is written to it."""

        def __init__(self) -> None:
            super().__init__()
            self.sent: list[bytes] = []

        def sendto(self, data: bytes, address: tuple[str, int], /) -> int:
            self.sent.append(data)
            return super().sendto(data, address)

        def settimeout(self, value: float | None, /) -> None:
            self._queue.append(b"RREF," + struct.pack("<if", len(DATAREFS), 3.25))
            super().settimeout(value)

    faults = ActuatorFaults(fit_surfaces(elevon_samples()), [parse_actuator_fault("jam@0+5:1,5")])
    dataref = faults.surface_map.surfaces[1].dataref
    assert faults.readback == {1: dataref}
    xp = SurfaceXPlane()
    reader = TruthReader(xp, extra=list(faults.readback.values()))
    reader.subscribe()
    assert any(p[:4] == b"RREF" and dataref.encode() in p for p in xp.sent)
    rows: list[dict[str, int | float | str]] = []
    run_bridge(MspSerialLink(FakeFc()), reader, xp, ("127.0.0.1", 49000), SensorEncoder(),
               BridgeConfig(rate_hz=100, duration_s=0.3), rows, log=False,
               actuators=faults)  # fmt: skip
    assert rows and rows[-1]["surface1_deg"] == pytest.approx(3.25)
    jam = {"kind": "jam", "start_s": 0.0, "duration_s": 5.0, "surface": 1, "deg": 5.0}
    run = save_run(tmp_path, "takeoff", [{**r, "phase": "test"} for r in rows],
                   {"actuator_faults": [jam]})  # fmt: skip
    assert json.loads((run / "summary.json").read_text())["actuator_faults"] == [jam]
    graded, _, _ = load_run(run)
    assert graded[-1].surface_deg == {1: pytest.approx(3.25)}
