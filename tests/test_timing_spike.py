"""Offline tests for the serial link, timing statistics and spike loop."""

import time

import pytest

from bridge.link_stats import Summary, percentile, summarize
from bridge.msp_simulator import MSP_SIMULATOR, encode_simulator_stop
from bridge.serial_link import MspSerialLink
from bridge.timing_spike import RateResult, assess, run_rate
from tests.fake_fc import FakeFc


def test_percentile_nearest_rank() -> None:
    values = [float(v) for v in range(1, 101)]
    assert percentile(values, 50) == 50
    assert percentile(values, 99) == 99
    assert percentile(values, 100) == 100
    assert percentile(values, 0) == 1
    with pytest.raises(ValueError):
        percentile([], 50)


def test_summarize_converts_to_microseconds() -> None:
    s = summarize([3000, 1000, 2000])
    assert s == Summary(count=3, mean=2.0, min=1.0, p50=2.0, p95=3.0, p99=3.0, max=3.0)


def test_link_request_round_trip() -> None:
    fc = FakeFc()
    with MspSerialLink(fc) as link:
        reply = link.request(2, timeout_s=0.1)
    assert reply is not None and reply.payload == b"INAV"
    assert fc.closed


def test_link_receive_times_out() -> None:
    link = MspSerialLink(FakeFc())
    t0 = time.perf_counter_ns()
    assert link.receive(t0 + 2_000_000) is None
    assert time.perf_counter_ns() - t0 >= 2_000_000


def test_run_rate_all_replies_echo_matched() -> None:
    fc = FakeFc(osd=b"\x00" * 10)
    rows: list[dict[str, int | str]] = []
    result = run_rate(MspSerialLink(fc), rate_hz=200, duration_s=0.25, log_rows=rows)
    assert result.sent == fc.sim_frames == 50
    assert result.replied == 50
    assert result.missing == result.stale == 0
    assert result.reply_bytes == 19 + 10
    assert result.rtt_us is not None and result.rtt_us.count == 50
    assert len(rows) == 50 and rows[0]["seq"] == 0


def test_run_rate_counts_missing_replies() -> None:
    fc = FakeFc(drop_every=5)
    result = run_rate(MspSerialLink(fc), rate_hz=200, duration_s=0.25)
    assert result.missing == 10
    assert result.replied == 40
    assert result.verdict == "MISSES"
    assert any("no reply" in r for r in result.reasons)


def test_stop_frame_reaches_fc() -> None:
    fc = FakeFc()
    MspSerialLink(fc).send(MSP_SIMULATOR, encode_simulator_stop())
    assert fc.stopped


def _result(rtt_p99: float, late_p99: float, missing: int = 0) -> RateResult:
    def summary(p99: float) -> Summary:
        return Summary(count=1, mean=p99, min=p99, p50=p99, p95=p99, p99=p99, max=p99)

    return RateResult(
        rate_hz=100,
        duration_s=1,
        sent=100,
        missing=missing,
        rtt_us=summary(rtt_p99),
        send_lateness_us=summary(late_p99),
    )


def test_assess_holds_within_limits() -> None:
    assert assess(_result(rtt_p99=9_000, late_p99=1_000)).verdict == "HOLDS"


@pytest.mark.parametrize(
    ("rtt", "late", "missing", "reason"),
    [
        (11_000, 1_000, 0, "round trip"),
        (1_000, 2_500, 0, "lateness"),
        (1_000, 1_000, 1, "no reply"),
    ],
)
def test_assess_misses(rtt: float, late: float, missing: int, reason: str) -> None:
    result = assess(_result(rtt_p99=rtt, late_p99=late, missing=missing))
    assert result.verdict == "MISSES"
    assert any(reason in r for r in result.reasons)
