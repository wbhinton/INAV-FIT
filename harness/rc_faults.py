"""Faults in the channel values the pilot sends (catalog group G): pure transforms.

The ESP32-S3 sends whatever channel values the harness holds, so a wrong
value from the handset or a broken stick is a transform on the channels
before ``RxLink.hold``, applied while the fault is on. Written
``KIND[:ARG:...]`` (``--link-fault`` on ``pixi run takeoff``), channels
numbered from 1 like the RC map:

| Fault | Catalog | Channels sent |
| --- | --- | --- |
| ``set:CH:US`` | RX-G3, G4, G5, G9 | CH held at US (881-2159): stuck stick or switch, bad value |
| ``glitch:CH:US:EVERY_MS`` | RX-G6 | CH jumps to US for one update every EVERY_MS |
| ``noise:US:SEED`` | RX-G7 | CH1-CH4 plus uniform noise of +-US, from a seeded generator |
| ``swap:A:B`` | RX-G8 | channels A and B swapped (a wrong channel order) |

INAV 10 (``rx/rx.c``): a flight channel (CH1-CH4) outside ``rx_min_usec``
to ``rx_max_usec`` (885 to 2115 by default) makes the frame invalid, which
counts towards failsafe like a lost frame; an aux channel outside it is held
at its last good value. The seed is logged with the run (SYS-FLT-003).

ELRS limits what the FC can see: below full resolution the sticks are clamped
to 988-2012 us and the switches to 1000-2000 us, so an out-of-range value
arrives as a valid one. Only the full-resolution rates (``100F``, ``333F``, ...)
carry it; :func:`check_rate` refuses the others.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field

__all__ = ["KINDS", "ChannelFault", "check_rate", "parse_channel_fault"]

KINDS = {"set": 2, "glitch": 3, "noise": 2, "swap": 2}  # kind -> argument count
US_MIN, US_MAX = 881, 2159  # what the ESP32-S3 accepts (CRSF 0-2047 as INAV reads it)
STICKS = range(4)
RX_MIN_US, RX_MAX_US = 885, 2115  # INAV rx_min_usec / rx_max_usec defaults
ELRS_MIN, ELRS_MAX = 988, 2012  # widest a normal (not full-resolution) packet carries


@dataclass
class ChannelFault:
    """One channel fault; :meth:`apply` is called once per tick while it is on."""

    kind: str
    args: tuple[int, ...] = ()
    _rng: random.Random | None = field(default=None, repr=False)
    _next_glitch_ms: float = field(default=0.0, repr=False)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown channel fault {self.kind!r}; one of {', '.join(KINDS)}")
        if len(self.args) != KINDS[self.kind]:
            raise ValueError(f"{self.kind} takes {KINDS[self.kind]} arguments")
        if self.kind in ("set", "glitch"):
            ch, us = self.args[0], self.args[1]
            if not 1 <= ch <= 16 or not US_MIN <= us <= US_MAX:
                raise ValueError(f"{self.kind}: channel 1-16, value {US_MIN}-{US_MAX} us")
        if self.kind == "glitch" and self.args[2] < 1:
            raise ValueError("glitch: EVERY_MS must be 1 or more")
        if self.kind == "noise" and not 1 <= self.args[0] <= 500:
            raise ValueError("noise: US must be 1 to 500")
        if self.kind == "swap" and not all(1 <= a <= 16 for a in self.args):
            raise ValueError("swap: channels 1-16")

    @property
    def name(self) -> str:
        return ":".join([self.kind, *(str(a) for a in self.args)])

    @property
    def seed(self) -> int | None:
        return self.args[1] if self.kind == "noise" else None

    @property
    def invalid_flight_channel(self) -> bool:
        """True if it holds a flight channel where INAV calls every frame invalid."""
        return (
            self.kind == "set"
            and self.args[0] <= len(STICKS)
            and not RX_MIN_US <= self.args[1] <= RX_MAX_US
        )

    def reset(self) -> None:
        """Restart the noise and the glitch timer, for the next time it is on."""
        self._rng, self._next_glitch_ms = None, 0.0

    def apply(self, channels: Sequence[int], now_ms: float) -> tuple[int, ...]:
        ch = list(channels)
        if self.kind == "set":
            ch[self.args[0] - 1] = self.args[1]
        elif self.kind == "glitch":
            if now_ms >= self._next_glitch_ms:
                ch[self.args[0] - 1] = self.args[1]
                self._next_glitch_ms = now_ms + self.args[2]
        elif self.kind == "noise":
            if self._rng is None:
                self._rng = random.Random(self.args[1])
            for i in STICKS:
                ch[i] = round(ch[i] + self._rng.uniform(-self.args[0], self.args[0]))
        elif self.kind == "swap":
            a, b = self.args[0] - 1, self.args[1] - 1
            ch[a], ch[b] = ch[b], ch[a]
        return tuple(min(US_MAX, max(US_MIN, v)) for v in ch)


def parse_channel_fault(text: str) -> ChannelFault:
    """``KIND[:ARG...]`` -> ChannelFault."""
    kind, *rest = text.strip().split(":")
    try:
        return ChannelFault(kind, tuple(int(a) for a in rest))
    except ValueError as exc:
        raise ValueError(f"bad channel fault {text!r}: {exc}") from exc


def check_rate(fault: ChannelFault, elrs_rate: str) -> None:
    """Refuse a value that this ELRS rate would clamp before the FC sees it.
    Full-resolution rates are the ones named ``...F`` (``elrs.cpp``, ``kRates``)."""
    if fault.kind not in ("set", "glitch") or elrs_rate.endswith("F"):
        return
    if not ELRS_MIN <= fault.args[1] <= ELRS_MAX:
        raise ValueError(
            f"{fault.name}: ELRS {elrs_rate} clamps to {ELRS_MIN}-{ELRS_MAX} us, so the FC would"
            " see a valid value; use a full-resolution rate, e.g. --elrs-rate 100F"
        )
