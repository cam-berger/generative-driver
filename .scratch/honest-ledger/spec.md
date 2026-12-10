# The ledger and the verdict say what was not tested

Status: resolved (01); needs-triage (02, until ADR 0016 is accepted)

Seams: configurator (ledger, verdict), client interface (verdict fields), dashboard.

## Problem

- `behaviour_ledger.counts` reports `{listed, implemented, agreed, differed, not_tested}`. Rows ending
  `condition_not_met` or `condition_not_observed`, and rows whose condition is written `unobservable`, disappear into
  `not_tested`. Since PR 52 such rows can never fail, so a table that hides more looks no worse.
- `_self_evidence` (`configurator.py`) is `equivalent: true` on a replay of recorded live exchanges that include one
  non-identity operation; the ledger is not consulted. See [ADR 0016](../../docs/adr/0016-the-verdict-says-what-was-tested.md).

## Interfaces

1. `counts(rows)` adds `condition_not_met`, `condition_not_observed` and `unobservable_listed`. Existing keys keep
   their values. `untested(ledger)` names the three kinds separately.
2. (ADR 0016.) Every verdict gains `coverage: {counts, operations_agreed, operations_without_agreed_row}`. The
   self-evidence rule adds the coverage condition; a replay pass without coverage yields `equivalent: null` with one
   `diff` entry per uncovered operation and per `differed` row.
3. `docs/client-interface.md` version 6 documents `coverage`; `client_interface.VERSION` becomes 6.

## Tickets

1. Count hidden rows: resolved, see [resolved work](../resolved.md#honest-ledger-ticket-01)
2. [Verdict needs coverage](issues/02-verdict-needs-coverage.md)

## Check after

Regrade the stored revisions of the 2026-11-30 rerun with no model run: report, per device, `unobservable_listed`
and `condition_not_observed`, and how many self-evidence verdicts change. This measures how much of the rerun's
ledger was hidden.
