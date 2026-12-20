# Table operators and relative effects

Status: needs-triage
Blocked by: 01

Seams: runtime (`behaviour.validate_table`, `row_call`), configurator (`behaviour_ledger`), brief texts.

## Behaviours to test first

`tests/test_behaviour_table.py`:

- T1. `in` holds for a listed value; `not_in` for an unlisted one; shadowing detection treats `in` against `eq`.
- T2. `add: 1` agrees when the counter reads one higher after an accepted request; differs otherwise.
- T3. `toggle: [0, 1]` agrees on 0→1 and 1→0.
- T4. A relative effect whose observation cannot be read before the request yields no mark.
