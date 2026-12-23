# Record the kit's own verdict on graded runs

Status: needs-triage
Blocked by: ADR 0013 accepted

Seams: configurator (`_finalize`, `_self_evidence`), the emit check of a supplied run (`supplied/stages.py`), client
interface.

## What to build

[ADR 0013](0013-how-a-generality-claim-is-measured.md#workstream-generality-eval) interface 5. A run that no one
grades ends with the verdict of `_self_evidence`. A run on a supplied device ends with `"equivalence": "pending"` and
that rule is never asked, so nobody can say how often it is wrong. Ask it at the end of a supplied run too, and record
the answer as `own_verdict` in `progress`: `{equivalent, basis, diff}`, with basis `self-evidence`, and `equivalent`
null where the rule leaves a run unscored.

[The experiment](../../.scratch/generality-eval/experiment/results.txt) shows the one thing in the way. The records of a
supplied run hold what the rule reads, except that its emit check does not say how it verified the package
(`verified_by`), so the rule would answer false for every driver. The supplied emit check states it as the generic one
does, from the package's probe bytes and the live probes the configurator recorded.

`own_verdict` is a claim of the kit and never the run's verdict. `equivalence` stays null until the client posts one,
`record_evaluation` does not read it, and it is written after reuse, so no worker of the run can see it.

Runs already made hold the same records, without `verified_by`. It is worked out for them in the same way, from the
stored package and the live probes in the run's events. The rule can then be asked over a service's stored runs, without
a new run of a model. That gives the share of the kit's `equivalent` verdicts that were false. The runs the rule could
not judge are counted beside it, never as correct.

## Behaviours to test first

`tests/test_supplied_runs.py`, scripted workers on the gauge:

- V1. The right driver: `result` holds `own_verdict` with `equivalent: true` beside `"equivalence": "pending"`, and
  `status` still gives `equivalence` null.
- V2. A driver that reads the status under the name of the level: `equivalent: true`. The kit cannot tell; the report of
  ticket 04 counts it once the grader has said no.
- V3. A package whose probe record the configurator did not record: `equivalent: false`, with that reason.
- V4. A run that froze no driver: `equivalent: false`, "no driver emitted".
- V5. A posted verdict leaves `own_verdict` as it was, whichever way the two differ.

`docs/client-interface.md` gains the field, and its version goes up.

## Comments

- 2026-12-23, planning agent: build this before `honest-ledger` ticket 02, which makes the rule stricter. Asking both
  rules over the same graded runs then shows how many false claims the stricter one removes, and how many correct
  drivers it stops calling equivalent.
