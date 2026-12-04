# 16. The configurator's verdict says what was tested

Status: Proposed, 2026-12-04.

A generic run's own verdict (`_self_evidence`, `configurator.py`) is `equivalent: true` when the one emitted package
passes `emit_check` replay of live exchanges the configurator recorded, and those include one operation beyond
identity. The behaviour ledger plays no part. A replay of recorded exchanges is deterministic, so almost every run
that reaches emit with one live non-identity call passes. On real hardware, where no evaluator posts a verdict, this
is the only verdict there is, and the word "equivalent" overstates it.

Separately, the ledger's `counts` fold `condition_not_met` and `condition_not_observed` into `not_tested`
(`behaviour_ledger.counts`). Since PR 52, a row whose condition the device cannot show is never a difference. The
more a firmware's conditions fall outside the table's grammar, the more rows land there, and nothing reports it.

## Decision

1. **The ledger counts hidden rows.** `counts` adds `condition_not_met`, `condition_not_observed` and
   `unobservable_listed` (rows whose `when` holds `unobservable`). `not_tested` keeps its meaning as the sum of rows no
   call agreed or differed on.
2. **The verdict carries coverage.** Every configurator verdict gains `coverage`: the emitted ledger's counts, the
   operations with at least one agreed row, and the operations with none.
3. **`equivalent: true` needs coverage.** The configurator's own verdict is `true` only when today's replay rule holds
   **and** every operation of the frozen driver has at least one `agreed` row **and** no row is `differed`. When the
   replay rule holds and coverage does not, the verdict is `null` with a `diff` entry naming each operation without an
   agreed row and each `differed` row. `false` keeps today's meaning.
4. A verdict posted by an evaluator (basis `evaluator`) is unchanged and also gets `coverage`, for reporting.

## Choices

1. **Strengthen `true` and add coverage (recommended).** Keeps the field name every client reads and makes `true`
   mean something on real hardware. *Alternative:* rename the self-evidence outcome to `replayed`, which is honest but
   breaks every client of `equivalence`.
2. **"At least one agreed row per operation" (recommended).** Cheap to reach on a working device and fails a driver
   whose operations were never exercised. *Alternative:* every `accepts` row agreed, which is stronger but fails
   correct drivers whose rows need states no granted effect can reach.

## Consequences

- Fewer `true` verdicts on generic runs; the change is visible in `status`, the dashboard and the client interface.
  `docs/client-interface.md` gains `coverage` in its version 6.
- Ledger summaries and ADR 0013 reports can track the share of hidden rows per cell.
