"""What a run was made with: harness commit and FC configuration (SYS-LOG-001, SYS-CFG-002).

Every run's ``summary.json`` and every suite's ``summary.md`` record the
harness commit (with a note if the working tree had uncommitted changes) and
the newest ``configs/applied/`` snapshot, the ``diff all`` the FC was last
set to. A suite can also read ``diff all`` from the FC and compare it with
that snapshot before the first run (``pixi run suite --check-config``).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

__all__ = ["APPLIED_DIR", "compare_diffs", "git", "harness_commit", "last_applied_config",
           "setting"]  # fmt: skip

ROOT = Path(__file__).resolve().parents[1]
APPLIED_DIR = ROOT / "configs" / "applied"
#: INAV measures these at startup and stores them itself (``gyro.c``,
#: ``navigation_pos_estimator.c``): they change without anyone applying a config.
SELF_CALIBRATED = ("gyro_zero_x", "gyro_zero_y", "gyro_zero_z", "ins_gravity_cmss")

#: A mission upload is stored too, and clears the approach slots of mission LAND
#: waypoints (8 and up). Each mission run uploads and reads back its own mission.
MISSION_LINE = re.compile(r"wp \d|fwapproach ([89]|\d\d) ")


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, check=False,
                              timeout=10, cwd=ROOT).stdout.strip()  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return "?"


def harness_commit() -> str:
    """Short commit hash, with " (uncommitted changes)" if the tree is dirty."""
    dirty = " (uncommitted changes)" if git("status", "--porcelain") else ""
    return git("rev-parse", "--short", "HEAD") + dirty


def last_applied_config(applied_dir: Path = APPLIED_DIR) -> Path | None:
    """The newest snapshot by name (dated, with -2, -3 ... suffixes), not mtime."""

    def key(p: Path) -> tuple[str, int]:
        stem = p.stem
        base, _, n = stem.rpartition("-")
        return (base, int(n)) if n.isdigit() and base[-1:].isalpha() else (stem, 1)

    files = [p for p in applied_dir.glob("*.txt") if "before" not in p.stem]
    return max(files, key=key) if files else None


def setting(diff: str, name: str) -> str | None:
    """The value of ``set <name> = ...`` in a ``diff all``; None if at its default."""
    for line in _settings(diff):
        key, _, value = line.removeprefix("set ").partition("=")
        if line.startswith("set ") and key.strip() == name:
            return value.strip()
    return None


def _settings(diff: str) -> list[str]:
    """The command lines of a ``diff all``: comments, blanks, spacing, the
    FC's own startup calibration and uploaded missions dropped."""
    lines = (" ".join(raw.split()) for raw in diff.replace("\r", "").splitlines())
    skip = ("#", *(f"set {name} =" for name in SELF_CALIBRATED))
    return [x for x in lines if x and not x.startswith(skip) and not MISSION_LINE.match(x)]


def compare_diffs(expected: str, actual: str) -> list[str]:
    """Lines only in one of two ``diff all`` outputs, ``-`` expected and ``+`` actual."""
    want, got = _settings(expected), _settings(actual)
    missing = [f"- {line}" for line in want if line not in got]
    extra = [f"+ {line}" for line in got if line not in want]
    return missing + extra
