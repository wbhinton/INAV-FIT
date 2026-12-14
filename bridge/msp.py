"""MSP v2 ("native", ``$X``) framing.

Matches INAV 10 ``src/main/msp/msp_serial.c`` (``mspSerialProcessReceivedData``,
``mspSerialPrepareFrame``) and ``src/main/common/crc.c`` (``crc8_dvb_s2``):

    '$' 'X' <dir> | flags:u8 cmd:u16le size:u16le | payload[size] | crc:u8

``dir`` is ``<`` for a request to the FC, ``>`` for a reply and ``!`` for an
error reply. The CRC is CRC-8/DVB-S2 (poly 0xD5, init 0) over the five header
bytes and the payload, not over ``$X<``.

Pure code: no serial port access, so it is unit-tested offline.
"""

from __future__ import annotations

import enum
import struct
from dataclasses import dataclass

__all__ = [
    "MSP_FC_MAX_REQUEST_PAYLOAD",
    "MspDirection",
    "MspFrame",
    "MspV2Parser",
    "crc8_dvb_s2",
    "encode_frame",
    "encode_request",
]

#: INAV drops any request whose payload exceeds ``MSP_PORT_INBUF_SIZE`` (192).
MSP_FC_MAX_REQUEST_PAYLOAD = 192
#: The size field is a u16, so no frame can carry more than this.
MSP_V2_MAX_PAYLOAD = 0xFFFF

_HEADER = struct.Struct("<BHH")  # flags, cmd, size
_PREAMBLE = b"$X"
_PREFIX_LEN = 3  # '$', 'X', direction
_OVERHEAD = _PREFIX_LEN + _HEADER.size + 1  # + CRC


def _make_crc_table() -> tuple[int, ...]:
    table = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0xD5) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
        table.append(crc)
    return tuple(table)


_CRC_TABLE = _make_crc_table()


def crc8_dvb_s2(data: bytes | bytearray | memoryview, crc: int = 0) -> int:
    """CRC-8/DVB-S2 over ``data``, continuing from ``crc``."""
    for byte in data:
        crc = _CRC_TABLE[crc ^ byte]
    return crc


class MspDirection(enum.Enum):
    """Third byte of a ``$X`` frame."""

    REQUEST = b"<"
    REPLY = b">"
    ERROR = b"!"


@dataclass(frozen=True, slots=True)
class MspFrame:
    """One decoded MSP v2 frame."""

    direction: MspDirection
    cmd: int
    payload: bytes
    flags: int = 0


def encode_frame(
    direction: MspDirection,
    cmd: int,
    payload: bytes = b"",
    flags: int = 0,
) -> bytes:
    """Encode one MSP v2 frame in any direction."""
    if not 0 <= cmd <= 0xFFFF:
        raise ValueError(f"cmd {cmd:#x} does not fit in u16")
    if not 0 <= flags <= 0xFF:
        raise ValueError(f"flags {flags:#x} does not fit in u8")
    if len(payload) > MSP_V2_MAX_PAYLOAD:
        raise ValueError(f"payload of {len(payload)} bytes does not fit in u16 size")
    header = _HEADER.pack(flags, cmd, len(payload))
    crc = crc8_dvb_s2(payload, crc8_dvb_s2(header))
    return _PREAMBLE + direction.value + header + payload + bytes((crc,))


def encode_request(cmd: int, payload: bytes = b"", flags: int = 0) -> bytes:
    """Encode a request to the FC, refusing payloads the FC would drop."""
    if len(payload) > MSP_FC_MAX_REQUEST_PAYLOAD:
        raise ValueError(
            f"request payload of {len(payload)} bytes exceeds the FC's "
            f"{MSP_FC_MAX_REQUEST_PAYLOAD}-byte receive buffer"
        )
    return encode_frame(MspDirection.REQUEST, cmd, payload, flags)


class MspV2Parser:
    """Incremental MSP v2 decoder for a byte stream.

    Feed it whatever the serial port returns; it yields complete frames and
    resynchronises on noise, MSP v1 traffic and CRC errors. Counters record
    what was thrown away so the bridge can log link quality (SYS-BRG-002).
    """

    def __init__(self, max_payload: int = MSP_V2_MAX_PAYLOAD) -> None:
        self._buf = bytearray()
        self._max_payload = max_payload
        self.crc_errors = 0
        self.oversize_frames = 0
        self.discarded_bytes = 0

    def feed(self, data: bytes | bytearray | memoryview) -> list[MspFrame]:
        """Add received bytes and return every frame they complete."""
        self._buf += data
        frames: list[MspFrame] = []
        while True:
            start = self._buf.find(_PREAMBLE)
            if start < 0:
                # Keep a trailing '$': it may be the start of the next frame.
                keep = 1 if self._buf.endswith(b"$") else 0
                self._discard(len(self._buf) - keep)
                return frames
            self._discard(start)
            if len(self._buf) < _PREFIX_LEN + _HEADER.size:
                return frames
            try:
                direction = MspDirection(bytes(self._buf[2:3]))
            except ValueError:
                self._discard(1)
                continue
            flags, cmd, size = _HEADER.unpack_from(self._buf, _PREFIX_LEN)
            if size > self._max_payload:
                self.oversize_frames += 1
                self._discard(1)
                continue
            total = _OVERHEAD + size
            if len(self._buf) < total:
                return frames
            body = memoryview(self._buf)[_PREFIX_LEN : total - 1]
            crc_ok = crc8_dvb_s2(body) == self._buf[total - 1]
            body.release()
            if not crc_ok:
                self.crc_errors += 1
                self._discard(1)
                continue
            payload_start = _PREFIX_LEN + _HEADER.size
            frames.append(
                MspFrame(direction, cmd, bytes(self._buf[payload_start : total - 1]), flags)
            )
            del self._buf[:total]

    def _discard(self, count: int) -> None:
        if count > 0:
            del self._buf[:count]
            self.discarded_bytes += count
