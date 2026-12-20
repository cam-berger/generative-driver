# Rows that establish their own state

Status: needs-triage
Blocked by: 07

Seams: runtime (`behaviour.row_call`), configurator (gateway, reset path, ledger), supplied provider (`replace` as
reset).

## Behaviours to test first

- R1. A row with a hidden condition and a setup: reset, setup, request; condition `established`; a mismatch is
  `differed`, not set aside.
- R2. A failed setup call: no mark, the failing step named.
- R3. Without a `reset` grant, the call is refused before any device I/O and the row stays `not_tested`.
- R4. The ledger counts `established` rows apart, and they no longer count in `condition_not_observed`.
