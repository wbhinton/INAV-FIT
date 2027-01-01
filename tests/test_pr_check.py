"""The search for existing INAV fixes: which branches touch the code of a planned one (D-071)."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.pr_check import changed_in, commits, find_remote, git, main, overlap, plain

CODE = """int speed = 0;

void setSpeed(int value)
{
    int unused = 1;
    speed = value;
}
"""


def commit(repo: Path, name: str, text: str, message: str) -> None:
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "base")
    commit(tmp_path, "nav.c", CODE, "start")
    git(tmp_path, "checkout", "-qb", "their-fix")
    commit(tmp_path, "nav.c", CODE.replace("unused = 1", "unused = 2"), "their fix")
    git(tmp_path, "checkout", "-q", "base")
    commit(tmp_path, "other.c", CODE, "the base moves on")
    return tmp_path


def test_a_branch_that_changes_the_function_is_found(repo: Path) -> None:
    found = overlap(repo, "base", "their-fix", ["nav.c"], ["setSpeed", "speed", "getSpeed"])
    assert found is not None
    assert found.files == ("nav.c",)
    assert found.code == ("setSpeed",)  # named only in the head of the hunk


def test_what_the_base_changed_since_is_not_the_branch(repo: Path) -> None:
    assert overlap(repo, "base", "their-fix", ["other.c"], []) is None


def test_commits_can_be_narrowed_to_the_code(repo: Path) -> None:
    def subjects(*code: str) -> list[str]:
        found = commits(repo, ["their-fix"], ["nav.c"], code, 30)
        return [line.split(" ", 2)[2] for line in found]

    assert subjects() == ["their fix", "start"]
    assert subjects("unused") == ["their fix", "start"]
    assert subjects("speed") == ["start"]


def test_a_longer_file_name_is_another_file() -> None:
    diff = "diff --git a/crsf.cpp b/crsf.cpp\n@@ -1 +1 @@\n-a\n+b\n"
    assert changed_in(diff, ["crsf.c"], []) is None
    assert changed_in(diff, ["crsf.cpp"], ["b"]) is not None


@pytest.mark.parametrize("url", ["https://github.com/iNavFlight/inav.git",
                                 "git@github.com:iNavFlight/inav.git"])  # fmt: skip
def test_the_remote_is_inav_not_a_fork(repo: Path, url: str) -> None:
    git(repo, "remote", "add", "origin", "git@github.com:someone/inav.git")
    with pytest.raises(RuntimeError):
        find_remote(repo)
    git(repo, "remote", "add", "upstream", url)
    assert find_remote(repo) == "upstream"


def test_a_clone_that_is_missing_is_an_error_not_good_news(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--words", "x", "--file", "a.c", "--repo", str(tmp_path / "none")]) == 1
    assert "Not checked" in capsys.readouterr().err


def test_a_title_cannot_make_a_link() -> None:
    assert plain("a | [b](c) <d>") == "a    b (c)  d "
