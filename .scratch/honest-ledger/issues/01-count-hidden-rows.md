# Count hidden rows

Status: resolved

Seams: configurator (`behaviour_ledger`), dashboard (shows the new counts).

## What to build

[Spec](../spec.md) interface 1.

## Behaviours to test first

`tests/test_behaviour_ledger.py`:

- H1. A ledger with one row of each `checked` value counts each new key once and keeps `not_tested` as today.
- H2. A row whose `when` holds `unobservable` counts in `unobservable_listed` whatever its `checked` value.
- H3. `untested` names `condition_not_observed` rows apart from never-called rows.
- H4 (`tests/test_dashboard.py`). The run page shows the three counts.

## Answer

`behaviour_ledger.counts` adds `condition_not_met`, `condition_not_observed` and `unobservable_listed`; the existing keys
keep their values. `behaviour_check` rows carry the text of an `unobservable` condition, and the ledger row keeps it.
`untested` names the rows no call tested, those whose condition was not met and those whose condition could not be
observed in separate groups, then which of them are `unobservable`. The dashboard's stage cards show the counts. The
verdict is unchanged (ticket 02).
