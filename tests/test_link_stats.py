"""The slow-loop measure (SYS-BRG-003): fewest answered frames in any 1 s."""

from __future__ import annotations

from bridge.link_stats import fewest_in_window

S = 1_000_000_000
TICK = S // 50


def test_a_steady_50_hz_loop_has_50() -> None:
    times = [i * TICK for i in range(500)]
    assert fewest_in_window(times, times[-1], S) == 50


def test_missing_frames_are_counted_wherever_they_fall() -> None:
    gone = {200, 207, 213, 220}
    times = [i * TICK for i in range(500) if i not in gone]
    assert fewest_in_window(times, times[-1], S) == 46


def test_a_frozen_pc_shows_although_the_loop_catches_up() -> None:
    """All frames get sent and answered in the end, but 30 of them in a burst."""
    times = [i * TICK if not 100 <= i < 130 else 130 * TICK + i for i in range(500)]
    times.sort()
    fewest = fewest_in_window(times, times[-1], S)
    assert fewest is not None and fewest < 50
    stalled = [i * TICK for i in range(100)] + [160 * TICK + i for i in range(60)]
    assert fewest_in_window(stalled, 161 * TICK, S) == 0


def test_silence_at_the_end_counts() -> None:
    times = [i * TICK for i in range(100)]
    assert fewest_in_window(times, times[-1] + S // 2, S) == 25


def test_shorter_than_a_window_or_empty_is_not_judged() -> None:
    assert fewest_in_window([0, TICK], S - 1, S) is None
    assert fewest_in_window([], 10 * S, S) is None


def test_agrees_with_counting_every_window() -> None:
    times = [i * TICK + (i * 7919) % 9_000_000 for i in range(400) if i % 11 and i % 17]
    end = times[-1] + S // 5
    brute = min(sum(t < x <= t + S for x in times) for t in times if t + S <= end)
    assert fewest_in_window(times, end, S) == brute
