# An absent model starts a repair

Status: resolved

Seams: configurator (`_outcome`, `_check`), supplied stages (`observe_stage`).

## What to build

Interface 6 of the spec, on both paths. Today a supplied run skips probe with "no interpreted model available"
(`supplied/stages.adapt`) and a generic run launches probe and ground workers with the note "No interpreted model
available" (`_stage_inputs`); neither records a difference, so neither repairs.

## Behaviours to test first

- A1. Supplied run: an interpretation that leaves no model records the difference and starts revision 1; no probe
  is prepared before it; the repairing worker's feedback names the defect.
- A2. Generic run: the same, and no probe worker is launched before the repair.
- A3. A model on the second attempt goes on to probe.
- A4. No model on every attempt spends the budget, and the run goes on as before.
- A5. With `max_revisions` 0 the run goes on as before.
- A6. A skipped interpretation is not repaired.
- A7. A task-mode repair that starts from an attempt with no model runs the single worker and says why.

## Done

`configurator.absent_model` is the difference; the interpret check gives it on both paths (`_check` for a generic
run, `supplied.stages.observe_stage` for a supplied one) when the seal is intact and no `model.json` is behind it,
and `_outcome` revises from a difference at interpret as it does at probe and ground, with the reason
"Interpretation left no model". The repairing worker's feedback is that entry. `tests/test_absent_model.py` runs
both paths in process with scripted workers: the hand-written gauge a client supplies, and a canned line device on
an operator's binding, which is the path a physical device takes. `docs/design.md` and `CONTEXT.md` say it in one
sentence each.

It differs from the ticket's first sentence in one way: the difference is recorded with the interpretation, not when
probe is prepared, so no probe is prepared or skipped before the repair and a skipped interpretation leaves none.

Before, an absent model on a repair attempt sent the earlier model to the device again. Now it revises at once while
repairs remain, and with the budget spent the earlier model goes on as before.

Three older tests held the earlier behaviour. `tests/test_configurator.py` said a difference at interpret is
ignored; it now says it revises. `tests/test_service.py` and `tests/test_stm32_probe_runs.py` each read one
interpretation that leaves no model; they now start with `max_revisions` 0, which keeps their runs as they were.

Left: the repair's context file still speaks of correcting the latest candidate when there is none; the defect
entry is what says the model is missing. A device-first interpretation that leaves no model reads the device again
on its repair, read-only as before.
