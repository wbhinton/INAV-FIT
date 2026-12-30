"""MSP v2 over a serial port (the FC's USB virtual COM port).

The transport is anything with ``write``, ``read`` and ``in_waiting`` (a
``serial.Serial`` in real use, a fake FC in tests), so the link logic is
tested without hardware. All timestamps come from ``time.perf_counter_ns``,
the single monotonic host clock of SYS-BRG-002.
"""

from __future__ import annotations

import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from types import TracebackType
from typing import Protocol, Self

from bridge.msp import MspFrame, MspV2Parser, encode_request
from bridge.msp_simulator import MSP_SIMULATOR, encode_simulator_stop

__all__ = [
    "MspSerialLink",
    "TimedFrame",
    "Transport",
    "identify_fc",
    "open_serial_link",
    "reboot_fc",
    "stop_hitl",
]

MSP_FC_VARIANT = 2
MSP_FC_VERSION = 3
MSP_BUILD_INFO = 5
MSP_REBOOT = 68
REBOOT_ASK_S = 0.2
REBOOT_DROP_S = 1.5  # the old USB port is gone by then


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

    def drain_input(self, quiet_s: float = 0.05, limit_s: float = 0.5) -> int:
        """Read and discard input until the line is quiet; return bytes dropped."""
        dropped = 0
        end = time.perf_counter() + limit_s
        last_data = time.perf_counter()
        while (now := time.perf_counter()) < end and now - last_data < quiet_s:
            waiting = self._transport.in_waiting
            data = self._transport.read(waiting if waiting > 0 else 1)
            if data:
                dropped += len(data)
                last_data = time.perf_counter()
        self._pending.clear()
        return dropped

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


def stop_hitl(link: MspSerialLink, timeout_s: float = 0.3) -> bool:
    """Send the HITL stop frame, wait for its reply, then drain the line.

    Closing the port while the FC is still sending is suspected of wedging
    the FC's USB port (seen twice on the bench, 14 Dec 2026), so the bridge
    lets the FC finish before it closes. Returns whether the FC replied.
    """
    link.send(MSP_SIMULATOR, encode_simulator_stop())
    deadline = time.perf_counter_ns() + int(timeout_s * 1e9)
    replied = False
    while (timed := link.receive(deadline)) is not None:
        if timed.frame.cmd == MSP_SIMULATOR:
            replied = True
            break
    link.drain_input()
    return replied


def reboot_fc(
    port: str,
    idle: Callable[[], object] = lambda: None,
    timeout_s: float = 20.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[MspSerialLink, float]:
    """Restart the FC (MSP_REBOOT: no setting changes); return an open link the moment it
    answers MSP again, and the seconds from the restart to that answer.

    On the bench the old port still opens for about 1 s and the new one is there 0.5 s later,
    but INAV answers only about 3 s after that: hence one question after another. Few of them:
    INAV answers them all once it is up, at about 100 per second, before anything else.
    ``idle`` runs at least every 0.4 s: the ESP32-S3 turns its transmitter off after
    0.5 s without a line from the host."""
    with open_serial_link(port) as link:
        link.request(MSP_REBOOT)
    start = clock()
    while clock() - start < REBOOT_DROP_S:
        idle()
        sleep(0.05)
    while clock() - start < timeout_s:
        idle()
        try:
            link = open_serial_link(port)
        except OSError:  # SerialException: the port is away or not ready
            sleep(0.02)
            continue
        try:
            while clock() - start < timeout_s:
                idle()
                if link.request(MSP_FC_VARIANT, timeout_s=REBOOT_ASK_S) is not None:
                    link.drain_input(limit_s=0.2)  # answers to the questions before
                    return link, clock() - start
        except OSError:
            pass
        with suppress(OSError):
            link.close()
    raise RuntimeError(f"no answer from the FC on {port} {timeout_s:.0f} s after its restart")


def open_serial_link(port: str, read_timeout_s: float = 0.001) -> MspSerialLink:
    """Open a COM port; the short read timeout keeps ``receive`` responsive.

    Warns on stderr if opening takes over 5 s: Windows blocks inside the open
    call when the FC's USB port has stopped responding, and only unplugging
    and replugging the FC clears it.
    """
    import serial  # imported here so the offline core does not need pyserial

    warn = threading.Timer(
        5.0,
        lambda: print(
            f"Opening {port} is taking over 5 s: the FC's USB port looks stuck. "
            "Unplug and replug the FC.",
            file=sys.stderr,
            flush=True,
        ),
    )
    warn.daemon = True
    warn.start()
    try:
        transport = serial.Serial(port, 115200, timeout=read_timeout_s, write_timeout=0.5)
    finally:
        warn.cancel()
    transport.reset_input_buffer()
    return MspSerialLink(transport)
