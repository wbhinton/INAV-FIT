"""Offline tests of degraded-link and channel faults (TC-109 to TC-112, D-029)."""

from __future__ import annotations

import pytest

from harness.outage_grade import Envelope, Row, envelope_for, grade
from harness.rc_faults import ChannelFault, check_rate, parse_channel_fault
from harness.rc_map import RcCommand
from harness.rc_outage import OutageConfig, RcOutage
from tests.test_rc_outage import CRUISE, in_test, obs, to_outage

NEUTRAL = RcCommand(arm=True, throttle=1500).channels()


def test_channel_faults_parse_and_refuse_nonsense() -> None:
    assert parse_channel_fault("set:3:2159") == ChannelFault("set", (3, 2159))
    assert parse_channel_fault("noise:60:11").seed == 11
    for bad in ("set:3", "set:17:1500", "set:3:3000", "glitch:1:2000:0", "noise:0:1",
                "swap:1:20", "hold", "wobble:1"):  # fmt: skip
        with pytest.raises(ValueError):
            parse_channel_fault(bad)


def test_set_and_swap() -> None:
    assert parse_channel_fault("set:3:2159").apply(NEUTRAL, 0.0)[2] == 2159
    swapped = parse_channel_fault("swap:1:3").apply(NEUTRAL, 0.0)
    assert swapped[0] == NEUTRAL[2] and swapped[2] == NEUTRAL[0]


def test_glitch_hits_once_per_period() -> None:
    f = parse_channel_fault("glitch:1:2000:500")
    hits = [t for t in range(0, 2000, 20) if f.apply(NEUTRAL, float(t))[0] == 2000]
    assert hits == [0, 500, 1000, 1500]


def test_noise_is_seeded_and_bounded() -> None:
    a, b = parse_channel_fault("noise:60:11"), parse_channel_fault("noise:60:11")
    runs = [[f.apply(NEUTRAL, float(t))[:4] for t in range(50)] for f in (a, b)]
    assert runs[0] == runs[1]
    assert all(abs(v - n) <= 60 for row in runs[0] for v, n in zip(row, NEUTRAL[:4], strict=True))
    assert len({row for row in runs[0]}) > 40
    a.reset()
    assert [a.apply(NEUTRAL, float(t))[:4] for t in range(50)] == runs[0]


def test_esp32_fault_is_sent_then_cleared() -> None:
    prog = RcOutage(OutageConfig(outage_ms=5000, fault="DROP 300 42", expect="none"))
    assert prog.metrics["fault_seed"] == 42.0 and prog.metrics["expect_failsafe"] == 0.0
    seq = in_test(prog)
    t0 = to_outage(prog, seq)
    assert prog.rx_commands == ["DROP 300 42"]
    prog.rx_commands.clear()
    seq.step(obs(t0 + 4.9, modes=CRUISE))
    assert prog.rx_commands == []
    seq.step(obs(t0 + 5.0, modes=CRUISE))
    assert prog.rx_commands == ["CLEAR"]


def test_channel_fault_is_applied_only_while_on() -> None:
    prog = RcOutage(OutageConfig(outage_ms=2000, fault="set:3:2159"))
    assert "expect_failsafe" not in prog.metrics  # auto: graded by length (invalid throttle)
    assert prog.transform_channels(NEUTRAL, 0.0) == NEUTRAL
    seq = in_test(prog)
    t0 = to_outage(prog, seq)
    assert prog.rx_commands == []  # nothing for the ESP32-S3: the pilot changes the channels
    assert prog.transform_channels(NEUTRAL, 0.0)[2] == 2159
    seq.step(obs(t0 + 2.0, modes=CRUISE))
    assert prog.transform_channels(NEUTRAL, 0.0) == NEUTRAL


def test_valid_channel_faults_default_to_either() -> None:
    assert RcOutage(OutageConfig(fault="set:1:1600")).metrics["expect_failsafe"] == 0.5
    assert RcOutage(OutageConfig(fault="set:7:2159")).metrics["expect_failsafe"] == 0.5
    with pytest.raises(ValueError):
        OutageConfig(fault="set:1:1600", expect="maybe")
    with pytest.raises(ValueError):
        OutageConfig(fault="wobble")


def test_grader_follows_the_run_expectation() -> None:
    rows = [Row(0.0, "outages", frozenset({"NAV CRUISE"}), 2.0, 0.0, 60.0),
            Row(9.0, "settle", frozenset({"NAV CRUISE"}), 1.0, 0.0, 60.0)]  # fmt: skip
    checks, facts = grade(rows, {"outage_ms": 5000.0, "expect_failsafe": 0.0})
    assert facts["expect_failsafe"] == 0.0 and all(c.passed for c in checks)
    checks, _ = grade(rows, {"outage_ms": 5000.0, "expect_failsafe": 0.5})
    assert [c.name for c in checks] == ["min AGL from the first outage (m)"]
    checks, _ = grade(rows, {"outage_ms": 5000.0})  # auto: 5 s must fail safe
    assert not all(c.passed for c in checks)


def test_out_of_range_values_need_a_full_resolution_rate() -> None:
    """Below full resolution ELRS clamps 2159 us to a valid value (firmware test
    ``elrs_out_of_range_values_need_full_resolution``)."""
    for text in ("set:3:2159", "set:7:2159", "glitch:1:900:500"):
        with pytest.raises(ValueError, match="100F"):
            check_rate(parse_channel_fault(text), "150")
        check_rate(parse_channel_fault(text), "100F")
    for text in ("set:1:1600", "glitch:1:2000:500", "noise:30:50", "swap:1:2"):
        check_rate(parse_channel_fault(text), "150")


def test_only_an_invalid_flight_channel_gets_more_time_to_fail_safe() -> None:
    """INAV holds an invalid flight channel for 300 ms before failsafe starts to count."""
    assert envelope_for("set:3:2159").failsafe_limit_s == pytest.approx(1.3)
    for fault in ("", "set:7:2159", "set:1:1600", "DROP 950 44", "CORRUPT 1000 48"):
        assert envelope_for(fault) == Envelope()
