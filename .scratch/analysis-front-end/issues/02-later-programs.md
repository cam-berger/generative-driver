# Find and seed a later program

Status: ready-for-agent
Blocked by: 01

Seams: analysis kit (`image_map_check.py`), configurator (`kit_analysis._raw`).

## Problem

A bootloader-plus-application dump hides the application behind a computed jump. Its vector table may lie past the
first 64 KiB and is never seeded.

## What to build

[Spec](../spec.md) interfaces 1 and 3. A later table counts only when its reset vector and at least three handlers
fall inside the image under the best mapping.

## Behaviours to test first

- P1. A synthetic image with tables at 0 and at 0x10000 decides two programs, roles `first` and `later`, both seeded.
- P2. A later table at an address not 128-aligned is not reported; a coherent one at a 256-aligned address is.
- P3. Random bytes past the first table that happen to look like a stack pointer and an odd word are not reported
  (fixed seed, at least 1 MiB of random data).
- P4. The `why` of the decision names both programs.
- P5. A later table with a valid stack pointer, reset vector and one handler is listed under `later_candidates` and
  not seeded; named in the `vector_tables` option, it is seeded and recorded as operator-named.
