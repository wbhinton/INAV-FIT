"""The run always ends with the FC disarmed, however the bridge loop ended (SYS-SCN-004)."""

from __future__ import annotations

import struct
from typing import cast

import pytest

from bridge.msp import MspDirection, MspFrame
from harness.rc_map import MID
from harness.rx_link import RxLink, RxLinkError
from harness.takeoff import ensure_disarmed

ARMED = 1 << 2


class Bench:
    """An FC in failsafe: the ARM switch works only once a stick has moved."""

    def __init__(self, armed: bool = True, obeys: bool = True, rx_dead: bool = False) -> None:
        self.armed, self.obeys, self.rx_dead = armed, obeys, rx_dead
        self.commands: list[str] = []

    def request(self, cmd: int, payload: bytes = b"") -> MspFrame | None:
        flags = ARMED if self.armed else 0
        payload_ = struct.pack("<HHHHBI", 0, 0, 0, 0, 0, flags) + bytes(9)
        return MspFrame(MspDirection.REPLY, cmd, payload_)

    def command(self, text: str, timeout_s: float = 1.0) -> str:
        if self.rx_dead:
            raise RxLinkError("no answer")
        self.commands.append(text)
        return ""

    def poll(self) -> list[object]:
        return []

    def hold(self, channels: list[int]) -> None:
        if self.obeys and "TX ON" in self.commands:
            self.armed = self.armed and not (channels[4] < 1300 and abs(channels[0] - MID) > 50)


def disarm(bench: Bench) -> bool:
    return ensure_disarmed(bench, cast(RxLink, bench), timeout_s=0.1)


def test_armed_fc_is_disarmed_after_an_abort() -> None:
    bench = Bench()
    assert disarm(bench) and not bench.armed
    assert bench.commands == ["CLEAR", "TX ON"]


def test_disarmed_fc_is_left_alone() -> None:
    bench = Bench(armed=False)
    assert disarm(bench) and bench.commands == []


@pytest.mark.parametrize("bench", [Bench(obeys=False), Bench(rx_dead=True)])
def test_an_fc_that_stays_armed_is_reported(bench: Bench) -> None:
    assert not disarm(bench)
