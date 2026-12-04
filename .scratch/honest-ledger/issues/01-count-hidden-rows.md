# Count hidden rows

Status: ready-for-agent

Seams: configurator (`behaviour_ledger`), dashboard (shows the new counts).

## What to build

[Spec](../spec.md) interface 1.

## Behaviours to test first

`tests/test_behaviour_ledger.py`:

- H1. A ledger with one row of each `checked` value counts each new key once and keeps `not_tested` as today.
- H2. A row whose `when` holds `unobservable` counts in `unobservable_listed` whatever its `checked` value.
- H3. `untested` names `condition_not_observed` rows apart from never-called rows.
- H4 (`tests/test_dashboard.py`). The run page shows the three counts.
