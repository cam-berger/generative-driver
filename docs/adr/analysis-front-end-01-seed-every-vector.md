# Seed every vector

Status: ready-for-agent
Done: V1, V2 and the script. Open: V3, the native-lane test, which needs a Ghidra installation to write against.

Seams: analysis kit script (`SeedCortexM.java`), configurator (`kit_analysis._raw`, decision record).

First ticket of the workstream `analysis-front-end`: corrections and extensions to the kit analysis, so that it loads
the images real devices ship. No ADR: the kit analysis's contract (`kit-analysis-index/1`, the decision record) only
gains fields. Ticket 02, find and seed a later program, is resolved
([resolved work](../../.scratch/resolved.md#analysis-front-end-ticket-02)). Tickets
[03](analysis-front-end-03-firmware-file-formats.md), [04](analysis-front-end-04-more-elf-machines.md) and
[05](analysis-front-end-05-svd-peripherals.md) follow this one in any order; 05 waits for a decision it states.

## Problem

Seeding (`SeedCortexM.java`) disassembles from the reset vector only. Interrupt handlers are reachable only through
the vector table, so firmware that handles its host interface in an interrupt, as most I2C and SPI peripheral-role
firmware does, may never be decompiled, and the index then cannot rank those handlers.

## Terms

- **Program**: one vector table and the code reachable from it. A dump may hold several.
- **Seed**: an address the analysis disassembles and makes a function at before auto-analysis.

## What to build

For the first program only:

1. The decision record gains `programs`: a list of `{vector_file_offset, load_base, seeds, role}` with `role`
   `first` or `later`. The prescript's arguments are the vector-table addresses, never handler addresses; the script
   derives the seeds from each table's entries. The configurator computes `seeds` from the same tables by the same
   rule for the record, and a native-lane test checks that the two agree.
2. `SeedCortexM.java` takes a list of vector-table addresses (one argument per table) and seeds every non-zero, odd,
   in-image entry of each table (reset, faults, and each IRQ), not only reset. It labels them `vector_<n>` unless
   named.

## Behaviours to test first

- V1 (`tests/test_kit_analysis.py`). A decided raw image's decision lists `seeds` holding the reset vector and every
  other non-zero odd in-image entry of its table, in table order.
- V2. A table entry pointing outside the image is left out and counted under `seeds_skipped`.
- V3 (native lane, `tests/native_ghidra.py`). A synthetic Thumb image whose only path to a function is an IRQ entry
  of the table exports that function.

## Rules for the workstream

Tickets 03, 04 and 05 keep them too.

- Synthetic images built in tests. The default suite never runs Ghidra; real-Ghidra checks go in the native lane.
- `skills_revision` / `toolchain_revision` digests change with the scripts; update pinned digests only where a test
  requires it.
- Report an effect on the pass rate only from a draw of its own (ADR 0013 decision 6); until there is one, report none.
