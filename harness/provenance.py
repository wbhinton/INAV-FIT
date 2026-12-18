"""What a run was made with: harness commit and FC configuration (SYS-LOG-001, SYS-CFG-002).

Every run's ``summary.json`` and every suite's ``summary.md`` record the
harness commit (with a note if the working tree had uncommitted changes) and
the newest ``configs/applied/`` snapshot, the ``diff all`` the FC was last
set to. A suite can also read ``diff all`` from the FC and compare it with
that snapshot before the first run (``pixi run suite --check-config``).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

__all__ = ["APPLIED_DIR", "compare_diffs", "git", "harness_commit", "last_applied_config"]

ROOT = Path(__file__).resolve().parents[1]
APPLIED_DIR = ROOT / "configs" / "applied"
#: INAV measures these at startup and stores them itself (``gyro.c``,
#: ``navigation_pos_estimator.c``): they change without anyone applying a config.
SELF_CALIBRATED = ("gyro_zero_x", "gyro_zero_y", "gyro_zero_z", "ins_gravity_cmss")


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


def _settings(diff: str) -> list[str]:
    """The command lines of a ``diff all``: comments, blanks, spacing and the
    FC's own startup calibration dropped."""
    lines = (" ".join(raw.split()) for raw in diff.replace("\r", "").splitlines())
    own = tuple(f"set {name} =" for name in SELF_CALIBRATED)
    return [line for line in lines if line and not line.startswith(("#", *own))]


def compare_diffs(expected: str, actual: str) -> list[str]:
    """Lines only in one of two ``diff all`` outputs, ``-`` expected and ``+`` actual."""
    want, got = _settings(expected), _settings(actual)
    missing = [f"- {line}" for line in want if line not in got]
    extra = [f"+ {line}" for line in got if line not in want]
    return missing + extra
