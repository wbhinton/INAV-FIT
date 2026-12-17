"""A session with the INAV CLI over the FC's USB serial port.

Sending ``#`` on the MSP port puts INAV into CLI mode: it prints a banner and
a ``# `` prompt, echoes each typed command and answers with text followed by
a new prompt. INAV leaves CLI mode only by rebooting, so ``save`` (write and
reboot) and ``exit`` (discard and reboot) both end the session and drop the
USB port for a few seconds.

The transport is anything with ``write``, ``read`` and ``in_waiting``
(``bridge.serial_link.Transport``), so the session is tested offline against
a fake CLI.
"""

from __future__ import annotations

import time

from bridge.serial_link import Transport

__all__ = ["CliError", "CliSession"]

PROMPT = b"\n# "
# How INAV's CLI error replies begin ("Parse error", "Invalid name", "###ERROR...").
# Matched at line starts only, so normal output such as "I2C Errors: 0" passes.
ERROR_STARTS = ("###", "error", "invalid", "parse error", "unknown command")


class CliError(RuntimeError):
    """The CLI did not answer, or rejected a command."""


class CliSession:
    """Enter the INAV CLI, run commands and read their output."""

    def __init__(self, transport: Transport, timeout_s: float = 3.0, quiet_s: float = 0.05) -> None:
        self._transport = transport
        self._timeout_s = timeout_s
        self._quiet_s = quiet_s
        self.active = False

    def enter(self) -> str:
        """Switch the port from MSP to CLI mode; return the banner."""
        self._read_until_quiet()
        self._transport.write(b"#")
        banner = self._read_until_prompt("entering the CLI")
        self.active = True
        return banner

    def run(self, command: str) -> str:
        """Run one command and return its output without the echo or prompt.

        Raises ``CliError`` if INAV's reply looks like an error message.
        """
        if not self.active:
            raise CliError("not in CLI mode: call enter() first")
        if "\n" in command or "\r" in command:
            raise CliError(f"one command per call: {command!r}")
        self._transport.write(command.encode("ascii") + b"\n")
        text = self._read_until_prompt(repr(command))
        lines = text.replace("\r", "").split("\n")
        if lines and lines[0].strip() == command.strip():
            lines = lines[1:]
        output = "\n".join(lines).strip()
        if any(line.strip().lower().startswith(ERROR_STARTS) for line in lines):
            raise CliError(f"INAV rejected {command!r}: {output}")
        return output

    def save(self) -> str:
        """Write the settings to flash; the FC then reboots and the port drops."""
        return self._leave(b"save\n")

    def exit(self) -> str:
        """Leave the CLI without saving; INAV discards the changes and reboots."""
        return self._leave(b"exit\n")

    def _leave(self, command: bytes) -> str:
        if not self.active:
            raise CliError("not in CLI mode")
        self._transport.write(command)
        self.active = False
        # The FC answers, then reboots; the read may fail once the port goes away.
        try:
            return self._read_until_quiet(limit_s=1.0).decode("ascii", "replace")
        except OSError:
            return ""

    def _read_until_prompt(self, what: str) -> str:
        buf = bytearray()
        deadline = time.perf_counter() + self._timeout_s
        last_data = time.perf_counter()
        while True:
            now = time.perf_counter()
            if buf.endswith(PROMPT) and now - last_data >= self._quiet_s:
                return buf[: -len(PROMPT)].decode("ascii", "replace")
            if now >= deadline:
                tail = bytes(buf[-200:]).decode("ascii", "replace")
                raise CliError(f"no CLI prompt after {what} within {self._timeout_s} s: {tail!r}")
            waiting = self._transport.in_waiting
            data = self._transport.read(waiting if waiting > 0 else 1)
            if data:
                buf += data
                last_data = time.perf_counter()

    def _read_until_quiet(self, limit_s: float = 0.3) -> bytes:
        buf = bytearray()
        end = time.perf_counter() + limit_s
        last_data = time.perf_counter()
        while (now := time.perf_counter()) < end and now - last_data < self._quiet_s:
            waiting = self._transport.in_waiting
            data = self._transport.read(waiting if waiting > 0 else 1)
            if data:
                buf += data
                last_data = time.perf_counter()
        return bytes(buf)
