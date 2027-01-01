"""Run a reproduction script on two SITL builds of INAV: without a fix and with it (D-069).

INAV's SITL is the firmware built as a program for the PC. Here it stands in for the flight
controller in a bench script from ``docs/problem-reports/repro/``, so that a defect and its
fix can be shown without our rig (D-055). Nothing is flown, and no result of it counts for a
test case. What needs a real board (USB, UART timing, drivers) does not show in SITL.

The script must take the port as its only argument, also as ``socket://HOST:PORT``, and exit
with 0 when the defect is gone, 1 when it is there, and anything else when it could not run.

Run: ``pixi run sitl-check WITHOUT_FIX.exe WITH_FIX.exe SCRIPT.py``
Exit code: 0 if the defect shows without the fix and not with it, 1 if not, 2 if a run failed.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path

from bridge.serial_link import MSP_FC_VARIANT, MspSerialLink

__all__ = ["judge", "main", "run_on_sitl"]

BASE_PORTS = (5860, 5960)  # SITL's UART1; the others follow. 5760 is its default
START_S = 20.0
SCRIPT_S = 300.0
FAILED = 2


def judge(without: int, with_fix: int) -> tuple[int, str]:
    """Our exit code and a sentence, from the two exit codes of the script."""
    if not {without, with_fix} <= {0, 1}:
        return FAILED, "a run failed: nothing is shown"
    match without, with_fix:
        case 1, 0:
            return 0, "the defect shows without the fix and is gone with it"
        case 0, 0:
            return 1, "the defect does not show in either build"
        case 1, 1:
            return 1, "the defect shows in both builds"
        case _:
            return 1, "the defect shows only WITH the fix: are the builds swapped?"


def _wait_for(port: int) -> None:
    """Until INAV answers: on a first start its port opens some seconds before that."""
    import serial  # as in bridge.serial_link

    end = time.monotonic() + START_S
    while time.monotonic() < end:
        with suppress(OSError):  # SerialException: not listening yet, or dropped us
            transport = serial.serial_for_url(f"socket://127.0.0.1:{port}", timeout=0.05)
            with MspSerialLink(transport) as link:
                if link.request(MSP_FC_VARIANT) is not None:
                    return
        time.sleep(0.2)
    raise RuntimeError(f"no answer from SITL on port {port}")


def run_on_sitl(sitl: Path, script: Path, port: int) -> tuple[int, str]:
    """The script's exit code and output, on a SITL with settings of its own."""
    with tempfile.TemporaryDirectory(prefix="sitl-", ignore_cleanup_errors=True) as folder:
        # SITL restarts as a new process, which we cannot follow: a name nobody else uses
        # lets us stop that one and no other. Its DLLs must stand beside it.
        program = Path(folder) / f"sitl-{uuid.uuid4().hex[:12]}.exe"
        shutil.copy(sitl, program)
        for dll in sitl.parent.glob("*.dll"):
            shutil.copy(dll, folder)
        try:
            subprocess.Popen(
                [str(program), "--path=eeprom.bin", f"--tcpbaseport={port}"],
                cwd=folder,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            _wait_for(port)
            run = subprocess.run(
                [sys.executable, str(script), f"socket://127.0.0.1:{port}"],
                capture_output=True,
                text=True,
                timeout=SCRIPT_S,
                check=False,
            )
            # Python also exits with 1 when a script crashes: that shows nothing.
            code = FAILED if "Traceback (most recent call last)" in run.stderr else run.returncode
            return code, run.stdout + run.stderr
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            return FAILED, str(exc)
        finally:
            subprocess.run(
                ["taskkill", "/F", "/IM", program.name], capture_output=True, check=False
            )
            time.sleep(0.5)  # Windows lets go of the files


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One script on SITL without and with a fix.")
    parser.add_argument("without_fix", type=Path)
    parser.add_argument("with_fix", type=Path)
    parser.add_argument("script", type=Path)
    args = parser.parse_args(argv)
    builds: tuple[Path, Path] = (args.without_fix, args.with_fix)
    for path in (*builds, args.script):
        if not path.is_file():
            parser.error(f"no file {path}")
    with ThreadPoolExecutor(2) as pool:
        runs = list(pool.map(run_on_sitl, builds, (args.script, args.script), BASE_PORTS))
    for name, build, (code, output) in zip(("WITHOUT", "WITH"), builds, runs, strict=True):
        print(f"=== {name} the fix: {build}\n{output.rstrip()}\nexit code {code}\n")
    code, verdict = judge(runs[0][0], runs[1][0])
    print(f"Result: {verdict}")
    return code


if __name__ == "__main__":
    sys.exit(main())
