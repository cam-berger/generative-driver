# A language id that is not installed

Status: ready-for-agent

Seams: analysis kit (`resources/tools/workspace/ghidra_run.py`).

## What to build

Interface 3 of the spec.

## Behaviours to test first

- L1. An id that no `.ldefs` file lists is refused before Ghidra is launched, with the ids of the same processor.
- L2. A listed id is launched as before.
- L3. A folder with no `.ldefs` file is not checked.
