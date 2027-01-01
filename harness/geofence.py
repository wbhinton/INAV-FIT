"""TC-115, TC-116 and TC-119: a flight straight at an INAV geozone border (INAV pulls 12432,
12394 and 12447).

A test program for step 8 of the standard run sequence (``--program geofence``). After T0 it turns
to ``heading_deg`` in NAV ALTHOLD, lets go of the sticks and flies at the border of a circular
inclusive zone whose action is AVOID. It never touches the sticks again: a turn back is INAV's own.

``--fence-mode`` picks what the pilot has switched on when the aircraft meets the border: NAV
ALTHOLD with the ANGLE switch on, NAV ALTHOLD alone (the mode switch in its ACRO position), or
NAV CRUISE, in which INAV is known to act.

With ``--fence-switch`` (TC-116) the pilot flips a switch 100 m outside: NAV RTH on, or NAV ALTHOLD
off. The FC must take it, whatever the geozone is doing.

With ``--fence-hold`` (TC-119) the zone's action is a position hold. The pilot ends it with a short
move of the roll stick while the nose points back into the zone, lets go, and INAV must keep the
height it has.

INAV leaves geozones out of boards with 512 KB of flash: this needs a build with them (D-066) and
the ``geozone-circle`` variant (``geozone-hold`` for TC-119). ``read_fence`` reads the zone back
before the flight.
"""

from __future__ import annotations

import csv
import json
import math
import struct
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from bridge.serial_link import MspSerialLink
from harness.landing_grade import Check
from harness.mission_grade import _local
from harness.rc_map import MID, FlightMode, NavMode, RcCommand, stick_for_angle
from harness.runway import Observation

__all__ = [
    "FENCE_MODES",
    "FENCE_SWITCHES",
    "Fence",
    "Geofence",
    "GeofenceConfig",
    "Grade",
    "decode_fence",
    "grade",
    "grade_hold",
    "grade_run",
    "grade_switch",
    "read_fence",
]

MSP2_GEOZONE, MSP2_GEOZONE_VERTEX = 0x2210, 0x2212  # INAV msp_protocol_v2_inav.h
INCLUSIVE, CIRCULAR, AVOID, POS_HOLD = 1, 0, 1, 2
FENCE_MODES = {
    "althold": (NavMode.ALTHOLD, FlightMode.ANGLE),
    "althold-only": (NavMode.ALTHOLD, FlightMode.ACRO),
    "cruise": (NavMode.CRUISE, FlightMode.ANGLE),
}
FENCE_SWITCHES = ("none", "rth", "off")
MAX_ANSWER_S = 2.0  # guess: the modes are polled every 0.5 s
MAX_SINK_M = 20.0  # guess: INAV held its height within a few metres in every level run
MAX_OUTSIDE_M = 200.0  # guess: INAV starts to turn 75 m before the border, and a turn takes ~130 m


@dataclass(frozen=True, slots=True)
class Fence:
    lat_deg: float
    lon_deg: float
    radius_m: float
    ceiling_m: float = 0.0  # above home; 0 for none

    def outside_m(self, lat_deg: float, lon_deg: float) -> float:
        """Distance beyond the border; negative inside."""
        return math.hypot(*_local(self.lat_deg, self.lon_deg, lat_deg, lon_deg)) - self.radius_m


@dataclass(frozen=True, slots=True)
class GeofenceConfig:
    mode: str = "althold"
    heading_deg: float = 40.0  # along the runway: the ground there is known out to 2300 m
    bank_deg: float = 30.0
    bank_per_deg: float = 1.0
    aligned_deg: float = 4.0
    aligned_s: float = 1.0
    max_roll_angle_deg: float = 55.0  # the baseline's max_angle_inclination_rll
    turn_timeout_s: float = 45.0
    active_timeout_s: float = 2.0
    leg_timeout_s: float = 90.0
    min_run_in_m: float = 250.0  # straight and hands off before the border
    near_m: float = 150.0  # this close counts as having met the border
    through_m: float = 400.0  # this far outside, INAV has let the aircraft go
    back_m: float = 200.0  # this far inside again, INAV has turned it back
    switch: str = "none"
    switch_at_m: float = 100.0  # outside the border
    switch_watch_s: float = 20.0  # then the flight ends, 750 m outside if nothing happened
    hold: bool = False  # the zone holds position instead of turning the aircraft back
    min_hold_s: float = 4.0  # INAV ignores the sticks for the first 2.5 s
    inward_deg: float = 30.0  # the nose this near the zone's centre before the stick moves
    inside_m: float = 50.0  # outside, INAV's return to the zone would overwrite the altitude target
    hold_timeout_s: float = 90.0
    nudge_s: float = 0.5
    nudge_us: int = 150  # INAV wants 40 us over the three sticks together
    hold_watch_s: float = 25.0  # about 800 m: the far border is 1900 m away
    max_drop_m: float = 80.0  # then INAV has shown what it does
    floor_agl_m: float = 100.0
    throttle_us: float = MID


class Geofence:
    """Fly at the border with the sticks centred and see who turns the aircraft."""

    def __init__(self, config: GeofenceConfig | None = None, fence: Fence | None = None) -> None:
        self.fence = fence  # the FC's own, known once the link is open
        self.stage = "turn"
        self.config = config or GeofenceConfig()
        self.events: list[tuple[float, str]] = []
        self.metrics: dict[str, float] = {}
        self.invalid_reason = ""
        self._aligned_since: float | None = None
        self._leg_start: float | None = None
        self._met = False
        self._active = False
        self._flipped: float | None = None
        self._held: float | None = None
        self._nudged: float | None = None
        self._height_m = 0.0

    def _stop(self, reason: str) -> RcCommand | None:
        self.invalid_reason = reason
        return None

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        c = self.config
        nav, switch = FENCE_MODES[c.mode]
        if obs.agl_m < c.floor_agl_m:
            return self._stop(f"below {c.floor_agl_m:.0f} m AGL on the way to the fence")
        if self.fence is None:
            return self._stop("no fence was read from the FC")
        outside = self.fence.outside_m(obs.lat_deg, obs.lon_deg)
        if self._leg_start is None:
            error = (c.heading_deg - obs.heading_deg + 180.0) % 360.0 - 180.0
            if abs(error) > c.aligned_deg or abs(obs.roll_deg) > c.aligned_deg:
                self._aligned_since = None
            elif self._aligned_since is None:
                self._aligned_since = t
            if self._aligned_since is None or t - self._aligned_since < c.aligned_s:
                if t > c.turn_timeout_s:
                    return self._stop("did not get on the heading for the fence")
                bank = max(-c.bank_deg, min(c.bank_deg, c.bank_per_deg * error))
                stick = MID + stick_for_angle(bank, c.max_roll_angle_deg)
                return RcCommand(arm=True, throttle=c.throttle_us, nav=NavMode.ALTHOLD, roll=stick)
            if outside > -c.min_run_in_m:
                return self._stop("too close to the fence when the turn was done")
            self._leg_start = t
            self.stage = "fence"
            self.events.append((obs.t_s, f"sticks centred in {c.mode}, {-outside:.0f} m to go"))
        leg = t - self._leg_start
        if not self._met:
            self._active = self._active or nav.value in (obs.active_modes or frozenset())
            if not self._active and leg > c.active_timeout_s:
                return self._stop(f"FC not in NAV {nav.name} on the way to the fence")
            at_hold = c.hold and NavMode.POSHOLD.value in (obs.active_modes or frozenset())
            if outside > -c.near_m or at_hold:
                self._met = True
                self.events.append((obs.t_s, f"{-outside:.0f} m from the fence"))
        elif c.hold:
            return self._end_the_hold(obs, t)
        elif c.switch != "none":
            if self._flipped is not None or outside > c.switch_at_m:
                return self._after_the_switch(obs, t)
        elif outside > c.through_m or outside < -c.back_m:
            self.events.append((obs.t_s, "through the fence" if outside > 0 else "turned back"))
            return None
        if leg > c.leg_timeout_s:
            if self._met:
                return None  # neither through nor back: the grade says how far out it got
            return self._stop("never met the fence")
        return RcCommand(arm=True, throttle=c.throttle_us, nav=nav, mode=switch)

    def _end_the_hold(self, obs: Observation, t: float) -> RcCommand | None:
        """Wait for INAV's hold, end it with the roll stick, then hands off."""
        c = self.config
        assert self.fence is not None and self._leg_start is not None
        nav, mode = FENCE_MODES[c.mode]
        holding = NavMode.POSHOLD.value in (obs.active_modes or frozenset())
        roll: float = MID
        if self._nudged is not None:
            since = t - self._nudged
            drop = self._height_m - obs.elevation_m
            if not holding and "hold_ended_s" not in self.metrics:
                self.metrics["hold_ended_s"] = since
            if since > c.nudge_s + 2.0 and "hold_ended_s" not in self.metrics:
                return self._stop("the roll stick did not end INAV's position hold")
            if since > c.hold_watch_s or drop > c.max_drop_m:
                self.events.append((obs.t_s, f"{drop:+.1f} m lower {since:.1f} s after the stick"))
                return None
            if since < c.nudge_s:
                roll = MID + c.nudge_us
        elif self._held is None:
            if holding:
                self._held = t
                self.events.append((obs.t_s, "INAV holds position"))
            elif t - self._leg_start > c.leg_timeout_s:
                return self._stop("INAV did not hold position at the fence")
        elif t - self._held > c.hold_timeout_s:
            return self._stop("the hold was never inside the zone with the nose pointing back in")
        elif t - self._held > c.min_hold_s:
            f = self.fence
            east, north = _local(obs.lat_deg, obs.lon_deg, f.lat_deg, f.lon_deg)
            off = math.degrees(math.atan2(east, north)) - obs.heading_deg
            inside = f.outside_m(obs.lat_deg, obs.lon_deg) < -c.inside_m
            if inside and abs((off + 180.0) % 360.0 - 180.0) < c.inward_deg:
                self._nudged, self._height_m = t, obs.elevation_m
                self.stage = "released"
                self.events.append((obs.t_s, "roll stick moved to end the hold"))
                roll = MID + c.nudge_us
        return RcCommand(arm=True, throttle=c.throttle_us, nav=nav, mode=mode, roll=roll)

    def _after_the_switch(self, obs: Observation, t: float) -> RcCommand | None:
        """NAV RTH goes on on top of the mode switch, as a pilot would; "off" leaves ANGLE."""
        c = self.config
        nav, mode = FENCE_MODES[c.mode]
        if self._flipped is None:
            self._flipped = t
            self.stage = "switched"
            what = "NAV RTH on" if c.switch == "rth" else f"NAV {nav.name} off"
            self.events.append((obs.t_s, f"{what}, {c.switch_at_m:.0f} m outside the fence"))
        since = t - self._flipped
        if since > c.switch_watch_s:
            return None
        active = obs.active_modes or frozenset()
        answered = NavMode.RTH.value in active if c.switch == "rth" else nav.value not in active
        if answered and since > 0 and "switch_answered_s" not in self.metrics:
            self.metrics["switch_answered_s"] = since
            self.events.append((obs.t_s, f"the FC took the switch after {since:.1f} s"))
        if c.switch == "rth":
            return RcCommand(
                arm=True, throttle=c.throttle_us, nav=nav, mode=mode, extra_nav=(NavMode.RTH,)
            )
        return RcCommand(arm=True, throttle=c.throttle_us, mode=mode)


def decode_fence(zone: bytes, vertex: bytes, hold: bool = False) -> Fence:
    """The FC's zone 0; ``ValueError`` unless it is the kind of fence this test needs."""
    if len(zone) < 14 or len(vertex) < 14:
        raise ValueError("the FC has no geozone 0")
    _, kind, shape, low, high, amsl, action, _ = struct.unpack_from("<BBBiiBBB", zone)
    wanted, name = (POS_HOLD, "POSHOLD") if hold else (AVOID, "AVOID")
    if (kind, shape, action) != (INCLUSIVE, CIRCULAR, wanted) or low or high < 0 or amsl:
        raise ValueError(f"geozone 0 is not an inclusive circle from the ground with action {name}")
    _, _, lat, lon, radius_cm = struct.unpack_from("<BBiiI", vertex)
    return Fence(lat / 1e7, lon / 1e7, radius_cm / 100.0, high / 100.0)


def read_fence(link: MspSerialLink, ceiling: bool = False, hold: bool = False) -> Fence:
    """``ceiling``: whether the test needs one, or needs a fence without. ``hold``: its action."""
    zone = link.request(MSP2_GEOZONE, bytes([0]), timeout_s=1.0)
    vertex = link.request(MSP2_GEOZONE_VERTEX, bytes([0, 0]), timeout_s=1.0)
    try:
        fence = decode_fence(zone.payload if zone else b"", vertex.payload if vertex else b"", hold)
        if bool(fence.ceiling_m) is not ceiling:
            raise ValueError(f"geozone 0 has {'no' if ceiling else 'a'} ceiling")
        return fence
    except ValueError as exc:
        variant = "geozone-ceiling" if ceiling else "geozone-hold" if hold else "geozone-circle"
        raise RuntimeError(
            f"{exc}: this needs a build with geozones and the {variant} variant"
        ) from exc


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def grade(fence: Fence, track: Iterable[tuple[float, float, float]]) -> Grade:
    """``track``: time, latitude and longitude of X-Plane's truth from the start of the leg."""
    out = [(t, fence.outside_m(lat, lon)) for t, lat, lon in track]
    farthest = max(d for _, d in out)
    beyond = [t for t, d in out if d > 0]
    checks = [
        Check("farthest outside the fence (m)", farthest, f"<= {MAX_OUTSIDE_M:g}",
              farthest <= MAX_OUTSIDE_M),
        Check("back inside at the end", float(out[-1][1] < 0), "= 1", out[-1][1] < 0),
    ]  # fmt: skip
    facts = {"end_outside_m": out[-1][1]}
    if beyond:
        facts["crossed_after_s"] = beyond[0] - out[0][0]
        facts["last_outside_after_s"] = beyond[-1] - out[0][0]
    return Grade(all(c.passed for c in checks), checks, facts)


def grade_switch(answered_s: float | None, watched_s: float) -> Grade:
    """``answered_s``: None if the FC never took the switch while it was watched."""
    took = watched_s if answered_s is None else answered_s
    ok = answered_s is not None and answered_s <= MAX_ANSWER_S
    checks = [Check("the FC took the mode switch after (s)", took, f"<= {MAX_ANSWER_S:g}", ok)]
    return Grade(ok, checks, {"answered": float(answered_s is not None)})


def grade_hold(heights: list[float]) -> Grade:
    """``heights``: truth altitude from the moment the stick ended the hold, in metres."""
    sank = heights[0] - min(heights)
    checks = [Check("sank after the hold (m)", sank, f"<= {MAX_SINK_M:g}", sank <= MAX_SINK_M)]
    facts = {"climbed_m": max(heights) - heights[0], "end_change_m": heights[-1] - heights[0]}
    return Grade(checks[0].passed, checks, facts)


def grade_run(run: Path) -> Grade | None:
    """Whether INAV kept the aircraft in, or took the switch; None if it never got there."""
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    if not summary.get("fence"):
        return None
    with (run / "frames.csv").open(encoding="utf-8", newline="") as f:
        rows = [
            (
                r["program_stage"],
                int(r["t_sched_ns"]) / 1e9,
                float(r["lat_deg"]),
                float(r["lon_deg"]),
                float(r["elevation_m"]),
            )
            for r in csv.DictReader(f)
            if r["program_stage"] in ("fence", "switched", "released") and r["lat_deg"]
        ]
    fence = Fence(**summary["fence"])
    if summary.get("fence_hold"):
        heights = [r[4] for r in rows if r[0] == "released"]
        if not heights:
            return None
        result = grade_hold(heights)
    elif summary.get("fence_switch", "none") != "none":
        after = [r for r in rows if r[0] == "switched"]
        if not after:
            return None
        result = grade_switch(
            summary["metrics"].get("switch_answered_s"), after[-1][1] - after[0][1]
        )
        result.facts["end_outside_m"] = fence.outside_m(after[-1][2], after[-1][3])
    elif rows:
        result = grade(fence, [r[1:4] for r in rows])
    else:
        return None
    out = {
        "verdict": "PASS" if result.passed else "FAIL",
        "checks": [asdict(c) for c in result.checks],
        "facts": result.facts,
    }
    (run / "geofence-grade.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return result
