"""Has somebody already fixed this? Run before writing a fix for INAV and before posting (D-071).

Looks in three places, because two people seldom describe one defect in the same words:

1. GitHub's search, for issues and pull requests in any state that use the given words.
2. The code of every open pull request: which of them change the same files, and the same functions?
3. The newest commits on INAV's branches that touch those files: it may be fixed already.

It only reads, and posts nothing. In the INAV clone it updates the remote's branches and keeps the
pull requests under ``refs/pr-check/``; the clone's own branches and files stay as they are.
A list without hits is no proof: read ``docs/inav-issues.md``, "Before writing a fix".

Run: ``pixi run pr-check --words "crsf telemetry" --file src/main/telemetry/crsf.c
--code handleCrsfTelemetry``
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

__all__ = ["Overlap", "changed_in", "commits", "find_remote", "main", "overlap", "plain"]

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "runs" / "pr-check"
API = "https://api.github.com"
INAV = "iNavFlight/inav"
PAGE = 100
MAX_PAGES = 6
MAX_WORDS = 8  # GitHub allows 10 searches a minute without a login
REFS = "refs/pr-check"


@dataclass(frozen=True, slots=True)
class Overlap:
    files: tuple[str, ...]
    code: tuple[str, ...]  # the asked names that stand in the changed lines or their function


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)  # fmt: skip
    if done.returncode:
        raise RuntimeError(f"git {args[0]}: {done.stderr.strip()[:300]}")
    return done.stdout


def find_remote(repo: Path) -> str:
    """The name of the clone's remote that is INAV itself, not a fork."""
    for line in git(repo, "remote", "-v").splitlines():
        name, url, *_ = line.split()
        if re.search(rf"[/:]{INAV}(\.git)?$", url, re.IGNORECASE):
            return name
    raise RuntimeError(f"{repo} has no remote for {INAV}")


def changed_in(diff: str, files: Sequence[str], code: Sequence[str]) -> Overlap | None:
    """What a ``git diff -U0`` has in common with the files and names of a planned fix."""
    heads = "\n".join(x for x in diff.splitlines() if x.startswith("diff --git "))
    touched = tuple(f for f in files if re.search(rf" b/{re.escape(f)}(/|$)", heads, re.M))
    if not touched:
        return None
    # Changed lines, and hunk heads: git writes the enclosing function behind the second @@.
    lines = "\n".join(x for x in diff.splitlines() if re.match(r"@@|[+-](?![+-]{2} )", x))
    return Overlap(touched, tuple(c for c in code if re.search(rf"\b{re.escape(c)}\b", lines)))


def overlap(
    repo: Path, base: str, head: str, files: Sequence[str], code: Sequence[str]
) -> Overlap | None:
    """The same for a branch: only what it changed since it left ``base``."""
    diff = git(repo, "diff", "-U0", "--no-ext-diff", "--no-color", f"{base}...{head}", "--", *files)
    return changed_in(diff, files, code)


def commits(
    repo: Path, branches: Sequence[str], files: Sequence[str], code: Sequence[str], days: int
) -> list[str]:
    """Newest commits on INAV's branches to the files; with names, only those that change them."""
    pick = ["-G", "|".join(rf"\b{re.escape(c)}\b" for c in code)] if code else []
    return git(repo, "log", "--no-merges", f"--since={days} days ago", "--format=%h %as %s", *pick,
               *branches, "--", *files).splitlines()  # fmt: skip


def _ask(path: str) -> Any:  # noqa: ANN401 - a list or an object, as GitHub answers
    request = urllib.request.Request(
        API + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "issue-reader"}
    )
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.load(reply)


def open_pulls() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        items = _ask(f"/repos/{INAV}/pulls?state=open&per_page={PAGE}&page={page}")
        found += items
        if len(items) < PAGE:
            return found
    raise RuntimeError(f"more than {PAGE * MAX_PAGES} open pull requests: raise MAX_PAGES")


def search(words: str) -> tuple[int, list[dict[str, Any]]]:
    query = urllib.parse.quote(f"repo:{INAV} {words}")
    answer = _ask(f"/search/issues?q={query}&per_page=10")
    return answer["total_count"], answer["items"]


def state_of(item: dict[str, Any]) -> str:
    pull = item.get("pull_request")
    if pull is not None:
        state = "merged" if pull.get("merged_at") else item["state"]
        return f"pull request, {state}{', draft' if item.get('draft') else ''}"
    return f"issue, {item['state']}"


def plain(title: str) -> str:
    """Titles are strangers' words: nothing in them may become a link or a table cell."""
    return re.sub(r"[|\[\]<>`\r\n]", " ", title)


def row(item: dict[str, Any], what: str) -> str:
    return (f"| [#{item['number']}]({item['html_url']}) | {what} | {plain(item['title'])} "
            f"| {item['user']['login']} | {item['created_at'][:10]} |")  # fmt: skip


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Look for existing fixes before writing one.")
    parser.add_argument("--words", action="append", required=True,
                        help="words of the symptom or cause, 2 or 3 at a time; repeat")  # fmt: skip
    parser.add_argument("--file", action="append", required=True,
                        help="a file the fix would change, from INAV's root; repeat")  # fmt: skip
    parser.add_argument("--code", action="append", default=[],
                        help="a function or variable the fix would change; repeatable")  # fmt: skip
    parser.add_argument("--repo", type=Path, default=ROOT.parent / "inav", help="an INAV clone")
    parser.add_argument("--days", type=int, default=365, help="how far back to read commits")
    args = parser.parse_args(argv)
    if len(args.words) > MAX_WORDS:
        parser.error(f"at most {MAX_WORDS} --words: GitHub limits searches")
    files = [f.replace("\\", "/") for f in args.file]
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    try:
        remote = find_remote(args.repo)
        git(args.repo, "fetch", "--quiet", "--no-tags", remote)
        branches = [b for b in git(args.repo, "for-each-ref", "--format=%(refname:short)",
                                   f"refs/remotes/{remote}").split()
                    if re.search(r"/(maintenance-\d+\.x|next-[\d.]+|master)$", b)]  # fmt: skip
        for f in files:  # a mistyped path would find nothing and look like good news
            if not any(git(args.repo, "ls-tree", "--name-only", b, "--", f) for b in branches):
                parser.error(f"{f} is on none of INAV's branches")
        pulls = open_pulls()
        print(f"Reading the code of {len(pulls)} open pull requests ...", file=sys.stderr)
        git(args.repo, "fetch", "--quiet", "--no-tags", remote,
            *(f"+refs/pull/{p['number']}/head:{REFS}/{p['number']}" for p in pulls))  # fmt: skip

        def look(pull: dict[str, Any]) -> Overlap | str | None:
            try:
                return overlap(args.repo, f"{remote}/{pull['base']['ref']}",
                               f"{REFS}/{pull['number']}", files, args.code)  # fmt: skip
            except RuntimeError as exc:
                return str(exc)

        with ThreadPoolExecutor(4) as pool:
            looked = list(zip(pulls, pool.map(look, pulls), strict=True))
        landed = commits(args.repo, branches, files, args.code, args.days)
        found = {w: search(w) for w in args.words}
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"Not checked: {exc}", file=sys.stderr)
        return 1

    head = ["| INAV | What | Title | By | Opened |", "| --- | --- | --- | --- | --- |"]
    hits = [(p, o) for p, o in looked if isinstance(o, Overlap)]
    hits.sort(key=lambda h: (-len(h[1].code), -len(h[1].files), -h[0]["number"]))
    unread = [(p, o) for p, o in looked if isinstance(o, str)]
    now = datetime.now(UTC)
    out = [f"# Existing work on a planned INAV fix, {now:%Y-%m-%d %H:%M} UTC", "",
           f"Files: {', '.join(files)}. Code: {', '.join(args.code) or 'not given'}.", "",
           f"## Open pull requests that change the same files ({len(hits)} of {len(pulls)})",
           ""]  # fmt: skip
    if hits:
        out += head
        for p, o in hits:
            what = f"**changes {', '.join(o.code)}**" if o.code else "same file"
            out.append(row(p, what + (", draft" if p["draft"] else "")))
    if unread:
        out += ["", "**Not read**, look at them by hand: "
                + ", ".join(f"#{p['number']}" for p, _ in unread)]  # fmt: skip
    named = " that change that code" if args.code else ""
    out += ["", f"## Commits to these files on INAV's branches{named}, {args.days} days", ""]
    out += [f"- {plain(line)}" for line in landed[:30]] or ["None."]
    if len(landed) > 30:
        out.append(f"- and {len(landed) - 30} older ones")
    for words, (total, items) in found.items():
        out += ["", f"## Search: {words} ({total} found, the first {len(items)} here)", ""]
        out += [*head, *(row(i, state_of(i)) for i in items)] if items else ["None."]
    out += ["", "Read every hit that could be the same defect, with its comments. No hits is no "
            "proof: try other words."]  # fmt: skip
    text = "\n".join(out) + "\n"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    saved = OUT_DIR / f"{now:%Y%m%d-%H%M%S}.md"
    saved.write_text(text, encoding="utf-8", newline="\n")
    print(text)
    print(f"Saved {saved}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
