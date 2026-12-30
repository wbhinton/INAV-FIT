"""The options and checks behind the suites for open INAV issues (docs/inav-issues.md, D-064)."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import ClassVar

import pytest

from bridge import serial_link
from bridge.serial_link import reboot_fc
from harness.landing_grade import grade_landed
from harness.link_loss import SOARING_BOX, LinkLoss, LinkLossConfig
from harness.mission import ACTIONS, load_mission
from harness.mission_grade import Row, Wp, grade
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
    sent: ClassVar[list[int]] = []

    def __enter__(self) -> _Link:
        return self

    def __exit__(self, *_: object) -> None: ...

    def request(self, cmd: int) -> None:
        self.sent.append(cmd)


def _reboot(monkeypatch: pytest.MonkeyPatch, there: list[bool]) -> float:
    now = [0.0]
    monkeypatch.setattr(serial_link, "open_serial_link", lambda _port: _Link())

    def ports() -> list[str]:
        return ["COM11"] if (there.pop(0) if len(there) > 1 else there[0]) else []

    return reboot_fc("COM11", ports, 5.0, lambda: now[0], lambda s: now.__setitem__(0, now[0] + s))


def test_reboot_waits_for_the_port_to_go_and_come_back(monkeypatch: pytest.MonkeyPatch) -> None:
    away = _reboot(monkeypatch, [True, True, False, False, False, True])
    assert away == pytest.approx(0.04)
    assert _Link.sent[-1] == 68


@pytest.mark.parametrize("there", [[True], [False]])
def test_reboot_gives_up(monkeypatch: pytest.MonkeyPatch, there: list[bool]) -> None:
    with pytest.raises(RuntimeError):
        _reboot(monkeypatch, there)
