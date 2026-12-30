"""Offline tests of the unattended suite runner (SYS-SCN-008)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from harness.suite import Entry, Suite, load_suite, run_suite, wait_for_fc, write_reports


class FakeTakeoff:
    """Stands in for ``python -m harness.takeoff``: writes a log and a run directory."""

    def __init__(self, root: Path, script: Sequence[tuple[int | None, str]]) -> None:
        self.root = root
        self.script = list(script)  # (exit code, verdict) per run
        self.calls: list[list[str]] = []

    def __call__(self, argv: Sequence[str], log: Path, timeout_s: float) -> int | None:
        self.calls.append(list(argv))
        code, verdict = self.script.pop(0)
        run = self.root / f"run{len(self.calls)}"
        if verdict:
            run.mkdir()
            (run / "summary.json").write_text(json.dumps(
                {"verdict": verdict, "reason": "" if verdict == "COMPLETE" else "gate missed",
                 "metrics": {"arm_latency_s": 0.04}}))  # fmt: skip
            log.write_text(f"... flying ...\nLogs: {run}\n", encoding="utf-8")
        else:
            log.write_text("Cannot open the ESP32-S3 on COM3\n", encoding="utf-8")
        return code


def suite(*entries: Entry, max_rig_errors: int = 2) -> Suite:
    return Suite("t", entries, run_timeout_s=60.0, max_rig_errors=max_rig_errors)


def test_runs_every_entry_with_its_args_and_classifies(tmp_path: Path) -> None:
    fake = FakeTakeoff(tmp_path, [(0, "COMPLETE"), (3, "INVALID"), (0, "COMPLETE")])
    s = suite(Entry("TC-002", 2, ("--test-seconds", "30")), Entry("TC-009", 1, ("--x",)))
    results, stopped = run_suite(s, ["--port", "COM11"], tmp_path, launch=fake, echo=lambda _: None)
    assert stopped == ""
    assert [r.outcome for r in results] == ["PASS", "INVALID", "PASS"]
    assert fake.calls[0][-6:-2] == ["--port", "COM11", "--test-seconds", "30"]
    assert "--note" in fake.calls[2] and "TC-009 run 1 of 1" in fake.calls[2][-1]
    assert results[1].reason == "gate missed"


def test_a_failed_grader_is_a_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from harness import suite as suite_mod
    from harness.landing_grade import Check, Grade

    def fake_grade(run: Path) -> Grade:
        return Grade(False, [Check("touchdown off centreline (m)", 6.5, "<= 5.0", False)], {})

    monkeypatch.setitem(suite_mod.GRADERS, "landing", fake_grade)
    fake = FakeTakeoff(tmp_path, [(0, "COMPLETE")])
    results, _ = run_suite(suite(Entry("TC-003", 1, (), ("landing",))), [], tmp_path,
                           launch=fake, echo=lambda _: None)  # fmt: skip
    assert results[0].outcome == "FAIL"
    assert results[0].failed_checks == ["landing: touchdown off centreline (m) 6.5 (<= 5.0)"]


def test_stops_after_rig_errors_in_a_row(tmp_path: Path) -> None:
    fake = FakeTakeoff(tmp_path, [(1, ""), (0, "COMPLETE"), (None, ""), (1, ""), (0, "COMPLETE")])
    results, stopped = run_suite(suite(Entry("TC-002", 5, ())), [], tmp_path,
                                 launch=fake, echo=lambda _: None)  # fmt: skip
    assert [r.outcome for r in results] == ["ERROR", "PASS", "ERROR", "ERROR"]
    assert "2 rig errors in a row" in stopped
    assert "time limit" in results[2].reason


def test_reports(tmp_path: Path) -> None:
    fake = FakeTakeoff(tmp_path, [(0, "COMPLETE"), (3, "INVALID")])
    s = suite(Entry("TC-002", 2, ()))
    results, stopped = run_suite(s, [], tmp_path, launch=fake, echo=lambda _: None)
    write_reports(tmp_path, s, results, stopped, {"harness commit": "abc1234"})
    md = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "| TC-002 | 2 of 2 | 1 | 0 | 1 | 0 |" in md and "abc1234" in md
    csv_text = (tmp_path / "results.csv").read_text(encoding="utf-8")
    assert "arm_latency_s" in csv_text.splitlines()[0]


def test_report_counts_a_test_with_several_entries_once(tmp_path: Path) -> None:
    fake = FakeTakeoff(tmp_path, [(3, "INVALID")] + [(0, "COMPLETE")] * 3)
    s = suite(Entry("TC-103", 2, ("a",)), Entry("TC-103", 2, ("b",)))
    results, stopped = run_suite(s, [], tmp_path, launch=fake, echo=lambda _: None)
    write_reports(tmp_path, s, results, stopped, {})
    md = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert md.count("| TC-103 | ") == 1 and "| TC-103 | 4 of 4 | 3 | 0 | 1 | 0 |" in md


def test_wait_for_fc_outlasts_a_reboot_but_not_a_dead_fc() -> None:
    now = [0.0]

    def sleep(s: float) -> None:
        now[0] += s

    def ask() -> None:
        if now[0] < 5.0:
            raise OSError("port gone")
        if now[0] < 8.0:
            raise RuntimeError("FC did not answer MSP")

    assert wait_for_fc(ask, clock=lambda: now[0], sleep=sleep) and 8.0 <= now[0] < 9.0
    now[0] = 0.0
    assert not wait_for_fc(ask, timeout_s=6.0, clock=lambda: now[0], sleep=sleep)


def test_load_suite(tmp_path: Path) -> None:
    path = tmp_path / "s.toml"
    path.write_text('[suite]\nname = "x"\n[[run]]\ntest = "TC-003"\nrepeat = 2\n'
                    'args = ["--end", "land"]\ngraders = ["landing"]\n')  # fmt: skip
    s = load_suite(path)
    assert s.name == "x" and s.entries == (Entry("TC-003", 2, ("--end", "land"), ("landing",)),)
    path.write_text('[[run]]\ntest = "TC-003"\ngraders = ["nope"]\n')
    with pytest.raises(ValueError, match="nope"):
        load_suite(path)


def test_suite_args_come_before_each_runs_own(tmp_path: Path) -> None:
    path = tmp_path / "s.toml"
    path.write_text('[suite]\nargs = ["--wind", "0"]\n[[run]]\ntest = "TC-107"\n'
                    '[[run]]\ntest = "TC-205"\nargs = ["--wind", "5,310"]\n')  # fmt: skip
    first, second = load_suite(path).entries
    assert first.args == ("--wind", "0")
    assert second.args == ("--wind", "0", "--wind", "5,310")


def test_the_first_hour_suite_loads() -> None:
    s = load_suite(Path("suites/first-hour.toml"))
    assert [(e.test, e.repeat) for e in s.entries] == [("TC-002", 3), ("TC-003", 5), ("TC-101", 5)]


def test_report_graders_are_shown_but_not_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness import suite as suite_mod
    from harness.landing_grade import Check, Grade

    def fails(run: Path) -> Grade:
        return Grade(False, [Check("touchdown off centreline (m)", 6.5, "<= 5.0", False)], {})

    def passes(run: Path) -> Grade:
        return Grade(True, [Check("failsafe after the cut (s)", 0.8, "<= 1.0", True)], {})

    monkeypatch.setitem(suite_mod.GRADERS, "landing", fails)
    monkeypatch.setitem(suite_mod.GRADERS, "link-loss", passes)
    fake = FakeTakeoff(tmp_path, [(0, "COMPLETE")])
    s = suite(Entry("TC-101", 1, (), ("link-loss",), ("landing",)))
    results, stopped = run_suite(s, [], tmp_path, launch=fake, echo=lambda _: None)
    assert results[0].outcome == "PASS" and results[0].failed_checks == []
    assert results[0].noted_checks == ["landing: touchdown off centreline (m) 6.5 (<= 5.0)"]
    write_reports(tmp_path, s, results, stopped, {})
    md = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "(not counted) landing: touchdown" in md


@pytest.mark.parametrize("name", sorted(p.stem for p in Path("suites").glob("*.toml")))
def test_every_suite_file_loads_and_parses_its_takeoff_args(name: str) -> None:
    from harness.rc_faults import check_rate
    from harness.rc_outage import OutageConfig, RcOutage
    from harness.takeoff import build_parser

    s = load_suite(Path(f"suites/{name}.toml"))
    parser = build_parser()
    for entry in s.entries:
        args = parser.parse_args(["--port", "COM11", "--rx-port", "COM3", *entry.args])
        if args.mission is not None:
            assert Path(args.mission).exists()
        fault = RcOutage(OutageConfig(fault=args.link_fault)).channel_fault
        if fault is not None:
            check_rate(fault, args.elrs_rate)  # the bad value must reach the FC
        assert args.wind is not None, "a suite must set its wind (D-050)"


def test_the_actuator_suite_jams_a_real_aileron() -> None:
    """The map also lists surfaces X-Plane reports but the Surfwing does not have:
    jamming one would pass TC-501 without touching the aircraft."""
    from bridge.surfaces import load_surface_map
    from harness.takeoff import build_parser

    surfaces = load_surface_map(Path("configs/xplane/surfwing-surfaces.toml")).surfaces
    for entry in load_suite(Path("suites/actuator.toml")).entries:
        args = build_parser().parse_args(["--port", "COM11", "--rx-port", "COM3", *entry.args])
        for jam in args.actuator_fault:
            assert surfaces[jam.surface].dataref in (
                "sim/flightmodel2/wing/aileron1_deg[0]",
                "sim/flightmodel2/wing/aileron1_deg[1]",
            )


def test_newest_applied_config_by_name(tmp_path: Path) -> None:
    from harness.provenance import last_applied_config

    for stem in ("2026-12-17-board-before-baseline", "2026-12-17-board", "2026-12-17-board-2",
                 "2026-12-17-board-10", "2026-12-16-board-12"):  # fmt: skip
        (tmp_path / f"{stem}.txt").write_text("")
    newest = last_applied_config(tmp_path)
    assert newest is not None and newest.stem == "2026-12-17-board-10"
    assert last_applied_config(tmp_path / "none") is None


def test_compare_diffs_ignores_comments_and_spacing() -> None:
    from harness.provenance import compare_diffs

    applied = "# INAV/SKYSTARSF722HDPRO 10.0.0\r\n\nset  failsafe_delay = 5\nfeature GPS\n"
    on_fc = "# diff all\nset failsafe_delay = 5\nfeature GPS\nset nav_rth_altitude = 6000\n"
    assert compare_diffs(applied, applied.replace("#", "# x")) == []
    assert compare_diffs(applied, on_fc) == ["+ set nav_rth_altitude = 6000"]


def test_compare_diffs_ignores_the_fcs_own_startup_calibration() -> None:
    """These four lines stopped the first rc-outage-sweep (18 Dec 2026)."""
    from harness.provenance import compare_diffs

    applied = "set failsafe_delay = 5\n"
    own = ("set gyro_zero_x = -22\nset gyro_zero_y = 18\nset gyro_zero_z = -11\n"
           "set ins_gravity_cmss =  980.000\n")  # fmt: skip
    assert compare_diffs(applied, applied + own) == []
    assert compare_diffs(applied + own, applied) == []
    # Calibration the owner does by hand still counts, and so does a real change.
    changed = own + "set failsafe_delay = 10\nset acczero_x = 5\n"
    assert compare_diffs(applied, changed) == [
        "- set failsafe_delay = 5", "+ set failsafe_delay = 10", "+ set acczero_x = 5",
    ]  # fmt: skip


def test_compare_diffs_ignores_an_uploaded_mission_but_not_the_rth_approach() -> None:
    """What the FC held after the first TC-001 flight (18 Dec 2026)."""
    from harness.provenance import compare_diffs

    applied = "fwapproach 0 5000 0 0 40 0 0\nfwapproach 8 5000 0 0 40 0 0\n"
    flown = "fwapproach 0 5000 0 0 40 0 0\nwp 0 1 349096070 -834640532 20000 0 0 0 0\n"
    assert compare_diffs(applied, flown) == []
    assert compare_diffs(applied, "") == ["- fwapproach 0 5000 0 0 40 0 0"]


def test_setting_reads_a_diff_all() -> None:
    from harness.provenance import setting

    diff = "# set pitot_hardware = ADC\nset pitot_hardware = MSP\nset pitot_scale =  1.000\n"
    assert setting(diff, "pitot_hardware") == "MSP" and setting(diff, "pitot_scale") == "1.000"
    assert setting(diff, "pitot") is None


def test_an_invalid_run_is_not_graded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SYS-BRG-003: INVALID, not FAIL, although the grader would have failed it."""
    from harness import suite as suite_mod

    def never(run: Path) -> None:
        raise AssertionError("graded an INVALID run")

    monkeypatch.setitem(suite_mod.GRADERS, "landing", never)
    fake = FakeTakeoff(tmp_path, [(3, "INVALID")])
    results, stopped = run_suite(suite(Entry("TC-003", 1, (), ("landing",))), [], tmp_path,
                                 launch=fake, echo=lambda _: None)  # fmt: skip
    assert results[0].outcome == "INVALID" and stopped == ""
