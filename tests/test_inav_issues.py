"""The options and checks behind the suites for open INAV issues (docs/inav-issues.md, D-064)."""

from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import ClassVar

import pytest

from bridge import serial_link
from bridge.faults import FaultSpec
from bridge.serial_link import reboot_fc
from harness.autotune import Autotune, AutotuneConfig, ff_of, set_ff
from harness.autotune import grade as tune_grade
from harness.ceiling import Ceiling, CeilingConfig
from harness.ceiling import grade as ceiling_grade
from harness.fault_grade import merge_losses, swings
from harness.geofence import (
    Fence,
    Geofence,
    GeofenceConfig,
    decode_fence,
    grade_hold,
    grade_switch,
)
from harness.geofence import grade as fence_grade
from harness.landing_grade import grade_landed
from harness.link_loss import SOARING_BOX, LinkLoss, LinkLossConfig
from harness.mission import ACTIONS, load_mission
from harness.mission_grade import Row, Wp, grade, route
from harness.rc_map import FlightMode, NavMode
from harness.suite import load_suite
from harness.suite_text import flight_detail
from tests.test_link_loss import obs

SUITES = sorted(Path("suites").glob("inav-*.toml"))


def test_every_issue_suite_is_listed_and_every_listed_suite_exists() -> None:
    text = Path("docs/inav-issues.md").read_text(encoding="utf-8")
    assert set(re.findall(r"`(inav-\d+)`", text)) == {p.stem for p in SUITES}


@pytest.mark.parametrize("path", SUITES, ids=lambda p: p.stem)
def test_an_issue_suite_stops_at_the_first_rig_error(path: Path) -> None:
    assert load_suite(path).max_rig_errors == 1  # a frozen FC needs a person


def test_the_camera_mission_is_the_box_plus_one_record() -> None:
    box = load_mission(Path("missions/tc001-ge99-box.mission"))
    poi = load_mission(Path("missions/tc006-ge99-poi.mission"))
    assert [w.action for w in poi.waypoints] == [1, 1, 1, ACTIONS["SET_POI"], 1, 1]
    assert [replace(w, number=0) for w in poi.geo()] == [replace(w, number=0) for w in box.geo()]


def corner(north_past_deg: float) -> float:
    """Overshoot check of a northbound leg, then a right turn, with a camera record between."""
    wps = [Wp(1, 34.90, -83.46, 80, True), Wp(2, 34.91, -83.46, 80, True, camera_next=True),
           Wp(4, 34.91, -83.45, 80, True)]  # fmt: skip
    track = [(1, 34.900, -83.46), (2, 34.905, -83.46), (3, 34.91, -83.46),
             (4, 34.91 + north_past_deg, -83.459), (4, 34.91, -83.45)]  # fmt: skip
    rows = [Row(float(i), "test", "mission", lat, lon, 580, 80, 0, n, False)
            for i, (n, lat, lon) in enumerate(track)]  # fmt: skip
    checks, _ = grade(rows, wps, {"mission_finished_s": 5.0})
    named = {c.name: c for c in checks}
    assert named["waypoints flown in order"].passed  # record 3 is not a waypoint
    c = named["overshoot past waypoint 2 (m)"]
    assert c.passed == (c.value <= 60)
    return c.value


def test_overshoot_is_measured_along_the_leg_into_the_corner() -> None:
    assert corner(0.0004) == pytest.approx(44.5, abs=1)
    assert corner(0.0010) == pytest.approx(111, abs=2)


@pytest.mark.parametrize(("by_fc", "passed"), [(1.0, True), (0.0, False)])
def test_landed_grader(tmp_path: Path, by_fc: float, passed: bool) -> None:
    (tmp_path / "summary.json").write_text(json.dumps({"metrics": {"disarmed_by_fc": by_fc}}))
    result = grade_landed(tmp_path)
    assert result is not None and result.passed is passed


def test_landed_grader_without_a_landing(tmp_path: Path) -> None:
    (tmp_path / "summary.json").write_text("{}")
    assert grade_landed(tmp_path) is None


@pytest.mark.parametrize("soaring", [True, False])
def test_the_link_is_cut_only_while_soaring(soaring: bool) -> None:
    program = LinkLoss(LinkLossConfig(cruise_s=5.0, require_box=SOARING_BOX))
    modes = frozenset({53, SOARING_BOX} if soaring else {53})
    for t in (0.0, 1.0, 7.0):
        program.step(obs(t, heading=220.0, modes=modes), t)
    assert program.link_on is not soaring
    assert bool(program.invalid_reason) is not soaring


def test_the_stick_is_described() -> None:
    text = flight_detail(["--mission-stick", "45+10:1650"])
    assert text == "roll stick at 1650 us from 45 s for 10 s"


class _Link:
    """An FC that answers from ``ready_at`` on; the port opens from ``port_at`` on."""

    now = 0.0
    sent: ClassVar[list[int]] = []

    def __init__(self, ready_at: float) -> None:
        self.ready_at = ready_at

    def __enter__(self) -> _Link:
        return self

    def __exit__(self, *_: object) -> None: ...

    def close(self) -> None: ...

    def drain_input(self, limit_s: float) -> None:
        _Link.now += limit_s

    def request(self, cmd: int, timeout_s: float = 0.0) -> object:
        self.sent.append(cmd)
        _Link.now += timeout_s
        return "answer" if _Link.now >= self.ready_at else None


def _reboot(monkeypatch: pytest.MonkeyPatch, port_at: float, ready_at: float) -> float:
    _Link.now, _Link.sent[:] = 0.0, []

    def open_link(_port: str) -> _Link:
        if 0.0 < _Link.now < port_at:
            raise OSError("not there")
        return _Link(ready_at)

    def sleep(s: float) -> None:
        _Link.now += s

    monkeypatch.setattr(serial_link, "open_serial_link", open_link)
    told = [0.0]  # when the ESP32-S3 last heard from the host
    link, took = reboot_fc("COM11", lambda: told.append(_Link.now), 20.0, lambda: _Link.now, sleep)
    assert isinstance(link, _Link)
    assert max(b - a for a, b in pairwise([*told, _Link.now])) < 0.45  # its watchdog: 0.5 s
    return took


def test_reboot_returns_as_soon_as_the_fc_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _reboot(monkeypatch, 1.7, 4.6) == pytest.approx(4.8, abs=0.21)
    assert _Link.sent[0] == 68


@pytest.mark.parametrize(("port_at", "ready_at"), [(99.0, 99.0), (1.7, 99.0)])
def test_reboot_gives_up(monkeypatch: pytest.MonkeyPatch, port_at: float, ready_at: float) -> None:
    with pytest.raises(RuntimeError):
        _reboot(monkeypatch, port_at, ready_at)


def test_autotune_swings_only_the_asked_axis() -> None:
    program = Autotune(AutotuneConfig(axes=("roll",)))
    sticks = []
    for i in range(120):
        t = i * 0.5
        cmd = program.step(obs(t, modes={21}, agl=200.0), t)
        assert cmd is not None and cmd.nav is NavMode.ALTHOLD
        sticks.append((cmd.roll, cmd.pitch))
    rolls = {round(r) for r, _ in sticks}
    assert len(rolls) == 2 and sum(rolls) == 3000  # as far right as left
    assert len({p for _, p in sticks}) == 1
    assert program.step(obs(60.0, modes={21}, agl=200.0), 60.0) is None
    assert not program.invalid_reason


@pytest.mark.parametrize(("modes", "agl"), [({3}, 200.0), ({21}, 70.0)])
def test_autotune_is_invalid_without_the_mode_or_too_low(modes: set[int], agl: float) -> None:
    program = Autotune()
    program.step(obs(0.0, modes={21}, agl=200.0), 0.0)
    assert program.step(obs(3.0, modes=modes, agl=agl), 3.0) is None
    assert program.invalid_reason


GAINS = bytes([15, 5, 7, 255, 15, 5, 7, 250, 20, 0, 0, 100])


def test_only_roll_and_pitch_ff_are_set() -> None:
    assert ff_of(GAINS) == {"roll": 255, "pitch": 250}
    assert set_ff(GAINS, 120) == bytes([15, 5, 7, 120, 15, 5, 7, 120, 20, 0, 0, 100])


def test_autotune_grade_shows_the_defect_only_for_both_axes() -> None:
    before = {"roll": 120, "pitch": 120}
    after = {"roll": 180, "pitch": 121}
    assert tune_grade(("roll",), before, after).passed
    both = tune_grade(("roll", "pitch"), before, after)
    assert [c.name for c in both.checks if not c.passed] == ["pitch FF changed by"]


FENCE = Fence(34.9130632, -83.4605710, 1000.0)


def fly_at_fence(mode: str, turns_back: bool, modes: set[int] | None = None) -> Geofence:
    """Fly north from the centre at 30 m/s; INAV turns the aircraft round at the border, or not."""
    program = Geofence(GeofenceConfig(mode=mode, heading_deg=0.0), FENCE)
    north, speed, heading = 0.0, 30.0, 60.0
    for i in range(400):
        t = i * 0.5
        if program.stage == "turn":
            heading = max(0.0, heading - 10.0)
        elif turns_back and north > 1050.0:
            speed = -30.0
        north += speed * 0.5
        active = {3} if program.stage == "turn" else modes
        o = replace(obs(t, heading=heading, modes=active, agl=200.0),
                    lat_deg=FENCE.lat_deg + north / 111195.0, lon_deg=FENCE.lon_deg)  # fmt: skip
        cmd = program.step(o, t)
        if cmd is None:
            return program
        if program.stage == "fence":  # hands off: a turn is INAV's own
            assert (cmd.roll, cmd.pitch, cmd.yaw) == (1500, 1500, 1500)
            assert cmd.nav is (NavMode.CRUISE if mode == "cruise" else NavMode.ALTHOLD)
            assert cmd.mode is (FlightMode.ACRO if mode == "althold-only" else FlightMode.ANGLE)
    raise AssertionError("the program never ended")


@pytest.mark.parametrize(("mode", "box"), [("althold", 3), ("althold-only", 3), ("cruise", 53)])
def test_the_fence_flight_ends_when_it_is_through_or_turned_back(mode: str, box: int) -> None:
    through = fly_at_fence(mode, turns_back=False, modes={box})
    back = fly_at_fence(mode, turns_back=True, modes={box})
    assert not through.invalid_reason and not back.invalid_reason
    assert through.events[-1][1] == "through the fence"
    assert back.events[-1][1] == "turned back"


def test_the_fence_flight_needs_its_mode_a_fence_and_height() -> None:
    assert "not in NAV CRUISE" in fly_at_fence("cruise", False, modes={3}).invalid_reason
    no_fence = Geofence()
    assert no_fence.step(obs(0.0, agl=200.0), 0.0) is None and no_fence.invalid_reason
    low = Geofence(fence=FENCE)
    assert low.step(obs(0.0, agl=90.0), 0.0) is None and "AGL" in low.invalid_reason


def test_the_fence_grade_allows_an_overshoot_but_not_a_flight_through() -> None:
    def track(metres: list[float]) -> list[tuple[float, float, float]]:
        return [(float(i), FENCE.lat_deg + m / 111195.0, FENCE.lon_deg)
                for i, m in enumerate(metres)]  # fmt: skip

    assert fence_grade(FENCE, track([500, 950, 1100, 790])).passed
    assert fence_grade(FENCE, track([500, 900, 790])).passed
    assert not fence_grade(FENCE, track([500, 1300, 790])).passed
    through = fence_grade(FENCE, track([500, 1100, 1401]))
    assert [c.passed for c in through.checks] == [False, False]
    assert through.facts["crossed_after_s"] == 1.0


@pytest.mark.parametrize("switch", ["rth", "off"])
@pytest.mark.parametrize("obeys", [True, False])
def test_a_switch_is_flipped_outside_the_fence_and_timed(switch: str, obeys: bool) -> None:
    program = Geofence(GeofenceConfig(heading_deg=0.0, switch=switch), FENCE)
    north, flipped_at = 0.0, None
    for i in range(400):
        t = i * 0.5
        north += 15.0
        taken = obeys and flipped_at is not None and t - flipped_at >= 1.0
        modes = {3} if not taken else {10} if switch == "rth" else set()
        o = replace(obs(t, heading=0.0, modes=modes, agl=200.0),
                    lat_deg=FENCE.lat_deg + north / 111195.0, lon_deg=FENCE.lon_deg)  # fmt: skip
        cmd = program.step(o, t)
        if cmd is None:
            break
        if program.stage == "switched":
            if flipped_at is None:
                flipped_at = t
                assert 1100 < north <= 1115
            assert cmd.mode is FlightMode.ANGLE
            assert (NavMode.RTH in cmd.extra_nav) == (switch == "rth")
            assert (cmd.nav is None) == (switch == "off")
    assert flipped_at is not None and not program.invalid_reason
    assert program.metrics.get("switch_answered_s") == (1.0 if obeys else None)
    assert grade_switch(program.metrics.get("switch_answered_s"), 20.0).passed is obeys


def fly_over_ceiling(
    mode: str, target_m: float, climbs: bool = True
) -> tuple[Ceiling, list[float]]:
    """Home at 500 m, ceiling at 230 m; INAV goes to ``target_m`` at 5 m/s once the mode is on."""
    program = Ceiling(CeilingConfig(mode=mode))
    program.fence, program.home_elevation_m = replace(FENCE, ceiling_m=230.0), 500.0
    height, heading, pitch, roll, vs = 200.0, 90.0, 0.0, 8.0, 0.0
    over: list[float] = []
    for i in range(6000):
        t = i * 0.02
        bank = 0.0 if program.stage == "turn" else roll
        o = replace(obs(t, heading=heading, agl=height), elevation_m=500.0 + height,
                    pitch_deg=pitch, roll_deg=bank, vs_ms=vs)  # fmt: skip
        cmd = program.step(o, t)
        if cmd is None:
            return program, over
        if program.stage == "turn":
            heading = max(40.0, heading - 0.4)
        elif program.stage == "climb":
            assert cmd.nav is None and cmd.mode is FlightMode.ACRO  # INAV must not hold it back
            pitch += (1500 - cmd.pitch) * 0.056 * 0.02  # ACRO: the stick is a rate
            roll += (cmd.roll - 1500) * 0.07 * 0.02
            vs += (32.0 * math.sin(math.radians(pitch)) - vs) * 0.04 if climbs else 0.0
            height += vs * 0.02
        elif program.stage == "above":
            assert cmd.nav is (None if mode == "angle" else NavMode.CRUISE)
            assert cmd.mode is (FlightMode.ACRO if mode == "cruise-only" else FlightMode.ANGLE)
            assert cmd.pitch == cmd.roll == 1500
            assert abs(roll) < 1.0 or over
            over.append(height - 230.0)
            height = max(target_m, height - 0.1)
    raise AssertionError("the program never ended")


@pytest.mark.parametrize("mode", ["cruise-only", "angle", "angle-cruise"])
def test_the_ceiling_flight_tells_a_small_descent_from_a_dive(mode: str) -> None:
    program, back = fly_over_ceiling(mode, 215.0)
    assert not program.invalid_reason and 2.0 <= back[0] <= 8.0
    assert ceiling_grade(back).passed
    program, dive = fly_over_ceiling(mode, 0.0)
    assert not program.invalid_reason and min(dive) > -85.0  # stopped in time
    assert not ceiling_grade(dive).passed
    _, stays = fly_over_ceiling(mode, 236.0)
    assert not ceiling_grade(stays).passed


def test_the_ceiling_flight_needs_a_ceiling_and_a_climb() -> None:
    no_ceiling = Ceiling()
    no_ceiling.fence, no_ceiling.home_elevation_m = FENCE, 500.0
    assert no_ceiling.step(obs(0.0, agl=200.0), 0.0) is None and no_ceiling.invalid_reason
    assert "above the ceiling" in fly_over_ceiling("angle", 0.0, climbs=False)[0].invalid_reason


def end_a_hold(
    sinks_ms: float, obeys: bool = True, holds: bool = True, hold_at_m: float = 900.0
) -> Geofence:
    """INAV circles ``hold_at_m`` north of the zone's centre until the roll stick moves."""
    program = Geofence(GeofenceConfig(mode="cruise", heading_deg=0.0, hold=True), FENCE)
    north, heading, height, nudged = 0.0, 0.0, 700.0, False
    for i in range(2000):
        t = i * 0.1
        holding = holds and north >= hold_at_m and not (nudged and obeys)
        if holding:
            heading = (heading + 2.0) % 360.0
        elif nudged:
            height -= sinks_ms * 0.1
        elif north < hold_at_m:
            north += 3.0
        o = replace(obs(t, heading=heading, modes={11 if holding else 53}, agl=200.0),
                    lat_deg=FENCE.lat_deg + north / 111195.0, lon_deg=FENCE.lon_deg,
                    elevation_m=height)  # fmt: skip
        cmd = program.step(o, t)
        if cmd is None:
            return program
        if cmd.roll != 1500 and program.stage == "released" and not nudged:
            nudged = True
            assert abs(heading - 180.0) <= 32.0  # back into the zone
    raise AssertionError("the program never ended")


def test_a_hold_is_ended_with_the_stick_and_the_height_watched() -> None:
    level, dive = end_a_hold(0.0), end_a_hold(6.0)
    assert not level.invalid_reason and not dive.invalid_reason
    assert "+0.0 m lower 25." in level.events[-1][1]
    assert dive.events[-1][1].startswith("+80.")
    assert "did not end" in end_a_hold(0.0, obeys=False).invalid_reason
    assert "did not hold" in end_a_hold(0.0, holds=False).invalid_reason
    # Outside, the return to the zone hides what the hold handed on (first flights, 1 Jan 2027)
    assert "never inside" in end_a_hold(0.0, hold_at_m=1100.0).invalid_reason


def test_the_hold_grade_fails_a_dive_and_allows_a_climb() -> None:
    assert grade_hold([700.0, 695.0, 702.0]).passed
    assert grade_hold([700.0, 760.0]).facts["climbed_m"] == 60.0
    assert not grade_hold([700.0, 690.0, 620.0]).passed


def test_the_fence_is_read_from_the_fc() -> None:
    zone = struct.pack("<BBBiiBBB", 0, 1, 0, 0, 0, 0, 1, 2)
    vertex = struct.pack("<BBiiI", 0, 0, 349130632, -834605710, 100000)
    assert decode_fence(zone, vertex) == FENCE
    capped = struct.pack("<BBBiiBBB", 0, 1, 0, 0, 23000, 0, 1, 2)
    assert decode_fence(capped, vertex) == replace(FENCE, ceiling_m=230.0)
    with pytest.raises(ValueError, match="no geozone"):
        decode_fence(b"", b"")  # stock INAV on this board
    with pytest.raises(ValueError, match="AVOID"):
        decode_fence(struct.pack("<BBBiiBBB", 0, 1, 0, 0, 0, 0, 0, 2), vertex)
    holding = struct.pack("<BBBiiBBB", 0, 1, 0, 0, 0, 0, 2, 2)
    assert decode_fence(holding, vertex, hold=True) == FENCE
    with pytest.raises(ValueError, match="POSHOLD"):
        decode_fence(zone, vertex, hold=True)


LAPS = [Wp(1, 34.900, -83.46, 80.0, True), Wp(2, 34.910, -83.46, 80.0, True),
        Wp(3, 34.910, -83.45, 80.0, True, jump=(1, 2))]  # fmt: skip


def lap_checks(order: list[int], passed_at: dict[int, float] | None = None) -> dict[str, bool]:
    """Checks of a flight that has each waypoint of ``order`` active for 10 s and gets to it,
    or stays ``passed_at`` degrees of latitude short of it."""
    rows = [Row(0.0, "arm", "", 34.9, -83.46, 819.0, 0.0, 0.0, -1, False)]
    by_number = {w.number: w for w in LAPS}
    for i, n in enumerate(order):
        w = by_number[n]
        short = (passed_at or {}).get(i, 0.0)
        rows.append(Row(10.0 * i, "test", "mission", w.lat + short, w.lon, 899.0, 80.0, 0.0, n,
                        False))  # fmt: skip
        rows.append(replace(rows[-1], t_s=10.0 * i + 5, wp_number=4))  # the JUMP record itself
    checks, _ = grade(rows, LAPS, {"mission_finished_s": 200.0})
    return {c.name: c.passed for c in checks}


def test_the_laps_mission_is_the_box_with_a_jump() -> None:
    box = load_mission(Path("missions/tc001-ge99-box.mission"))
    laps = load_mission(Path("missions/tc009-ge99-laps.mission"))
    assert laps.waypoints[:4] == box.waypoints[:4]
    jump = laps.waypoints[4]
    assert (jump.action, jump.p1, jump.p2, len(laps.waypoints)) == (ACTIONS["JUMP"], 1, 5, 5)


def test_route_follows_the_jumps() -> None:
    assert route(LAPS) == [1, 2, 3] * 3
    assert route([replace(w, jump=None) for w in LAPS]) == [1, 2, 3]
    inner = [LAPS[0], replace(LAPS[1], jump=(1, 1)), replace(LAPS[2], jump=(1, 1))]
    assert route(inner) == [1, 2, 1, 2, 3, 1, 2, 1, 2, 3]
    with pytest.raises(ValueError):
        route([replace(LAPS[2], jump=(1, -1))])


def test_a_jump_to_the_wrong_waypoint_fails() -> None:
    order, near = "waypoints flown in order", "farthest any waypoint was passed (m)"
    good = lap_checks([1, 2, 3] * 3)
    assert good[order] and good[near]
    skipped = lap_checks([1, 2, 3, 2, 3, 1, 2, 3])
    assert not skipped[order]
    # Waypoint 1 active for a moment only, 1.1 km away: the order alone looks right.
    dropped = lap_checks([1, 2, 3] * 3, {3: 0.01})
    assert dropped[order] and not dropped[near]


@pytest.mark.parametrize("jump", ['parameter1="4"', 'parameter1="9"', 'parameter1="0"'])
def test_a_jump_that_makes_no_lap_is_refused(tmp_path: Path, jump: str) -> None:
    text = Path("missions/tc009-ge99-laps.mission").read_text(encoding="utf-8")
    head, tail = text.split('action="JUMP"')
    bad = tmp_path / "bad.mission"
    bad.write_text(head + 'action="JUMP"' + tail.replace('parameter1="1"', jump), encoding="utf-8")
    with pytest.raises(ValueError):
        load_mission(bad)


def test_short_gps_losses_count_as_one() -> None:
    six = [FaultSpec("gps-loss", 85.0 + 14 * i, 10.0) for i in range(6)]
    assert merge_losses(six, 30.0) == [FaultSpec("gps-loss", 85.0, 80.0)]
    assert merge_losses(six, 4.0) == six
    other = [FaultSpec("gps-loss", 10.0, 5.0), FaultSpec("gps-timeout", 16.0, 5.0)]
    assert merge_losses(other, 30.0) == other


def test_pitch_swings() -> None:
    assert swings([], 10.0) == 0
    assert swings([0, 5, 0, 5, 0], 10.0) == 0
    assert swings([0, 12, 0, 12, 0], 10.0) == 3
    assert swings([0, -12, 0, -12, -3], 10.0) == 2


def test_repeated_gps_losses_are_described_once() -> None:
    args = [a for i in range(6) for a in ("--fault", f"gps-loss@{85 + 14 * i}+10")]
    assert flight_detail(args) == "no GPS fix 6 times for 10 s, 4 s apart"
