"""Waypoint missions: read a mission file, upload it over MSP, read it back (SYS-SCN-002).

Mission files are the XML that INAV Configurator and mwp write
(``missions/*.mission``): one ``missionitem`` per waypoint with ``action``,
``lat``, ``lon``, ``alt`` (metres), ``parameter1`` to ``parameter3`` and
``flag``. Bit 0 of ``parameter3`` picks the altitude reference: 0 relative to
home, 1 above sea level.

The wire format is INAV 10's (``fc/fc_msp.c``, ``navigation/navigation.c``):

- ``MSP_SET_WP`` (209) takes 21 bytes: number u8, action u8, lat i32, lon i32
  (1e-7 deg), alt i32 (cm), p1 i16, p2 i16, p3 i16, flag u8. Waypoints must
  go up in order from 1; number 1 clears the old mission. The FC refuses
  uploads while NAV WP is active.
- The mission is valid once a waypoint with flag ``0xA5`` (last) arrives.
- ``MSP_WP`` (118) returns the same 21 bytes for a waypoint number, and
  ``MSP_WP_GETINFO`` (20) returns reserved u8, max waypoints u8, valid u8,
  count u8.
- INAV refuses to arm while the first waypoint is more than
  ``nav_wp_max_safe_distance`` (default 100 m) from the aircraft, so a
  mission flown after a runway takeoff starts near the takeoff spot.

Pure except :func:`upload`, which talks to the FC through any object with a
``request(cmd, payload)`` method (``bridge.serial_link.MspSerialLink``).
"""

from __future__ import annotations

import math
import struct
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Protocol

from bridge.msp import MspDirection, MspFrame
from harness.runway import distance_m

__all__ = [
    "ACTIONS",
    "FLAG_LAST",
    "MSP_SET_WP",
    "MSP_WP",
    "MSP_WP_GETINFO",
    "Mission",
    "Waypoint",
    "decode_wp",
    "destination",
    "encode_wp",
    "first_wp_distance_m",
    "has_landing_approach",
    "landing_approaches",
    "legs",
    "load_mission",
    "upload",
]

MSP_WP_GETINFO = 20
MSP_WP = 118
MSP_SET_WP = 209
MSP2_INAV_FW_APPROACH = 0x204A
SAFEHOMES = 8  # approach records 0-7 belong to safehomes, 8-16 to missions
FLAG_LAST = 0xA5
ALT_ABSOLUTE = 1  # parameter3 bit 0
ACTIONS = {"WAYPOINT": 1, "HOLD_TIME": 3, "RTH": 4, "SET_POI": 5, "JUMP": 6, "SET_HEAD": 7,
           "LAND": 8}  # fmt: skip
_GEO_ACTIONS = frozenset({1, 3, 8})  # actions with a position
_WP = struct.Struct("<BBiiihhhB")
EARTH_RADIUS_M = 6371000.0


@dataclass(frozen=True, slots=True)
class Waypoint:
    number: int
    action: int
    lat_e7: int
    lon_e7: int
    alt_cm: int
    p1: int = 0
    p2: int = 0
    p3: int = 0
    flag: int = 0

    @property
    def lat_deg(self) -> float:
        return self.lat_e7 / 1e7

    @property
    def lon_deg(self) -> float:
        return self.lon_e7 / 1e7

    @property
    def is_geo(self) -> bool:
        return self.action in _GEO_ACTIONS

    @property
    def alt_relative(self) -> bool:
        return not self.p3 & ALT_ABSOLUTE


@dataclass(frozen=True, slots=True)
class Mission:
    name: str
    waypoints: tuple[Waypoint, ...]

    def geo(self) -> list[Waypoint]:
        return [w for w in self.waypoints if w.is_geo]


def encode_wp(wp: Waypoint) -> bytes:
    return _WP.pack(wp.number, wp.action, wp.lat_e7, wp.lon_e7, wp.alt_cm, wp.p1, wp.p2, wp.p3,
                    wp.flag)  # fmt: skip


def decode_wp(payload: bytes) -> Waypoint:
    if len(payload) < _WP.size:
        raise ValueError(f"MSP_WP reply of {len(payload)} bytes, expected {_WP.size}")
    return Waypoint(*_WP.unpack_from(payload))


def load_mission(path: Path) -> Mission:
    """Parse a mission file; the last waypoint gets the last flag if it lacks it."""
    root = ET.parse(path).getroot()
    items = sorted(root.iter("missionitem"), key=lambda e: int(e.get("no", "0")))
    if not items:
        raise ValueError(f"{path}: no missionitem elements")
    wps: list[Waypoint] = []
    for n, item in enumerate(items, 1):
        if int(item.get("no", "0")) != n:
            raise ValueError(
                f"{path}: waypoints must be numbered 1, 2, 3 ... (got {item.get('no')})"
            )
        action = item.get("action", "WAYPOINT").upper()
        if action not in ACTIONS:
            raise ValueError(f"{path}: waypoint {n}: unknown action {action}")
        wps.append(
            Waypoint(
                number=n,
                action=ACTIONS[action],
                lat_e7=round(float(item.get("lat", "0")) * 1e7),
                lon_e7=round(float(item.get("lon", "0")) * 1e7),
                alt_cm=round(float(item.get("alt", "0")) * 100),
                p1=int(item.get("parameter1", "0")),
                p2=int(item.get("parameter2", "0")),
                p3=int(item.get("parameter3", "0")),
                flag=int(item.get("flag", "0")),
            )
        )
    if wps[-1].flag != FLAG_LAST:
        last = wps[-1]
        wps[-1] = Waypoint(last.number, last.action, last.lat_e7, last.lon_e7, last.alt_cm,
                           last.p1, last.p2, last.p3, FLAG_LAST)  # fmt: skip
    for w in wps:
        if w.action == ACTIONS["JUMP"]:
            before = wps[w.number - 2] if w.number > 1 else None
            if before is None or not before.is_geo or not 1 <= w.p1 < w.number - 1:
                raise ValueError(f"{path}: waypoint {w.number}: a JUMP must follow a waypoint with"
                                 " a position and go back past it")  # fmt: skip
            if not wps[w.p1 - 1].is_geo:
                raise ValueError(f"{path}: waypoint {w.number}: JUMP to a record with no position")
    if len(wps) > 15:
        raise ValueError(f"{path}: {len(wps)} waypoints; INAV 10 takes at most 15 by default")
    return Mission(path.stem, tuple(wps))


def destination(lat: float, lon: float, bearing_deg: float, dist_m: float) -> tuple[float, float]:
    """The point ``dist_m`` from (lat, lon) along ``bearing_deg`` (spherical earth)."""
    d = dist_m / EARTH_RADIUS_M
    b = math.radians(bearing_deg)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1),
                         math.cos(d) - math.sin(p1) * math.sin(p2))  # fmt: skip
    return math.degrees(p2), math.degrees(l2)


class MspRequester(Protocol):
    def request(
        self, cmd: int, payload: bytes = b"", timeout_s: float = 0.5
    ) -> MspFrame | None: ...


def _ok(frame: MspFrame | None) -> bool:
    return frame is not None and frame.direction is MspDirection.REPLY


def landing_approaches(link: MspRequester) -> list[bytes]:
    """The safehomes' autoland approach records, as raw MSP payloads (15 bytes:
    index u8, approach alt i32, land alt i32, side u8, headings 2 x i16, MSL u8)."""
    replies = [link.request(MSP2_INAV_FW_APPROACH, bytes([i])) for i in range(SAFEHOMES)]
    return [r.payload if r is not None and _ok(r) else b"" for r in replies]


def has_landing_approach(records: Sequence[bytes]) -> bool:
    """Whether any safehome has an approach heading; without one INAV circles down."""
    return any(len(r) == 15 and any(r[10:14]) for r in records)


def upload(link: MspRequester, mission: Mission) -> list[str]:
    """Send every waypoint, then read the mission back. Returns the problems
    found; an empty list means the FC holds exactly this mission and calls it
    valid. Call it while disarmed.

    Waypoint 0 goes first: it resets INAV's count of uploaded missions, which
    otherwise wipes every autoland approach at the ninth upload since boot
    (PR-004). While armed it could move home."""
    problems: list[str] = []
    approaches = landing_approaches(link)
    if not _ok(link.request(MSP_SET_WP, bytes(21))):
        return ["waypoint 0: MSP_SET_WP not acknowledged"]
    for wp in mission.waypoints:
        if not _ok(link.request(MSP_SET_WP, encode_wp(wp))):
            problems.append(f"waypoint {wp.number}: MSP_SET_WP not acknowledged")
            return problems
    info = link.request(MSP_WP_GETINFO)
    if not _ok(info) or info is None or len(info.payload) < 4:
        return [*problems, "MSP_WP_GETINFO: no reply"]
    valid, count = info.payload[2], info.payload[3]
    if not valid:
        problems.append("FC reports the mission as not valid")
    if count != len(mission.waypoints):
        problems.append(f"FC holds {count} waypoints, sent {len(mission.waypoints)}")
    for wp in mission.waypoints:
        reply = link.request(MSP_WP, bytes([wp.number]))
        if not _ok(reply) or reply is None:
            problems.append(f"waypoint {wp.number}: no MSP_WP reply")
            continue
        try:
            got = decode_wp(reply.payload)
        except ValueError as exc:
            problems.append(f"waypoint {wp.number}: {exc}")
            continue
        if got != wp:
            problems.append(f"waypoint {wp.number}: read back {got}, sent {wp}")
    if landing_approaches(link) != approaches:
        problems.append("the upload changed the safehomes' landing approaches (PR-004)")
    return problems


def first_wp_distance_m(mission: Mission, lat: float, lon: float) -> float:
    """Distance from (lat, lon) to the first waypoint with a position."""
    geo = mission.geo()
    if not geo:
        return 0.0
    return distance_m(lat, lon, geo[0].lat_deg, geo[0].lon_deg)


def legs(mission: Mission) -> Sequence[tuple[Waypoint, Waypoint]]:
    """Consecutive pairs of waypoints with a position."""
    geo = mission.geo()
    return list(pairwise(geo))
