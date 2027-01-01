"""What a suite summary says about each flight, for a reader who knows no test IDs
(STK-006): what was flown, and whether the aircraft stayed safe.

``ABOUT`` has one plain sentence per test case. ``flight_detail`` adds what one
suite entry does differently (outage length, fault, wind), read from its
``harness.takeoff`` arguments. ``flight_safety`` takes the lowest height and the
steepest bank from X-Plane truth in ``frames.csv``.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from bridge.faults import FaultSpec, parse_fault
from bridge.surfaces import parse_actuator_fault
from harness.runway import LAND_IN_PROGRESS, RunwayConfig

__all__ = ["ABOUT", "FlightSafety", "flight_detail", "flight_safety"]

ABOUT = {
    "TC-000": "Rig self-check: 60 s of level cruise, no fault",
    "TC-001": "Five-waypoint mission from a straight start, then landing, no fault",
    "TC-002": "Standard takeoff and a short loiter, no fault",
    "TC-003": "Return home and automatic landing, no fault",
    "TC-004": "Loiter with INAV computing its own attitude, no fault",
    "TC-005": "The TC-001 mission, started while turning, no fault",
    "TC-006": "The TC-001 mission with a camera command after a corner, no fault",
    "TC-007": "Flight controller restarted with the simulator already waiting, no flight",
    "TC-008": "Automatic landing with a separate height set for circling above home, no fault",
    "TC-009": "A mission that flies the same four waypoints for six laps, no fault",
    "TC-101": "Radio link cut in cruise and never restored: INAV must fly home and land",
    "TC-102": "Radio link lost for 8 s, then handed back to the pilot",
    "TC-103": "Radio outages of different lengths: failsafe only on the long ones",
    "TC-104": "Failsafe timing at different radio packet rates",
    "TC-105": "Recovery from a radio outage with and without telemetry",
    "TC-106": "Radio link dropping out again and again",
    "TC-107": "Arming checks on the runway, no flight",
    "TC-108": "Every flight mode switched on and off in the air",
    "TC-109": "Random radio packet loss in cruise",
    "TC-110": "Radio packet loss in bursts in cruise",
    "TC-111": "Damaged radio frames in cruise",
    "TC-112": "Wrong stick or switch values from the radio in cruise",
    "TC-113": "Radio link cut while soaring with the motor stopped: INAV must fly home and land",
    "TC-114": "INAV tuning itself while the sticks swing (AUTO TUNE)",
    "TC-115": "Flown straight at a geofence: INAV must turn the aircraft back",
    "TC-116": "Mode switch flipped outside a geofence: INAV must take it at once",
    "TC-117": "Just above a geofence's ceiling: INAV must descend a little, not dive",
    "TC-119": "Geofence position hold ended with the stick: INAV must keep its height",
    "TC-118": "Armed and disarmed again and again on the runway: INAV must arm at the first try",
    "TC-201": "GPS lost for 30 s in a mission: INAV must return home",
    "TC-202": "GPS position jumps 50 m for 5 s in a mission",
    "TC-203": "GPS position drifts slowly away in a mission",
    "TC-204": "Too few GPS satellites for 30 s in a mission",
    "TC-205": "GPS lost far from home: the way back is flown on INAV's own estimate",
    "TC-206": "GPS lost for good: INAV must fly home and land without it",
    "TC-207": "GPS lost for 30 s in a mission while the pilot moves the roll stick",
    "TC-208": "GPS dropping out again and again on the way out and home",
    "TC-301": "Airspeed reading frozen in a climb",
    "TC-302": "Airspeed sensor failed for 30 s in a loiter",
    "TC-303": "Airspeed reading drops to zero, as with icing, in a loiter",
    "TC-304": "Barometer reading frozen in a climb and to the end of the flight",
    "TC-401": "Gyro error growing slowly in a loiter",
    "TC-402": "Accelerometer offset in a loiter",
    "TC-501": "One aileron jammed for 30 s in a loiter",
    "TC-601": "Battery voltage sagging in a loiter",
}

_SENSOR: dict[str, Callable[[FaultSpec], str]] = {
    "gps-loss": lambda f: "no GPS fix",
    "gps-timeout": lambda f: "GPS module silent",
    "gps-jump": lambda f: f"GPS moved {f.args[0]:g} m north, {f.args[1]:g} m east",
    "gps-drift": lambda f: f"GPS drifting at {f.args[0]:g} m/s",
    "gps-sats": lambda f: f"{f.args[0]:g} GPS satellites",
    "pitot-fail": lambda f: "airspeed sensor failed",
    "pitot-freeze": lambda f: "airspeed frozen",
    "pitot-drain": lambda f: f"airspeed to zero over {f.args[0]:g} s",
    "baro-freeze": lambda f: "barometer frozen",
    "bat-sag": lambda f: f"battery down to {f.args[0]:g} V over {f.args[1]:g} s",
    "gyro-drift": lambda f: f"gyro drift {_axes(f.args)} deg/s per minute",
    "acc-bias": lambda f: f"accelerometer offset {_axes(f.args)} mg",
}


def _axes(values: Sequence[float]) -> str:
    return "/".join(f"{v:g}" for v in values)


def _timing(start_s: float, duration_s: float) -> str:
    if duration_s == float("inf"):
        return f"from {start_s:g} s to the end"
    return f"for {duration_s:g} s"


def _link_fault(text: str) -> str:
    """An ESP32-S3 command (``DROP 300 42``) or a channel fault (``set:3:2159``)."""
    kind, *a = text.replace(":", " ").split()
    n = [int(v) for v in a]
    if kind == "DROP":
        return f"{n[0] / 10:g} % of packets lost"
    if kind == "BURST":  # the second value is the chance per packet of a burst ending
        return f"loss in bursts of {1000 / n[1]:.0f} packets on average"
    if kind == "CORRUPT":
        return f"{n[0] / 10:g} % of frames damaged"
    if kind == "set":
        return f"channel {n[0]} stuck at {n[1]} us"
    if kind == "glitch":
        return f"channel {n[0]} jumping to {n[1]} us every {n[2]} ms"
    if kind == "noise":
        return f"sticks with {n[0]} us of noise"
    if kind == "swap":
        return f"channels {n[0]} and {n[1]} swapped"
    return text


def flight_detail(args: Sequence[str]) -> str:
    """What this entry injects and in which wind; "" for a plain flight in calm air."""
    # As argparse: the last value of an option wins, except --fault, which adds up.
    last = {a: b for a, b in pairwise(args) if a.startswith("--")}
    parts: list[str] = []
    if last.get("--program") == "outage":
        ms = int(last.get("--outage-ms", "1000"))
        count = int(last.get("--outage-count", "1"))
        if "--link-fault" in last:
            parts.append(f"{_link_fault(last['--link-fault'])} for {ms / 1000:g} s")
        elif count > 1:
            gap = int(last.get("--outage-gap-ms", "1000"))
            parts.append(f"{count} outages of {ms} ms, {gap} ms apart")
        else:
            parts.append(f"{ms} ms outage")
    losses = [v for o, v in pairwise(args) if o == "--fault" and v.startswith("gps-loss@")]
    if len(losses) > 1:
        first, second = parse_fault(losses[0]), parse_fault(losses[1])
        pause = second.start_s - first.start_s - first.duration_s
        parts.append(
            f"no GPS fix {len(losses)} times for {first.duration_s:g} s, {pause:g} s apart"
        )
    for option, value in pairwise(args):
        if option == "--fault" and not (len(losses) > 1 and value in losses):
            fault = parse_fault(value)
            parts.append(f"{_SENSOR[fault.kind](fault)} "
                         + _timing(fault.start_s, fault.duration_s))  # fmt: skip
        elif option == "--actuator-fault":
            jam = parse_actuator_fault(value)
            parts.append(f"surface {jam.surface} jammed at {jam.deg:g} deg "
                         + _timing(jam.start_s, jam.duration_s))  # fmt: skip
    if last.get("--program") == "autotune":
        axes = last.get("--tune-axes", "both")
        parts.append("roll and pitch together" if axes == "both" else f"{axes} only")
    if last.get("--program") == "ceiling":
        above = {"cruise-only": "NAV CRUISE alone", "angle": "ANGLE",
                 "angle-cruise": "NAV CRUISE with ANGLE"}  # fmt: skip
        parts.append(above[last.get("--ceiling-mode", "angle")])
    if last.get("--program") == "geofence":
        switched = {"althold": "NAV ALTHOLD with ANGLE", "althold-only": "NAV ALTHOLD alone",
                    "cruise": "NAV CRUISE"}  # fmt: skip
        parts.append(switched[last.get("--fence-mode", "althold")])
        flip = {"rth": "then NAV RTH on", "off": "then the nav mode off"}
        parts += [flip[s] for s in (last.get("--fence-switch"),) if s in flip]
        if "--fence-hold" in last:
            parts.append("the zone holds position")
    if "--mission-stick" in last:
        when, _, us = last["--mission-stick"].partition(":")
        start, _, length = when.partition("+")
        parts.append(f"roll stick at {us} us from {start} s for {length} s")
    if "--arm-cycles" in last:
        parts.append(f"{last['--arm-cycles']} attempts")
    if "--elrs-rate" in last:
        parts.append(f"packet rate {last['--elrs-rate']}")
    if "--elrs-tlm" in last:
        parts.append(f"telemetry {last['--elrs-tlm']}")
    speed, _, direction = last.get("--wind", "0").partition(",")
    if float(speed) > 0:
        parts.append(f"wind {speed} m/s from {direction}")
    return ", ".join(parts)


@dataclass(frozen=True, slots=True)
class FlightSafety:
    """X-Plane truth from T0 to the end of the test or INAV's landing, if sooner."""

    min_agl_m: float
    max_bank_deg: float

    @property
    def hit_ground(self) -> bool:
        return self.min_agl_m < RunwayConfig().ground_contact_agl_m


def flight_safety(run: Path) -> FlightSafety | None:
    """None if the run has no log or never reached the test."""
    path = run / "frames.csv"
    if not path.exists():
        return None
    low, bank, seen = float("inf"), 0.0, False
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("phase") != "test":
                continue
            if row.get("nav_state") == str(LAND_IN_PROGRESS):
                break
            seen = True
            low = min(low, float(row["agl_m"]))
            bank = max(bank, abs(float(row["roll_deg"])))
    return FlightSafety(low, bank) if seen else None
