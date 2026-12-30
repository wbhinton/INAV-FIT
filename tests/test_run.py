"""Offline tests of the bridge loop against a fake FC and a fake X-Plane."""

import struct

from bridge.controls import OVERRIDE_JOYSTICK, PITCH, ROLL, THROTTLE, YAW
from bridge.run import BridgeConfig, run_bridge
from bridge.sensors import SensorEncoder
from bridge.serial_link import MspSerialLink
from bridge.xplane_truth import DATAREFS, TruthReader
from tests.fake_fc import FakeFc
from tests.test_xplane import RPOS_PACKET

RREF_PACKET = b"RREF," + b"".join(
    struct.pack("<if", i, v)
    for i, v in enumerate([17.5, 33.0, 1.0, -0.05, 0.02, 92_636.0, 15.0, 270.0, 120.0, 0.0])
)
assert len(DATAREFS) == 10


class StreamingXPlane:
    """Sends one RREF + RPOS pair per drain (one X-Plane frame per tick), until
    ``frames`` run out; records every DREF the bridge writes."""

    def __init__(self, frames: int = 10_000) -> None:
        self.frames = frames
        self._queue: list[bytes] = []
        self.drefs: list[tuple[str, float]] = []

    def sendto(self, data: bytes, address: tuple[str, int], /) -> int:
        if data[:4] == b"DREF":
            value = struct.unpack_from("<f", data, 5)[0]
            self.drefs.append((data[9:].split(b"\x00", 1)[0].decode(), value))
        return len(data)

    def settimeout(self, value: float | None, /) -> None:
        if value == 0.0 and self.frames > 0:
            self.frames -= 1
            self._queue += [RREF_PACKET, RPOS_PACKET]

    def recvfrom(self, bufsize: int, /) -> tuple[bytes, tuple[str, int]]:
        if not self._queue:
            raise TimeoutError
        return self._queue.pop(0), ("127.0.0.1", 49000)

    def close(self) -> None:
        pass


def fly(
    fc: FakeFc,
    xp: StreamingXPlane,
    seconds: float = 0.2,
    box_ids: tuple[int, ...] = (),
    **cfg: float | bool,
):
    config = BridgeConfig(rate_hz=100, duration_s=seconds, status_every_s=100, **cfg)
    rows: list[dict[str, int | float | str]] = []
    result = run_bridge(
        MspSerialLink(fc),
        TruthReader(xp),
        xp,
        ("127.0.0.1", 49000),
        SensorEncoder(),
        config,
        rows,
        log=False,
        box_ids=box_ids,
    )
    return result, rows


def test_loop_applies_fc_commands_to_xplane() -> None:
    fc = FakeFc(commands=(250, 100, -50, 88), armed=True)
    xp = StreamingXPlane()
    result, rows = fly(fc, xp)
    assert result.abort_reason == ""
    assert result.ticks == 20
    assert result.replies == 20 == fc.sim_frames
    assert result.missing == result.late_replies == 0
    assert result.armed_ticks == 20
    # One frame's controls: override, roll 0.5, pitch -0.2, yaw 0.1, throttle 0.588
    first = dict(xp.drefs[:5])
    assert first[OVERRIDE_JOYSTICK] == 1.0
    assert abs(first[ROLL] - 0.5) < 1e-6
    assert abs(first[PITCH] + 0.2) < 1e-6
    assert abs(first[YAW] - 0.1) < 1e-6
    assert abs(first[THROTTLE] - 0.588) < 1e-6
    assert len(rows) == 20 and rows[0]["fc_throttle_cmd"] == 88


def test_loop_releases_controls_and_stops_hitl_when_asked() -> None:
    fc = FakeFc()
    xp = StreamingXPlane()
    fly(fc, xp, seconds=0.05, stop_hitl=True)
    assert xp.drefs[-5:] == [
        (ROLL, 0.0),
        (PITCH, 0.0),
        (YAW, 0.0),
        (THROTTLE, 0.0),
        (OVERRIDE_JOYSTICK, 0.0),
    ]
    assert fc.stopped


def test_loop_aborts_when_fc_goes_silent() -> None:
    fc = FakeFc(silent_after=5)
    xp = StreamingXPlane()
    result, _ = fly(fc, xp, seconds=1.0, fc_timeout_s=0.1)
    assert "did not reply" in result.abort_reason
    assert result.replies == 5
    assert result.ticks < 100
    assert not fc.stopped  # default leaves HITL (PR-001)
    assert xp.drefs[-1] == (OVERRIDE_JOYSTICK, 0.0)


def test_a_good_loop_is_not_slow() -> None:
    result, _ = fly(FakeFc(), StreamingXPlane(), seconds=1.2)
    assert result.fewest_answered_1s is not None and result.fewest_answered_1s >= 95
    assert result.slow_loop == ""


def test_some_unanswered_frames_are_not_a_slow_loop() -> None:
    result, _ = fly(FakeFc(drop_every=10), StreamingXPlane(), seconds=1.2)
    assert result.missing == 12
    assert result.slow_loop == ""


def test_too_many_unanswered_frames_are_a_slow_loop() -> None:
    """Known-bad: a third of the frames unanswered, never enough in a row to abort."""
    result, _ = fly(FakeFc(drop_every=3), StreamingXPlane(), seconds=1.2)
    assert result.abort_reason == ""
    assert result.fewest_answered_1s is not None and result.fewest_answered_1s < 80
    assert "slow loop" in result.slow_loop
    assert any("slow loop" in e for e in result.events)


def test_a_run_under_one_second_is_not_judged() -> None:
    result, _ = fly(FakeFc(drop_every=2), StreamingXPlane(), seconds=0.3)
    assert result.fewest_answered_1s is None and result.slow_loop == ""


def test_loop_aborts_when_xplane_goes_silent() -> None:
    fc = FakeFc()
    xp = StreamingXPlane(frames=5)
    result, _ = fly(fc, xp, seconds=1.0, truth_timeout_s=0.1)
    assert "X-Plane" in result.abort_reason
    assert result.ticks < 100
    assert result.repeated_truth_ticks > 0  # held the last sample until the timeout


def test_arming_releases_parking_brake() -> None:
    xp = StreamingXPlane()
    result, _ = fly(FakeFc(armed=True), xp, seconds=0.05)
    assert any("ARMED" in e for e in result.events)
    assert ("sim/flightmodel/controls/parkbrake", 0.0) in xp.drefs


def test_brake_untouched_while_disarmed() -> None:
    xp = StreamingXPlane()
    fly(FakeFc(armed=False), xp, seconds=0.05)
    assert all(path != "sim/flightmodel/controls/parkbrake" for path, _ in xp.drefs)


def test_default_skips_stop_frame_but_releases_controls() -> None:
    fc = FakeFc()
    xp = StreamingXPlane()
    result, _ = fly(fc, xp, seconds=0.05)
    assert not fc.stopped
    assert xp.drefs[-1] == (OVERRIDE_JOYSTICK, 0.0)
    assert any("left in HITL" in e for e in result.events)


class StopAfter:
    """A TickObserver that ends the run after ``n`` ticks."""

    def __init__(self, n: int) -> None:
        self.n = n
        self.seen = 0

    @property
    def done(self) -> bool:
        return self.seen >= self.n

    def on_tick(self, truth, reply, ratios, fc_status, nav_status):  # type: ignore[no-untyped-def]
        self.seen += 1
        return {"observer_tick": self.seen, "observer_roll": ratios.roll}


def test_observer_adds_columns_and_ends_the_run() -> None:
    fc = FakeFc(commands=(250, 0, 0, 0))
    xp = StreamingXPlane()
    observer = StopAfter(7)
    config = BridgeConfig(rate_hz=100, duration_s=1.0, status_every_s=100)
    rows: list[dict[str, int | float | str]] = []
    result = run_bridge(MspSerialLink(fc), TruthReader(xp), xp, ("127.0.0.1", 49000),
                        SensorEncoder(), config, rows, log=False, observer=observer)  # fmt: skip
    assert result.ticks == 7 and len(rows) == 7
    assert rows[-1]["observer_tick"] == 7
    assert abs(float(rows[0]["observer_roll"]) - 0.5) < 1e-6
    assert any("run sequence finished" in e for e in result.events)
    assert xp.drefs[-1] == (OVERRIDE_JOYSTICK, 0.0)  # controls released as usual


def test_loop_logs_fc_modes_nav_state_and_sent_sensors() -> None:
    fc = FakeFc()
    fc.nav = struct.pack("<BBBBBHH", 2, 2, 0, 0, 0, 0, 9000)  # RTH enroute
    xp = StreamingXPlane()
    result, rows = fly(fc, xp, seconds=0.3, box_ids=(0, 1, 10, 3), fc_poll_hz=20)
    assert fc.status_requests >= 4
    last = rows[-1]
    assert last["fc_modes"] == "ANGLE"
    assert last["nav_state"] == 2
    assert last["nav_desired_heading_cdeg"] == 9000
    assert last["sent_baro_pa"] > 90_000
    assert "sent_lat_e7" in last
    assert any("FC modes: ANGLE" in e for e in result.events)
    assert any("FC nav: RTH/RTH_ENROUTE" in e for e in result.events)
    assert result.missing == 0
