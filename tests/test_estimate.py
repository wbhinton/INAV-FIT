"""Offline tests of flying home without GPS (TC-205, TC-206, D-044): the wind check at
T0, faults that last into the landing, the hands-off landing and the grader."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from bridge.controls import ControlRatios
from bridge.faults import FaultInjector, FaultSpec, parse_fault
from bridge.msp_simulator import SimulatorReply
from bridge.xplane_truth import TruthSample
from harness import takeoff
from harness.estimate_grade import grade
from harness.fault_grade import Row
from harness.landing_grade import GE99
from harness.mission import destination
from harness.mission_flight import MissionConfig, MissionFlight
from harness.rc_map import MID, NavMode, RcCommand
from harness.runway import (
    HOVER_ABOVE_HOME,
    LAND_IN_PROGRESS,
    LAND_SETTLE,
    Observation,
    Phase,
    RunwayConfig,
    RunwaySequence,
    Verdict,
)
from harness.rx_link import RxLink
from harness.takeoff import RunwayPilot, build_parser, main, mission_config, parse_wind
from tests.test_xplane_reset import REST

RTH_ENROUTE, EMERGENCY = 2, 14


def obs(t: float, agl: float = 200.0, state: int = 5, armed: bool = True,
        modes: tuple[NavMode, ...] = (NavMode.WP,)) -> Observation:  # fmt: skip
    return Observation(
        t_s=t, lat_deg=GE99.aim[0], lon_deg=GE99.aim[1], agl_m=agl, tas_ms=32.0,
        groundspeed_ms=32.0, heading_deg=40.0, roll_deg=0.0, pitch_deg=0.0, armed=armed,
        yoke_roll=0.0, yoke_pitch=0.0, yoke_yaw=0.0, arming_flags=0,
        active_modes=frozenset({1} | {m.value for m in modes}), hitl=True, vs_ms=-1.5,
        nav_state=state,
    )  # fmt: skip


# --- wind at T0 ---


def establish(wind: tuple[float, float], want: tuple[float, float] | None) -> RunwaySequence:
    """A loiter in ``wind`` (speed, from) up to T0, for a test that needs ``want``."""
    seq = RunwaySequence(RunwayConfig(wind=want, handover_agl_m=200.0), phase=Phase.ESTABLISH)
    seq._phase_start, seq._test_agl = 0.0, 200.0
    toward = math.radians(wind[1] + 180.0)
    for i in range(120):
        h = math.radians(i * 1.2)  # turning, as the loiter does
        seq.step(replace(
            obs(i * 0.1, modes=(NavMode.POSHOLD,)), heading_deg=math.degrees(h),
            vel_east_ms=32.0 * math.sin(h) + wind[0] * math.sin(toward),
            vel_north_ms=32.0 * math.cos(h) + wind[0] * math.cos(toward),
        ))  # fmt: skip
        if seq.phase is not Phase.ESTABLISH:
            break
    return seq


def test_wind_is_measured_and_recorded_when_no_wind_is_asked_for() -> None:
    seq = establish((2.6, 185.0), None)
    assert seq.phase is Phase.TEST
    assert seq.metrics["wind_ms"] == pytest.approx(2.6, abs=0.01)
    assert seq.metrics["wind_from_deg"] == pytest.approx(185.0, abs=0.1)


@pytest.mark.parametrize(
    ("wind", "want", "ok"),
    [
        ((5.0, 310.0), (5.0, 310.0), True),
        ((3.5, 335.0), (5.0, 310.0), True),
        ((5.0, 350.0), (5.0, 10.0), True),  # across north
        ((0.1, 310.0), (5.0, 310.0), False),  # a calm run must not pass as a crosswind run
        ((5.0, 40.0), (5.0, 310.0), False),  # a headwind is not a crosswind
        ((8.0, 310.0), (5.0, 310.0), False),
        ((0.3, 90.0), (0.0, 0.0), True),
        ((2.1, 196.0), (0.0, 0.0), False),
    ],
)
def test_a_test_with_the_wrong_wind_is_invalid_at_t0(
    wind: tuple[float, float], want: tuple[float, float], ok: bool
) -> None:
    seq = establish(wind, want)
    if ok:
        assert seq.phase is Phase.TEST and seq.verdict is Verdict.RUNNING
    else:
        assert seq.verdict is Verdict.INVALID and "test needs" in seq.reason
        assert seq.phase is Phase.END  # which disarms


def test_the_wind_check_reads_x_planes_velocity_axes() -> None:
    """X-Plane sends velocity east, up and SOUTH."""
    sample = replace(REST, rpos=replace(REST.rpos, vel_east_ms=3.0, vel_south_ms=4.0))
    reply = cast(SimulatorReply, SimpleNamespace(armed=True))
    seen = takeoff.observation(0.0, sample, reply, ControlRatios(0.0, 0.0, 0.0, 0.0), None)
    assert (seen.vel_north_ms, seen.vel_east_ms) == (-4.0, 3.0)


def test_parse_wind() -> None:
    assert parse_wind("5,310") == (5.0, 310.0) and parse_wind("0") == (0.0, 0.0)
    for bad in ("5", "-1,90", "50,90", "x"):
        with pytest.raises(ValueError):
            parse_wind(bad)


# --- how long a fault and its test last ---


def test_a_fault_can_last_to_the_end() -> None:
    f = parse_fault("gps-loss@40+end")
    assert f.endless and f.name == "gps-loss@40+end" and parse_fault(f.name) == f
    assert not f.active(39.9) and f.active(40.0) and f.active(1e6)
    assert not parse_fault("gps-loss@40+30").endless


def test_an_endless_fault_needs_a_mission_that_lands(capsys: pytest.CaptureFixture[str]) -> None:
    ports = ["--port", "X", "--rx-port", "Y", "--fault", "gps-loss@40+end"]
    mission = ["--program", "mission", "--mission", "missions/tc001-ge99-box.mission"]
    for args in (ports + mission, [*ports, "--end", "land"]):
        with pytest.raises(SystemExit):
            main(args)
        assert "lasts to the end" in capsys.readouterr().err


def test_the_test_runs_on_after_gps_returns() -> None:
    """TC-205: home before GPS is back at 170 s; there must be flight after it to judge."""
    flight = MissionFlight(mission_config("now", [parse_fault("gps-loss@85+85")]))
    assert flight.step(obs(0.0), 0.0) is not None
    for t in (155.0, 170.0, 170.0 + takeoff.AFTER_FAULT_S - 0.1):
        assert flight.step(obs(t, state=LAND_SETTLE), t) is not None
    assert flight.step(obs(175.0, state=LAND_SETTLE), 175.0) is None
    assert flight.land_command is None  # the landing step selects NAV RTH, as before
    assert mission_config("aligned", []) == MissionConfig(start="aligned")


# --- landing without GPS ---


def endless_flight() -> RunwaySequence:
    program = MissionFlight(mission_config("now", [parse_fault("gps-loss@40+end")]))
    seq = RunwaySequence(RunwayConfig(end_action="land"), program=program, phase=Phase.TEST)
    seq._phase_start = seq.t0_s = 0.0
    seq.step(obs(0.0))
    return seq


def hands_off(cmd: RcCommand) -> bool:
    return cmd.nav is NavMode.WP and cmd.arm and (cmd.roll, cmd.pitch, cmd.yaw) == (MID,) * 3


@pytest.mark.parametrize("state", [LAND_IN_PROGRESS, EMERGENCY])
def test_inav_lands_by_itself_and_no_switch_helps_it(state: int) -> None:
    seq = endless_flight()
    for t in range(66, 96):  # the 30 s hold does not end the test
        assert hands_off(seq.step(obs(float(t), state=LAND_SETTLE, modes=(NavMode.RTH,))))
    assert seq.phase is Phase.TEST
    for t in range(96, 196):  # neither landing is mode NAV RTH for long
        assert hands_off(seq.step(obs(float(t), agl=2.0 * (196 - t), state=state, modes=())))
    assert hands_off(seq.step(obs(196.0, agl=0.2, state=state, modes=())))
    assert seq.phase is Phase.LAND and seq.verdict is Verdict.RUNNING
    seq.step(replace(obs(200.0, agl=0.0, state=state, armed=False), groundspeed_ms=0.0))
    assert seq.verdict is Verdict.COMPLETE and seq.done
    assert seq.metrics["touchdown_vs_ms"] == -1.5 and seq.metrics["disarmed_by_fc"] == 1.0


def test_ground_contact_is_still_invalid_when_the_fault_ends() -> None:
    program = MissionFlight(mission_config("now", [parse_fault("gps-loss@40+30")]))
    seq = RunwaySequence(RunwayConfig(end_action="land"), program=program, phase=Phase.TEST)
    seq._phase_start = 0.0
    seq.step(obs(50.0, agl=0.2))
    assert seq.verdict is Verdict.INVALID and "ground contact" in seq.reason


class QuietRx:
    def poll(self) -> list[object]:
        return []

    def hold(self, channels: list[int]) -> None:
        pass

    def command(self, text: str) -> str:
        return ""


def test_sensor_faults_run_on_into_the_landing(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    seq = endless_flight()
    pilot = RunwayPilot(seq, cast(RxLink, QuietRx()), log=False,
                        faults=FaultInjector((parse_fault("gps-loss@40+end"),)))  # fmt: skip
    monkeypatch.setattr(pilot, "_now_s", lambda: now[0])
    state = [5]
    monkeypatch.setattr(takeoff, "observation", lambda t, *_: obs(t, state=state[0]))

    def tick(t: float) -> tuple[str, str]:
        now[0] = t
        row = pilot.on_tick(cast(TruthSample, None), cast(SimulatorReply, None),
                            cast(ControlRatios, None), None, None)  # fmt: skip
        return str(row["phase"]), str(row["faults"])

    assert tick(39.0) == ("test", "")
    assert tick(41.0) == ("test", "gps-loss")
    state[0] = LAND_IN_PROGRESS
    assert tick(96.0) == ("land", "gps-loss")
    assert tick(150.0) == ("land", "gps-loss")
    assert seq.since_t0(150.0) is None and seq.since_t0(150.0, landing=True) == 150.0
    seq.abort(151.0, "operator")
    assert tick(151.0)[1] == ""


# --- the grader ---

LOSS = FaultSpec("gps-loss", 85.0, 85.0)
ENDLESS = FaultSpec("gps-loss", 85.0, math.inf)
TOUCHDOWN = {
    "touchdown_lat": GE99.aim[0], "touchdown_lon": GE99.aim[1], "touchdown_heading_deg": 40.0,
    "touchdown_vs_ms": -1.8, "disarmed_by_fc": 1.0, "wind_ms": 5.0, "wind_from_deg": 310.0,
    "stop_lat": GE99.aim[0], "stop_lon": GE99.aim[1],
}  # fmt: skip


def row(t: float, state: int, away_m: float, faulted: bool, agl: float = 200.0,
        roll: float = 30.0, landing: bool = False) -> Row:  # fmt: skip
    lat, lon = destination(*GE99.aim, 40.0, away_m)
    modes = frozenset({"NAV RTH"} if state in (RTH_ENROUTE, LAND_SETTLE) else {"NAV WP"})
    return Row(t, 32.0, roll, agl, 819.0 + agl, lat, lon, 20.0, 20.0, modes, state, 3, 1,
               landing=landing, faults=frozenset({"gps-loss"} if faulted else ()))  # fmt: skip


def flight(loss: FaultSpec, hold_at: float = 155.0, away_m: float = 180.0) -> list[Row]:
    """Lost at 85 s, RTH at 92 s, hold until 185 s, on the ground at 300 s."""
    rows = []
    for t in range(80, 305):
        on = loss.active(t)
        if t < 92:
            rows.append(row(t, 5, 1400.0, on))
        elif t < hold_at:
            rows.append(row(t, RTH_ENROUTE, 1600.0, on))
        elif t < 185:
            rows.append(row(t, LAND_SETTLE, away_m, on, landing=t > 175))
        else:  # the pattern banks more, descends and goes far from the safehome
            agl = max(0.0, 200.0 * (300 - t) / 115)
            rows.append(row(t, LAND_IN_PROGRESS, 900.0, on, agl, roll=55.0, landing=True))
    return rows


def failed(rows: list[Row], loss: FaultSpec, metrics: dict[str, float] = TOUCHDOWN) -> list[str]:
    return [c.name for c in grade(rows, loss, metrics)[0] if not c.passed]


FAR = "max true distance from the safehome in the hold (m)"
PAST = "touchdown past the 05 threshold (m)"
NO_HOLD = "hold above home reached without GPS (s after the loss)"


def test_home_on_the_estimate_passes_and_the_landing_pattern_is_not_judged() -> None:
    assert failed(flight(LOSS), LOSS, {}) == []  # GPS came back: the landing is not graded
    assert failed(flight(ENDLESS), ENDLESS) == []
    facts = grade(flight(ENDLESS), ENDLESS, TOUCHDOWN)[1]
    assert facts["wind_ms"] == 5.0
    assert facts["true distance when the hold starts (m)"] == pytest.approx(180.0, abs=1.0)
    assert facts["flown without GPS (s)"] == 215.0


def test_a_drifted_estimate_fails_although_inav_thinks_it_is_home() -> None:
    assert failed(flight(LOSS, away_m=450.0), LOSS, {}) == [FAR]
    # 450 m off once GPS is back is INAV on its way, not the estimate's error.
    late = [replace(r, lat=GE99.aim[0] + 0.01) if 170 < r.t_s < 185 else r for r in flight(LOSS)]
    assert failed(late, LOSS, {}) == []


def test_getting_home_only_after_gps_returned_fails() -> None:
    assert failed(flight(LOSS, hold_at=172.0), LOSS, {}) == [NO_HOLD, FAR]


def test_a_loss_that_never_reached_the_fc_fails() -> None:
    gaps = [replace(r, faults=frozenset()) if r.landing else r for r in flight(ENDLESS)]
    assert failed(gaps, ENDLESS) == ["frames of the loss sent without the fault"]


def test_height_bank_and_floor_are_judged_up_to_the_landing_pattern() -> None:
    def at_130(**kw: float) -> list[Row]:
        return [replace(r, **kw) if r.t_s == 130 else r  # type: ignore[arg-type]
                for r in flight(LOSS)]  # fmt: skip

    assert failed(at_130(elevation_m=990.0), LOSS, {}) == ["altitude change without GPS (m)"]
    assert failed(at_130(roll_deg=-50.0), LOSS, {}) == ["max bank, loss to the hold (deg)"]
    assert failed(at_130(agl_m=20.0), LOSS, {}) == ["min AGL before the landing pattern (m)"]


def test_bank_in_the_hold_is_recorded_not_judged() -> None:
    """INAV banks past 45 deg in this loiter with GPS too (TC-101, D-042)."""
    rows = [replace(r, roll_deg=46.0) if r.nav_state == LAND_SETTLE else r for r in flight(LOSS)]
    checks, facts = grade(rows, LOSS, {})
    assert all(c.passed for c in checks) and facts["max bank in the hold (deg)"] == 46.0


def test_an_emergency_landing_fails_an_endless_loss() -> None:
    """INAV without gps-fix-estimation: motor off 14 s into the loss, gliding away."""
    rows = [row(t, 5, 1400.0, t >= 85) for t in range(80, 99)]
    rows += [replace(row(t, EMERGENCY, 1400.0 + 25 * (t - 99), True, max(0.0, 200 - 5.5 * (t - 99)),
                         landing=t > 135), modes=frozenset()) for t in range(99, 140)]  # fmt: skip
    names = failed(rows, ENDLESS, {})
    assert "NAV RTH after the loss (s)" in names and NO_HOLD in names
    assert "altitude change without GPS (m)" in names
    assert names[-3:] == [PAST, "sink at touchdown (m/s)", "disarmed by INAV"]


def test_the_touchdown_is_judged_when_gps_never_returns() -> None:
    def at(bearing: float, dist_m: float, sink: float = 1.8) -> list[str]:
        lat, lon = destination(*GE99.aim, bearing, dist_m)
        spot = {"touchdown_lat": lat, "touchdown_lon": lon, "touchdown_vs_ms": -sink}
        return failed(flight(ENDLESS), ENDLESS, {**TOUCHDOWN, **spot})

    runway = GE99.bearing_deg
    assert at(runway, 310.0) == []  # long, but on the runway
    assert at(runway, 1600.0) == [PAST]
    assert at(runway - 90.0, 400.0, 4.0) == ["sink at touchdown (m/s)"]
    assert failed(flight(ENDLESS), ENDLESS, {**TOUCHDOWN, "disarmed_by_fc": 0.0}) == [
        "disarmed by INAV"
    ]
    rolling = {k: v for k, v in TOUCHDOWN.items() if k != "stop_lat"}
    assert failed(flight(ENDLESS), ENDLESS, rolling) == ["stopped before the disarm"]


def test_the_distance_beside_the_centreline_is_recorded_not_judged() -> None:
    lat, lon = destination(*GE99.aim, GE99.bearing_deg - 90.0, 84.0)
    metrics = {**TOUCHDOWN, "touchdown_lat": lat, "touchdown_lon": lon}
    checks, facts = grade(flight(ENDLESS), ENDLESS, metrics)
    assert all(c.passed for c in checks)
    assert facts["touchdown right of the centreline (m)"] == pytest.approx(-84.0, abs=0.5)


def test_a_run_that_ended_early_fails() -> None:
    short = [r for r in flight(LOSS) if r.t_s < 120]
    assert failed(short, LOSS, {}) == ["run reached the end of the loss (s)"]


def test_an_endless_fault_survives_the_run_summary(tmp_path: Path) -> None:
    from harness.fault_grade import load_run

    spec = {"kind": "gps-loss", "start_s": 40.0, "duration_s": math.inf, "args": []}
    (tmp_path / "summary.json").write_text(json.dumps({"faults": [spec]}))
    (tmp_path / "frames.csv").write_text("phase\n")
    assert load_run(tmp_path)[1] == [parse_fault("gps-loss@40+end")]


@pytest.mark.parametrize("name", ["gps-loss-wind", "gps-loss-calm", "gps-loss-calm-refly"])
def test_the_gps_loss_suites_say_which_wind_they_need(name: str) -> None:
    from harness.suite import load_suite

    want = (5.0, 310.0) if name == "gps-loss-wind" else (0.0, 0.0)
    for entry in load_suite(Path(f"suites/{name}.toml")).entries:
        args = build_parser().parse_args(["--port", "X", "--rx-port", "Y", *entry.args])
        assert args.wind == want and entry.graders == ("estimate",)


def test_the_headwind_suite_warms_inav_up_before_it_takes_gps_away() -> None:
    from harness.suite import load_suite

    entries = load_suite(Path("suites/gps-loss-headwind.toml")).entries
    parsed = [build_parser().parse_args(["--port", "X", "--rx-port", "Y", *e.args])
              for e in entries]  # fmt: skip
    assert all(a.wind == (5.0, 40.0) and a.wind_to_ground for a in parsed)
    assert not parsed[0].fault and [f.kind for f in parsed[1].fault] == ["gps-loss"]


def test_hover_above_home_counts_as_the_hold() -> None:
    rows = [replace(r, nav_state=HOVER_ABOVE_HOME) if r.nav_state == LAND_SETTLE else r
            for r in flight(LOSS)]  # fmt: skip
    assert failed(rows, LOSS, {}) == []
