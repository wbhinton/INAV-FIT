"""A fake INAV CLI on a fake serial port, for testing the CLI tools offline.

It mimics what INAV does on the USB port: ``#`` enters CLI mode with a
banner and prompt, typed commands are echoed and answered, ``serial`` lists
the port settings, ``serial <id> ...`` changes one, ``save`` and ``exit``
reboot (the fake just records which one happened). It also keeps settings
(``set``/``get``), the ``aux``, ``mmix``, ``smix``, ``safehome`` and
``fwapproach`` tables, features and the channel map, and ``defaults
noreboot`` clears them, for the config tool. A test that adds the tables
``geozone`` and ``geozone vertex`` gets a build with geozones.
"""

from __future__ import annotations

PROMPT = "\r\n# "
TABLES = ("aux", "mmix", "smix", "safehome", "fwapproach")


class FakeCli:
    def __init__(
        self,
        ports: dict[int, str] | None = None,
        ignore_serial_writes: bool = False,
        frozen_settings: dict[str, str] | None = None,
    ) -> None:
        self.ports = dict(ports or {})
        self.ignore_serial_writes = ignore_serial_writes
        self.frozen_settings = dict(frozen_settings or {})  # "set" accepted, value stuck
        self.settings: dict[str, str] = dict(self.frozen_settings)
        self.tables: dict[str, dict[int, str]] = {name: {} for name in TABLES}
        self.features: set[str] = set()
        self.map = "TAER"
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
        elif command in ("defaults noreboot", "batch start", "batch end"):
            if command.startswith("defaults"):
                self.settings = dict(self.frozen_settings)
                self.tables = {name: {} for name in TABLES}
                self.features.clear()
            self._send(PROMPT)
        elif words[0] == "set" and "=" in command:
            name, _, value = command[4:].partition("=")
            if name.strip() not in self.frozen_settings:
                self.settings[name.strip()] = value.strip()
            self._send(PROMPT)
        elif words[0] == "get" and len(words) == 2:
            if words[1] in self.settings:
                self._send(
                    f"\r\n{words[1]} = {self.settings[words[1]]}\r\nAllowed range: x" + PROMPT
                )
            else:
                self._send("\r\nInvalid name" + PROMPT)
        elif words[:2] == ["geozone", "vertex"] and "geozone vertex" in self.tables:
            corners = self.tables["geozone vertex"]
            if len(words) == 2:
                self._send("".join(f"\r\n{x}" for x in corners.values()) + PROMPT)
            else:
                corners[int(words[2]) * 100 + int(words[3])] = " ".join(words)
                self._send(PROMPT)
        elif words[0] in self.tables:
            table = self.tables[words[0]]
            if len(words) == 1:
                rows = "".join(f"\r\n{line}" for _, line in sorted(table.items()))
                self._send(rows + PROMPT)
            elif words[1] == "reset":
                table.clear()
                self._send(PROMPT)
            else:
                table[int(words[1])] = "  ".join(words)  # INAV pads its columns
                self._send(PROMPT)
        elif words[0] == "feature":
            if len(words) == 2:
                self.features.add(words[1])
                self._send(PROMPT)
            else:
                self._send("\r\nEnabled: " + " ".join(sorted(self.features)) + PROMPT)
        elif words[0] == "map":
            if len(words) == 2:
                self.map = words[1]
            self._send(f"\r\nmap {self.map}" + PROMPT)
        elif command == "diff all":
            self._send("\r\n# INAV/FAKETARGET 10.0.0\r\nset name = X" + PROMPT)
        else:
            self._send("\r\nUnknown command, try 'help'" + PROMPT)
