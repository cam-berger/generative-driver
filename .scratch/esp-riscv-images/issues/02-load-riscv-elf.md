# Load a RISC-V ELF in the kit analysis

Status: ready-for-agent
Done: K1, K2. Open: K3, the native-lane test.
Blocked by: 01

Seams: configurator (`kit_analysis._elf`).

## What to build

Per the [spec](../spec.md), interface 3.

## Behaviours to test first

`tests/test_kit_analysis.py`:

- K1. A 32-bit little-endian ELF of machine 243 is decided with the RV32 language and `ElfLoader`.
- K2. An ELF of an unmapped machine is still `undecided`, naming the machine.
- K3. `tests/native_ghidra.py` (real-Ghidra lane only): a two-function RV32IMC ELF yields both functions.
