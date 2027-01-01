"""The list of INAV issues worth reading (D-070), without GitHub."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from harness.inav_watch import (
    LIKELY,
    PAGE,
    Item,
    assess,
    fetch,
    known_numbers,
    report,
)


def item(title: str, body: str | None = "", number: int = 1, pr: bool = False) -> Item:
    made: dict[str, Any] = {
        "number": number,
        "title": title,
        "body": body,
        "html_url": f"https://github.com/iNavFlight/inav/issues/{number}",
        "user": {"login": "someone"},
        "created_at": "2027-01-01T00:00:00Z",
        "labels": [],
    }
    return made | ({"pull_request": {}} if pr else {})


@pytest.mark.parametrize(
    "title",
    [
        "Infinite loop in failsafeUpdateState() when GPS fix estimation failsafe triggers",
        "RTH home altitude prevents autoland from finishing",
        "Fix geozone actions blocking the mode switches in NAV ALTHOLD",
    ],
)
def test_lists_what_the_rig_can_fly(title: str) -> None:
    assert assess(item(title)).score >= LIKELY


@pytest.mark.parametrize(
    "title",
    [
        "Add FlyingRC H7Wlite V2 target",
        "docs: fix typos in the failsafe page",
        "Multirotor: RTH overshoots",
        "MAVLink: several flight modes share one custom_mode",
        "I2C async calling -- AK8963 mag",
    ],
)
def test_leaves_out_what_it_cannot(title: str) -> None:
    assert assess(item(title)).score < LIKELY


def test_the_title_counts_more_and_pasted_settings_not_at_all() -> None:
    assert assess(item("Failsafe")).score > assess(item("Odd", "failsafe")).score > 0
    pasted = "```\nset failsafe_delay = 5\n```\nset nav_rth_altitude = 50\n<!-- autoland? -->"
    assert assess(item("Odd", pasted)).score == 0
    assert assess(item("Odd", None)).score == 0


def test_knows_what_our_documents_name() -> None:
    text = "[#1](https://github.com/iNavFlight/inav/pull/12415), INAV #12410, our PR-005, #77"
    assert known_numbers([text]) == {12415, 12410}


def test_reads_page_after_page_until_one_is_not_full() -> None:
    pages = [[item("a")] * PAGE, [item("b")]]
    asked: list[str] = []

    def ask(url: str) -> list[Item]:
        asked.append(url)
        return pages[len(asked) - 1]

    assert len(fetch(datetime(2027, 1, 1, tzinfo=UTC), ask)) == PAGE + 1
    assert "since=2027-01-01T00:00:00Z" in asked[0] and "page=2" in asked[1]


def test_a_title_cannot_break_the_table() -> None:
    text = report([assess(item("Failsafe | [x](http://bad)\n<b>"))], 1, 0, "2027-01-01")
    (row,) = [line for line in text.splitlines() if line.startswith("| 4 ")]
    assert row.count("|") == 7
    assert "](http://bad)" not in row and "<b>" not in row
