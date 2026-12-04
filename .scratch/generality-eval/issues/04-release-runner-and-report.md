# Release runner and report

Status: needs-triage
Blocked by: 01, 03

## What to build

[Spec](../spec.md) interface 4. Run every test-set entry three times on one kit revision, model and budget; collect
verdicts graded under the committed rules; write `generality-report/1`.

## Behaviours to test first

- G1. A cell with 5 passes of 6 runs reports the interval 0.36 to 1.00, upper bound 0.996 (two-sided 95% Clopper-Pearson).
- G2. A run graded under a rules hash other than the committed one is excluded and listed.
- G3. The report lists per-device pass counts, so a device that passes 1 of 3 is visible.
