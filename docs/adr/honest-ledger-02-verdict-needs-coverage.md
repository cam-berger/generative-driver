# Verdict needs coverage

Status: needs-triage
Blocked by: 01, ADR 0016 accepted

Seams: configurator (`verdict.self_evidence`, `device_evidence.emitted_ledger`), client interface.

## What to build

[ADR 0016](0016-the-verdict-says-what-was-tested.md#workstream-honest-ledger) interfaces 2 and 3.

## Behaviours to test first

`tests/test_configurator.py`, scripted workers:

- C1. Replay passes, every operation has an agreed row, nothing differed: `equivalent: true`, `coverage` present.
- C2. Replay passes, one operation has no agreed row: `equivalent: null`, `diff` names that operation.
- C3. Replay passes, one row `differed`: `equivalent: null`, `diff` names the row.
- C4. No replay of live exchanges: `equivalent: false`, as today.
- C5. A posted evaluator verdict keeps its `equivalent` and gains `coverage`.

## Comments

- 2026-12-10, planning agent: ADR 0017 (Proposed) adds `outputs` and `outputs_unconfirmed` to `coverage`
  (`modbus-rtu` ticket 14). Neither changes `equivalent`.
- 2026-12-24, build agent of `generality-eval` ticket 06: a graded run now records what `self_evidence` says of it, so
  this change reaches `own_verdict` too. `.scratch/generality-eval/experiment/stored_verdicts.py` asks the installed
  rule about every graded run a service holds. Run it on the same runs before and after this change: it then shows how
  many false claims the stricter rule removes, and how many correct drivers it stops calling equivalent.
- 2026-12-24, the same agent: coverage refuses a driver that was not tested, not one whose names are wrong. In the
  [experiment](../../.scratch/generality-eval/experiment/results.txt) the wrong driver reads the status under the name
  of the level, its table makes the same mistake, and the device agrees with every row: C1 would call it equivalent.
