"""MSP v2 over a serial port (the FC's USB virtual COM port).

The transport is anything with ``write``, ``read`` and ``in_waiting`` (a
``serial.Serial`` in real use, a fake FC in tests), so the link logic is
tested without hardware. All timestamps come from ``time.perf_counter_ns``,
the single monotonic host clock of SYS-BRG-002.
"""

from __future__ import annotations

import time
from collections import deque
from types import TracebackType
from typing import Protocol, Self

from bridge.msp import MspFrame, MspV2Parser, encode_request

__all__ = ["MspSerialLink", "TimedFrame", "Transport", "identify_fc", "open_serial_link"]

MSP_FC_VARIANT = 2
MSP_FC_VERSION = 3
MSP_BUILD_INFO = 5


class Transport(Protocol):
    """The part of ``serial.Serial`` the link uses."""

    @property
    def in_waiting(self) -> int: ...

    def write(self, data: bytes, /) -> int | None: ...

    def read(self, size: int = 1, /) -> bytes: ...

    def close(self) -> None: ...


class TimedFrame:
    """A received frame and the host time its last byte was read."""

    __slots__ = ("frame", "t_ns")

    def __init__(self, frame: MspFrame, t_ns: int) -> None:
        self.frame = frame
        self.t_ns = t_ns


class MspSerialLink:
    """Send MSP v2 requests and collect replies with host timestamps."""

    def __init__(self, transport: Transport) -> None:
        self._transport = transport
        self._parser = MspV2Parser()
        self._pending: deque[TimedFrame] = deque()

    @property
    def parser(self) -> MspV2Parser:
        """The stream parser, for its error counters."""
        return self._parser

    def send(self, cmd: int, payload: bytes = b"") -> int:
        """Write one request; return the host time just after the write."""
        self._transport.write(encode_request(cmd, payload))
        return time.perf_counter_ns()

    def receive(self, deadline_ns: int) -> TimedFrame | None:
        """Return the next frame, or ``None`` if none completes by ``deadline_ns``."""
        while True:
            if self._pending:
                return self._pending.popleft()
            waiting = self._transport.in_waiting
            data = self._transport.read(waiting if waiting > 0 else 1)
            now = time.perf_counter_ns()
            if data:
                self._pending.extend(TimedFrame(f, now) for f in self._parser.feed(data))
            elif now >= deadline_ns:
                return None

    def request(self, cmd: int, payload: bytes = b"", timeout_s: float = 0.5) -> MspFrame | None:
        """Send a request and wait for the reply to the same command."""
        self.send(cmd, payload)
        deadline = time.perf_counter_ns() + int(timeout_s * 1e9)
        while (timed := self.receive(deadline)) is not None:
            if timed.frame.cmd == cmd:
                return timed.frame
        return None

    def close(self) -> None:
        self._transport.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


def identify_fc(link: MspSerialLink) -> dict[str, str]:
    """Ask the FC for its firmware variant, version and build; raise if it is silent."""
    variant = link.request(MSP_FC_VARIANT)
    if variant is None:
        raise RuntimeError(
            "FC did not answer MSP. Is INAV Configurator or XITL connected, or the port wrong?"
        )
    info = {"variant": variant.payload.decode("ascii", "replace")}
    version = link.request(MSP_FC_VERSION)
    if version is not None and len(version.payload) >= 3:
        info["version"] = ".".join(str(b) for b in version.payload[:3])
    build = link.request(MSP_BUILD_INFO)
    if build is not None:
        info["build"] = build.payload.decode("ascii", "replace")
    return info


def open_serial_link(port: str, read_timeout_s: float = 0.001) -> MspSerialLink:
    """Open a COM port; the short read timeout keeps ``receive`` responsive."""
    import serial  # imported here so the offline core does not need pyserial

    transport = serial.Serial(port, 115200, timeout=read_timeout_s, write_timeout=0.5)
    transport.reset_input_buffer()
    return MspSerialLink(transport)
