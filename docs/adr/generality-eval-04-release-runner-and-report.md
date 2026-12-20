# Release runner and report

Status: needs-triage
Blocked by: 01, 03

## What to build

[ADR 0013](0013-how-a-generality-claim-is-measured.md#workstream-generality-eval) interface 4. Run every test-set entry exactly three times on one kit revision, model and budget; collect
verdicts graded under the committed rules; write `generality-report/1`.

## Behaviours to test first

- G1. A cell of three devices passing 3/3, 3/3 and 1/3 seeds reports 2 of 3 devices passing every seed with the
  interval 0.09 to 0.99 (two-sided 95% Clopper-Pearson over devices), a device-level pass rate of 0.78, and one device
  with mixed outcomes.
- G1b. The bootstrap resamples devices with their seeds together: a test with one device that always fails and two
  that always pass never draws a resample mixing seeds across devices. Its spread is labelled descriptive.
- G1c. A device with other than three runs is excluded from the cell and listed.
- G2. A run graded under a rules hash other than the committed one is excluded and listed.
- G2b. A `curated` cell's interval is printed under "descriptive of the tested corpus", never as a claim about
  the cell; a `drawn` cell's interval names its frame and draw seed.
- G3. The report lists per-device pass counts, so a device that passes 1 of 3 is visible.
