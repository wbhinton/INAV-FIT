"""Offline tests of the ESP32-S3 harness protocol driver and the RC channel map."""

from __future__ import annotations

import pytest

from harness.rc_map import FlightMode, NavMode, RcCommand
from harness.rx_link import RxLink, RxLinkError, parse_fields


class FakeEsp32:
    """Answers each command line the way the firmware does (protocol 2)."""

    def __init__(self, proto: int = 2, silent: bool = False) -> None:
        self.proto = proto
        self.silent = silent
        self.lines: list[str] = []
        self._out = bytearray()
        self._line = bytearray()

    def push(self, text: str) -> None:
        self._out += text.encode("ascii")

    @property
    def in_waiting(self) -> int:
        return len(self._out)

    def read(self, size: int = 1, /) -> bytes:
        chunk = bytes(self._out[:size])
        del self._out[:size]
        return chunk

    def write(self, data: bytes, /) -> int:
        for byte in data:
            if byte == ord("\n"):
                self._answer(self._line.decode("ascii"))
                self._line.clear()
            else:
                self._line.append(byte)
        return len(data)

    def close(self) -> None:
        pass

    def _answer(self, line: str) -> None:
        self.lines.append(line)
        word = line.split(" ", 1)[0]
        if self.silent or word == "HB":
            return
        if word == "PING":
            self.push(f"OK PING esp32-rx 0.2.0 proto={self.proto} t=5\n")
        elif word == "STATUS":
            self.push("OK STATUS profile=ELRS rx=CONNECTED lq=100 sent=12\n")
        elif word == "ELRS" and line.split()[1] == "BOGUS":
            self.push("ERR ELRS unknown rate\n")
        else:
            self.push(f"OK {line}\n")


class Clock:
    def __init__(self) -> None:
        self.ns = 0

    def __call__(self) -> int:
        self.ns += 1_000_000  # each read moves time 1 ms, so waits end
        return self.ns


def test_command_returns_its_reply_and_skips_other_lines() -> None:
    esp = FakeEsp32()
    rx = RxLink(esp)
    esp.push("S 100 TENTATIVE\nT 101 C80A08\n")
    assert rx.command("TX ON") == "OK TX ON"
    assert [e.line for e in rx.events] == ["S 100 TENTATIVE"]
    assert rx.counters.telemetry_frames == 1


def test_err_reply_and_silence_raise() -> None:
    with pytest.raises(RxLinkError, match="unknown rate"):
        RxLink(FakeEsp32()).command("ELRS BOGUS")
    with pytest.raises(RxLinkError, match="no reply"):
        RxLink(FakeEsp32(silent=True), clock_ns=Clock()).command("PING", timeout_s=0.05)


def test_ping_checks_the_protocol_version() -> None:
    info = RxLink(FakeEsp32()).ping()
    assert info["proto"] == "2" and info["firmware"] == "0.2.0"
    with pytest.raises(RxLinkError, match="protocol 3"):
        RxLink(FakeEsp32(proto=3)).ping()


def test_status_fields() -> None:
    status = RxLink(FakeEsp32()).status()
    assert status["rx"] == "CONNECTED" and status["sent"] == "12"
    assert parse_fields("OK X a=1 b c=d=e") == {"a": "1", "c": "d=e"}


def test_hold_sends_channels_on_change_and_heartbeats_otherwise() -> None:
    esp = FakeEsp32()
    clock = Clock()
    rx = RxLink(esp, heartbeat_s=0.1, clock_ns=clock)
    channels = RcCommand().channels()
    rx.hold(channels)
    rx.hold(channels)  # unchanged, heartbeat not due
    assert esp.lines == ["CH " + " ".join(map(str, channels))]
    clock.ns += 150_000_000
    rx.hold(channels)
    assert esp.lines[-1] == "HB"
    rx.hold(RcCommand(arm=True).channels())
    assert esp.lines[-1].startswith("CH 1500 1500 1000 1500 2000")
    rx.poll()
    assert len(rx._replies) <= 32  # CH replies never pile up


def test_poll_joins_lines_split_across_reads_and_relays_telemetry() -> None:
    frames: list[bytes] = []
    esp = FakeEsp32()
    rx = RxLink(esp, on_telemetry=lambda _t, f: frames.append(f))
    esp.push("T 1 C8")
    assert rx.poll() == []
    esp.push("0A08\nW 2 watchdog\n")
    events = rx.poll()
    assert frames == [bytes.fromhex("C80A08")]
    assert [e.kind for e in events] == ["W"]


def test_wait_for_event() -> None:
    esp = FakeEsp32()
    rx = RxLink(esp, clock_ns=Clock())
    esp.push("S 1 TENTATIVE\nS 2 CONNECTED\n")
    event = rx.wait_for_event("S", "CONNECTED", timeout_s=0.05)
    assert event is not None and event.line == "S 2 CONNECTED"
    assert rx.wait_for_event("S", "CONNECTED", timeout_s=0.01) is None


def test_channel_map_matches_the_baseline_aux_lines() -> None:
    safe = RcCommand().channels()
    assert len(safe) == 16
    assert safe[:4] == (1500, 1500, 1000, 1500)  # AETR, throttle low
    assert safe[4] == 1000 and safe[5] == 1000  # disarmed, ANGLE
    assert all(v == 1000 for v in safe[6:])
    poshold = RcCommand(arm=True, nav=NavMode.POSHOLD, mode=FlightMode.MANUAL).channels()
    assert poshold[4] == 2000 and poshold[5] == 2000 and poshold[8] == 2000  # CH9
    assert RcCommand(roll=2400, yaw=200).channels()[0::3][:2] == (2000, 1000)
