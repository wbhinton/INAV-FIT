"""Driver for the ESP32-S3 receiver emulator's harness protocol (``esp32-rx/README.md``).

Plain text lines over the board's USB CDC port. Each command gets one reply,
``OK <command> ...`` or ``ERR <command> <reason>``, except ``HB``. The board
also sends lines unasked: ``HELLO``, receiver state ``S``, relayed FC
telemetry ``T``, outage end ``E``, watchdog ``W`` and, with logging on,
``F`` and ``LATE``.

Two ways to talk to it:

- :meth:`RxLink.command` sends one command and waits for its reply: for
  setup, before the flight loop starts.
- :meth:`RxLink.hold` and :meth:`RxLink.poll` never wait: the flight loop
  calls them every tick. ``hold`` sends ``CH`` only when a channel changes
  and ``HB`` otherwise, often enough to feed the board's watchdog (500 ms by
  default: if the harness stops, the transmitter stops and INAV enters
  failsafe, RX-A5).

The transport is anything with ``write``, ``read`` and ``in_waiting``
(``bridge.serial_link.Transport``), so the driver is tested offline.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from bridge.serial_link import Transport

__all__ = ["PROTOCOL_VERSION", "RxEvent", "RxLink", "RxLinkError", "parse_fields"]

PROTOCOL_VERSION = 2
MAX_LINE = 512
MAX_PENDING_REPLIES = 32


class RxLinkError(RuntimeError):
    """The board did not answer, or rejected a command."""


@dataclass(frozen=True, slots=True)
class RxEvent:
    """One unsolicited line other than telemetry, stamped on the host clock."""

    host_ns: int
    line: str

    @property
    def kind(self) -> str:
        return self.line.split(" ", 1)[0]


def parse_fields(text: str) -> dict[str, str]:
    """``key=value`` pairs from a reply such as ``OK STATUS profile=ELRS ...``."""
    return dict(word.split("=", 1) for word in text.split() if "=" in word)


@dataclass
class RxCounters:
    telemetry_frames: int = 0
    replies: int = 0
    errors: list[str] = field(default_factory=list)


class RxLink:
    """One ESP32-S3 receiver emulator on a serial transport."""

    def __init__(
        self,
        transport: Transport,
        heartbeat_s: float = 0.1,
        clock_ns: Callable[[], int] = time.perf_counter_ns,
        on_telemetry: Callable[[int, bytes], None] | None = None,
    ) -> None:
        self._transport = transport
        self._heartbeat_ns = round(heartbeat_s * 1e9)
        self._clock_ns = clock_ns
        self._on_telemetry = on_telemetry
        self._buf = bytearray()
        self._replies: list[str] = []
        self._sent: tuple[int, ...] | None = None
        self._last_write_ns = 0
        self.events: list[RxEvent] = []
        self.counters = RxCounters()

    # --- setup: blocking ---

    def command(self, text: str, timeout_s: float = 1.0) -> str:
        """Send one command; return its ``OK`` reply. Raise on ``ERR`` or timeout."""
        self._replies.clear()
        self._write(text)
        word = text.split(" ", 1)[0]
        deadline = self._clock_ns() + round(timeout_s * 1e9)
        while self._clock_ns() < deadline:
            self.poll()
            for reply in self._replies:
                status, _, rest = reply.partition(" ")
                if rest.split(" ", 1)[0] != word:
                    continue
                self._replies.clear()
                if status == "ERR":
                    raise RxLinkError(f"ESP32 rejected {text!r}: {reply}")
                return reply
            time.sleep(0.002)
        raise RxLinkError(f"no reply to {text!r} within {timeout_s} s")

    def ping(self) -> dict[str, str]:
        """``PING``: firmware and protocol version; raises on a protocol mismatch."""
        reply = self.command("PING")
        fields = parse_fields(reply)
        if fields.get("proto") != str(PROTOCOL_VERSION):
            raise RxLinkError(
                f"ESP32 speaks protocol {fields.get('proto')}, need {PROTOCOL_VERSION}"
            )
        fields["firmware"] = reply.split()[3] if len(reply.split()) > 3 else "?"
        return fields

    def status(self) -> dict[str, str]:
        return parse_fields(self.command("STATUS"))

    def wait_for_event(self, kind: str, last_word: str, timeout_s: float) -> RxEvent | None:
        """Wait for a new unsolicited line of ``kind`` ending in ``last_word``,
        e.g. ``("S", "CONNECTED")`` for ``S <t> CONNECTED``."""
        seen = len(self.events)
        deadline = self._clock_ns() + round(timeout_s * 1e9)
        while self._clock_ns() < deadline:
            self.poll()
            for event in self.events[seen:]:
                if event.kind == kind and event.line.split()[-1] == last_word:
                    return event
            seen = len(self.events)
            time.sleep(0.002)
        return None

    # --- flight loop: never blocks ---

    def hold(self, channels: Sequence[int]) -> None:
        """Hold these channels: ``CH`` on change, else ``HB`` once per heartbeat."""
        values = tuple(int(v) for v in channels)
        now = self._clock_ns()
        if values != self._sent:
            self._write("CH " + " ".join(str(v) for v in values))
            self._sent = values
        elif now - self._last_write_ns >= self._heartbeat_ns:
            self._write("HB")

    def poll(self) -> list[RxEvent]:
        """Read whatever has arrived; return the new unsolicited events."""
        waiting = self._transport.in_waiting
        if waiting > 0:
            self._buf += self._transport.read(waiting)
        new: list[RxEvent] = []
        while (end := self._buf.find(b"\n")) >= 0:
            line = self._buf[:end].decode("ascii", "replace").strip()
            del self._buf[: end + 1]
            if line:
                event = self._handle(line)
                if event is not None:
                    new.append(event)
        if len(self._buf) > MAX_LINE:  # a line with no end: drop it
            self._buf.clear()
        return new

    def _handle(self, line: str) -> RxEvent | None:
        now = self._clock_ns()
        if line.startswith("T "):
            self.counters.telemetry_frames += 1
            if self._on_telemetry is not None:
                with contextlib.suppress(IndexError, ValueError):  # a garbled T line
                    self._on_telemetry(now, bytes.fromhex(line.split()[2]))
            return None
        if line.startswith(("OK ", "ERR ")):
            self.counters.replies += 1
            if line.startswith("ERR "):
                self.counters.errors.append(line)
            self._replies.append(line)
            del self._replies[:-MAX_PENDING_REPLIES]  # the loop never reads its CH replies
            return None
        event = RxEvent(now, line)
        self.events.append(event)
        return event

    def _write(self, text: str) -> None:
        self._transport.write(text.encode("ascii") + b"\n")
        self._last_write_ns = self._clock_ns()

    def close(self) -> None:
        self._transport.close()
