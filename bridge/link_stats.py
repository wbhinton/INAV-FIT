"""Summary statistics for link timing (SYS-BRG-002)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["Summary", "percentile", "summarize"]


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
