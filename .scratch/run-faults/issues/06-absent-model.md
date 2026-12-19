# An absent model starts a repair

Status: ready-for-agent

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
