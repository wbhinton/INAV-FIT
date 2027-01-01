"""Comparing a script's result on two SITL builds (D-069), without SITL."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness import sitl_check
from harness.sitl_check import FAILED, judge, main


@pytest.mark.parametrize(
    ("without", "with_fix", "code"),
    [(1, 0, 0), (0, 0, 1), (1, 1, 1), (0, 1, 1), (2, 0, FAILED), (1, 2, FAILED), (-1, 0, FAILED)],
)
def test_only_a_defect_that_goes_away_counts(without: int, with_fix: int, code: int) -> None:
    assert judge(without, with_fix)[0] == code


def test_each_build_gets_its_own_port_and_both_are_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    files = [tmp_path / name for name in ("old.exe", "new.exe", "script.py")]
    for path in files:
        path.write_bytes(b"")
    ports: list[int] = []

    def run(sitl: Path, script: Path, port: int) -> tuple[int, str]:
        ports.append(port)
        return (1, "broken") if sitl.name == "old.exe" else (0, "fine")

    monkeypatch.setattr(sitl_check, "run_on_sitl", run)
    assert main([str(path) for path in files]) == 0
    assert len(set(ports)) == 2
    out = capsys.readouterr().out
    assert out.index("broken") < out.index("fine") < out.index("gone with it")


def test_refuses_a_missing_build(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main([str(tmp_path / "no.exe")] * 3)
