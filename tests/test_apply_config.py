"""Offline tests of the baseline config tool (SYS-CFG-001, SYS-CFG-002)."""

from datetime import date
from pathlib import Path

import pytest

from harness.apply_config import (
    APPLIED_DIR,
    apply_session,
    build_session,
    check_readback,
    config_files,
    last_writes,
    load_cli_file,
    snapshot_path,
    target_name,
)
from harness.fc_cli import CliError, CliSession
from tests.fake_cli import FakeCli


def session(fake: FakeCli) -> CliSession:
    cli = CliSession(fake, timeout_s=0.5, quiet_s=0.0)
    cli.enter()
    return cli


def test_repository_files_build_one_session() -> None:
    commands = build_session(config_files("esp32"))
    assert commands[:2] == ["defaults noreboot", "batch start"]
    assert commands[-1] == "batch end"
    assert "save" not in commands
    assert commands.count("defaults noreboot") == 1
    # The receiver file comes after the base file, so its serial lines win.
    assert commands.index("serial 5 64 115200 115200 0 115200") > commands.index("map AETR")
    assert "aux 0 0 0 1700 2100" in commands


def test_every_variant_file_loads() -> None:
    names = [p.stem for p in (config_files("elrs")[0].parent / "variants").glob("*.txt")]
    assert names
    assert len(config_files("elrs", names)) == 3 + len(names)
    for name in names:
        build_session(config_files("elrs", [name]))


def test_unknown_commands_are_refused(tmp_path: Path) -> None:
    bad = tmp_path / "bad.txt"
    bad.write_text("# comment\nset a = 1\nresource MOTOR 1 B06\n")
    with pytest.raises(ValueError, match="unsupported command 'resource MOTOR 1 B06'"):
        load_cli_file(bad)


def test_defaults_must_come_first_and_only_once(tmp_path: Path) -> None:
    first, second = tmp_path / "a.txt", tmp_path / "b.txt"
    first.write_text("set a = 1\n")
    second.write_text("defaults noreboot\nset b = 2\n")
    with pytest.raises(ValueError, match="must start with"):
        build_session([first])
    first.write_text("defaults noreboot\nset a = 1\n")
    with pytest.raises(ValueError, match="only once"):
        build_session([first, second])


def test_missing_variant_is_reported() -> None:
    with pytest.raises(ValueError, match="missing config files"):
        config_files("esp32", ["no-such-variant"])


COMMANDS = [
    "defaults noreboot",
    "batch start",
    "set name = HITL_SURFWING",
    "set fw_turn_assist_pitch_gain = 0.300",
    "feature GPS",
    "map AETR",
    "serial 5 64 115200 115200 0 115200",
    "aux 0 0 0 1700 2100",
    "mmix reset",
    "mmix 0 1.000 0.000 0.000 0.000",
    "smix reset",
    "smix 0 1 0 50 0 -1",
    "batch end",
]


def test_apply_reads_everything_back_then_saves() -> None:
    fake = FakeCli()
    assert apply_session(session(fake), COMMANDS, report=lambda _: None)
    assert fake.saved and not fake.exited
    assert fake.settings["name"] == "HITL_SURFWING"
    assert fake.tables["mmix"][0] == "mmix  0  1.000  0.000  0.000  0.000"
    assert "get fw_turn_assist_pitch_gain" in fake.commands


def test_value_that_does_not_stick_blocks_the_save() -> None:
    fake = FakeCli(frozen_settings={"name": "OLD"})
    messages: list[str] = []
    assert not apply_session(session(fake), COMMANDS, report=messages.append)
    assert fake.exited and not fake.saved
    assert any("name: wrote 'HITL_SURFWING'" in m for m in messages)


def test_readback_reports_table_and_feature_mismatches() -> None:
    fake = FakeCli()
    cli = session(fake)
    for cmd in ("aux 0 0 0 1700 2000", "feature OSD", "map TAER"):
        cli.run(cmd)
    problems = check_readback(cli, ["aux 0 0 0 1700 2100", "feature GPS", "map AETR"])
    assert len(problems) == 3
    assert "reads back as 'aux 0 0 0 1700 2000'" in problems[0]


def test_safehome_and_fwapproach_read_back() -> None:
    commands = ["safehome 0 1 349130632 -834605710", "fwapproach 0 5000 0 0 40 0 0"]
    fake = FakeCli()
    cli = session(fake)
    for cmd in commands:
        cli.run(cmd)
    assert check_readback(cli, commands) == []

    # Firmware built without autoland rejects the command: nothing is saved.
    no_autoland = FakeCli()
    del no_autoland.tables["fwapproach"]
    with pytest.raises(CliError):
        apply_session(session(no_autoland), commands, report=lambda _: None)
    assert no_autoland.exited and not no_autoland.saved


@pytest.mark.parametrize("variant", ["geozone-circle", "geozone-ceiling", "geozone-hold"])
def test_a_fence_reads_back_corner_by_corner(variant: str) -> None:
    commands = load_cli_file(Path(f"configs/inav/variants/{variant}.txt"))
    fence = [c for c in last_writes(commands) if not c.startswith("set ")]
    assert len(fence) == 4  # both corners, not just the last
    fake = FakeCli()
    fake.tables |= {"geozone": {}, "geozone vertex": {}}
    cli = session(fake)
    for cmd in commands:
        cli.run(cmd)
    assert check_readback(cli, commands) == []
    fake.tables["geozone vertex"][0] = "geozone vertex 0 0 0 0"
    assert len(check_readback(cli, commands)) == 1

    stock = FakeCli()  # INAV on a 512 KB board has no geozones
    with pytest.raises(CliError):
        apply_session(session(stock), commands, report=lambda _: None)
    assert stock.exited and not stock.saved


def test_a_variant_overrides_the_baseline_and_still_saves() -> None:
    # The baseline sets nav_rth_allow_landing = NEVER, the variant ALWAYS:
    # only the last write is read back (this failed on the bench, 17 Dec 2026).
    fake = FakeCli()
    commands = build_session(config_files("esp32", ["autoland-ge99"]))
    assert "set nav_rth_allow_landing = NEVER" in commands
    assert apply_session(session(fake), commands, report=lambda _: None)
    assert fake.saved
    assert fake.settings["nav_rth_allow_landing"] == "ALWAYS"


def test_autoland_variant_loads() -> None:
    commands = build_session(config_files("esp32", ["autoland-ge99"]))
    assert "safehome 0 1 349130632 -834605710" in commands
    assert "fwapproach 8 5000 0 0 40 0 0" in commands  # a mission's LAND waypoint
    assert "set nav_rth_allow_landing = ALWAYS" in commands


def test_numbers_compare_by_value() -> None:
    fake = FakeCli()
    cli = session(fake)
    cli.run("set fw_turn_assist_pitch_gain = 0.3")
    assert check_readback(cli, ["set fw_turn_assist_pitch_gain = 0.300"]) == []


def test_snapshot_named_after_target_and_date() -> None:
    assert target_name("# INAV/SKYSTARSF722HDPRO 10.0.0 Sep 28 2026") == "SKYSTARSF722HDPRO"
    assert target_name("garbage") == "fc"
    path = snapshot_path("FAKETARGET", date(2000, 1, 2))
    assert path == APPLIED_DIR / "2000-01-02-faketarget.txt"


def test_radio_variant_needs_the_elrs_receiver() -> None:
    with pytest.raises(ValueError, match="--rx elrs"):
        config_files("esp32", ["radio-inav-fw"])


def test_radio_variant_replaces_every_baseline_switch() -> None:
    base = [c for c in build_session(config_files("elrs")) if c.startswith("aux")]
    both = last_writes(build_session(config_files("elrs", ["radio-inav-fw"])))
    aux = [c for c in both if c.startswith("aux")]
    assert len(aux) == len(base) == 9
    assert not any(c.split()[2] == "27" for c in aux)  # no FAILSAFE switch


def test_no_variant_asks_for_more_than_two_servos() -> None:
    """The bench FC has two servo outputs beside the motor; INAV will not arm with more."""
    folder = config_files("elrs")[0].parent / "variants"
    for name in [p.stem for p in folder.glob("*.txt")]:
        rows = [c.split() for c in last_writes(build_session(config_files("elrs", [name])))]
        servos = {int(r[2]) for r in rows if r[0] == "smix" and len(r) > 3}
        assert max(servos) - min(servos) < 2, name
