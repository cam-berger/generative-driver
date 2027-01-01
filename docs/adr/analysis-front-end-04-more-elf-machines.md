# Map AVR and MSP430 ELFs

Status: ready-for-agent
Done: M1, M2, with language ids checked against Ghidra 12.2 (`avr8:LE:16:default`, `TI_MSP430:LE:16:default`;
e_flags variants are not chosen). Open: M3, the native-lane test.

Seams: configurator (`kit_analysis.ELF_LANGUAGES`).

Workstream `analysis-front-end`; its terms and rules are in
[ticket 03](analysis-front-end-03-firmware-file-formats.md).

## What to build

`ELF_LANGUAGES` adds AVR (83) and MSP430 (105) with the installed Ghidra's language ids. Before this workstream it
mapped ARM, AArch64 and Xtensa; RISC-V came with esp-riscv-images (`.scratch/resolved.md`).

## Behaviours to test first

- M1. A 32-bit little-endian ELF of machine 83 decides the AVR language; machine 105 the MSP430 language.
- M2. The `why` names the machine and the language.
- M3 (native lane). A two-function AVR ELF yields both functions.

## Out of scope

Raw AVR and MSP430 images. They have no self-describing header, so they load only through
[ticket 03](analysis-front-end-03-firmware-file-formats.md)'s conversion with an operator-named `architecture` (its
F7 and F8).
