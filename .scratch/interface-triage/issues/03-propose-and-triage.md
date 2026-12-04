# Propose a kind and run the triage task

Status: needs-triage
Blocked by: 01

Seams: configurator (`analysis_index.propose_kind`, `interpret_tasks`), brief `TRIAGE.md`, stage notes, status.

## What to build

[Spec](../spec.md) interfaces 2, 3 and 7. `dispatcher` and `unknown` route to today's inventory unchanged.

## Behaviours to test first

- K1. Each rule of interface 2 proposes its kind on a synthetic index, and the rules apply in their order.
- K2. A scripted triage task that agrees: the inventory brief of that kind runs; notes record proposal and decision.
- K3. A scripted triage task that overrides with evidence: the override's kind runs; `overrides_proposal: true`.
- K4. A triage output without evidence is refused and today's inventory runs, with the refusal in the notes.
- K5. `status` and the final verdict name the kind.
