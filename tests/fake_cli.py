"""A fake INAV CLI on a fake serial port, for testing the CLI tools offline.

It mimics what INAV does on the USB port: ``#`` enters CLI mode with a
banner and prompt, typed commands are echoed and answered, ``serial`` lists
the port settings, ``serial <id> ...`` changes one, ``save`` and ``exit``
reboot (the fake just records which one happened).
"""

from __future__ import annotations

PROMPT = "\r\n# "


class FakeCli:
    def __init__(
        self, ports: dict[int, str] | None = None, ignore_serial_writes: bool = False
    ) -> None:
        self.ports = dict(ports or {})
        self.ignore_serial_writes = ignore_serial_writes
        self.cli_mode = False
        self.commands: list[str] = []
        self.saved = False
        self.exited = False
        self._line = bytearray()
        self._out = bytearray()

    @property
    def in_waiting(self) -> int:
        return len(self._out)

    def read(self, size: int = 1, /) -> bytes:
        chunk = bytes(self._out[:size])
        del self._out[:size]
        return chunk

    def close(self) -> None:
        pass

    def write(self, data: bytes, /) -> int:
        for byte in data:
            if not self.cli_mode:
                if byte == ord("#"):
                    self.cli_mode = True
                    self._send(
                        "\r\nEntering CLI Mode, type 'exit' to return, or 'help'\r\n" + PROMPT
                    )
                continue
            if byte in b"\r\n":
                if self._line:
                    self._execute(self._line.decode("ascii"))
                    self._line.clear()
                continue
            self._line.append(byte)
            self._out.append(byte)  # echo
        return len(data)

    def _send(self, text: str) -> None:
        self._out += text.encode("ascii")

    def _execute(self, command: str) -> None:
        self.commands.append(command)
        words = command.split()
        if command == "save":
            self.saved, self.cli_mode = True, False
            self._send("\r\nSaving\r\nRebooting")
        elif command == "exit":
            self.exited, self.cli_mode = True, False
            self._send("\r\nLeaving CLI mode, unsaved changes lost.\r\n")
        elif command == "serial":
            listing = "".join(f"\r\n{line}" for _, line in sorted(self.ports.items()))
            self._send(listing + PROMPT)
        elif words[0] == "serial" and len(words) == 7 and words[1].isdigit():
            if not self.ignore_serial_writes:
                self.ports[int(words[1])] = " ".join(words)
            self._send(PROMPT)
        else:
            self._send("\r\nUnknown command, try 'help'" + PROMPT)
