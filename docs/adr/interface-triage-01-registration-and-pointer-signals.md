# Registration, pointer-table and vector-handler signals

Status: needs-triage
Blocked by: ADR 0014 accepted

Seams: configurator (`analysis_index`), analysis kit (`ExportDecomp.java` exports call-site arguments and data
pointer runs if it does not already).

## What to build

[ADR 0014](0014-interpretation-classifies-the-host-interface.md#workstream-interface-triage) interface 1: `registration_candidates`, `pointer_tables`, and the `peripheral_reads` and
`indexed_ram` fields of `vector_handlers`. `ExportDecomp.java` exports, per function, the RAM accesses whose address
is a constant base plus a variable offset, with the access width and whether the offset's p-code derives from a load
of a peripheral address in the same function.

## Behaviours to test first

`tests/test_kit_analysis.py`, synthetic exports:

- T1. Three calls to one callee, each passing a string and a function address: one registration candidate with three
  pairs.
- T2. A data table of four `{string*, function*}` entries: one registration candidate naming the table.
- T3. Two such calls: one candidate with two pairs (the proposal rule, not the candidate rule, asks for three).
- T3b. One such call: no candidate.
- T4. Four consecutive code pointers in data: one pointer table reaching four functions.
- T6. A synthetic export whose vector handler loads a peripheral data register and stores to a RAM base plus that
  value yields one `indexed_ram` entry with the base, width and `from_peripheral: true`.
- T7 (native lane). The exporter run on a synthetic Thumb image with such an I2C interrupt handler produces that
  entry, and `propose_kind` on the resulting index proposes `register_file`.
- T5. The index stays within `INDEX_MAX_BYTES`, keeping new candidates by rank as dispatcher candidates are kept.
