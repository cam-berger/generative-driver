# Propose a kind and run the triage task

Status: needs-triage
Blocked by: 01

Seams: configurator (`analysis_index.propose_kind`, `interpret_tasks`), brief `TRIAGE.md`, stage notes, status.

## What to build

[ADR 0014](0014-interpretation-classifies-the-host-interface.md#workstream-interface-triage) interfaces 2, 3 and 7. `dispatcher` routes to today's inventory unchanged. `unknown` runs today's single-worker interpretation, as ADR 0014
decision 5 requires. `interpreted` never reaches an inventory or a single worker (ticket 07).

## Behaviours to test first

- K1. Each rule of interface 2 proposes its kind on a synthetic index, and the rules apply in their order. The
  `register_file` rule is also covered on an exporter-produced index by ticket 01's T7.
- K2. A scripted triage task that agrees: the inventory brief of that kind runs; notes record proposal and decision.
- K3. A scripted triage task that overrides with evidence: the override's kind runs; `overrides_proposal: true`.
- K4. A triage output without evidence is refused, with the refusal in the notes, and the configurator's proposed kind
  applies: `dispatcher` to today's inventory, `unknown` to the single worker, `interpreted` to no model (ticket 07),
  any other kind to that kind's inventory. A test covers the `interpreted` case and asserts no `model.json` is
  written.
- K5. `status` and the final verdict name the kind.
