# Compare two revisions

Status: ready-for-agent
Blocked by: 04

## What to build

A comparison by [ADR 0013](0013-how-a-generality-claim-is-measured.md) decision 6: a draw of its own, each device run
once at each of two kit revisions with one model, effort and budget, and graded under one registered set of rules. The
registration names both revisions and the number of devices. The report gives how many devices changed each way, the
sign test's p, tokens per run at each revision, and the smallest gain that number of devices would find nine times in
ten if one in twenty turned the other way.

First use: `2e149be`, the revision of the last December runs, against the first release's. It asks whether the changes
between them, all together, raise the pass rate on devices they were not made from. Up to `6f56c2b` those are PR 64 and,
in PR 63, one fix to `worker_tools.py` taken from it and a newer `pypdf` in the lock file, which only a run given a PDF
uses. `203cf6d` against `ea67567` would ask about the rest of PR 64 alone. The November fixes, this ticket's
first subject (`2d94146^`, `0fd81e0`, `77fdcf6`), can be compared the same way if someone needs that claim; three
revisions on 30 devices are 90 runs.

## Behaviours to test first

- A1. Eight devices better and one worse gives p = 0.039. Seven and one gives p = 0.070, and the report says "not
  shown", never "no effect".
- A2. The revision that runs first on a device is drawn too, by the last bit of the SHA-256 of `h:first:t:i` (ticket
  03), so a drift of the model's service favours neither.
- A3. A fault at one revision is run again at that revision; a pair counts only when both of its runs have an outcome.

## Done when

The first comparison's line stands under Registrations in ADR 0013, whichever way it came out.
