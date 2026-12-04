# Registration and pointer-table signals

Status: needs-triage
Blocked by: ADR 0014 accepted

Seams: configurator (`analysis_index`), analysis kit (`ExportDecomp.java` exports call-site arguments and data
pointer runs if it does not already).

## What to build

[Spec](../spec.md) interface 1, `registration_candidates` and `pointer_tables`.

## Behaviours to test first

`tests/test_kit_analysis.py`, synthetic exports:

- T1. Three calls to one callee, each passing a string and a function address: one registration candidate with three
  pairs.
- T2. A data table of four `{string*, function*}` entries: one registration candidate naming the table.
- T3. Two such calls: one candidate with two pairs (the proposal rule, not the candidate rule, asks for three).
- T3b. One such call: no candidate.
- T4. Four consecutive code pointers in data: one pointer table reaching four functions.
- T5. The index stays within `INDEX_MAX_BYTES`, keeping new candidates by rank as dispatcher candidates are kept.
