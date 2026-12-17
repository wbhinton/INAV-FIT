"""Offline tests of the INAV CLI session and the receiver switch (SYS-CFG-001)."""

from pathlib import Path

import pytest

from bridge.fc_status import ARMED
from bridge.serial_link import MspSerialLink
from harness.fc_cli import CliError, CliSession
from harness.set_rx import (
    RX_DIR,
    Change,
    Outcome,
    apply_receiver,
    check_disarmed,
    load_rx_commands,
    parse_serial_lines,
    plan_changes,
)
from tests.fake_cli import FakeCli
from tests.fake_fc import FakeFc

ELRS_ACTIVE = {
    0: "serial 0 64 115200 115200 0 115200",
    1: "serial 1 2 115200 115200 0 115200",
    5: "serial 5 0 115200 115200 0 115200",
    20: "serial 20 1 115200 115200 0 115200",
}
ESP32_LINES = [
    "serial 0 0 115200 115200 0 115200",
    "serial 5 64 115200 115200 0 115200",
]


def session(fake: FakeCli) -> CliSession:
    cli = CliSession(fake, timeout_s=0.5, quiet_s=0.0)
    cli.enter()
    return cli


def test_receiver_files_hold_only_serial_lines() -> None:
    assert load_rx_commands(RX_DIR / "rx-esp32.txt") == ESP32_LINES
    assert load_rx_commands(RX_DIR / "rx-elrs.txt") == [
        "serial 0 64 115200 115200 0 115200",
        "serial 5 0 115200 115200 0 115200",
    ]


def test_receiver_file_with_other_commands_is_refused(tmp_path: Path) -> None:
    bad = tmp_path / "rx-bad.txt"
    bad.write_text("# comment\nserial 5 64 115200 115200 0 115200\nset failsafe_delay = 1\n")
    with pytest.raises(ValueError, match="only 'serial' lines"):
        load_rx_commands(bad)


def test_cli_run_strips_echo_and_prompt() -> None:
    cli = session(FakeCli(ELRS_ACTIVE))
    assert parse_serial_lines(cli.run("serial")) == ELRS_ACTIVE


def test_cli_rejected_command_raises() -> None:
    cli = session(FakeCli())
    with pytest.raises(CliError, match="rejected"):
        cli.run("sreial")


def test_cli_without_prompt_times_out() -> None:
    cli = CliSession(FakeFc(), timeout_s=0.05, quiet_s=0.0)  # an FC that never enters CLI
    with pytest.raises(CliError, match="no CLI prompt"):
        cli.enter()


def test_plan_lists_only_ports_that_differ() -> None:
    assert plan_changes(ELRS_ACTIVE, ESP32_LINES) == [
        Change(0, ELRS_ACTIVE[0], ESP32_LINES[0]),
        Change(5, ELRS_ACTIVE[5], ESP32_LINES[1]),
    ]
    applied = ELRS_ACTIVE | {0: ESP32_LINES[0], 5: ESP32_LINES[1]}
    assert plan_changes(applied, ESP32_LINES) == []


def test_apply_saves_after_confirm_and_read_back() -> None:
    fake = FakeCli(ELRS_ACTIVE)
    outcome = apply_receiver(session(fake), ESP32_LINES, lambda _c: True, report=lambda _s: None)
    assert outcome is Outcome.SAVED
    assert fake.saved and not fake.exited
    assert fake.ports[0] == ESP32_LINES[0] and fake.ports[5] == ESP32_LINES[1]
    assert fake.ports[20] == ELRS_ACTIVE[20]  # the MSP port is never touched


def test_apply_without_confirm_exits_unsaved() -> None:
    fake = FakeCli(ELRS_ACTIVE)
    outcome = apply_receiver(session(fake), ESP32_LINES, lambda _c: False, report=lambda _s: None)
    assert outcome is Outcome.ABORTED
    assert fake.exited and not fake.saved
    assert fake.commands == ["serial", "exit"]


def test_apply_when_already_set_exits_unsaved() -> None:
    fake = FakeCli(ELRS_ACTIVE | {0: ESP32_LINES[0], 5: ESP32_LINES[1]})
    asked: list[list[Change]] = []

    def confirm(changes: list[Change]) -> bool:
        asked.append(changes)
        return True

    outcome = apply_receiver(session(fake), ESP32_LINES, confirm, report=lambda _s: None)
    assert outcome is Outcome.UNCHANGED
    assert not asked and fake.exited and not fake.saved


def test_apply_with_bad_read_back_does_not_save() -> None:
    fake = FakeCli(ELRS_ACTIVE, ignore_serial_writes=True)
    with pytest.raises(CliError, match="read-back"):
        apply_receiver(session(fake), ESP32_LINES, lambda _c: True, report=lambda _s: None)
    assert fake.exited and not fake.saved


def test_check_disarmed() -> None:
    fc = FakeFc()
    check_disarmed(MspSerialLink(fc))
    fc.arming_flags |= ARMED
    with pytest.raises(RuntimeError, match="ARMED"):
        check_disarmed(MspSerialLink(fc))
