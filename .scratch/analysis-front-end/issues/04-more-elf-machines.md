# Map AVR and MSP430 ELFs

Status: ready-for-agent

Seams: configurator (`kit_analysis.ELF_LANGUAGES`).

## Behaviours to test first

- M1. A 32-bit little-endian ELF of machine 83 decides the AVR language; machine 105 the MSP430 language.
- M2. The `why` names the machine and the language.
- M3 (native lane). A two-function AVR ELF yields both functions.

## Out of scope

Raw AVR and MSP430 images: they have no self-describing header; ticket 03's HEX path covers how they are usually
shipped.
