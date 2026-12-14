"""MSP v2 framing tests against hand-built byte strings (SYS-BRG-001)."""

import pytest

from bridge.msp import (
    MSP_FC_MAX_REQUEST_PAYLOAD,
    MspDirection,
    MspFrame,
    MspV2Parser,
    crc8_dvb_s2,
    encode_frame,
    encode_request,
)

# MSP_IDENT (100) request with no payload, as documented for MSP v2.
IDENT_REQUEST = bytes.fromhex("24 58 3C 00 64 00 00 00 8F")


def test_crc8_dvb_s2_check_value() -> None:
    # Standard CRC catalogue check value for CRC-8/DVB-S2.
    assert crc8_dvb_s2(b"123456789") == 0xBC


def test_crc8_continues_from_previous_value() -> None:
    assert crc8_dvb_s2(b"6789", crc8_dvb_s2(b"12345")) == 0xBC


def test_encode_empty_request_matches_reference() -> None:
    assert encode_request(100) == IDENT_REQUEST


def test_encode_layout_with_payload() -> None:
    frame = encode_frame(MspDirection.REPLY, 0x201F, b"\x01\x02\x03", flags=0x05)
    assert frame[:3] == b"$X>"
    assert frame[3:8] == bytes([0x05, 0x1F, 0x20, 0x03, 0x00])  # flags, cmd LE, size LE
    assert frame[8:11] == b"\x01\x02\x03"
    assert frame[11] == crc8_dvb_s2(frame[3:11])
    assert len(frame) == 12


def test_request_payload_limit_matches_fc_buffer() -> None:
    encode_request(1, bytes(MSP_FC_MAX_REQUEST_PAYLOAD))
    with pytest.raises(ValueError, match="receive buffer"):
        encode_request(1, bytes(MSP_FC_MAX_REQUEST_PAYLOAD + 1))


@pytest.mark.parametrize(("cmd", "flags"), [(-1, 0), (0x10000, 0), (1, 256), (1, -1)])
def test_encode_rejects_out_of_range_header(cmd: int, flags: int) -> None:
    with pytest.raises(ValueError):
        encode_frame(MspDirection.REQUEST, cmd, flags=flags)


def test_parser_round_trip_all_directions() -> None:
    frames = [
        MspFrame(MspDirection.REQUEST, 100, b""),
        MspFrame(MspDirection.REPLY, 0x201F, bytes(range(40)), flags=1),
        MspFrame(MspDirection.ERROR, 0x1234, b"\xff"),
    ]
    stream = b"".join(encode_frame(f.direction, f.cmd, f.payload, f.flags) for f in frames)
    assert MspV2Parser().feed(stream) == frames


def test_parser_handles_byte_by_byte_feed() -> None:
    parser = MspV2Parser()
    out: list[MspFrame] = []
    for byte in IDENT_REQUEST:
        out += parser.feed(bytes([byte]))
    assert out == [MspFrame(MspDirection.REQUEST, 100, b"")]
    assert parser.discarded_bytes == 0


def test_parser_skips_noise_and_msp_v1() -> None:
    v1_frame = b"$M<\x00\x64\x64"  # MSP v1 MSP_IDENT request
    parser = MspV2Parser()
    out = parser.feed(b"\x00garbage$" + v1_frame + IDENT_REQUEST + b"\xaa")
    assert out == [MspFrame(MspDirection.REQUEST, 100, b"")]
    assert parser.discarded_bytes == len(b"\x00garbage$") + len(v1_frame) + 1


def test_parser_drops_bad_crc_and_resyncs() -> None:
    bad = bytearray(encode_frame(MspDirection.REPLY, 5, b"abc"))
    bad[-1] ^= 0xFF
    good = encode_frame(MspDirection.REPLY, 6, b"xyz")
    parser = MspV2Parser()
    assert parser.feed(bytes(bad) + good) == [MspFrame(MspDirection.REPLY, 6, b"xyz")]
    assert parser.crc_errors == 1


def test_parser_rejects_oversize_frame() -> None:
    parser = MspV2Parser(max_payload=8)
    big = encode_frame(MspDirection.REPLY, 1, bytes(9))
    small = encode_frame(MspDirection.REPLY, 2, bytes(8))
    assert parser.feed(big + small) == [MspFrame(MspDirection.REPLY, 2, bytes(8))]
    assert parser.oversize_frames == 1


def test_parser_waits_for_incomplete_frame() -> None:
    frame = encode_frame(MspDirection.REPLY, 7, b"hello")
    parser = MspV2Parser()
    assert parser.feed(frame[:-1]) == []
    assert parser.feed(frame[-1:]) == [MspFrame(MspDirection.REPLY, 7, b"hello")]


def test_parser_keeps_trailing_dollar() -> None:
    parser = MspV2Parser()
    assert parser.feed(b"noise$") == []
    assert parser.feed(IDENT_REQUEST[1:]) == [MspFrame(MspDirection.REQUEST, 100, b"")]
