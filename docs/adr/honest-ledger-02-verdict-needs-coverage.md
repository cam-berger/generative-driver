# Verdict needs coverage

Status: needs-triage
Blocked by: 01, ADR 0016 accepted

Seams: configurator (`_self_evidence`, `_emitted_ledger`), client interface.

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
