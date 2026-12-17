"""Offline tests of the landing grader (SYS-GRD-005, TC-003)."""

from __future__ import annotations

import math

import pytest

from harness.landing_grade import GE99, Sample, along_across, estimate_wind, grade
from harness.runway import distance_m

M_PER_DEG_LAT = 111_195.0


def point(along: float, across: float) -> tuple[float, float]:
    """A position ``along`` m past the 05 threshold and ``across`` m right of the centreline."""
    lat0, lon0 = GE99.threshold_a
    b = math.radians(GE99.bearing_deg)
    north = along * math.cos(b) - across * math.sin(b)
    east = along * math.sin(b) + across * math.cos(b)
    return lat0 + north / M_PER_DEG_LAT, lon0 + east / (
        M_PER_DEG_LAT * math.cos(math.radians(lat0))
    )


def approach(direction: float, across: float = 0.0, wind=(0.0, 0.0)) -> list[Sample]:
    """A straight final along the runway ending at touchdown, aimed at the aim point."""
    aim_along, _ = along_across(GE99, *GE99.aim)
    sign = 1.0 if direction < 180 else -1.0
    samples = []
    trk = math.radians(direction)
    for i in range(60):  # 30 m/s, one sample a second, the last at touchdown
        dist = (59 - i) * 30.0
        lat, lon = point(aim_along + 50 * sign - sign * dist, across)
        ve, vn = 30 * math.sin(trk) + wind[0], 30 * math.cos(trk) + wind[1]
        samples.append(Sample(float(i), lat, lon, max(0.3, dist * 0.08), 30.0, direction, vn, ve))
    return samples


def metrics_for(samples: list[Sample], **over: float) -> dict[str, float]:
    td = samples[-1]
    stop = point(along_across(GE99, td.lat, td.lon)[0] + 150, 0.0)
    m = dict(
        touchdown_lat=td.lat, touchdown_lon=td.lon, touchdown_vs_ms=-0.8,
        touchdown_roll_deg=2.0, touchdown_heading_deg=td.heading_deg, bounce_max_agl_m=0.3,
        stop_lat=stop[0], stop_lon=stop[1], disarmed_by_fc=1.0, disarm_after_stop_s=0.5,
        touchdown_t_s=td.t_s,
    )  # fmt: skip
    m.update(over)
    return m


def test_runway_geometry() -> None:
    assert GE99.length_m == pytest.approx(1534, abs=1)
    assert GE99.bearing_deg == pytest.approx(39.6, abs=0.1)
    along, across = along_across(GE99, *GE99.aim)
    assert along == pytest.approx(600, abs=1) and abs(across) < 1
    lat, lon = point(300.0, -20.0)
    a, c = along_across(GE99, lat, lon)
    assert (a, c) == (pytest.approx(300, abs=0.5), pytest.approx(-20, abs=0.5))
    assert distance_m(*GE99.threshold_a, lat, lon) == pytest.approx(math.hypot(300, 20), abs=1)


@pytest.mark.parametrize("direction", [39.6, 219.6])
def test_a_good_landing_passes_in_either_direction(direction: float) -> None:
    samples = approach(direction)
    checks, facts = grade(samples, metrics_for(samples))
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]
    assert facts["landing_direction_deg"] == pytest.approx(direction, abs=0.1)
    past = next(c for c in checks if c.name.startswith("touchdown past"))
    assert past.value == pytest.approx(50, abs=2)  # 50 m past the aim, in the landing direction


def test_off_the_centreline_and_a_harness_disarm_fail() -> None:
    samples = approach(219.6, across=-14.0)
    checks, _ = grade(samples, metrics_for(samples, disarmed_by_fc=0.0))
    failed = {c.name for c in checks if not c.passed}
    assert failed == {"touchdown off centreline (m)", "FC disarm after stop (s)"}


def test_a_crossing_final_fails_the_approach_check() -> None:
    samples = approach(219.6)
    # Last 200 m flown 25 deg off the runway line.
    bent = [
        Sample(s.t_s, s.lat, s.lon, s.agl_m, s.tas_ms, 244.6,
               30 * math.cos(math.radians(244.6)), 30 * math.sin(math.radians(244.6)))
        if i > 54 else s
        for i, s in enumerate(samples)
    ]  # fmt: skip
    checks, _ = grade(bent, metrics_for(bent))
    worst = next(c for c in checks if c.name.startswith("final approach"))
    assert not worst.passed and worst.value == pytest.approx(25, abs=0.5)


def test_no_touchdown_fails() -> None:
    checks, _ = grade(approach(39.6), {})
    assert [c.passed for c in checks] == [False]


def test_wind_estimate() -> None:
    # Wind from 185 deg at 2.6 m/s blows toward 5 deg: east +0.23, north +2.59.
    w = (2.6 * math.sin(math.radians(5)), 2.6 * math.cos(math.radians(5)))
    speed, from_deg = estimate_wind(approach(219.6, wind=w))
    assert speed == pytest.approx(2.6, abs=0.05) and from_deg == pytest.approx(185, abs=1)
