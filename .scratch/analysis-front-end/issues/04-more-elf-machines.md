# Map AVR and MSP430 ELFs

Status: ready-for-agent

Seams: configurator (`kit_analysis.ELF_LANGUAGES`).

## Behaviours to test first

- M1. A 32-bit little-endian ELF of machine 83 decides the AVR language; machine 105 the MSP430 language.
- M2. The `why` names the machine and the language.
- M3 (native lane). A two-function AVR ELF yields both functions.

## Out of scope

Raw AVR and MSP430 images. They have no self-describing header, so they load only through ticket 03's conversion
with an operator-named `architecture` (spec interface 4, ticket 03 F7 and F8).
