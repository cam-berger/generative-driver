# A language id that is not installed

Status: resolved

Seams: analysis kit (`resources/tools/workspace/ghidra_run.py`).

## What to build

Interface 3 of the spec.

## Behaviours to test first

- L1. An id that no `.ldefs` file lists is refused before Ghidra is launched, with the ids of the same processor.
- L2. A listed id is launched as before.
- L3. A folder with no `.ldefs` file is not checked.

## Done

`installed_languages` and `unknown_language` in `ghidra_run.py`, called by `run` beside `preflight`;
`test_03_L1` to `L3` in `tests/test_ghidra_exports.py`, against a scripted Ghidra with invented `.ldefs` files. The
files read are those of `Ghidra/Processors/*/data/languages` and `Ghidra/Extensions/*/data/languages`. Not run against
an installed Ghidra.
