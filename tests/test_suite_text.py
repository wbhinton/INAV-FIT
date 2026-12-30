"""The suite summary says what was flown and whether the aircraft stayed safe (STK-006)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bridge.faults import KINDS
from harness.suite import EVERY_RUN, RunResult, Suite, load_suite, write_reports
from harness.suite_text import _SENSOR, ABOUT, FlightSafety, flight_detail, flight_safety

SUITES = sorted(Path("suites").glob("*.toml"))
MAX_WORDS = 600  # docs/requirements.md, "Where the numbers come from"


def test_every_required_test_case_is_described() -> None:
    text = Path("docs/requirements.md").read_text(encoding="utf-8")
    assert set(re.findall(r"^\| (TC-\d+) \|", text, re.MULTILINE)) == set(ABOUT)


def test_every_sensor_fault_has_words() -> None:
    assert set(_SENSOR) == set(KINDS)


@pytest.mark.parametrize("path", SUITES, ids=lambda p: p.stem)
def test_every_suite_can_be_described(path: Path) -> None:
    """Entries of the same test must read differently, or the reader cannot tell them apart."""
    entries = load_suite(path).entries
    texts = [(e.test, flight_detail(e.args)) for e in entries]
    assert all(test in ABOUT for test, _ in texts)
    assert len(set(texts)) == len(texts)


@pytest.mark.parametrize(
    ("args", "text"),
    [
        ("--wind 0 --test-seconds 30", ""),
        ("--program outage --outage-ms 300", "300 ms outage"),
        (
            "--program outage --outage-ms 600 --outage-count 10 --outage-gap-ms 400",
            "10 outages of 600 ms, 400 ms apart",
        ),
        ("--fault gps-loss@40+end --wind 5,310",
         "no GPS fix from 40 s to the end, wind 5 m/s from 310"),
        ("--fault gps-jump@40+5:32,-38", "GPS moved 32 m north, -38 m east for 5 s"),
        ("--actuator-fault jam@20+30:0,5", "surface 0 jammed at 5 deg for 30 s"),
        ("--wind 0 --wind 5,40", "wind 5 m/s from 40"),
    ],
)  # fmt: skip
def test_flight_detail(args: str, text: str) -> None:
    assert flight_detail(args.split()) == text


@pytest.mark.parametrize(
    ("fault", "text"),
    [
        ("DROP 300 42", "30 % of packets lost for 20 s"),
        ("BURST 20 200 46", "loss in bursts of 5 packets on average for 20 s"),
        ("CORRUPT 1000 49", "100 % of frames damaged for 20 s"),
        ("set:3:2159", "channel 3 stuck at 2159 us for 20 s"),
        ("swap:1:2", "channels 1 and 2 swapped for 20 s"),
    ],
)
def test_link_faults_in_words(fault: str, text: str) -> None:
    args = ["--program", "outage", "--outage-ms", "20000", "--link-fault", fault]
    assert flight_detail(args) == text


def _frames(run: Path, rows: list[tuple[str, int, float, float]]) -> Path:
    lines = ["phase,nav_state,agl_m,roll_deg", *(",".join(map(str, r)) for r in rows)]
    (run / "frames.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return run


def test_safety_counts_the_test_only_and_stops_at_the_landing(tmp_path: Path) -> None:
    run = _frames(tmp_path, [
        ("climb", 0, 0.2, 60.0),  # takeoff: not judged here
        ("test", 0, 61.0, -10.0),
        ("test", 2, 44.4, -35.6),
        ("test", 9, 0.1, 50.0),  # INAV's landing
        ("end", 0, 0.1, 0.0),
    ])  # fmt: skip
    safety = flight_safety(run)
    assert safety == FlightSafety(44.4, 35.6)
    assert not safety.hit_ground


def test_a_crash_in_the_test_is_ground_contact(tmp_path: Path) -> None:
    safety = flight_safety(_frames(tmp_path, [("test", 14, 30.0, 5.0), ("test", 14, 0.3, 80.0)]))
    assert safety is not None and safety.hit_ground


def test_a_run_that_never_reached_the_test_has_no_safety(tmp_path: Path) -> None:
    assert flight_safety(tmp_path) is None
    assert flight_safety(_frames(tmp_path, [("ground", 0, 0.1, 0.0)])) is None


def _summary(out: Path, suite: Suite, results: list[RunResult]) -> str:
    write_reports(out, suite, results, "", {"started": "2026-12-29T10:00:00"})
    return (out / "summary.md").read_text(encoding="utf-8")


def _results(suite: Suite, safety: FlightSafety) -> list[RunResult]:
    return [
        RunResult(e.test, i, "PASS", 0, 170.0, "runs/takeoff-20261221-170957",
                  detail=flight_detail(e.args), safety=safety)
        for e in suite.entries
        for i in range(1, e.repeat + 1)
    ]  # fmt: skip


@pytest.mark.parametrize("path", SUITES, ids=lambda p: p.stem)
def test_the_part_to_read_fits_five_minutes(path: Path, tmp_path: Path) -> None:
    """Also with every third run failed: the longer suites are where it gets tight."""
    suite = load_suite(path)
    results = _results(suite, FlightSafety(44.0, 35.6))
    for r in results[::3]:
        r.outcome = "FAIL"
        r.failed_checks = ["fault: max bank, cut to hold or landing pattern (deg) 46.2 (<= 45)"]
    top, _, table = _summary(tmp_path, suite, results).partition(EVERY_RUN)
    assert table.count("takeoff-20261221-170957") == len(results)  # nothing left out below
    words = [w for w in re.split(r"[\s|]+", top) if re.search(r"\w", w)]
    assert len(words) <= MAX_WORDS


def test_the_summary_answers_the_three_questions(tmp_path: Path) -> None:
    suite = load_suite(Path("suites/first-green.toml"))
    results = _results(suite, FlightSafety(44.0, 35.6))
    results[1].outcome, results[1].failed_checks = "FAIL", ["fault: pitot reported 1.4 (<= 1.0)"]
    results[1].safety = FlightSafety(0.2, 71.0)
    md = _summary(tmp_path, suite, results)
    assert "**2 of 3 runs passed.**" in md  # what failed
    assert "pitot reported 1.4" in md
    assert "Radio link cut in cruise" in md  # what was flown
    assert "Run 2, TC-302: FAIL" in md.partition(EVERY_RUN)[0]
    assert "hit the ground in run 2" in md and "71 deg (run 2)" in md  # did it stay safe


def test_no_flight_is_not_reported_as_safe(tmp_path: Path) -> None:
    suite = load_suite(Path("suites/first-green.toml"))
    md = _summary(tmp_path, suite, [RunResult("TC-000", 1)])
    assert "No run reached the test" in md and "No ground contact" not in md
