# Read Intel HEX, S-record and UF2

Status: ready-for-agent
Done: F1 to F5, the parsers in `_toolchain/firmware_formats.py`, not yet called by acquire. Open: F6 to F8, which need acquire to write the conversion record, the run's `architecture` option, the kit analysis reading both, and AVR and MSP430 seeding scripts that need a Ghidra installation to write against.

Seams: toolchain (`acquire_firmware_artifact`), configurator (kit analysis decision takes the conversion's
`load_address`).

## What to build

[Spec](../spec.md) interface 4. Parsers are standard library only, in one new module under `_toolchain/`.

## Behaviours to test first

- F1. An Intel HEX file with extended linear address records becomes the expected bytes and `load_address`.
- F2. A record with a wrong checksum is refused, naming the line.
- F3. S-record S1/S2/S3 data records; an S0 header is kept in the conversion record.
- F4. UF2 blocks out of order are assembled; a family id is recorded.
- F5. A gap larger than 1 MiB is refused, naming both addresses.
- F6. The kit analysis decides a converted Cortex-M image at the conversion's `load_address`, not at its own guess.
- F7. A converted image with `architecture: avr` is decided with the AVR language and `BinaryLoader` at its
  `load_address`, seeded from the jump at address 0. An `msp430` image loaded at `0xC000` is seeded from the word at
  `0xFFFE`, not from its first bytes.
- F7b. An `msp430` image that does not cover `0xFFFE` is `undecided`, naming the address; likewise an `avr` image
  that does not cover its `reset_address` (address 0 when the option is absent).
- F7c. A bootloader-only `avr` image loaded at `0x7000` with `reset_address: 0x7000` is decided and seeded from the
  entry at `0x7000`, although it does not cover address 0.
- F7d. A combined `avr` image covering `0x0000` and `0x7000` with `reset_address: 0x7000` seeds `0x7000` as the
  reset program and the vector table at 0 as a `later` program.
- F8. A converted AVR image with no `architecture` option is `undecided`, and the reason names the option.
