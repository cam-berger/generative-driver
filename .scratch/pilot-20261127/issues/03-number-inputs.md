# A whole-valued float binds to an integer parameter

Status: claimed

Seam: configurator/workers.

## Problem

A `copy` binding refuses a whole-valued float. `_parameter_value`
(`src/generative_driver/supplied/capabilities.py:38`) raises "Integer parameter requires an integer" for `24.0`, where
`affine_value` (`:20`) accepts an exact conversion. A client that sends its numbers as floats is refused before the
device is contacted.

## Behaviour

A `copy` binding onto an integer parameter accepts a float whose value is whole and passes the integer on. It refuses
`24.5` with "Integer parameter requires exact conversion", the message `affine_value` uses. Bounds apply as today. A
`number` parameter and a `string` parameter behave as today.

## Red tests

In `tests/test_supplied_stages.py`: `bind_task` with a `copy` binding onto an integer parameter takes `24.0` as the
integer `24`, refuses `24.5` with the message above, and still refuses a whole value outside the bounds;
`validate_capabilities` agrees.

## Done when

The red tests pass and the supplied-stage and supplied-run suites pass.

## Comments

- 2026-11-28: scope cut by the user. This ticket first also spent one repair when a task input typed `number` could
  only take whole numbers, and told interpret to look for a scale. The user decided that a scale the firmware never
  uses is not required of a driver: a value must be interpretable from how the firmware uses it, and otherwise the
  value as the firmware gives it should pass. That is a grading matter, recorded apart. Both parts were removed.
- 2026-11-28, implementing agent: implemented in the working tree of `mdk/pilot-fixes`, not committed (the commit was
  declined in the session). `_parameter_value` takes a whole-valued float as its integer and refuses a fraction with
  "Integer parameter requires exact conversion"; bounds, `number` and `string` parameters are as before. Tests:
  `test_pilot03_B1`–`B3` in `tests/test_supplied_stages.py`. `supplied/instrument_evidence.py` checks the parameters a
  call ran with through the same function, so it takes a whole-valued float there too.
- 2026-11-28, implementing agent: `main` took PR 49, a second implementation of this ticket. PR 50 merges `main` and
  keeps this one; see the comments of ticket 02.
