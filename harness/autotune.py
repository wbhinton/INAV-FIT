"""TC-114: INAV's fixed-wing AUTOTUNE, one axis at a time and two together (INAV issue 12265).

A test program for step 8 of the standard run sequence (``--program autotune``). After T0 it
switches to ANGLE with AUTO TUNE on and swings the stick of each axis under test from side to
side for ``tune_s``. ANGLE levels the aircraft between swings, and each swing asks for the full
rate, so AUTOTUNE takes samples (it needs over half of it, and 5 s of samples before the first
change). Rates are not tuned in ANGLE, only the feed-forward gains (FF).

AUTO TUNE has no switch in the baseline: the ``autotune-switch`` variant puts it on CH11 in place
of NAV ALTHOLD.

The harness sets the starting FF before the run, reads what INAV learned after it, and puts the
old gains back (``set_ff``, ``read_gains``). Nothing is saved on the FC.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from bridge.serial_link import MspSerialLink
from harness.landing_grade import Check
from harness.rc_map import MID, NavMode, RcCommand, stick_for_angle
from harness.runway import Observation

__all__ = [
    "AXES",
    "Autotune",
    "AutotuneConfig",
    "Grade",
    "ff_of",
    "grade",
    "grade_run",
    "read_gains",
    "set_ff",
    "write_gains",
]

AUTOTUNE_BOX = 21  # INAV fc_msp_box.c
MSP2_PID, MSP2_SET_PID = 0x2030, 0x2031  # P, I, D, FF of each item; roll and pitch come first
AXES = ("roll", "pitch")
START_FF = 120  # half the baseline's 255, which is also the most AUTOTUNE sets
MIN_CHANGE = 10  # an axis that INAV tuned moves at least this far (guess)


@dataclass(frozen=True, slots=True)
class AutotuneConfig:
    axes: tuple[str, ...] = AXES
    tune_s: float = 60.0
    swing_s: float = 1.5  # to one side
    roll_deg: float = 35.0
    pitch_deg: float = 18.0
    max_roll_angle_deg: float = 55.0  # the baseline's max_angle_inclination_rll
    max_pitch_angle_deg: float = 30.0
    trim_pitch_deg: float = 3.0
    alt_kp_deg_per_m: float = 0.3
    max_alt_correction_deg: float = 8.0
    active_timeout_s: float = 2.0
    floor_agl_m: float = 80.0
    throttle_us: float = MID


class Autotune:
    """Swing the sticks with AUTO TUNE on."""

    def __init__(self, config: AutotuneConfig | None = None) -> None:
        self.config = config or AutotuneConfig()
        self.events: list[tuple[float, str]] = []
        self.metrics: dict[str, float] = {}
        self.invalid_reason = ""
        self._target_m: float | None = None

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        c = self.config
        if self._target_m is None:
            self._target_m = obs.elevation_m
            self.events.append((obs.t_s, f"AUTO TUNE on, swinging {' and '.join(c.axes)}"))
        on = AUTOTUNE_BOX in (obs.active_modes or frozenset())
        if on and "autotune_on_s" not in self.metrics:
            self.metrics["autotune_on_s"] = t
        if not on and t > c.active_timeout_s:
            self.invalid_reason = "FC not in AUTO TUNE: is the autotune-switch variant applied?"
            return None
        if obs.agl_m < c.floor_agl_m:
            self.invalid_reason = f"below {c.floor_agl_m:.0f} m AGL while tuning"
            return None
        if t >= c.tune_s:
            return None
        side = 1.0 if int(t / c.swing_s) % 2 == 0 else -1.0
        bank = side * c.roll_deg if "roll" in c.axes else 0.0
        climb = c.alt_kp_deg_per_m * (self._target_m - obs.elevation_m)
        climb = max(-c.max_alt_correction_deg, min(c.max_alt_correction_deg, climb))
        nose_up = c.trim_pitch_deg + climb + (side * c.pitch_deg if "pitch" in c.axes else 0.0)
        return RcCommand(
            arm=True,
            throttle=c.throttle_us,
            roll=MID + stick_for_angle(bank, c.max_roll_angle_deg),
            pitch=MID - stick_for_angle(nose_up, c.max_pitch_angle_deg),
            nav=NavMode.ALTHOLD,  # CH11: AUTO TUNE in the variant
        )


def ff_of(gains: bytes) -> dict[str, int]:
    return {axis: gains[4 * i + 3] for i, axis in enumerate(AXES)}


def set_ff(gains: bytes, ff: int = START_FF) -> bytes:
    """``gains`` with the roll and pitch FF at ``ff``."""
    out = bytearray(gains)
    for i in range(len(AXES)):
        out[4 * i + 3] = ff
    return bytes(out)


def read_gains(link: MspSerialLink) -> bytes:
    reply = link.request(MSP2_PID, timeout_s=1.0)
    if reply is None or len(reply.payload) < 4 * len(AXES):
        raise RuntimeError("the FC did not send its PID gains")
    return reply.payload


def write_gains(link: MspSerialLink, gains: bytes) -> None:
    """Set the gains in the FC's memory (not saved) and read them back."""
    link.request(MSP2_SET_PID, gains, timeout_s=1.0)
    if read_gains(link) != gains:
        raise RuntimeError("the FC did not take the PID gains: restart it before flying again")


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def grade(axes: tuple[str, ...], before: Mapping[str, int], after: Mapping[str, int]) -> Grade:
    checks: list[Check] = []
    facts: dict[str, float] = {}
    for axis in AXES:
        change = abs(after[axis] - before[axis])
        facts[f"{axis}_ff_before"], facts[f"{axis}_ff_after"] = before[axis], after[axis]
        if axis in axes:
            checks.append(Check(f"{axis} FF changed by", float(change), f">= {MIN_CHANGE}",
                                change >= MIN_CHANGE))  # fmt: skip
        else:
            facts[f"{axis}_ff_change_unasked"] = float(change)
    return Grade(all(c.passed for c in checks), checks, facts)


def grade_run(run: Path) -> Grade | None:
    """Whether INAV tuned every axis that was swung; None if the run has no learned gains."""
    tune = json.loads((run / "summary.json").read_text(encoding="utf-8")).get("autotune") or {}
    if not tune.get("ff_after"):
        return None
    return grade(tuple(tune["axes"]), tune["ff_before"], tune["ff_after"])
