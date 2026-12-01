# A test the device cannot confirm is not a difference

Status: claimed

Seams: runtime/package (the row report); configurator/workers (ledger, device diff, what workers are told).
Model format, table format and package format do not change.

## Problem

A row may depend on state that no read operation reports, such as a latch that a command sets. A call that names
such a row is sent anyway, and its report says the condition was `not_observed`.

When the worker has not brought the device into that state, the device does what another row says. Today
`row_call` (`src/interface_runtime/behaviour.py`) still marks the named row `differed`:

- when the device gives the row's answer and an effect reads back otherwise;
- when it gives another answer that no row before it predicts, even if a row after it does.

The configurator then orders a repair of a model that is right. In the 2026-11-30 rerun this caused four repairs in
two runs, spent both runs' whole repair allowance and left a wrong `differed` mark on two equivalent drivers.

## What to build

Interfaces: [spec](../spec.md), sections 1–4.

1. **Row report.** `row_call` sets a mismatch aside when a candidate row explains the device (its answer and, for
   an accepted request, its listed effects): no mark, `predicted_by` naming those rows and `unobserved` naming each
   hidden condition. A mismatch that no candidate row
   explains stays `differed`.
2. **Ledger.** A report with `unobserved` records `condition_not_observed`, by the rule `condition_not_met`
   follows.
3. **Device diff.** Such a call adds no entry for its row.
4. **Texts.** The rule of spec section 4, in the testing brief, the three tool descriptions, the model guide,
   `docs/design.md` and `CONTEXT.md`.

## Behaviours to test first

Each uses a made-up device and a hand-written table. Observe each fail, then pass.

Runtime (`tests/test_behaviour_table.py`):

- A1. A named row with a hidden condition, a later row with the same answer, and an effect that reads back
  otherwise: no mark, `predicted_by` names the later row, and `unobserved` names the row with its text.
- A2. The same call after the hidden state was established, so the device does as the row says: `agreed`.
- A3. A named row whose condition is `met` and an effect that reads back otherwise: still `differed`. Covered by
  `test_pilot02_D2`, which stays as it is.
- A4. A named row with a hidden condition, and another answer that a later candidate row gives: no mark,
  `predicted_by` names that row, and `unobserved` is present.
- A5. A named row with a hidden condition, and an answer no candidate row gives: `differed`.
- A6. A named row behind a row with a hidden condition, the same answer and an effect that reads back otherwise:
  no mark, and `unobserved` names the earlier row.
- A7. A state read that fails: `unobserved` holds `{row, observation, error}`.
- A8. The candidate rows' conditions are read before the request is sent.
- A9. A later candidate row with a hidden condition of its own: `unobserved` lists both conditions, in table order.
- A10. Every candidate row lists an effect that reads back otherwise: `differed`, whichever row is named.

Ledger (`tests/test_behaviour_ledger.py`):

- B1. A report with `unobserved` records `condition_not_observed`, counts as `not_tested`, and the open question
  gives the reason.
- B2. It never replaces `agreed` or `differed`.
- B3. The newer of `condition_not_met` and `condition_not_observed` is the one recorded.

Configurator (`tests/test_configurator.py`, scripted worker and a scripted line device):

- C1. A probe call whose report holds `unobserved` starts no repair, and the stage notes list the row as not
  tested.
- C2. A probe call that differs with its condition `met` still starts a repair.

Texts (`tests/test_package_texts.py`):

- D1. The testing brief, the descriptions of `probe_run` and `interface_execute` and the model guide state the rule;
  the description of `behaviour_status` names `condition_not_observed`.

## Done when

- The behaviours above pass, and the whole kit test command passes.
- `docs/design.md` and `CONTEXT.md` state the rule.
