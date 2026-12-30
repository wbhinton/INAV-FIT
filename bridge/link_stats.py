"""Summary statistics for link timing (SYS-BRG-002) and the slow-loop measure (SYS-BRG-003)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["Summary", "fewest_in_window", "percentile", "summarize"]


@dataclass(frozen=True, slots=True)
class Summary:
    """Distribution of a timing quantity, in microseconds."""

    count: int
    mean: float
    min: float
    p50: float
    p95: float
    p99: float
    max: float


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100) of already sorted values."""
    if not sorted_values:
        raise ValueError("percentile of no values")
    if not 0 <= q <= 100:
        raise ValueError(f"q={q} outside 0..100")
    rank = max(1, math.ceil(q / 100 * len(sorted_values)))
    return sorted_values[rank - 1]


def summarize(values_ns: Sequence[int]) -> Summary:
    """Summarise nanosecond samples, reported in microseconds."""
    if not values_ns:
        raise ValueError("summarize needs at least one value")
    us = sorted(v / 1000 for v in values_ns)
    return Summary(
        count=len(us),
        mean=sum(us) / len(us),
        min=us[0],
        p50=percentile(us, 50),
        p95=percentile(us, 95),
        p99=percentile(us, 99),
        max=us[-1],
    )


def fewest_in_window(times_ns: Sequence[int], end_ns: int, window_ns: int) -> int | None:
    """Fewest of the ascending ``times_ns`` in any window between the first of them
    and ``end_ns``; None if that span is shorter than one window.

    The emptiest window always starts just after one of the times, so only those
    are looked at: ``(t, t + window_ns]``.
    """
    fewest: int | None = None
    last = 0  # times up to here are inside the window
    for i, start in enumerate(times_ns):
        if start + window_ns > end_ns:
            break
        while last < len(times_ns) and times_ns[last] <= start + window_ns:
            last += 1
        inside = last - i - 1
        fewest = inside if fewest is None else min(fewest, inside)
    return fewest
