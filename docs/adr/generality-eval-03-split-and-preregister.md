# Split and pre-register

Status: ready-for-human
Blocked by: 02

## What to build

[ADR 0013](0013-how-a-generality-claim-is-measured.md#workstream-generality-eval) interface 3. Split each cell's entries into development and test by a seeded random draw recorded
with its seed. Write `grading-rules/1` for the first release, including the scaling rule of 2026-11-28 stated as a
rule, and commit it with its hash before any test-set run.

## Done when

The split and the rules hash are committed, and the bench refuses a test-set run whose rules hash is not committed.
