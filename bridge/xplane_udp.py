"""X-Plane 11 and 12 UDP packet codec: RPOS position stream and RREF dataref stream.

Formats from "Exchanging Data with X-Plane" (``Instructions``, the same in both versions):

RPOS request (to port 49000): ``b"RPOS\\0"`` + ASCII rate + ``b"\\0"``.
RPOS reply: ``"RPOS"`` + 1 internal byte + 64 packed little-endian bytes::

    f64 lon (deg) | f64 lat (deg) | f64 elevation MSL (m) | f32 AGL (m)
    f32 pitch | f32 true heading | f32 roll (deg)
    f32 vx east | f32 vy up | f32 vz south (m/s)
    f32 P roll | f32 Q pitch | f32 R yaw rate (rad/s)

RREF request: ``b"RREF\\0"`` + i32 freq + i32 index + char[400] dataref path.
A freq of 0 unsubscribes. RREF reply: ``"RREF"`` + 1 byte + repeated
(i32 index, f32 value). X-Plane sends replies to the request's source port.

DREF (write a dataref): ``b"DREF\\0"`` + f32 value + dataref path, null
terminated and padded with spaces to 500 bytes (509 bytes in all).

CMND (run a command): ``b"CMND\\0"`` + command path. Command names are in
``Resources/plugins/Commands.txt``; ``sim/operation/reset_flight`` puts the
aircraft back where the flight last started (X-Plane 11 may pick the other runway end).

PREL (start on a runway): ``b"PREL\\0"`` + i32 start type (11 = takeoff) + i32 aircraft
+ char[8] airport + i32 runway index + i32 direction + five f64 not used here.

Pure code: no sockets, so it is unit-tested offline. Supports SYS-BRG-004.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

__all__ = [
    "RREF_PATH_LEN",
    "XPLANE_PORT",
    "Rpos",
    "decode_rpos",
    "decode_rref",
    "encode_cmnd",
    "encode_dref",
    "encode_prel",
    "encode_rpos_request",
    "encode_rref_request",
    "packet_kind",
]

XPLANE_PORT = 49000
RREF_PATH_LEN = 400
DREF_PATH_LEN = 500

_RPOS = struct.Struct("<dddffffffffff")
_RREF_REQ = struct.Struct(f"<4sxii{RREF_PATH_LEN}s")
_RREF_ITEM = struct.Struct("<if")
_DREF_HEAD = struct.Struct("<4sxf")
_PREL = struct.Struct("<4sxii8sii5d")
_START_TAKEOFF = 11
_HEADER_LEN = 5


@dataclass(frozen=True, slots=True)
class Rpos:
    """One RPOS position packet, in X-Plane's units."""

    lon_deg: float
    lat_deg: float
    elevation_m: float
    agl_m: float
    pitch_deg: float
    heading_deg: float
    roll_deg: float
    vel_east_ms: float
    vel_up_ms: float
    vel_south_ms: float
    p_rad_s: float
    q_rad_s: float
    r_rad_s: float


def packet_kind(packet: bytes) -> str:
    """The 4-character packet type, e.g. ``"RPOS"`` or ``"RREF"``."""
    return packet[:4].decode("ascii", "replace")


def encode_rpos_request(rate_hz: int) -> bytes:
    """Ask X-Plane for ``rate_hz`` RPOS packets per second (0 stops)."""
    if not 0 <= rate_hz <= 999:
        raise ValueError(f"RPOS rate {rate_hz} outside 0..999")
    return b"RPOS\x00" + str(rate_hz).encode("ascii") + b"\x00"


def decode_rpos(packet: bytes) -> Rpos:
    """Decode an RPOS reply."""
    if packet[:4] != b"RPOS":
        raise ValueError(f"not an RPOS packet: {packet[:5]!r}")
    if len(packet) != _HEADER_LEN + _RPOS.size:
        raise ValueError(f"RPOS packet is {len(packet)} bytes, expected {_HEADER_LEN + _RPOS.size}")
    return Rpos(*_RPOS.unpack_from(packet, _HEADER_LEN))


def encode_rref_request(freq_hz: int, index: int, dataref: str) -> bytes:
    """Subscribe ``dataref`` at ``freq_hz`` under client ``index`` (freq 0 stops)."""
    path = dataref.encode("ascii")
    if len(path) >= RREF_PATH_LEN:
        raise ValueError(f"dataref path longer than {RREF_PATH_LEN - 1} bytes")
    if freq_hz < 0:
        raise ValueError("RREF frequency must be >= 0")
    return _RREF_REQ.pack(b"RREF", freq_hz, index, path)


def decode_rref(packet: bytes) -> list[tuple[int, float]]:
    """Decode an RREF reply into (index, value) pairs."""
    if packet[:4] != b"RREF":
        raise ValueError(f"not an RREF packet: {packet[:5]!r}")
    body = len(packet) - _HEADER_LEN
    if body < 0 or body % _RREF_ITEM.size:
        raise ValueError(f"RREF body of {body} bytes is not a whole number of items")
    return [
        _RREF_ITEM.unpack_from(packet, offset)
        for offset in range(_HEADER_LEN, len(packet), _RREF_ITEM.size)
    ]


def encode_dref(dataref: str, value: float) -> bytes:
    """Set ``dataref`` to ``value`` (X-Plane converts the float for int datarefs)."""
    path = dataref.encode("ascii")
    if len(path) >= DREF_PATH_LEN:
        raise ValueError(f"dataref path longer than {DREF_PATH_LEN - 1} bytes")
    padded = (path + b"\x00").ljust(DREF_PATH_LEN, b" ")
    return _DREF_HEAD.pack(b"DREF", value) + padded


def encode_cmnd(command: str) -> bytes:
    """Run an X-Plane command once, e.g. ``sim/operation/reset_flight``."""
    path = command.encode("ascii")
    if not path or b"\x00" in path:
        raise ValueError(f"not a command path: {command!r}")
    return b"CMND\x00" + path + b"\x00"


def encode_prel(airport: str, runway: int = 0, end: int = 0) -> bytes:
    """Put the user's aircraft on a runway for takeoff: the airport's ``runway``-th
    in apt.dat, from its first (0) or second (1) end."""
    name = airport.encode("ascii")
    if not 0 < len(name) < 8:
        raise ValueError(f"not an airport id: {airport!r}")
    return _PREL.pack(b"PREL", _START_TAKEOFF, 0, name, runway, end, 0.0, 0.0, 0.0, 0.0, 0.0)
