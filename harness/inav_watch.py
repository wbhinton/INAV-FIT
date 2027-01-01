"""List new INAV issues and pull requests that this rig could test (D-070).

Reads the open issues and pull requests of iNavFlight/inav from GitHub, sorts them by how well
their words fit what the rig can fly, and writes a short list. It only reads: nothing is posted,
and no suite is made. A high place means "read this one", not "this is a defect". What was
listed once, or stands in ``docs/inav-issues.md``, is not listed again.

Run: ``pixi run inav-watch`` (``--days 14`` at first; ``--all`` lists again what was listed).
``--open`` is for the weekly Windows task: it opens the list if there is something on it.
GitHub allows 60 questions an hour without a login; one run needs about 3.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

__all__ = ["Candidate", "assess", "known_numbers", "main", "report"]

ROOT = Path(__file__).resolve().parents[1]
ISSUES_PAGE = ROOT / "docs" / "inav-issues.md"
PROBLEM_REPORTS = ROOT / "docs" / "problem-reports"
OUT_DIR = ROOT / "runs" / "inav-watch"
URL = "https://api.github.com/repos/iNavFlight/inav/issues"
PAGE = 100
MAX_PAGES = 6
LIKELY = 4.0  # at 4, all 14 open ones picked by hand in December are listed, of 532

# What the rig can fly or break, and how much a word about it counts. Half of that when it
# stands only in the text: descriptions mention many things in passing.
FITS = {
    "failsafe": (4, r"fail-?safe|(link|rc|signal) loss"),
    "landing": (4, r"auto-?land|\bFW landing|fixed.?wing.{0,20}landing|landing (approach|point)"),
    "RTH": (3, r"\brth\b|return.to.home"),
    "mission": (3, r"\bmissions?\b|way-?points?\b"),
    "nav modes": (3, r"pos-?hold|\bloiter|alt-?hold|\bcruise\b"),
    "geozone": (3, r"geo-?(zone|fence)"),
    "GPS loss": (3, r"gps.{0,25}(loss|lost|fix|glitch|outage)|dead.?reckoning"),
    "airspeed": (3, r"pitot|air-?speed"),
    "estimator": (3, r"position estimat|altitude estimat|wind estimat|pos_estimator|\bahrs\b"),
    "autotune": (3, r"auto-?\s?tun"),
    "simulator": (3, r"\bhitl\b|msp_simulator|x-?plane|\bsimulator\b"),
    "barometer": (2, r"\bbaro(meter)?\b"),
    "fixed wing": (2, r"fixed.?wing|\b(air)?planes?\b|\bTECS\b|turn assist|soaring"),
    "arming": (2, r"\b(dis)?arm(s|ed|ing)?\b"),
    "CRSF": (2, r"\bcrsf\b|\belrs\b|expresslrs"),
    "freeze": (2, r"freez|infinite loop|hangs?\b|locks? up|calibrating"),
}
# What it cannot: one aircraft, one board, no motor, simulated sensors.
MISFITS = {
    "another board": (-8, r"\btargets?\b|official support|mcu (support|platform)|\bbootloader\b"),
    "documents or tools": (-8, r"^docs?\b|^tools?\b|typos?\b|release notes|^sync |^ci\b"),
    "MAVLink, not on an F722": (-8, r"mavlink|\bmlrs\b"),
    "multirotor": (-5, r"multi-?(rotor|copter)|quad(copter)?\b|\bvtol\b|tailsitter|\bMC\b"),
    "a driver": (-4, r"\bi2c|\bspi\b|sd ?card|afatfs|gyroscopes?\b|ublox|\bdma\b|\bexti"),
    "display": (-3, r"\bosd\b|\bled\b|\bvtx\b|smartaudio"),
}
LABELS = {"New target": -8, "Documentation": -8, "hardware needed": -3, "New Feature": -2,
          "Enhancement": -2, "Bugfix": 1, "Confirmed": 2, "Testing Required": 1}  # fmt: skip

Item = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Candidate:
    number: int
    title: str
    url: str
    author: str
    created: str
    is_pr: bool
    score: float
    why: tuple[str, ...]


def assess(item: Item) -> Candidate:
    title, body = item["title"], _prose(item.get("body") or "")
    score, why = 0.0, []
    for name, (points, pattern) in FITS.items():
        if re.search(pattern, title, re.IGNORECASE):
            score += points
            why.append(name)
        elif re.search(pattern, body, re.IGNORECASE):
            score += points / 2
            why.append(f"({name})")
    for name, (points, pattern) in MISFITS.items():
        if re.search(pattern, title, re.IGNORECASE):
            score += points
            why.append(f"not: {name}")
    score += sum(LABELS.get(label["name"], 0) for label in item["labels"])
    if "pull_request" in item and re.search(r"\bfix", title, re.IGNORECASE):
        score += 1  # a fix can be flown with and without
    return Candidate(
        number=item["number"],
        title=title,
        url=item["html_url"],
        author=item["user"]["login"],
        created=item["created_at"][:10],
        is_pr="pull_request" in item,
        score=score,
        why=tuple(why),
    )


def _prose(body: str) -> str:
    """Without template comments and pasted settings: a ``diff all`` names every feature."""
    body = re.sub(r"<!--.*?-->|```.*?```", " ", body, flags=re.DOTALL)
    lines = body.splitlines()
    return "\n".join(x for x in lines if not re.match(r"\s*(set|feature|aux|serial|#) ?", x))[:4000]


def known_numbers(texts: Iterable[str]) -> set[int]:
    """Numbers of INAV issues and pull requests that our documents already name."""
    pattern = r"iNavFlight/inav/(?:issues|pull)/(\d+)|INAV #(\d+)"
    return {int(a or b) for text in texts for a, b in re.findall(pattern, text)}


def fetch(since: datetime, ask: Callable[[str], list[Item]]) -> list[Item]:
    """Open issues and pull requests that changed after ``since``, newest change first."""
    found: list[Item] = []
    for page in range(1, MAX_PAGES + 1):
        query = f"state=open&per_page={PAGE}&since={since:%Y-%m-%dT%H:%M:%SZ}&page={page}"
        items = ask(f"{URL}?{query}")
        found += items
        if len(items) < PAGE:
            break
    return found


def _ask(url: str) -> list[Item]:
    request = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": "issue-reader"}
    )
    with urllib.request.urlopen(request, timeout=30) as reply:
        items: list[Item] = json.load(reply)
    return items


def report(candidates: Sequence[Candidate], read: int, skipped: int, day: str) -> str:
    """Markdown. Titles are strangers' words: they are quoted, and links are made by us."""
    likely = [c for c in candidates if c.score >= LIKELY]
    lines = [
        f"# INAV issues and pull requests to look at, {day}",
        "",
        f"{read} open ones changed in the period; {skipped} of them were listed before or are in "
        f"our documents. {len(likely)} of the other {len(candidates)} may fit the rig. "
        "Sorted by words only: read each one before believing it.",
        "",
        "| Score | INAV | Kind | Title | Opened | Why |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for c in likely:
        title = re.sub(r"[|\[\]<>`\r\n]", " ", c.title)
        kind = "pull request" if c.is_pr else "issue"
        lines.append(
            f"| {c.score:g} | [#{c.number}]({c.url}) | {kind} | {title} "
            f"| {c.created} | {', '.join(c.why)} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="New INAV issues that this rig could test.")
    parser.add_argument("--days", type=int, default=14, help="changed in the last N days")
    parser.add_argument("--all", action="store_true", help="also what was listed before")
    parser.add_argument("--open", action="store_true", help="open the list if it is not empty")
    args = parser.parse_args(argv)
    now = datetime.now(UTC)
    try:
        items = fetch(now - timedelta(days=args.days), _ask)
    except (OSError, ValueError) as exc:  # URLError, and an answer that is not JSON
        print(f"GitHub: {exc}", file=sys.stderr)
        if args.open:  # nobody reads the output of a scheduled task
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            failed = OUT_DIR / "failed.txt"
            failed.write_text(f"{now:%Y-%m-%d}: inav-watch got no answer from GitHub: {exc}\n")
            os.startfile(failed)
        return 1
    seen_file = OUT_DIR / "seen.json"
    seen: set[int] = set(json.loads(seen_file.read_text())) if seen_file.exists() else set()
    documents = [ISSUES_PAGE, *PROBLEM_REPORTS.glob("PR-*.md")]
    known = known_numbers(path.read_text(encoding="utf-8") for path in documents)
    skip = known if args.all else known | seen
    new = [assess(item) for item in items if item["number"] not in skip]
    new.sort(key=lambda c: (-c.score, -c.number))
    text = report(new, len(items), len(items) - len(new), f"{now:%Y-%m-%d}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{now:%Y%m%d-%H%M%S}.md"
    out.write_text(text, encoding="utf-8", newline="\n")
    listed = {c.number for c in new if c.score >= LIKELY}
    seen_file.write_text(json.dumps(sorted(seen | listed)))
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(text)
    print(f"Saved {out}")
    if args.open and listed:
        os.startfile(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
