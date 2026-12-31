"""Apply the INAV-FIT baseline configuration to the FC through the CLI.

The commands come from the versioned files in ``configs/inav/`` (SYS-CFG-001):
``00-base-hitl.txt``, ``10-nav-default.txt``, one receiver file from ``rx/``
and any number of ``variants/``. They are joined into one CLI session with a
single ``save``, as the setup guide describes, so a manual paste and this tool
give the same board.

Steps:

1. Connect over MSP, check the FC runs INAV and is disarmed.
2. Show the plan and ask the owner to confirm (``--yes`` skips this).
3. Enter the CLI, send every command. The first is ``defaults noreboot``,
   which wipes the FC's settings in RAM (nothing is written until ``save``).
4. Read every ``set``, ``aux``, ``serial``, ``feature``, ``map``, ``mmix``,
   ``smix``, ``safehome`` and ``fwapproach`` back; ``save`` only if all of
   them read back as written, otherwise leave without saving (the FC keeps
   its old settings).
5. After the reboot, reconnect and store ``diff all`` under
   ``configs/applied/<date>-<target>.txt``: the configuration index entry
   that runs point to (SYS-CFG-002).

Run: ``pixi run apply-config --port COM11 --rx esp32``
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

from bridge.serial_link import MspSerialLink, identify_fc
from harness.fc_cli import CliError, CliSession
from harness.set_rx import _open, check_disarmed

__all__ = [
    "APPLIED_DIR",
    "CONFIG_DIR",
    "build_session",
    "check_readback",
    "config_files",
    "load_cli_file",
    "main",
    "read_diff_all",
]

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "configs" / "inav"
APPLIED_DIR = ROOT / "configs" / "applied"
BASE_FILES = ("00-base-hitl.txt", "10-nav-default.txt")

DEFAULTS = "defaults noreboot"
# Session control lines in the files; the tool adds its own batch and save.
SESSION_LINES = frozenset({"save", "batch start", "batch end"})
COMMANDS = frozenset(
    {
        "set",
        "aux",
        "serial",
        "feature",
        "map",
        "mmix",
        "smix",
        "safehome",
        "fwapproach",
        "geozone",
    }
)


def _normalise(line: str) -> str:
    return " ".join(line.split())


def load_cli_file(path: Path) -> list[str]:
    """The commands of one CLI file: comments, blank and session lines dropped.

    Raises ``ValueError`` on a command the tool cannot read back, so nothing
    is ever applied unchecked.
    """
    commands = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = _normalise(raw)
        if not line or line.startswith("#") or line in SESSION_LINES:
            continue
        if line != DEFAULTS and line.split()[0] not in COMMANDS:
            raise ValueError(f"{path.name}:{number}: unsupported command {line!r}")
        commands.append(line)
    return commands


def config_files(receiver: str, variants: Sequence[str] = ()) -> list[Path]:
    """The files to apply, in order: base, nav defaults, receiver, variants.

    ``radio-*`` variants change the channel map to a hand-held transmitter's,
    so they are refused with the ESP32-S3, which sends the harness's map.
    """
    radios = [name for name in variants if name.startswith("radio-")]
    if radios and receiver != "elrs":
        raise ValueError(f"{radios[0]} is for hand flying: use it with --rx elrs")
    files = [CONFIG_DIR / name for name in BASE_FILES]
    files.append(CONFIG_DIR / "rx" / f"rx-{receiver}.txt")
    files += [CONFIG_DIR / "variants" / f"{name}.txt" for name in variants]
    missing = [str(f) for f in files if not f.is_file()]
    if missing:
        raise ValueError("missing config files: " + ", ".join(missing))
    return files


def build_session(files: Sequence[Path]) -> list[str]:
    """One session: ``defaults noreboot`` first, then a batch of every command.

    ``defaults noreboot`` must be the first command of the first file and
    appear nowhere else: anywhere later it would wipe what came before.
    """
    commands = [cmd for f in files for cmd in load_cli_file(f)]
    if not commands or commands[0] != DEFAULTS:
        raise ValueError(f"{files[0].name} must start with '{DEFAULTS}'")
    if DEFAULTS in commands[1:]:
        raise ValueError(f"'{DEFAULTS}' may appear only once, at the start")
    return [DEFAULTS, "batch start", *commands[1:], "batch end"]


def _same_value(a: str, b: str) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-6
    except ValueError:
        return a.strip().upper() == b.strip().upper()


def _same_tokens(written: str, listed: str) -> bool:
    """A table line reads back if its tokens match, numerically, as a prefix
    of the listed line (INAV may print extra trailing fields)."""
    w, got = written.split(), listed.split()
    return len(got) >= len(w) and all(_same_value(x, y) for x, y in zip(w, got, strict=False))


def _key_words(words: Sequence[str]) -> int:
    """How many words name a table row: ``geozone vertex <zone> <corner>`` has four."""
    return 4 if words[:2] == ["geozone", "vertex"] else 2


def _target(cmd: str) -> str:
    """What a command writes: a setting name, a table row, a feature or the map.
    A later command with the same target overrides an earlier one."""
    words = cmd.split()
    if words[0] == "set":
        return "set " + cmd[4:].partition("=")[0].strip().lower()
    if words[0] == "map":
        return "map"
    return " ".join(words[: _key_words(words)])


def last_writes(commands: Sequence[str]) -> list[str]:
    """The commands that decide the final state: the last one per target,
    in order (a variant overrides the baseline)."""
    final = {_target(cmd): cmd for cmd in commands if cmd.split()}
    return list(final.values())


def check_readback(cli: CliSession, commands: Sequence[str]) -> list[str]:
    """Read back every applied command; return one message per mismatch.

    Only the last write to each setting or table row is checked.
    """
    commands = last_writes(commands)
    problems: list[str] = []
    listings: dict[str, list[str]] = {}

    def listing(name: str) -> list[str]:
        if name not in listings:
            listings[name] = [_normalise(line) for line in cli.run(name).splitlines()]
        return listings[name]

    for cmd in commands:
        words = cmd.split()
        kind = words[0]
        if cmd in (DEFAULTS, "batch start", "batch end") or words[1:] == ["reset"]:
            continue
        if kind == "set":
            name, _, value = cmd[4:].partition("=")
            name, value = name.strip(), value.strip()
            got = cli.run(f"get {name}").splitlines()
            line = next((_normalise(x) for x in got if x.strip().startswith(f"{name} =")), "")
            if not _same_value(line.partition("=")[2], value):
                problems.append(f"{name}: wrote {value!r}, reads {line or 'nothing'!r}")
        elif kind == "feature":
            enabled = " ".join(listing("feature")).split()
            if words[1] not in enabled:
                problems.append(f"feature {words[1]} is not enabled")
        elif kind == "map":
            if not any(words[1] in line for line in listing("map")):
                problems.append(f"map {words[1]} not set")
        else:  # aux, serial, mmix, smix, safehome, fwapproach, geozone: one row each, by index
            n = _key_words(words)
            table = " ".join(words[: n // 2])
            rows = [x for x in listing(table) if x.split()[:n] == words[:n]]
            if not any(_same_tokens(cmd, row) for row in rows):
                problems.append(f"{cmd!r} reads back as {rows[0] if rows else 'nothing'!r}")
    return problems


def apply_session(
    cli: CliSession,
    commands: Sequence[str],
    report: Callable[[str], None] = print,
) -> bool:
    """Send the commands, read them back and save. Returns True if saved.

    Every path ends the CLI session, so the FC always reboots; without a
    ``save`` it reboots with its old settings.
    """
    try:
        for cmd in commands:
            cli.run(cmd)
        problems = check_readback(cli, commands)
        if problems:
            for problem in problems:
                report(f"  read-back: {problem}")
            report("Not saved: the FC reboots with its old settings.")
            cli.exit()
            return False
        cli.save()
        return True
    finally:
        if cli.active:
            cli.exit()


def target_name(diff: str) -> str:
    """The INAV target from a ``diff all`` header (``# INAV/<TARGET> 10.0.0 ...``)."""
    match = re.search(r"INAV/(\S+)", diff)
    return match.group(1) if match else "fc"


def snapshot_path(target: str, today: date) -> Path:
    """``configs/applied/<date>-<target>.txt``, with a suffix if taken."""
    stem = f"{today.isoformat()}-{target.lower()}"
    path = APPLIED_DIR / f"{stem}.txt"
    n = 2
    while path.exists():
        path = APPLIED_DIR / f"{stem}-{n}.txt"
        n += 1
    return path


def read_diff_all(port: str, after_reboot: bool = False) -> str:
    """``diff all`` through the CLI. Leaving the CLI reboots the FC (and ends HITL mode)."""
    return _diff_all(port, after_reboot)


def _diff_all(port: str, after_reboot: bool = True) -> str:
    if after_reboot:
        time.sleep(2.0)  # let the FC drop the old USB port before reopening
    transport = _open(port, wait_s=20.0 if after_reboot else 0.0)
    try:
        time.sleep(1.0)  # INAV ignores the CLI until it has finished booting
        cli = CliSession(transport, timeout_s=10.0)
        cli.enter()
        try:
            return cli.run("diff all")
        finally:
            cli.exit()
    finally:
        transport.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Apply the INAV-FIT baseline (configs/inav/) to the FC and save it."
    )
    parser.add_argument("--port", required=True, help="FC COM port, e.g. COM11")
    parser.add_argument("--rx", required=True, choices=["esp32", "elrs"], help="receiver file")
    parser.add_argument("--variant", action="append", default=[], help="variant file stem")
    parser.add_argument("--yes", action="store_true", help="apply without asking")
    args = parser.parse_args(argv)

    files = config_files(args.rx, args.variant)
    commands = build_session(files)
    print("Files, in order:")
    for f in files:
        print(f"  {f.relative_to(ROOT)}")
    print(f"{len(commands)} commands, starting with '{DEFAULTS}' (wipes every setting).")

    transport = _open(args.port, wait_s=0.0)
    try:
        link = MspSerialLink(transport)
        link.drain_input()
        info = identify_fc(link)
        if info.get("variant") != "INAV":
            print(f"Not an INAV FC: {info}", file=sys.stderr)
            return 1
        print(f"FC: INAV {info.get('version', '?')} {info.get('build', '')}".rstrip())
        check_disarmed(link)
        if not args.yes:
            answer = input("Wipe the FC's settings and apply these files? Type 'yes': ")
            if answer.strip().lower() != "yes":
                print("Aborted; nothing sent.")
                return 2
        cli = CliSession(transport, timeout_s=10.0)
        cli.enter()
        saved = apply_session(cli, commands)
    except (CliError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        transport.close()
    if not saved:
        return 1
    print("Saved; every setting read back as written. The FC is rebooting.")

    diff = _diff_all(args.port)
    out = snapshot_path(target_name(diff), date.today())
    out.write_text(diff.replace("\r", "") + "\n", encoding="utf-8")
    print(f"diff all stored: {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
