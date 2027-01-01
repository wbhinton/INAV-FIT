"""Offline tests of the blackbox log tool (SYS-LOG-002) against a fake flash."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from bridge.msp import MspDirection, MspV2Parser, encode_frame
from bridge.serial_link import MspSerialLink
from harness import blackbox
from harness.apply_config import CONFIG_DIR, load_cli_file
from harness.blackbox import (
    LOG_END,
    LOG_START,
    BlackboxError,
    Flash,
    cut_short,
    erase,
    flash_info,
    main,
    read_log,
)


class FakeFlash:
    """Answers MSP_DATAFLASH_SUMMARY, _READ and _ERASE as INAV 10 does (``fc_msp.c``)."""

    def __init__(self, data: bytes, total: int = 1 << 20) -> None:
        self.data, self.total = data, total
        self.block = 1000  # INAV sends less than asked when its buffer is smaller
        self.drop_reads = 0
        self.dead_from: int | None = None  # no answer from this address on
        self.busy_polls = 0  # summaries that still say "erasing"
        self.writing = False
        self.erased = False
        self._parser = MspV2Parser()
        self._out = bytearray()

    @property
    def in_waiting(self) -> int:
        return len(self._out)

    def write(self, data: bytes, /) -> int:
        for frame in self._parser.feed(data):
            if frame.cmd == 70:
                ready = self.busy_polls == 0
                self.busy_polls = max(0, self.busy_polls - 1)
                self._reply(70, struct.pack("<BIII", ready, 256, self.total, len(self.data)))
            elif frame.cmd == 71:
                at, size = struct.unpack("<IH", frame.payload)
                if self.dead_from is not None and at >= self.dead_from:
                    continue
                if self.drop_reads:
                    self.drop_reads -= 1
                    continue
                part = self.data[at : at + min(size, self.block)]
                self._reply(71, struct.pack("<I", at) + part)
            elif frame.cmd == 72:
                if self.writing:
                    self._out += encode_frame(MspDirection.ERROR, 72, b"")
                else:
                    self.data, self.erased = b"", True
                    self._reply(72, b"")
        return len(data)

    def read(self, size: int = 1, /) -> bytes:
        chunk = bytes(self._out[:size])
        del self._out[:size]
        return chunk

    def close(self) -> None:
        pass

    def _reply(self, cmd: int, payload: bytes) -> None:
        self._out += encode_frame(MspDirection.REPLY, cmd, payload)


LOG = bytes(range(256)) * 40


def test_a_log_is_copied_whole_even_when_a_reply_is_lost() -> None:
    fake = FakeFlash(LOG)
    fake.drop_reads = 1
    link, got = MspSerialLink(fake), bytearray()
    flash = flash_info(link)
    assert flash == Flash(True, 1 << 20, len(LOG)) and flash.readable == len(LOG)
    read_log(link, flash.readable, got.extend)
    assert bytes(got) == LOG and not fake.erased


def test_the_very_end_of_a_full_flash_is_left_out() -> None:
    assert Flash(True, 1 << 20, 1 << 20).readable == (1 << 20) - 8192
    assert Flash(True, 1 << 20, 0).readable == 0


def test_a_read_that_stops_keeps_what_it_has_and_says_so() -> None:
    fake = FakeFlash(LOG)
    fake.dead_from = 5000
    got = bytearray()
    with pytest.raises(BlackboxError, match="byte 5000"):
        read_log(MspSerialLink(fake), len(LOG), got.extend)
    assert bytes(got) == LOG[:5000]


def test_erase_waits_until_the_flash_is_empty() -> None:
    fake = FakeFlash(LOG)
    fake.busy_polls = 3
    erase(MspSerialLink(fake), poll_s=0.0)
    assert fake.erased and fake.busy_polls == 0


def test_erase_reports_a_refusal() -> None:
    fake = FakeFlash(LOG)
    fake.writing = True
    with pytest.raises(BlackboxError, match="refused"):
        erase(MspSerialLink(fake), poll_s=0.0)
    assert fake.data == LOG


def test_the_command_reads_without_overwriting_and_asks_before_erasing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeFlash(LOG)
    monkeypatch.setattr(blackbox, "open_serial_link", lambda _port: MspSerialLink(fake))
    monkeypatch.setattr(blackbox, "check_disarmed", lambda _link: None)
    out = tmp_path / "logs" / "a.bbl"
    read = ["read", "--port", "X", "--out", str(out)]
    assert main(read) == 0 and out.read_bytes() == LOG
    fake.data = b"new"
    assert main(read) == 1 and out.read_bytes() == LOG
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    assert main(["erase", "--port", "X"]) == 1 and not fake.erased
    assert "Nothing erased" in capsys.readouterr().out


def test_the_variant_sets_a_rate_that_fits_a_flight_and_the_turn_debugging() -> None:
    assert load_cli_file(CONFIG_DIR / "variants" / "blackbox-log.txt") == [
        "set blackbox_rate_num = 1", "set blackbox_rate_denom = 16", "set debug_mode = FW_TURN",
    ]  # fmt: skip


WHOLE = LOG_START + b" flight" + LOG_END + b" (disarm reason:4)\x00"
CUT = LOG_START + b" flight"


def test_finds_the_flights_that_stop_early() -> None:
    assert cut_short(b"") == []
    assert cut_short(WHOLE + b"\xff" * 300 + CUT) == [False, True]
    assert cut_short(CUT + WHOLE) == [True, False]


def test_check_fails_on_a_cut_or_empty_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {"whole": WHOLE * 2, "cut": WHOLE + CUT, "empty": b""}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    assert main(["check", str(tmp_path / "whole")]) == 0
    assert main(["check", *(str(tmp_path / name) for name in files)]) == 1
    out = capsys.readouterr().out
    assert "whole: 2 flight(s), all complete" in out
    assert "cut: 2 flight(s), cut short: 2" in out
    assert "empty: 0 flight(s), nothing logged" in out


@pytest.mark.parametrize("args", [["check"], ["read"], ["info", "x.bbl", "--port", "COM1"]])
def test_refuses_arguments_that_do_not_fit(args: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(args)
