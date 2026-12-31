"""TC-117: a few metres above the ceiling of an INAV geozone (INAV pull request 12391).

A test program for step 8 of the standard run sequence (``--program ceiling``). After T0 it turns to
the runway heading below the ceiling, switches ANGLE off and climbs through the ceiling in NAV
ALTHOLD, a combination in which INAV 10 lets geozones do nothing. A few metres above it, it lets go
of the sticks and switches to the mode under test: INAV must bring the aircraft back just under the
ceiling, not send it to the ground.

Needs a build with geozones (D-066) and the ``geozone-ceiling`` variant.
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from harness.geofence import Fence, Grade
from harness.landing_grade import Check
from harness.rc_map import MID, FlightMode, NavMode, RcCommand, stick_for_angle
from harness.runway import Observation

__all__ = ["CEILING_MODES", "Ceiling", "CeilingConfig", "grade", "grade_run"]

CEILING_MODES: dict[str, tuple[NavMode | None, FlightMode]] = {
    "cruise-only": (NavMode.CRUISE, FlightMode.ACRO),
    "angle": (None, FlightMode.ANGLE),
    "angle-cruise": (NavMode.CRUISE, FlightMode.ANGLE),
}
MAX_BELOW_M = 30.0  # guess: INAV aims for 1.5 x geozone_safe_altitude_distance (15 m) under it


@dataclass(frozen=True, slots=True)
class CeilingConfig:
    mode: str = "angle"
    heading_deg: float = 40.0  # along the runway: the ground there is known out to 2300 m
    bank_deg: float = 30.0
    aligned_deg: float = 4.0
    turn_timeout_s: float = 45.0
    max_roll_angle_deg: float = 55.0  # the baseline's max_angle_inclination_rll
    above_m: float = 5.0  # INAV's mistake needs less than 10 m, its safe altitude distance
    above_tolerance_m: float = 3.0
    climb_stick_us: float = 400.0  # nose up is below 1500
    climb_timeout_s: float = 40.0
    settle_s: float = 4.0
    # Every switch off first: with ANGLE on, INAV may stay in NAV ALTHOLD (pull request 12394).
    release_s: float = 0.5
    after_s: float = 15.0  # flown on once the aircraft is under the ceiling
    watch_s: float = 30.0
    dive_m: float = 80.0  # this far under the ceiling the answer is clear: stop
    floor_agl_m: float = 100.0
    throttle_us: float = MID


class Ceiling:
    """Climb through the ceiling, switch the mode, and see where INAV takes the aircraft."""

    def __init__(self, config: CeilingConfig | None = None) -> None:
        self.config = config or CeilingConfig()
        self.fence: Fence | None = None  # the FC's own, known once the link is open
        self.home_elevation_m: float | None = None  # where the aircraft armed
        self.stage = "turn"
        self.events: list[tuple[float, str]] = []
        self.metrics: dict[str, float] = {}
        self.invalid_reason = ""
        self._since = 0.0
        self._under: float | None = None

    def _stop(self, reason: str) -> RcCommand | None:
        self.invalid_reason = reason
        return None

    def _goto(self, stage: str, t: float, obs: Observation, what: str) -> None:
        self.stage, self._since = stage, t
        self.events.append((obs.t_s, what))

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        c = self.config
        if self.fence is None or not self.fence.ceiling_m or self.home_elevation_m is None:
            return self._stop("no fence with a ceiling was read from the FC")
        if obs.agl_m < c.floor_agl_m:
            if self.stage != "above":
                return self._stop(f"below {c.floor_agl_m:.0f} m AGL before the test")
            return None
        over = obs.elevation_m - self.home_elevation_m - self.fence.ceiling_m
        if self.stage == "turn":
            error = (c.heading_deg - obs.heading_deg + 180.0) % 360.0 - 180.0
            if abs(error) > c.aligned_deg or abs(obs.roll_deg) > c.aligned_deg:
                if t > c.turn_timeout_s:
                    return self._stop("did not get on the runway heading")
                bank = max(-c.bank_deg, min(c.bank_deg, error))
                stick = MID + stick_for_angle(bank, c.max_roll_angle_deg)
                return RcCommand(arm=True, throttle=c.throttle_us, nav=NavMode.ALTHOLD, roll=stick)
            self._goto("climb", t, obs, f"ANGLE off, climbing from {-over:.0f} m below the ceiling")
        since = t - self._since
        if self.stage == "climb":
            if over < c.above_m - 1.0:
                if since > c.climb_timeout_s:
                    return self._stop("did not get above the ceiling")
                return RcCommand(
                    arm=True,
                    throttle=c.throttle_us,
                    nav=NavMode.ALTHOLD,
                    mode=FlightMode.ACRO,
                    pitch=MID - c.climb_stick_us,
                )
            self._goto("settle", t, obs, "sticks centred above the ceiling")
            since = 0.0
        if self.stage == "settle":
            if since < c.settle_s:
                return RcCommand(
                    arm=True, throttle=c.throttle_us, nav=NavMode.ALTHOLD, mode=FlightMode.ACRO
                )
            if abs(over - c.above_m) > c.above_tolerance_m:
                return self._stop(f"{over:.1f} m above the ceiling, not {c.above_m:.0f}")
            self._goto("release", t, obs, f"{over:.1f} m above the ceiling")
            since = 0.0
        if self.stage == "release":
            if since < c.release_s:
                return RcCommand(arm=True, throttle=c.throttle_us, mode=FlightMode.ACRO)
            self._goto("above", t, obs, f"{c.mode} switched on")
            since = 0.0
        if over < 0 and self._under is None:
            self._under = t
        if over < -c.dive_m:
            self.events.append((obs.t_s, f"{c.dive_m:.0f} m under the ceiling and descending"))
            return None
        if since > c.watch_s or (self._under is not None and t - self._under > c.after_s):
            return None
        nav, mode = CEILING_MODES[c.mode]
        return RcCommand(arm=True, throttle=c.throttle_us, nav=nav, mode=mode)


def grade(over: list[float]) -> Grade:
    """``over``: metres above the ceiling (truth) from the moment the mode under test is on."""
    lowest = -min(over)
    under = any(x < 0 for x in over)
    checks = [
        Check("came back under the ceiling", float(under), "= 1", under),
        Check(
            "farthest under the ceiling (m)", lowest, f"<= {MAX_BELOW_M:g}", lowest <= MAX_BELOW_M
        ),
    ]
    facts = {"start_above_m": over[0], "end_above_m": over[-1]}
    return Grade(all(c.passed for c in checks), checks, facts)


def grade_run(run: Path) -> Grade | None:
    """Where INAV took the aircraft; None if it never got above the ceiling."""
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    if not summary.get("fence") or summary.get("home_elevation_m") is None:
        return None
    zero = summary["home_elevation_m"] + Fence(**summary["fence"]).ceiling_m
    with (run / "frames.csv").open(encoding="utf-8", newline="") as f:
        over = [
            float(r["elevation_m"]) - zero
            for r in csv.DictReader(f)
            if r["program_stage"] == "above" and r["elevation_m"] and r["phase"] == "test"
        ]
    if not over:
        return None
    result = grade(over)
    out = {
        "verdict": "PASS" if result.passed else "FAIL",
        "checks": [asdict(c) for c in result.checks],
        "facts": result.facts,
    }
    (run / "ceiling-grade.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return result
