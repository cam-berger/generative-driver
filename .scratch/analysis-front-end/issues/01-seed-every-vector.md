# Seed every vector

Status: ready-for-agent
Done: V1, V2 and the script. Open: V3, the native-lane test, which needs a Ghidra installation to write against.

Seams: analysis kit script (`SeedCortexM.java`), configurator (`kit_analysis._raw`, decision record).

## Problem

Only the reset vector is seeded. Interrupt handlers reached only through the vector table may never be decompiled,
and the index then cannot rank them.

## What to build

[Spec](../spec.md) interfaces 1 and 2, for the first program only.

## Behaviours to test first

- V1 (`tests/test_kit_analysis.py`). A decided raw image's decision lists `seeds` holding the reset vector and every
  other non-zero odd in-image entry of its table, in table order.
- V2. A table entry pointing outside the image is left out and counted under `seeds_skipped`.
- V3 (native lane, `tests/native_ghidra.py`). A synthetic Thumb image whose only path to a function is an IRQ entry
  of the table exports that function.
