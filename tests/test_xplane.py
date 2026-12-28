"""X-Plane UDP codec and truth reader tests (SYS-BRG-004).

Expected bytes follow "Exchanging Data with X-Plane" field by field.
"""

import math
import struct

import pytest

from bridge.xplane_truth import (
    DATAREFS,
    TruthReader,
    read_datarefs,
    sample_row,
    xplane_version,
)
from bridge.xplane_udp import (
    Rpos,
    decode_rpos,
    decode_rref,
    encode_cmnd,
    encode_prel,
    encode_rpos_request,
    encode_rref_request,
    packet_kind,
)


def test_cmnd_packet() -> None:
    assert encode_cmnd("sim/operation/reset_flight") == b"CMND\x00sim/operation/reset_flight\x00"
    with pytest.raises(ValueError):
        encode_cmnd("")


def f64(x: float) -> bytes:
    return struct.pack("<d", x)


def f32(x: float) -> bytes:
    return struct.pack("<f", x)


def i32(x: int) -> bytes:
    return struct.pack("<i", x)


RPOS_BODY = (
    f64(-83.4581860) + f64(34.9154256) + f64(612.25)  # lon, lat, elevation MSL
    + f32(1.5)  # AGL
    + f32(2.0) + f32(270.0) + f32(-10.0)  # pitch, true heading, roll
    + f32(-15.0) + f32(0.5) + f32(0.25)  # vx east, vy up, vz south
    + f32(0.125) + f32(-0.25) + f32(0.5)  # P, Q, R rad/s
)  # fmt: skip
RPOS_PACKET = b"RPOS4" + RPOS_BODY

EXPECTED_RPOS = Rpos(
    lon_deg=-83.4581860,
    lat_deg=34.9154256,
    elevation_m=612.25,
    agl_m=1.5,
    pitch_deg=2.0,
    heading_deg=270.0,
    roll_deg=-10.0,
    vel_east_ms=-15.0,
    vel_up_ms=0.5,
    vel_south_ms=0.25,
    p_rad_s=0.125,
    q_rad_s=-0.25,
    r_rad_s=0.5,
)


def test_prel_packet() -> None:
    packet = encode_prel("GE99", 0, 1)
    head = b"PREL" + bytes(1) + i32(11) + i32(0) + b"GE99" + bytes(4) + i32(0) + i32(1)
    assert packet == head + bytes(5 * 8)
    with pytest.raises(ValueError):
        encode_prel("TOOLONGID")


def test_rpos_request() -> None:
    assert encode_rpos_request(60) == b"RPOS\x0060\x00"
    assert encode_rpos_request(0) == b"RPOS\x000\x00"
    with pytest.raises(ValueError):
        encode_rpos_request(1000)


def test_rpos_decode_keeps_double_precision() -> None:
    rpos = decode_rpos(RPOS_PACKET)
    assert rpos == EXPECTED_RPOS
    # 1e-7 deg (about 1 cm) survives: float32 would round this latitude to ~4e-6 deg.
    assert rpos.lat_deg == 34.9154256


def test_rpos_decode_rejects_bad_packets() -> None:
    with pytest.raises(ValueError, match="not an RPOS"):
        decode_rpos(b"RREF," + RPOS_BODY)
    with pytest.raises(ValueError, match="bytes"):
        decode_rpos(RPOS_PACKET[:-1])


def test_rref_request_layout() -> None:
    req = encode_rref_request(50, 7, "sim/time/paused")
    assert len(req) == 5 + 4 + 4 + 400
    assert req[:5] == b"RREF\x00"
    assert req[5:9] == i32(50)
    assert req[9:13] == i32(7)
    assert req[13:28] == b"sim/time/paused"
    assert req[28:] == bytes(400 - 15)


def test_rref_request_limits() -> None:
    with pytest.raises(ValueError):
        encode_rref_request(10, 0, "x" * 400)
    with pytest.raises(ValueError):
        encode_rref_request(-1, 0, "sim/time/paused")


def test_rref_decode_multiple_items() -> None:
    packet = b"RREF," + i32(0) + f32(22.5) + i32(7) + f32(1.0)
    assert decode_rref(packet) == [(0, 22.5), (7, 1.0)]
    assert decode_rref(b"RREF,") == []
    with pytest.raises(ValueError, match="whole number"):
        decode_rref(packet[:-1])


def test_packet_kind() -> None:
    assert packet_kind(RPOS_PACKET) == "RPOS"
    assert packet_kind(b"RREF,") == "RREF"


class FakeXPlane:
    """A socket whose peer is X-Plane: records requests, replays queued packets."""

    def __init__(self, packets: list[bytes | type[BaseException]]) -> None:
        self.sent: list[tuple[bytes, tuple[str, int]]] = []
        self._packets = packets
        self.closed = False

    def sendto(self, data: bytes, address: tuple[str, int], /) -> int:
        self.sent.append((data, address))
        return len(data)

    def recvfrom(self, bufsize: int, /) -> tuple[bytes, tuple[str, int]]:
        if not self._packets:
            raise TimeoutError
        item = self._packets.pop(0)
        if isinstance(item, type):
            raise item
        return item, ("127.0.0.1", 49000)

    def settimeout(self, value: float | None, /) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def test_reader_subscribes_and_unsubscribes() -> None:
    fake = FakeXPlane([])
    with TruthReader(fake, ("127.0.0.1", 49000), rate_hz=100) as reader:
        reader.subscribe()
    requests = [data for data, _ in fake.sent]
    n = len(DATAREFS) + 2  # RPOS and X-Plane 11's pressure
    assert requests[0] == b"RPOS\x00100\x00"
    assert requests[n] == b"RPOS\x000\x00"
    for index, (_, dataref) in enumerate(DATAREFS):
        assert requests[1 + index] == encode_rref_request(100, index, dataref)
        assert requests[n + 1 + index] == encode_rref_request(0, index, dataref)
    assert fake.closed


def test_reader_merges_latest_rref_into_rpos_sample() -> None:
    tas = DATAREFS.index(("tas_ms", "sim/flightmodel/position/true_airspeed"))
    paused = len(DATAREFS) - 1
    fake = FakeXPlane(
        [
            ConnectionResetError,  # X-Plane not listening yet (Windows ICMP)
            b"RREF," + i32(tas) + f32(17.5) + i32(paused) + f32(0.0) + i32(99) + f32(3.0),
            b"junk",
            RPOS_PACKET,
        ]
    )
    reader = TruthReader(fake)
    sample = reader.read(0.5)
    assert sample is not None
    assert sample.rpos == EXPECTED_RPOS
    assert sample.tas_ms == 17.5
    assert sample.paused == 0.0
    assert math.isnan(sample.ias_kt)  # not received yet
    assert reader.unreachable == 1
    assert reader.bad_packets == 1
    assert reader.packets == 3
    assert sample.host_ns > 0


def test_air_pressure_of_both_versions() -> None:
    baro = [name for name, _ in DATAREFS].index("baro_pa")
    xp12 = b"RREF," + i32(baro) + f32(91_000.0) + i32(len(DATAREFS)) + f32(20.0)
    xp11 = b"RREF," + i32(baro) + f32(0.0) + i32(len(DATAREFS)) + f32(23.97458)
    reader = TruthReader(FakeXPlane([xp12, RPOS_PACKET, xp11, RPOS_PACKET]))
    first, second = reader.read(0.1), reader.read(0.1)
    assert first is not None and first.baro_pa == 91_000.0
    assert second is not None and second.baro_pa == pytest.approx(81_187.3, abs=0.5)


def test_extra_datarefs_come_after_our_own() -> None:
    packet = b"RREF," + i32(len(DATAREFS)) + f32(7.0) + i32(len(DATAREFS) + 1) + f32(20.0)
    reader = TruthReader(FakeXPlane([packet, RPOS_PACKET]), extra=["my/dataref"])
    sample = reader.read(0.1)
    assert reader.extra_value("my/dataref") == 7.0
    assert sample is not None and sample.baro_pa == pytest.approx(20 * 3386.389)


def test_reading_datarefs_once() -> None:
    fake = FakeXPlane([RPOS_PACKET, b"RREF," + i32(1) + f32(2.0), b"RREF," + i32(0) + f32(1.0)])
    assert read_datarefs(fake, ("127.0.0.1", 49000), ["a/b", "c/d"]) == [1.0, 2.0]
    assert fake.sent[-1][0] == encode_rref_request(0, 1, "c/d")  # and stops them again
    assert xplane_version(FakeXPlane([b"RREF," + i32(0) + f32(115501.0)]), ("x", 1)) == 115501
    with pytest.raises(OSError):
        read_datarefs(FakeXPlane([]), ("127.0.0.1", 49000), ["a/b"], timeout_s=0.01)


def test_reader_times_out_without_rpos() -> None:
    reader = TruthReader(FakeXPlane([b"RREF," + i32(0) + f32(1.0)]))
    assert reader.read(0.05) is None


def test_sample_row_flattens_all_fields() -> None:
    reader = TruthReader(FakeXPlane([RPOS_PACKET]))
    sample = reader.read(0.1)
    assert sample is not None
    row = sample_row(sample)
    assert row["lat_deg"] == 34.9154256
    assert set(row) >= {"host_ns", "agl_m", "p_rad_s", *(name for name, _ in DATAREFS)}
