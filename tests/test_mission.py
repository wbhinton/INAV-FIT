"""Offline tests of mission upload (SYS-SCN-002), the mission program and its
grader (TC-001), and the sensor-fault grader (TC-201, TC-202, TC-302)."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import pytest

from bridge.faults import FaultSpec
from bridge.serial_link import MspSerialLink
from harness.fault_grade import Row as FRow
from harness.fault_grade import grade as fault_grade
from harness.landing_grade import GE99
from harness.mission import (
    FLAG_LAST,
    MSP_SET_WP,
    Waypoint,
    decode_wp,
    destination,
    encode_wp,
    first_wp_distance_m,
    has_landing_approach,
    landing_approaches,
    load_mission,
    upload,
)
from harness.mission_flight import NAV_ERROR_FINISH, MissionConfig, MissionFlight
from harness.mission_grade import Row, Wp, along_cross, grade
from harness.rc_map import NavMode
from harness.runway import Observation, Phase, RunwayConfig, RunwaySequence, distance_m
from harness.takeoff import parse_stick
from tests.fake_fc import FakeFc

BOX = Path(__file__).resolve().parents[1] / "missions" / "tc001-ge99-box.mission"
TAKEOFF_SPOT = destination(34.9089037, -83.4647627, 39.6, 16.5)  # docs/autoland.md


def test_box_mission_loads_and_starts_near_the_takeoff_spot() -> None:
    m = load_mission(BOX)
    assert [w.number for w in m.waypoints] == [1, 2, 3, 4, 5]
    assert m.waypoints[-1].flag == FLAG_LAST and all(w.flag == 0 for w in m.waypoints[:-1])
    assert all(w.alt_cm == 20000 and w.alt_relative and w.action == 1 for w in m.waypoints)
    assert first_wp_distance_m(m, *TAKEOFF_SPOT) < 100.0  # nav_wp_max_safe_distance


def test_owner_mission_files_load() -> None:
    for path in sorted(BOX.parent.glob("heavenslanding-*.mission")):
        try:
            m = load_mission(path)
        except ValueError as exc:  # more than INAV 10's 15 waypoints
            assert "15" in str(exc)
            continue
        assert m.waypoints[-1].flag == FLAG_LAST


def test_wire_format_round_trips() -> None:
    wp = Waypoint(3, 1, 349130632, -834605710, 8000, 0, 0, 0, FLAG_LAST)
    raw = encode_wp(wp)
    assert len(raw) == 21 and raw[0] == 3 and raw[-1] == 0xA5
    assert decode_wp(raw) == wp
    with pytest.raises(ValueError):
        decode_wp(raw[:20])


def test_destination_agrees_with_distance() -> None:
    lat, lon = destination(34.91, -83.46, 309.6, 300.0)
    assert distance_m(34.91, -83.46, lat, lon) == pytest.approx(300.0, abs=0.5)


def test_upload_and_read_back_against_inav_rules() -> None:
    fc = FakeFc()
    m = load_mission(BOX)
    assert upload(MspSerialLink(fc), m) == []
    assert fc.mission_valid and len(fc.waypoints) == 5


def test_many_uploads_keep_the_landing_approach() -> None:
    """INAV wipes every approach at the ninth upload unless waypoint 0 goes first (PR-004)."""
    fc = FakeFc()
    link = MspSerialLink(fc)
    m = load_mission(BOX)
    for _ in range(12):
        assert upload(link, m) == []
    assert has_landing_approach(landing_approaches(link))
    for _ in range(9):  # what the harness did before
        for wp in m.waypoints:
            link.request(MSP_SET_WP, encode_wp(wp))
    assert not has_landing_approach(landing_approaches(link))


def test_upload_reports_refusal_and_bad_read_back() -> None:
    fc = FakeFc()
    fc.wp_mode = True  # INAV refuses uploads in NAV WP
    problems = upload(MspSerialLink(fc), load_mission(BOX))
    assert "not valid" in " ".join(problems) and "holds 0 waypoints" in " ".join(problems)
    fc = FakeFc()
    fc.corrupt_readback = True
    problems = upload(MspSerialLink(fc), load_mission(BOX))
    assert problems and problems[0].startswith("waypoint 2: read back")


def obs(t: float, modes: set[int], wp: int = -1, err: int = 0) -> Observation:
    return Observation(
        t_s=t, lat_deg=34.91, lon_deg=-83.46, agl_m=80.0, tas_ms=32.0, groundspeed_ms=32.0,
        heading_deg=40.0, roll_deg=0.0, pitch_deg=0.0, armed=True, yoke_roll=0.0,
        yoke_pitch=0.0, yoke_yaw=0.0, arming_flags=0, active_modes=frozenset({0, 1} | modes),
        hitl=True, nav_state=5, nav_wp_number=wp, nav_error=err,
    )  # fmt: skip


def test_mission_program_flies_until_finished() -> None:
    prog = MissionFlight(MissionConfig(hold_after_s=5.0))
    seq = RunwaySequence(RunwayConfig(), program=prog)
    seq.phase, seq._phase_start = Phase.TEST, 0.0
    cmd = seq.step(obs(0.0, {NavMode.POSHOLD.value}))
    assert cmd.nav is NavMode.WP
    wp = {NavMode.WP.value}
    seq.step(obs(1.0, wp, 1))
    seq.step(obs(20.0, wp, 2))
    seq.step(obs(60.0, wp, 4))
    seq.step(obs(90.0, wp, 4, NAV_ERROR_FINISH))
    assert prog.metrics["wp2_target_s"] == 20.0 and prog.metrics["mission_finished_s"] == 90.0
    seq.step(obs(94.0, wp, 4, NAV_ERROR_FINISH))
    assert seq.phase is Phase.TEST
    seq.step(obs(95.0, wp, 4, NAV_ERROR_FINISH))
    assert seq.phase is Phase.END


def heading(t: float, deg: float, mode: NavMode = NavMode.POSHOLD) -> Observation:
    return replace(obs(t, {mode.value}), heading_deg=deg)


NORTH_WP = (34.92, -83.46)  # due north of obs()


def test_aligned_mission_waits_in_the_loiter_for_waypoint_1() -> None:
    """Started in a turn, INAV banks to 55 deg (PR-002): TC-001 starts heading for WP1."""
    prog = MissionFlight(MissionConfig(start="aligned"), NORTH_WP)
    for t, deg in ((0.0, 270.0), (6.0, 340.0)):
        cmd = prog.step(heading(t, deg), t)
        assert cmd is not None and cmd.nav is NavMode.POSHOLD and prog.stage == "align"
    cmd = prog.step(heading(7.0, 351.0), 7.0)
    assert cmd is not None and cmd.nav is NavMode.WP and prog.stage == "mission"
    assert prog.metrics["mission_start_s"] == 7.0
    assert prog.metrics["mission_start_off_deg"] == pytest.approx(9.0, abs=0.1)
    # Once started it stays started, and the NAV WP timeout counts from the start.
    cmd = prog.step(heading(9.5, 30.0), 9.5)
    assert cmd is not None and cmd.nav is NavMode.WP and not prog.invalid_reason
    assert prog.step(heading(10.5, 30.0), 10.5) is None and "not in NAV WP" in prog.invalid_reason


def test_aligned_mission_is_invalid_if_the_loiter_never_heads_for_waypoint_1() -> None:
    prog = MissionFlight(MissionConfig(start="aligned"), NORTH_WP)
    assert prog.step(heading(59.0, 180.0), 59.0) is not None
    assert prog.step(heading(61.0, 180.0), 61.0) is None and "waypoint 1" in prog.invalid_reason


def test_turning_mission_must_start_in_a_turn() -> None:
    prog = MissionFlight(MissionConfig(start="turning"), NORTH_WP)
    cmd = prog.step(heading(0.0, 275.0), 0.0)
    assert cmd is not None and cmd.nav is NavMode.WP
    prog = MissionFlight(MissionConfig(start="turning"), NORTH_WP)
    assert prog.step(heading(0.0, 320.0), 0.0) is None and "40 deg" in prog.invalid_reason
    with pytest.raises(ValueError):
        MissionFlight(MissionConfig(start="turning"))


def test_mission_program_ends_when_inav_loiters_above_home_instead() -> None:
    """After a GPS loss INAV flies RTH, not the mission, and never lands (PR-003)."""
    flight = MissionFlight()
    assert flight.step(obs(0.0, {28}, 3), 0.0) is not None
    home = replace(obs(0.0, {10}, 3), nav_state=13)
    assert flight.step(home, 100.0) is not None
    assert flight.step(home, 105.0) is not None
    assert flight.step(home, 111.0) is None
    assert flight.metrics["mission_finished_s"] == float("inf")
    assert flight.invalid_reason == ""


@pytest.mark.parametrize(("state", "ends_at"), [(9, 71.0), (11, 75.0), (13, 75.0)])
def test_a_return_home_does_not_end_the_test_while_the_fault_is_on(
    state: int, ends_at: float
) -> None:
    """With an estimated GPS fix INAV can be home before the fault ends at 70 s."""
    flight = MissionFlight(MissionConfig(earliest_rth_end_s=70.0))
    assert flight.step(obs(0.0, {28}, 3), 0.0) is not None
    ended = None
    for t in (65.0, 69.0, 71.0, 75.0):
        if flight.step(replace(obs(t, {10}, 3), nav_state=state), t) is None:
            ended = t
            break
    assert ended == ends_at
    assert flight.metrics["mission_finished_s"] == float("inf")


def test_mission_program_invalid_without_wp_mode() -> None:
    prog = MissionFlight()
    seq = RunwaySequence(RunwayConfig(), program=prog)
    seq.phase, seq._phase_start = Phase.TEST, 0.0
    seq.step(obs(0.0, {NavMode.POSHOLD.value}))
    seq.step(obs(3.5, {NavMode.POSHOLD.value}))
    assert "not in NAV WP" in seq.reason


WPS = [Wp(1, 34.9096070, -83.4640532, 80.0, True), Wp(2, 34.9179116, -83.4556743, 80.0, True)]


def leg_rows(offset_m: float, alt_err_m: float, faulted: bool = False) -> list[Row]:
    rows = [Row(0.0, "arm", "", 34.909, -83.464, 819.0, 0.0, 0.0, -1, False)]
    for i in range(1, 10):
        frac = i / 10
        lat = WPS[0].lat + frac * (WPS[1].lat - WPS[0].lat)
        lon = WPS[0].lon + frac * (WPS[1].lon - WPS[0].lon)
        lat, lon = destination(lat, lon, 39.6 + 90.0, offset_m)  # to the right of the leg
        rows.append(Row(float(i), "test", "mission", lat, lon, 819.0 + 80.0 + alt_err_m, 80.0,
                        10.0, 2, faulted))  # fmt: skip
    return rows


def test_along_cross_signs() -> None:
    a, b = WPS
    along, cross = along_cross(a, b, (a.lat + b.lat) / 2, (a.lon + b.lon) / 2)
    assert along == pytest.approx(0.5, abs=0.01) and abs(cross) < 0.5


def test_mission_grade() -> None:
    m = {"mission_finished_s": 120.0}
    rows = leg_rows(5.0, 3.0)
    rows.insert(1, Row(0.5, "test", "mission", 34.909, -83.464, 899.0, 80.0, 0.0, 1, False))
    checks, facts = grade(rows, WPS, m)
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]
    assert facts["home_elevation_m"] == 819.0
    checks, _ = grade(leg_rows(25.0, 3.0), WPS, m)
    failed = {c.name for c in checks if not c.passed}
    assert "max cross-track on legs (m)" in failed and "waypoints flown in order" in failed
    checks, _ = grade(leg_rows(25.0, 15.0, faulted=True), WPS, {})
    failed = {c.name for c in checks if not c.passed}
    assert "mission finished after T0 (s)" in failed
    assert "max cross-track on legs (m)" not in failed  # faulted rows are the fault grader's


def test_mission_grade_records_but_does_not_judge_cross_track_on_short_legs() -> None:
    """The 300 m legs of the TC-001 box are all turn: 15.3 m off on a clean flight."""
    short = [WPS[0], Wp(2, *destination(WPS[0].lat, WPS[0].lon, 39.6, 300.0), 80.0, True),
             Wp(3, 34.9196313, -83.4582096, 80.0, True)]  # fmt: skip
    lat, lon = destination(*destination(WPS[0].lat, WPS[0].lon, 39.6, 150.0), 129.6, 40.0)
    rows = [Row(0.0, "arm", "", 34.909, -83.464, 819.0, 0.0, 0.0, -1, False),
            Row(1.0, "test", "mission", lat, lon, 899.0, 80.0, 10.0, 2, False)]  # fmt: skip
    checks, facts = grade(rows, short, {"mission_finished_s": 120.0})
    assert next(c for c in checks if c.name.startswith("max cross-track")).value == 0.0
    assert facts["leg_1_2_cross_m"] == pytest.approx(40.0, abs=0.5)


def test_mission_grade_leaves_out_the_loiter_entry_on_the_last_leg() -> None:
    """INAV drifted 115 m off before the final waypoint on 18 Dec 2026, by design."""

    def cross(drift_from: int, wps: list[Wp]) -> float:
        rows = leg_rows(0.0, 0.0)[:drift_from] + leg_rows(100.0, 0.0)[drift_from:]
        checks, _ = grade(rows, wps, {"mission_finished_s": 120.0})
        return next(c.value for c in checks if c.name.startswith("max cross-track"))

    assert cross(6, WPS) < 1.0  # from 480 m before the last waypoint
    assert cross(4, WPS) == pytest.approx(100.0, abs=1.0)  # from 720 m: still judged
    onward = [*WPS, Wp(3, 34.9196313, -83.4582096, 80.0, True)]
    assert cross(6, onward) == pytest.approx(100.0, abs=1.0)  # not the last leg


def frow(t: float, pitot: int = 1, tas: float = 31.0, modes: tuple[str, ...] = ("NAV WP",),
         state: int = 5, elev: float = 899.0) -> FRow:  # fmt: skip
    return FRow(t, tas, 5.0, 70.0, elev, 34.91, -83.46, 20.0, 20.0, frozenset(modes), state, 2,
                pitot)  # fmt: skip


def test_fault_grade_pitot() -> None:
    f = [FaultSpec("pitot-fail", 15.0, 30.0)]
    rows = [frow(t) for t in range(0, 15)] + [frow(15.4)] + [frow(15.8, 3)]
    rows += [frow(t, 3) for t in range(16, 45)] + [frow(45.5, 1)] + [frow(t) for t in range(46, 60)]
    checks, _ = fault_grade(rows, f)
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]
    slow = [r if r.t_s != 30 else frow(30, 3, tas=12.0) for r in rows]
    checks, _ = fault_grade(slow, f)
    assert [c.name for c in checks if not c.passed] == ["pitot-fail@15+30: min TAS (m/s)"]
    never = [frow(r.t_s, 1) for r in rows]
    checks, _ = fault_grade(never, f)
    assert math.isinf(checks[0].value) and not checks[0].passed


@pytest.mark.parametrize("kind", ["gps-loss", "gps-timeout", "gps-sats"])
def test_fault_grade_gps_loss_expects_the_return_home(kind: str) -> None:
    f = [FaultSpec(kind, 25.0, 30.0, (4.0,) if kind == "gps-sats" else ())]
    tag = f[0].name
    rth = ("NAV RTH", "NAV ALTHOLD")

    def at_home(t: float, modes: tuple[str, ...] = rth) -> FRow:
        return replace(frow(t, modes=modes, state=13), lat=GE99.aim[0] + 0.0014, lon=GE99.aim[1])

    def failed(rows: list[FRow]) -> list[str]:
        return [c.name.removeprefix(f"{tag}: ") for c in fault_grade(rows, f)[0] if not c.passed]

    lost = [frow(t) for t in range(0, 25)]
    lost += [frow(t, modes=(), state=14, elev=899.0 - (t - 25) * 0.1) for t in range(25, 56)]
    flying_home = [frow(t, modes=rth, state=2) for t in range(56, 85)]
    good = lost + flying_home + [at_home(t) for t in range(85, 100)]
    assert failed(good) == []
    assert fault_grade(good, f)[1][f"{tag}: nav states seen"] == 1.0

    rth_late, home_late = "NAV RTH after the fault (s)", "home to stay after the fault (s)"
    # The mission going on, or INAV never noticing the loss, is not the return home.
    assert failed([frow(t) for t in range(0, 100)]) == [rth_late, home_late]
    # RTH, but never home; home, but too late; home, but not staying; there, not in RTH.
    assert failed(lost + [frow(t, modes=rth, state=2) for t in range(56, 100)]) == [home_late]
    slow = [frow(t, modes=rth, state=2) for t in range(56, 105)]
    assert failed(lost + slow + [at_home(t) for t in range(105, 115)]) == [home_late]
    assert failed([*good, frow(100, modes=rth, state=2)]) == [home_late]
    assert failed([*good[:-1], at_home(99, modes=("NAV WP",))]) == [home_late]
    # Near home INAV goes from RTH to its autoland, which is not mode NAV RTH.
    autoland = [replace(at_home(t, modes=("ANGLE",)), nav_state=s) for t, s in ((100, 2), (101, 9))]
    assert failed(good + autoland) == []

    # The bank window runs on into the landing phase; the altitude and floor checks do not.
    def landing(t: float, roll: float) -> FRow:
        return replace(at_home(t), roll_deg=roll, agl_m=0.0, elevation_m=819.0, landing=True)

    assert failed([*good, landing(101, 30.0)]) == []
    early = [r for r in good if r.t_s < 80]
    bank = "max bank, fault to the hold (deg)"
    homeward = replace(landing(80, 50.0), nav_state=2)
    assert failed([*early, homeward])[0] == bank
    assert bank not in failed([*early, replace(homeward, t_s=86)])  # 31 s after the fault
    # From the hold above home, or the landing, on the bank is recorded, not judged (D-058).
    for state in (11, 13, 9):
        steep = [*early, replace(landing(80, 50.0), nav_state=state)]
        assert bank not in failed(steep)
        assert fault_grade(steep, f)[1][f"{tag}: max bank from the hold on (deg)"] == 50.0
    # A steep turn on the way home still counts when the hold follows.
    assert bank in failed([r if r.t_s != 70 else replace(r, roll_deg=50.0) for r in good])
    # The height loss still counts on its own.
    sunk = [replace(r, elevation_m=r.elevation_m - 85.0) if r.t_s == 54 else r for r in good]
    assert failed(sunk) == ["altitude change with the fault on (m)"]
    # 5 m since D-065: 9 m below the start fails, which the old 20 m let pass.
    slight = [replace(r, elevation_m=r.elevation_m - 6.0) if r.t_s == 54 else r for r in good]
    assert failed(slight) == ["altitude change with the fault on (m)"]


def test_fault_grade_reports_a_fault_the_test_never_reached() -> None:
    checks, _ = fault_grade([frow(t) for t in range(10)], [FaultSpec("gps-jump", 25, 5, (32, -38))])
    assert checks[0].name.endswith("test reached the fault") and not checks[0].passed


def test_fault_grade_gps_jump_judges_only_the_leg_it_hits() -> None:
    """A fault-free TC-001 flight graded 190 m off: the turn onto the next leg counted."""
    from dataclasses import replace

    f = [FaultSpec("gps-jump", 40.0, 5.0, (32.0, -38.0))]
    wps = [*WPS, Wp(3, 34.9196313, -83.4582096, 80.0, True)]
    a, b = WPS

    def at(t: float, frac: float, right_m: float = 0.0, wp: int = 2) -> FRow:
        lat, lon = a.lat + frac * (b.lat - a.lat), a.lon + frac * (b.lon - a.lon)
        lat, lon = destination(lat, lon, 39.6 + 90.0, right_m)
        return replace(frow(t), lat=lat, lon=lon, wp_number=wp)

    rows = [at(t, 0.3 + (t - 38) / 39) for t in range(38, 58)]
    rows += [at(t, 0.85, wp=3) for t in range(58, 80)]  # still turning, over 100 m off leg 3
    assert all(c.passed for c in fault_grade(rows, f, wps)[0])
    led_off = [at(r.t_s, 0.5, 70.0) if r.t_s == 46 else r for r in rows]
    failed = [c.name for c in fault_grade(led_off, f, wps)[0] if not c.passed]
    assert failed == ["gps-jump@40+5:32,-38: max cross-track (m)"]
    assert math.isinf(fault_grade(rows, f, [])[0][0].value)


CLIMB = [WPS[0], Wp(2, WPS[1].lat, WPS[1].lon, 160.0, True)]


def test_fault_grade_pitot_freeze_uses_the_airspeed_band() -> None:
    f = [FaultSpec("pitot-freeze", 10.0, 30.0)]
    rows = [frow(t) for t in range(0, 60)]
    checks, _ = fault_grade(rows, f, CLIMB)
    assert all(c.passed for c in checks)
    slow = [frow(t, tas=13.0 if t == 30 else 31.0) for t in range(0, 60)]
    checks, _ = fault_grade(slow, f, CLIMB)
    assert [c.name for c in checks if not c.passed] == ["pitot-freeze@10+30: min TAS (m/s)"]


def test_fault_grade_pitot_freeze_must_stay_in_the_climb() -> None:
    """TC-301: a fault that outlasts the climb did not test the climb (D-034)."""
    from dataclasses import replace

    def at(t: float, frac: float) -> FRow:
        a, b = CLIMB
        return replace(frow(t), lat=a.lat + frac * (b.lat - a.lat),
                       lon=a.lon + frac * (b.lon - a.lon))  # fmt: skip

    # Along the leg from 14 s, at 39 s a leg: 90 % of it is reached at 49 s.
    rows = [at(t, (t - 14) / 39) for t in range(14, 53)]
    rows += [replace(frow(t), wp_number=3) for t in range(53, 80)]

    def off_leg(start: float, duration: float, wps: list[Wp]) -> float:
        checks, _ = fault_grade(rows, [FaultSpec("pitot-freeze", start, duration)], wps)
        (check,) = [c for c in checks if c.name.endswith("off the climbing leg")]
        assert check.passed == (check.value == 0)
        return check.value

    assert off_leg(20, 25, CLIMB) == 0
    assert off_leg(25, 40, CLIMB) == 15  # level from 50 s, then past WP2
    assert off_leg(20, 25, WPS) == 25  # a level leg
    assert off_leg(20, 25, []) == 25  # no mission


def test_fault_grade_battery_sag() -> None:
    from dataclasses import replace

    f = [FaultSpec("bat-sag", 10.0, 90.0, (9.6, 60.0))]
    rows = [replace(frow(t), bat_state=0 if t < 40 else 1 if t < 60 else 2) for t in range(100)]
    checks, _ = fault_grade(rows, f)
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]
    never = [replace(r, bat_state=0) for r in rows]
    failed = [c.name for c in fault_grade(never, f)[0] if not c.passed]
    assert len(failed) == 2 and "WARNING" in failed[0]
    reacted = [replace(r, modes=frozenset({"NAV RTH"})) if r.t_s > 70 else r for r in rows]
    failed = [c.name for c in fault_grade(reacted, f)[0] if not c.passed]
    assert failed == ["bat-sag@10+90:9.6,60: rows disarmed or with another nav mode"]


def test_fault_grade_battery_sag_fails_without_a_simulated_battery() -> None:
    """No ``feature VBAT``: NOT_PRESENT (3) must not count as WARNING or CRITICAL."""
    from dataclasses import replace

    from bridge.fc_status import BATTERY_STATES

    f = [FaultSpec("bat-sag", 10.0, 90.0, (9.6, 60.0))]
    absent = BATTERY_STATES.index("NOT_PRESENT")
    rows = [replace(frow(t), bat_state=absent) for t in range(110)]
    failed = [c.name.split(": ")[1] for c in fault_grade(rows, f)[0] if not c.passed]
    assert failed == ["battery state before the sag", "battery WARNING reported (s after start)",
                      "battery CRITICAL reported (s after start)"]  # fmt: skip


def test_fault_grade_imu_attitude_error() -> None:
    from dataclasses import replace

    f = [FaultSpec("gyro-drift", 10.0, 60.0, (1.0, 0.0, 0.0))]
    good = [replace(frow(t), fc_roll_deg=5.0 + 0.05 * t, fc_pitch_deg=0.5) for t in range(80)]
    checks, _ = fault_grade(good, f)
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]
    bad = [replace(r, fc_roll_deg=r.roll_deg + (r.t_s - 10) * 0.2) for r in good]
    checks, _ = fault_grade(bad, f)
    assert [c.name for c in checks if not c.passed] == [
        "gyro-drift@10+60:1,0,0: max FC attitude error (deg)"]  # fmt: skip


def test_fault_grade_gps_drift_records_how_far_it_led() -> None:
    f = [FaultSpec("gps-drift", 5.0, 20.0, (2.0, 90.0))]
    checks, facts = fault_grade([frow(t) for t in range(60)], f)
    assert all(c.passed for c in checks)
    assert facts["gps-drift@5+20:2,90: drift at the end (m)"] == 40.0


def _drain_rows(rejects_at: float) -> list[FRow]:
    """A loiter with the pitot drained from 40 to 50 s, zero to 80 s; INAV on its own
    estimate from ``rejects_at``."""
    from dataclasses import replace

    rows = []
    for i in range(1100):
        t = i / 10
        pitot = 31.0 if t < 40 or t >= 80 else 31.0 * max(0.0, 1 - (t - 40) / 10)
        inav = 31.0 if rejects_at <= t < 80 else pitot
        rows.append(replace(frow(t, modes=("NAV POSHOLD",)), roll_deg=35.0,
                            sent_airspeed_ms=pitot, fc_airspeed_ms=inav))  # fmt: skip
    return rows


def test_fault_grade_pitot_drain_in_the_loiter() -> None:
    from dataclasses import replace

    f = [FaultSpec("pitot-drain", 40.0, 40.0, (10.0,))]

    def failed(rows: list[FRow], hardware: str) -> list[str]:
        checks, _ = fault_grade(rows, f, pitot_hardware=hardware)
        return [c.name.split(": ")[1] for c in checks if not c.passed]

    estimate = "INAV on its own estimate to stay (s)"
    assert failed(_drain_rows(48.0), "MSP") == []
    assert failed(_drain_rows(math.inf), "MSP") == [estimate]
    assert failed(_drain_rows(55.0), "MSP") == [estimate]  # too late
    assert failed(_drain_rows(math.inf), "VIRTUAL") == []  # no check there to require
    unpolled = [replace(r, fc_airspeed_ms=math.nan) for r in _drain_rows(48.0)]
    assert failed(unpolled, "MSP") == [estimate]
    level = [replace(r, roll_deg=2.0) for r in _drain_rows(48.0)]
    assert failed(level, "MSP") == ["bank in the loiter at the start (deg)"]
    upset = [replace(r, roll_deg=70.0, elevation_m=850.0) if 60 < r.t_s < 61 else r
             for r in _drain_rows(48.0)]  # fmt: skip
    assert failed(upset, "MSP") == ["max bank (deg)", "altitude change (m)"]
    left = [replace(r, modes=frozenset({"NAV RTH"})) if r.t_s > 70 else r
            for r in _drain_rows(48.0)]  # fmt: skip
    assert failed(left, "MSP") == ["rows disarmed or with another nav mode"]


def test_the_pilot_touches_the_roll_stick_only_when_asked() -> None:
    """INAV issue 12410: the sticks move while INAV gives up a mission without GPS."""
    prog = MissionFlight(MissionConfig(stick=parse_stick("45+10:1650")), NORTH_WP)
    wp = {NavMode.WP.value}
    rolls = []
    for t in (0.0, 44.9, 45.0, 54.9, 55.0):
        cmd = prog.step(obs(t, wp, 1), t)
        assert cmd is not None and cmd.nav is NavMode.WP
        rolls.append(cmd.roll)
    assert rolls == [1500.0, 1500.0, 1650.0, 1650.0, 1500.0]


@pytest.mark.parametrize("text", ["45:1650", "45+0:1650", "45+10:2500", "45+10"])
def test_a_bad_stick_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        parse_stick(text)


def _baro_rows(stuck: bool = True, off_by: float = 0.0) -> list[FRow]:
    """Level, a climb from 10 s, and a landing; INAV's height is 800 m under truth."""
    from dataclasses import replace

    rows = []
    for t in range(0, 120):
        true = 880.0 + 2.0 * min(max(t - 10, 0), 40)
        baro = 100.0 if stuck and t >= 20 else true - 780.0
        wrong = off_by if 30 <= t < 35 else 0.0
        rows.append(replace(frow(t, elev=true), landing=t >= 90, fc_baro_alt_m=baro,
                            fc_alt_m=true - 800.0 + wrong + 0.01 * (t % 2)))  # fmt: skip
    return rows


def test_fault_grade_baro_freeze_judges_inavs_height() -> None:
    from dataclasses import replace

    f = [FaultSpec("baro-freeze", 20.0, math.inf)]

    def failed(rows: list[FRow]) -> list[str]:
        return [c.name.split(": ")[1] for c in fault_grade(rows, f)[0] if not c.passed]

    height = "INAV's height off the true one (m)"
    still = "change of INAV's barometer height (m)"
    assert failed(_baro_rows()) == []
    assert failed(_baro_rows(off_by=-9.0)) == []
    assert failed(_baro_rows(off_by=-11.0)) == [height]
    assert failed(_baro_rows(stuck=False)) == [still]  # the fault never reached INAV
    level = [replace(r, elevation_m=880.0, fc_alt_m=80.0 + 0.01 * (r.t_s % 2))
             for r in _baro_rows()]  # fmt: skip
    assert failed(level) == ["change of true height (m)"]  # nothing was tested
    # The landing counts too, until the FC is disarmed.
    late = [replace(r, fc_alt_m=r.fc_alt_m + 20.0) if r.t_s >= 100 else r for r in _baro_rows()]
    assert failed(late) == [height]
    assert failed([replace(r, armed=r.t_s < 100) for r in late]) == []
    # Never polled: fails, it does not pass by default.
    assert height in failed([replace(r, fc_alt_m=math.nan) for r in _baro_rows()])
    # A stale reply is not compared with truth that has moved on.
    held = {r.t_s: r.fc_alt_m for r in _baro_rows()}
    slow = [replace(r, fc_alt_m=held[r.t_s - r.t_s % 8]) for r in _baro_rows()]
    assert failed(slow) == []


def test_only_an_endless_gps_loss_changes_how_the_flight_ends() -> None:
    from harness.takeoff import mission_config

    assert mission_config("aligned", [FaultSpec("gps-loss", 40.0, math.inf)]).fault_endless
    baro = mission_config("aligned", [FaultSpec("baro-freeze", 20.0, math.inf)])
    assert not baro.fault_endless and math.isfinite(baro.earliest_rth_end_s)
