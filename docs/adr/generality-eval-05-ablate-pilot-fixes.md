# Ablate the pilot fixes

Status: needs-triage
Blocked by: 04

## What to build

Release runs of cells A to D at three kit revisions: before PR 49, after PR 50, after PR 52 (`2d94146^`, `0fd81e0`,
`77fdcf6`), with today's model and budget, graded under one committed rules file. Report the difference in pass rate
and tokens between consecutive revisions per cell, with intervals.

## Done when

The report states, per cell, which revision step changed the pass rate by more than its interval width, or that none
did.
