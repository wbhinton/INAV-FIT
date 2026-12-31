# Validation evidence

Verification asks whether the rig meets its requirements; the test suites answer that. Validation asks whether it does what it is for, in someone else's hands. The developer cannot supply that evidence, so this page says what counts, what we have, and how to add to it.

## Status

**None yet (29 Dec 2026).** Every run and every reproduction so far was made by the developer on one bench.

| ID | Claim | Need | Evidence that counts | Status |
| --- | --- | --- | --- | --- |
| VAL-1 | A stranger can rebuild the rig | STK-007, gate G3 | Someone else flies [`first-green`](first-green-run.md) to PASS on their own hardware and reports it | Open. Guide written, not tried by anyone |
| VAL-2 | Our findings are real and can be reproduced | STK-011 | An INAV developer reproduces a finding from a problem report, or INAV merges our fix for it | Open. PR-004's fix is open at INAV as [#12415](https://github.com/iNavFlight/inav/pull/12415), PR-005's as [#12416](https://github.com/iNavFlight/inav/pull/12416), PR-009's as [#12433](https://github.com/iNavFlight/inav/pull/12433), none merged |

One piece of evidence closes a claim. A failed attempt is evidence too: it is recorded below, and what stopped it becomes an issue.

**What does not count**

- Our own runs, however many, or a rerun by the developer on a second board.
- A comment that a report looks right, without a reproduction or a merge.
- PR-002. INAV fixed that defect in [#12271](https://github.com/iNavFlight/inav/pull/12271) without our report. It shows that the rig found a real defect, but nobody reproduced it from our evidence.

## VAL-1: how to report a rebuild

Follow [first-green-run.md](first-green-run.md), then open an issue with the **Rebuild report** form. It asks for:

- the flight controller, ESP32 board, INAV version and X-Plane version;
- the commit you used (`git rev-parse HEAD`);
- the suite's `summary.md`;
- roughly how long it took, and every place where the guide was wrong or not enough.

Look through logs and `diff all` before you attach them: they can hold your craft name and your home position.

A rebuild counts when the three tests show PASS, from an unmodified commit or with changes listed in the report, and the person did not need help beyond the documents. If they did, the documents are corrected and the attempt is recorded as partial.

## VAL-2: how to reproduce a finding

| Finding | Needs | Start here |
| --- | --- | --- |
| [PR-004](problem-reports/PR-004-mission-uploads-wipe-autoland.md): mission uploads wipe the autoland approaches | Any INAV 10 board with fixed-wing autoland, USB, Python. No simulator | [repro/README.md](problem-reports/repro/README.md), under a minute |
| Other problem reports | The rig | The report itself |

PR-004 comes first because it is the only finding that can be checked without the rig, and it has a tested patch. Remaining steps:

1. Done, 30 Dec 2026: the owner reviewed the patch and the [pull request draft](problem-reports/PR-004-inav-pr-draft.md).
2. Done, 30 Dec 2026: the owner posted it as [#12415](https://github.com/iNavFlight/inav/pull/12415) (D-055).
3. A developer's reproduction, or the merge, is recorded below with its link.

## Record

| Date | Claim | Who | What they did | Result | Link |
| --- | --- | --- | --- | --- | --- |
| | | | Nothing yet | | |

Name people only as they name themselves in the public issue or pull request.
