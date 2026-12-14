"""The one monotonic host clock (SYS-BRG-002) and fixed-rate scheduling."""

from __future__ import annotations

import time

__all__ = ["SPIN_NS", "now_ns", "wait_until"]

SPIN_NS = 1_500_000  # busy-wait the last 1.5 ms: Windows sleep overshoots by about 1 ms

now_ns = time.perf_counter_ns


def wait_until(target_ns: int) -> None:
    """Return as close as possible to ``target_ns`` on the ``perf_counter_ns`` clock."""
    remaining = target_ns - time.perf_counter_ns()
    if remaining > SPIN_NS:
        time.sleep((remaining - SPIN_NS) / 1e9)
    while time.perf_counter_ns() < target_ns:
        pass
