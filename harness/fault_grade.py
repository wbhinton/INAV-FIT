"""Grade a sensor-fault run (TC-201 to TC-204, TC-301 to TC-304, TC-401, TC-402,
TC-601) from truth and the FC's reports.

Reads a run directory written by ``pixi run takeoff --fault ...`` (the fault
schedule is in ``summary.json``, the active faults in each ``frames.csv``
row) and checks each fault in the schedule against its test case:

| Fault | Check | Pass |
| --- | --- | --- |
| ``pitot-fail`` (TC-302) | detected | pitot UNHEALTHY within ``pitot_detect_s`` of the start |
| | airspeed | true airspeed from ``stall_margin`` x stall to ``vne_ms``, start to test end |
| | recovered | FC reports the pitot OK within ``recover_s`` of the end |
| ``gps-loss``, ``gps-timeout`` (TC-201) | bank | under ``bank_deg`` to the hold above home or the |
| | | landing, at most ``after_s`` past the end; in the hold it is recorded (D-058) |
| | altitude | within ``gps_alt_m`` of the altitude at the start, while the fault is on |
| | RTH | FC in NAV RTH within ``rth_s`` of the end (PR-003, D-039) |
| | home | by ``home_s`` after the end, truth within ``home_radius_m`` of the safehome, |
| | | and still there when the test ends |
| ``gps-jump`` (TC-202) | cross-track | under ``jump_cross_track_m`` to ``after_s`` past the end, |
| | | on the leg flown when the jump starts (the turn onto the next is far off it) |
| | track | course within ``max_track_deg`` of the leg, same window, turns at waypoints left out |
| ``gps-sats`` (TC-204) | as ``gps-loss`` | below ``gps_min_sats`` INAV has no fix |
| ``gps-drift`` (TC-203) | bank | under ``bank_deg`` to ``after_s`` past the end; how far the |
| | | aircraft was led off its leg is recorded, not judged |
| ``pitot-freeze`` (TC-301) | in the climb | every row with the fault on is on a |
| | | climbing mission leg, before INAV levels off |
| | airspeed | as ``pitot-fail`` |
| ``pitot-drain`` (TC-303) | in a turn | banked ``turn_bank_deg`` or more in NAV POSHOLD |
| | | when it starts: only turns use the airspeed (D-052) |
| | airspeed | as ``pitot-fail`` |
| | bank | under ``bank_deg`` from the start to the test end |
| | altitude | within ``drain_alt_m`` of the altitude at the start, same window |
| | no mode change | armed, and the same nav mode, same window |
| | rejected | only with a hardware pitot type set (``pitot_hardware`` in the run's |
| | | FC snapshot): INAV on its own airspeed estimate within ``pitot_reject_s`` |
| | | of the reading falling under 30 % of true, to the end of the fault |
| ``bat-sag`` (TC-601) | simulated | battery OK just before the sag (NOT_PRESENT: no battery) |
| | reported | battery WARNING, then CRITICAL, by ``battery_report_s`` |
| | | after the ramp ends |
| | no reaction | armed, and the same nav mode, from the start to the end |
| ``baro-freeze`` (TC-304) | tested | INAV's barometer height stands still (``baro_still_m``) |
| | | while the aircraft's true height changes by ``baro_moved_m`` or more |
| | height | INAV's height within ``baro_alt_err_m`` of truth, landing included; the |
| | | difference before the fault (INAV's zero point) is taken off |
| | bank | under ``bank_deg`` in the test and ``after_s`` past the end |
| ``gyro-drift``, ``acc-bias`` (TC-401, TC-402) | attitude | FC roll and pitch within |
| | | ``attitude_err_deg`` of truth while the fault is on |
| ``jam`` actuator fault (TC-501) | held | X-Plane reports the surface within ``jam_tol_deg`` |
| | | of the jam angle from ``jam_settle_s`` after the start to the end |
| | bank | under ``jam_bank_deg`` to ``after_s`` past the end |
| | altitude | loses under ``jam_alt_loss_m`` from the start to ``after_s`` past the end |
| any | floor | at least ``floor_agl_m`` above ground from the first fault on |

The test can end inside the ``after_s`` window, so the bank checks read on into
the landing phase. Every other check reads the test phase only: a landing has to
lose altitude and leave the mission.

The numbers are the test cases' guesses in ``docs/requirements.md``; the
stall speed is E0's (``docs/autoland.md``). Mode and sensor reports come from
the bridge's polls (``MSP2_INAV_STATUS``, ``MSP_NAV_STATUS``,
``MSP_SENSOR_STATUS``), so each is late by up to one poll period.

Pure functions plus a small CLI: ``pixi run grade-fault runs/takeoff-...``.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from itertools import pairwise
from pathlib import Path

from bridge.faults import FaultSpec
from bridge.fc_status import BATTERY_STATES
from harness.landing_grade import GE99, Check, _wrap180
from harness.mission_grade import Wp, along_cross
from harness.provenance import APPLIED_DIR, setting
from harness.runway import HOVER_ABOVE_HOME, LAND_IN_PROGRESS, LAND_SETTLE, distance_m

__all__ = ["Envelope", "Grade", "Jam", "Row", "grade", "grade_run", "load_jams", "load_run", "main"]

HW_OK, HW_UNHEALTHY = 1, 3
HOLD_STATES = (LAND_SETTLE, HOVER_ABOVE_HOME, LAND_IN_PROGRESS)  # TC-201's bank check ends here
BAT_OK, BAT_WARNING, BAT_CRITICAL = (BATTERY_STATES.index(s) for s in ("OK", "WARNING", "CRITICAL"))
RTH_ENROUTE = 2  # navSystemStatus_State_e
PITOT_MIN_RATIO = 0.3  # isPitotReadingPlausible, pitotmeter.c: rejects less than this
ON_ESTIMATE_RATIO = 0.5  # INAV's airspeed over the true one: clearly not the drained pitot's
BARO_REF_S = 10.0  # TC-304: INAV's height against truth is compared with this long before
CLIMB_ENDS = 0.9  # INAV reaches the waypoint altitude with 10 % of the leg to go


@dataclass(frozen=True, slots=True)
class Envelope:
    pitot_detect_s: float = 1.0  # TC-302: INAV's 500 ms timeout plus poll time
    stall_ms: float = 12.5  # E0 slow flight: 12-13 m/s
    stall_margin: float = 1.2
    vne_ms: float = 45.0  # (guess)
    recover_s: float = 2.0
    turn_bank_deg: float = 15.0  # TC-303: the loiter flies 17 to 41 deg
    drain_alt_m: float = 20.0  # TC-303 (guess)
    pitot_reject_s: float = 3.0  # TC-303: INAV needs 0.2 s, the polls up to 1 s (guess)
    bank_deg: float = 45.0  # TC-201
    gps_alt_m: float = 5.0  # TC-201, D-065
    rth_s: float = 15.0  # TC-201
    home_s: float = 45.0  # TC-201 (guess): 850 m away at 32 m/s is 27 s plus a turn
    home_radius_m: float = 200.0  # TC-201: the loiter there is up to 172 m out
    jump_cross_track_m: float = 60.0  # TC-202
    max_track_deg: float = 90.0  # TC-202
    after_s: float = 30.0
    floor_agl_m: float = 30.0
    battery_report_s: float = 5.0  # TC-601 (guess)
    baro_still_m: float = 0.5  # TC-304: as read back from INAV
    baro_moved_m: float = 20.0  # TC-304: where INAV drops the other height source
    baro_alt_err_m: float = 10.0  # TC-304 (guess): a model of INAV's estimator gives 6.5
    attitude_err_deg: float = 5.0  # TC-401, TC-402
    jam_bank_deg: float = 60.0  # TC-501
    jam_alt_loss_m: float = 50.0  # TC-501
    jam_tol_deg: float = 1.0  # TC-501: surface angle read back from X-Plane
    jam_settle_s: float = 0.5  # time for the jam to reach X-Plane and come back


@dataclass(frozen=True, slots=True)
class Row:
    t_s: float  # seconds after T0
    tas_ms: float
    roll_deg: float
    agl_m: float
    elevation_m: float
    lat: float
    lon: float
    vel_north_ms: float
    vel_east_ms: float
    modes: frozenset[str]
    nav_state: int
    wp_number: int
    hw_pitot: int
    pitch_deg: float = 0.0  # truth, nose up
    fc_roll_deg: float = math.nan  # FC's attitude estimate (MSP_SIMULATOR reply)
    fc_pitch_deg: float = math.nan  # nose up, like truth
    sent_airspeed_ms: float = math.nan  # what the pitot reads
    fc_airspeed_ms: float = math.nan  # what INAV flies on (MSP2_INAV_AIR_SPEED)
    fc_alt_m: float = math.nan  # INAV's estimated height (MSP_ALTITUDE), own zero point
    fc_baro_alt_m: float = math.nan  # and its barometer's
    bat_state: int = -1  # BATTERY_STATES index (MSP2_INAV_ANALOG)
    armed: bool = True
    surface_deg: Mapping[int, float] = field(default_factory=dict)  # read back from X-Plane
    landing: bool = False  # after the test, in the landing phase
    faults: frozenset[str] = frozenset()  # kinds on in the frame sent


def merge_losses(faults: Sequence[FaultSpec], gap_s: float) -> list[FaultSpec]:
    """GPS losses with less than ``gap_s`` between them count as one (TC-208).

    INAV has one answer to them all: it goes home at the first and must stay there."""
    out: list[FaultSpec] = []
    for f in sorted(faults, key=lambda f: f.start_s):
        last = out[-1] if out else None
        if (
            last is not None
            and f.kind == last.kind == "gps-loss"
            and f.start_s - (last.start_s + last.duration_s) < gap_s
        ):
            end = max(last.start_s + last.duration_s, f.start_s + f.duration_s)
            out[-1] = FaultSpec("gps-loss", last.start_s, end - last.start_s)
        else:
            out.append(f)
    return out


def swings(values: Sequence[float], size: float) -> int:
    """How often the values turned round after moving at least ``size``."""
    count, direction = 0, 0
    low = high = values[0] if values else 0.0
    for v in values:
        low, high = min(low, v), max(high, v)
        if direction >= 0 and high - v >= size:
            count, direction, low = count + (direction > 0), -1, v
        elif direction <= 0 and v - low >= size:
            count, direction, high = count + (direction < 0), 1, v
    return count


def _window(rows: Sequence[Row], start: float, end: float) -> list[Row]:
    return [r for r in rows if start <= r.t_s <= end]


@dataclass(frozen=True, slots=True)
class Jam:
    """An actuator fault from the run summary (``bridge.surfaces.ActuatorFault``)."""

    name: str
    start_s: float
    duration_s: float
    surface: int
    deg: float


def grade(
    rows: Sequence[Row],
    faults: Sequence[FaultSpec],
    wps: Sequence[Wp] = (),
    env: Envelope | None = None,
    jams: Sequence[Jam] = (),
    home_at: tuple[float, float] = GE99.aim,  # safehome 0 (autoland-ge99.txt)
    pitot_hardware: str = "",
) -> tuple[list[Check], dict[str, float]]:
    env = env or Envelope()
    checks: list[Check] = []
    facts: dict[str, float] = {}

    def add(name: str, value: float, limit: str, passed: bool) -> None:
        checks.append(Check(name, value, limit, passed))

    if not faults and not jams:
        add("faults scheduled", 0.0, "one or more", False)
        return checks, facts
    flight = rows  # test and landing
    rows = [r for r in flight if not r.landing]
    end_t = rows[-1].t_s if rows else 0.0

    def max_bank(start: float, stop: float) -> float:
        span = _window(flight, start, stop + env.after_s)
        return max((abs(r.roll_deg) for r in span), default=0.0)

    for j in jams:
        if end_t < j.start_s:
            add(f"{j.name}: test reached the fault", end_t, f">= {j.start_s:.0f} s", False)
            continue
        # The jam must be seen on the aircraft: bank and altitude alone also pass
        # when X-Plane ignored it.
        held = [r.surface_deg.get(j.surface, math.nan) for r in rows
                if j.start_s + env.jam_settle_s <= r.t_s < j.start_s + j.duration_s]  # fmt: skip
        off = max((math.inf if math.isnan(a) else abs(a - j.deg) for a in held),
                  default=math.inf)  # fmt: skip
        add(f"{j.name}: surface off the jam angle (deg)", off, f"<= {env.jam_tol_deg:.0f}",
            off <= env.jam_tol_deg)  # fmt: skip
        span = _window(rows, j.start_s, j.start_s + j.duration_s + env.after_s)
        bank = max_bank(j.start_s, j.start_s + j.duration_s)
        add(f"{j.name}: max bank (deg)", bank, f"<= {env.jam_bank_deg:.0f}",
            bank <= env.jam_bank_deg)  # fmt: skip
        ref = span[0].elevation_m if span else 0.0
        loss = max((ref - r.elevation_m for r in span), default=0.0)
        add(f"{j.name}: altitude lost (m)", loss, f"<= {env.jam_alt_loss_m:.0f}",
            loss <= env.jam_alt_loss_m)  # fmt: skip
    for f in merge_losses(faults, env.after_s):
        start, stop = f.start_s, f.start_s + f.duration_s
        tag = f.name
        if end_t < start:
            add(f"{tag}: test reached the fault", end_t, f">= {start:.0f} s", False)
            continue
        if f.kind == "pitot-fail":
            unhealthy = (r for r in rows if r.t_s >= start and r.hw_pitot == HW_UNHEALTHY)
            seen = next((r.t_s - start for r in unhealthy),
                        math.inf)  # fmt: skip
            add(f"{tag}: pitot reported unhealthy (s)", seen, f"<= {env.pitot_detect_s:.1f}",
                seen <= env.pitot_detect_s)  # fmt: skip
            _airspeed_band(add, tag, _window(rows, start, end_t), env)
            if end_t >= stop:
                back = next((r.t_s - stop for r in rows if r.t_s >= stop and r.hw_pitot == HW_OK),
                            math.inf)  # fmt: skip
                add(f"{tag}: pitot OK again (s)", back, f"<= {env.recover_s:.0f}",
                    back <= env.recover_s)  # fmt: skip
        elif f.kind == "pitot-drain":
            _drain_checks(add, facts, tag, f, rows, env, pitot_hardware)
        elif f.kind == "pitot-freeze":
            # Judged by position on the leg, not climb rate: the fault may upset that.
            off_leg = sum(not _on_climb(r, wps) for r in rows if start <= r.t_s < stop)
            add(f"{tag}: fault rows off the climbing leg", float(off_leg), "== 0",
                off_leg == 0)  # fmt: skip
            _airspeed_band(add, tag, _window(rows, start, end_t), env)
        elif f.kind in ("gps-loss", "gps-timeout", "gps-sats"):
            span = _window(flight, start, stop + env.after_s)
            hold = next((r.t_s for r in span if r.nav_state in HOLD_STATES), math.inf)
            bank = max((abs(r.roll_deg) for r in span if r.t_s < hold), default=math.inf)
            add(f"{tag}: max bank, fault to the hold (deg)", bank, f"<= {env.bank_deg:.0f}",
                bank <= env.bank_deg)  # fmt: skip
            if math.isfinite(hold):
                facts[f"{tag}: max bank from the hold on (deg)"] = max(
                    abs(r.roll_deg) for r in span if r.t_s >= hold
                )
            ref = next((r.elevation_m for r in rows if r.t_s >= start), 0.0)
            during = _window(rows, start, stop)
            drift = max((abs(r.elevation_m - ref) for r in during), default=0.0)
            add(f"{tag}: altitude change with the fault on (m)", drift, f"<= {env.gps_alt_m:.0f}",
                drift <= env.gps_alt_m)  # fmt: skip
            facts[f"{tag}: pitch range (deg)"] = max(
                (r.pitch_deg for r in during), default=0.0
            ) - min((r.pitch_deg for r in during), default=0.0)
            facts[f"{tag}: pitch swings of 10 deg or more"] = float(
                swings([r.pitch_deg for r in during], 10.0)
            )
            states = sorted({r.nav_state for r in during if r.nav_state >= 0})
            facts[f"{tag}: nav states seen"] = float(len(states))
            facts[f"{tag}: failsafe seen"] = float(any("FAILSAFE" in r.modes for r in during))
            # INAV does not go back to the mission while NAV WP stays on (PR-003).
            after = [r for r in rows if r.t_s >= stop]
            rth = next((r.t_s - stop for r in after if _returning(r)), math.inf)
            add(f"{tag}: NAV RTH after the fault (s)", rth, f"<= {env.rth_s:.0f}",
                rth <= env.rth_s)  # fmt: skip
            home = _home_to_stay(after, home_at, env.home_radius_m) - stop
            add(f"{tag}: home to stay after the fault (s)", home, f"<= {env.home_s:.0f}",
                home <= env.home_s)  # fmt: skip
        elif f.kind == "gps-jump":
            by_number = {w.number: w for w in wps}
            span = _window(rows, start, stop + env.after_s)
            jump_leg = span[0].wp_number if span else -1
            on_leg = jump_leg in by_number and jump_leg - 1 in by_number
            worst_cross = 0.0 if on_leg else math.inf  # no leg: nothing was tested
            worst_track = 0.0
            for r in span:
                b = by_number.get(r.wp_number)
                a = by_number.get(r.wp_number - 1)
                if a is None or b is None:
                    continue
                along, cross = along_cross(a, b, r.lat, r.lon)
                if r.wp_number == jump_leg:
                    worst_cross = max(worst_cross, abs(cross))
                if 0.1 <= along <= 0.9 and math.hypot(r.vel_north_ms, r.vel_east_ms) > 5.0:
                    east, north = _en(a, b)
                    leg = math.degrees(math.atan2(east, north))
                    course = math.degrees(math.atan2(r.vel_east_ms, r.vel_north_ms))
                    worst_track = max(worst_track, abs(_wrap180(course - leg)))
            add(f"{tag}: max cross-track (m)", worst_cross, f"<= {env.jump_cross_track_m:.0f}",
                worst_cross <= env.jump_cross_track_m)  # fmt: skip
            add(f"{tag}: max course off the leg (deg)", worst_track,
                f"<= {env.max_track_deg:.0f}", worst_track <= env.max_track_deg)  # fmt: skip
        elif f.kind == "gps-drift":
            span = _window(rows, start, stop + env.after_s)
            bank = max_bank(start, stop)
            add(f"{tag}: max bank (deg)", bank, f"<= {env.bank_deg:.0f}", bank <= env.bank_deg)
            # How far the drift led the aircraft off its leg: recorded, not judged.
            facts[f"{tag}: max true cross-track (m)"] = _max_cross(span, wps)
            facts[f"{tag}: drift at the end (m)"] = f.args[0] * f.duration_s
        elif f.kind == "baro-freeze":
            _baro_checks(add, facts, tag, f, flight, env)
            bank = max_bank(start, min(stop, end_t))
            add(f"{tag}: max bank (deg)", bank, f"<= {env.bank_deg:.0f}", bank <= env.bank_deg)
        elif f.kind == "bat-sag":
            ramp_end = min(stop, start + f.args[1])
            by = ramp_end + env.battery_report_s
            before = next((r.bat_state for r in reversed(rows)
                           if r.t_s < start and r.bat_state >= 0), -1)  # fmt: skip
            add(f"{tag}: battery state before the sag", float(before), "== 0 (OK)",
                before == BAT_OK)  # fmt: skip
            # Exact states: NOT_PRESENT (3) is above CRITICAL but means no battery.
            for state in (BAT_WARNING, BAT_CRITICAL):
                name = BATTERY_STATES[state]
                seen = next((r.t_s for r in rows if r.t_s >= start and r.bat_state == state),
                            math.inf)  # fmt: skip
                add(f"{tag}: battery {name} reported (s after start)", seen - start,
                    f"<= {by - start:.0f}", seen <= by)  # fmt: skip
            during = _window(rows, start, end_t)
            at_start = during[0] if during else None
            changed = sum(1 for r in during if at_start is not None and (
                not r.armed or _nav_modes(r.modes) != _nav_modes(at_start.modes)))  # fmt: skip
            add(f"{tag}: rows disarmed or with another nav mode", float(changed), "== 0",
                changed == 0)  # fmt: skip
        elif f.kind in ("gyro-drift", "acc-bias"):
            during = [r for r in _window(rows, start, stop) if not math.isnan(r.fc_roll_deg)]
            err = max((max(abs(r.fc_roll_deg - r.roll_deg), abs(r.fc_pitch_deg - r.pitch_deg))
                       for r in during), default=math.inf)  # fmt: skip
            add(f"{tag}: max FC attitude error (deg)", err, f"<= {env.attitude_err_deg:.0f}",
                err <= env.attitude_err_deg)  # fmt: skip
        else:
            facts[f"{tag}: graded"] = 0.0
    first = min([f.start_s for f in faults] + [j.start_s for j in jams])
    low = min((r.agl_m for r in rows if r.t_s >= first), default=0.0)
    add("min AGL from the first fault (m)", low, f">= {env.floor_agl_m:.0f}",
        low >= env.floor_agl_m)  # fmt: skip
    return checks, facts


def _airspeed_band(add: Callable[[str, float, str, bool], None], tag: str,
                   span: Sequence[Row], env: Envelope) -> None:  # fmt: skip
    lo, hi = env.stall_ms * env.stall_margin, env.vne_ms
    tas_lo = min((r.tas_ms for r in span), default=0.0)
    tas_hi = max((r.tas_ms for r in span), default=0.0)
    add(f"{tag}: min TAS (m/s)", tas_lo, f">= {lo:.1f}", tas_lo >= lo)
    add(f"{tag}: max TAS (m/s)", tas_hi, f"<= {hi:.0f}", tas_hi <= hi)


def _drain_checks(add: Callable[[str, float, str, bool], None], facts: dict[str, float],
                  tag: str, f: FaultSpec, rows: Sequence[Row], env: Envelope,
                  pitot_hardware: str) -> None:  # fmt: skip
    start, stop = f.start_s, f.start_s + f.duration_s
    span = [r for r in rows if r.t_s >= start]
    first = span[0]
    turning = "NAV POSHOLD" in first.modes and abs(first.roll_deg) >= env.turn_bank_deg
    add(f"{tag}: bank in the loiter at the start (deg)", abs(first.roll_deg),
        f">= {env.turn_bank_deg:.0f} in NAV POSHOLD", turning)  # fmt: skip
    _airspeed_band(add, tag, span, env)
    bank = max(abs(r.roll_deg) for r in span)
    add(f"{tag}: max bank (deg)", bank, f"<= {env.bank_deg:.0f}", bank <= env.bank_deg)
    alt = max(abs(r.elevation_m - first.elevation_m) for r in span)
    add(f"{tag}: altitude change (m)", alt, f"<= {env.drain_alt_m:.0f}", alt <= env.drain_alt_m)
    changed = sum(not r.armed or _nav_modes(r.modes) != _nav_modes(first.modes) for r in span)
    add(f"{tag}: rows disarmed or with another nav mode", float(changed), "== 0", changed == 0)

    # INAV's check, by the airspeed it flies on. NaN (never polled) fails every comparison.
    bad = [r for r in span if r.t_s < stop and r.sent_airspeed_ms < PITOT_MIN_RATIO * r.tas_ms]
    flown = [r.fc_airspeed_ms for r in bad if not math.isnan(r.fc_airspeed_ms)]
    if flown:
        facts[f"{tag}: lowest airspeed INAV flew on (m/s)"] = min(flown)
    on_estimate = math.inf
    for r in bad:
        if not r.fc_airspeed_ms >= ON_ESTIMATE_RATIO * r.tas_ms:
            on_estimate = math.inf
        elif math.isinf(on_estimate):
            on_estimate = r.t_s - bad[0].t_s
    if pitot_hardware not in ("", "NONE", "VIRTUAL"):
        add(f"{tag}: INAV on its own estimate to stay (s)", on_estimate,
            f"<= {env.pitot_reject_s:.0f}", on_estimate <= env.pitot_reject_s)  # fmt: skip
    else:
        facts[f"{tag}: INAV used its own estimate"] = float(math.isfinite(on_estimate))


def _baro_checks(add: Callable[[str, float, str, bool], None], facts: dict[str, float],
                 tag: str, f: FaultSpec, flight: Sequence[Row], env: Envelope) -> None:  # fmt: skip
    """TC-304. Only rows with a new reply count: in between, truth moves on."""
    start, stop = f.start_s, f.start_s + f.duration_s
    polled = [b for a, b in pairwise(flight)
              if b.armed and not math.isnan(b.fc_alt_m) and b.fc_alt_m != a.fc_alt_m]  # fmt: skip
    before = [r.fc_alt_m - r.elevation_m for r in polled if start - BARO_REF_S <= r.t_s < start]
    # From 1 s after the start: a reply on its way still has the last good reading.
    span = [r for r in polled if start + 1.0 <= r.t_s < stop]
    baro = [r.fc_baro_alt_m for r in span]
    still = max(baro) - min(baro) if baro else math.inf
    add(f"{tag}: change of INAV's barometer height (m)", still, f"<= {env.baro_still_m:.1f}",
        still <= env.baro_still_m)  # fmt: skip
    true = [r.elevation_m for r in span]
    moved = max(true) - min(true) if true else 0.0
    add(f"{tag}: change of true height (m)", moved, f">= {env.baro_moved_m:.0f}",
        moved >= env.baro_moved_m)  # fmt: skip
    worst = math.inf
    if before and span:
        zero = sum(before) / len(before)
        errors = [(r.fc_alt_m - r.elevation_m - zero, r.t_s) for r in span]
        error, at = max(errors, key=lambda e: abs(e[0]))
        worst = abs(error)
        facts[f"{tag}: largest height error, INAV minus true (m)"] = error
        facts[f"{tag}: seen (s after the start)"] = at - start
        facts[f"{tag}: height error at the end (m)"] = errors[-1][0]
    add(f"{tag}: INAV's height off the true one (m)", worst, f"<= {env.baro_alt_err_m:.0f}",
        worst <= env.baro_alt_err_m)  # fmt: skip


def _nav_modes(modes: frozenset[str]) -> frozenset[str]:
    return frozenset(m for m in modes if m.startswith("NAV") or m == "FAILSAFE")


def _on_climb(r: Row, wps: Sequence[Wp]) -> bool:
    """Flying a mission leg that climbs, and not yet at the part flown level."""
    by_number = {w.number: w for w in wps}
    a, b = by_number.get(r.wp_number - 1), by_number.get(r.wp_number)
    if a is None or b is None or "NAV WP" not in r.modes:
        return False
    climbs = a.relative == b.relative and b.alt_m > a.alt_m
    return climbs and along_cross(a, b, r.lat, r.lon)[0] <= CLIMB_ENDS


def _returning(r: Row) -> bool:
    """In INAV's RTH, or in the autoland that ends it, which is not mode NAV RTH."""
    return "NAV RTH" in r.modes or r.nav_state in (RTH_ENROUTE, LAND_IN_PROGRESS)


def _home_to_stay(rows: Sequence[Row], home: tuple[float, float], radius_m: float) -> float:
    """When the aircraft, in NAV RTH, came within the radius for good; inf if it did not."""
    since = math.inf
    for r in rows:
        if not _returning(r) or distance_m(r.lat, r.lon, *home) > radius_m:
            since = math.inf
        elif math.isinf(since):
            since = r.t_s
    return since


def _max_cross(span: Sequence[Row], wps: Sequence[Wp]) -> float:
    by_number = {w.number: w for w in wps}
    worst = 0.0
    for r in span:
        a, b = by_number.get(r.wp_number - 1), by_number.get(r.wp_number)
        if a is not None and b is not None:
            worst = max(worst, abs(along_cross(a, b, r.lat, r.lon)[1]))
    return worst


def _en(a: Wp, b: Wp) -> tuple[float, float]:
    """East and north metres from a to b."""
    north = math.radians(b.lat - a.lat) * 6371000.0
    east = math.radians(b.lon - a.lon) * 6371000.0 * math.cos(math.radians(a.lat))
    return east, north


def _cms(text: str | None) -> float:
    """cm/s to m/s; NaN for a missing column or the "never polled" -1."""
    value = float(text or -1)
    return value / 100.0 if value >= 0 else math.nan


def load_jams(run: Path) -> list[Jam]:
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    return [
        Jam(f"{a['kind']}@{float(a['start_s']):g}+{float(a['duration_s']):g}"
            f":{a['surface']},{float(a['deg']):g}", float(a["start_s"]), float(a["duration_s"]),
            int(a["surface"]), float(a["deg"]))
        for a in summary.get("actuator_faults") or []
    ]  # fmt: skip


def load_pitot_hardware(run: Path) -> str:
    """``pitot_hardware`` in the FC snapshot the run names. A missing snapshot gives
    "UNKNOWN", which is graded as a hardware pitot: the stricter way."""
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    snapshot = APPLIED_DIR / Path(str(summary.get("fc_config", "?"))).name.replace("?", "unknown")
    if not snapshot.is_file():
        return "UNKNOWN"
    return setting(snapshot.read_text(encoding="utf-8"), "pitot_hardware") or "NONE"


def load_run(run: Path) -> tuple[list[Row], list[FaultSpec], list[Wp]]:
    """Test and landing rows (time from T0), the sensor-fault schedule and the mission."""
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    faults = [FaultSpec(f["kind"], float(f["start_s"]), float(f["duration_s"]),
                        tuple(float(a) for a in f.get("args", ())))
              for f in summary.get("faults", [])]  # fmt: skip
    wps = [
        Wp(
            int(w["number"]),
            float(w["lat"]),
            float(w["lon"]),
            float(w["alt_m"]),
            bool(w["relative"]),
        )
        for w in (summary.get("mission") or {}).get("waypoints", [])
        if w.get("geo", True)
    ]
    jams = load_jams(run)
    rows: list[Row] = []
    t0: float | None = None
    with (run / "frames.csv").open(newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("phase") not in ("test", "land"):
                continue
            try:
                t = int(row["t_sched_ns"]) / 1e9
                t0 = t if t0 is None else t0
                rows.append(
                    Row(
                        t_s=t - t0,
                        tas_ms=float(row["tas_ms"]),
                        roll_deg=float(row["roll_deg"]),
                        agl_m=float(row["agl_m"]),
                        elevation_m=float(row["elevation_m"]),
                        lat=float(row["lat_deg"]),
                        lon=float(row["lon_deg"]),
                        vel_north_ms=float(row["sent_vel_north_cms"]) / 100.0,
                        vel_east_ms=float(row["sent_vel_east_cms"]) / 100.0,
                        modes=frozenset(m for m in row.get("fc_modes", "").split("+") if m),
                        nav_state=int(row.get("nav_state") or -1),
                        wp_number=int(row.get("nav_wp_number") or -1),
                        hw_pitot=int(row.get("hw_pitot") or -1),
                        pitch_deg=float(row.get("pitch_deg") or 0.0),
                        fc_roll_deg=float(row.get("fc_roll_ddeg") or "nan") / 10.0,
                        fc_pitch_deg=-float(row.get("fc_pitch_ddeg") or "nan") / 10.0,
                        sent_airspeed_ms=float(row.get("sent_airspeed_cms") or "nan") / 100.0,
                        fc_airspeed_ms=_cms(row.get("fc_airspeed_cms")),
                        fc_alt_m=float(row.get("fc_alt_cm") or "nan") / 100.0,
                        fc_baro_alt_m=float(row.get("fc_baro_alt_cm") or "nan") / 100.0,
                        bat_state=int(row.get("bat_state") or -1),
                        armed=row.get("fc_armed", "1") != "0",
                        landing=row["phase"] == "land",
                        faults=frozenset(k for k in row.get("faults", "").split("+") if k),
                        surface_deg={
                            j.surface: float(row.get(f"surface{j.surface}_deg") or "nan")
                            for j in jams
                        },
                    )
                )
            except (KeyError, ValueError):
                continue
    return rows, faults, wps


@dataclass(frozen=True, slots=True)
class Grade:
    passed: bool
    checks: list[Check]
    facts: dict[str, float]


def grade_run(run: Path) -> Grade | None:
    """Grade ``run``, write ``fault-grade.json``; None without a test phase or faults."""
    rows, faults, wps = load_run(run)
    jams = load_jams(run)
    if all(r.landing for r in rows) or not (faults or jams):
        return None
    checks, facts = grade(rows, faults, wps, jams=jams, pitot_hardware=load_pitot_hardware(run))
    result = Grade(all(c.passed for c in checks), checks, facts)
    out = {
        "verdict": "PASS" if result.passed else "FAIL",
        "checks": [asdict(c) for c in checks],
        "facts": facts,
        "envelope": asdict(Envelope()),
    }
    (run / "fault-grade.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade a sensor-fault run (TC-2xx/3xx/4xx/601).")
    parser.add_argument("run", type=Path, help="run directory, e.g. runs/takeoff-20261218-100000")
    args = parser.parse_args(argv)
    out = grade_run(args.run)
    if out is None:
        print(f"No faults or no test phase in {args.run} (run with --fault).", file=sys.stderr)
        return 1
    for c in out.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.name}: {c.value:.2f} ({c.limit})")
    for k, v in out.facts.items():
        print(f"  {k}: {v:.2f}")
    print(f"Faults: {'PASS' if out.passed else 'FAIL'}")
    return 0 if out.passed else 2


if __name__ == "__main__":
    sys.exit(main())
