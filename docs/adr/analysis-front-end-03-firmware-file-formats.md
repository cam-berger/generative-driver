# Read Intel HEX, S-record and UF2

Status: ready-for-agent
Done: F1 to F6. The parsers are in `_toolchain/firmware_formats.py`, and since `firmware-acquisition` ticket 01 acquire
calls them, its record carries the load address and the kit analysis uses it. Open: F7 and F8, which need the run's
`architecture` option and AVR and MSP430 seeding scripts that need a Ghidra installation to write against.

Seams: toolchain (`acquire_firmware_artifact`), configurator (kit analysis decision takes the conversion's
`load_address`).

First open ticket of the workstream `analysis-front-end`: corrections and extensions to the kit analysis, so that it
loads the images real devices ship. No ADR: the kit analysis's contract (`kit-analysis-index/1`, the decision record)
only gains fields. Tickets 01 and 02 are resolved
([resolved work](../../.scratch/resolved.md#analysis-front-end-ticket-01)). This one,
[04](analysis-front-end-04-more-elf-machines.md) and [05](analysis-front-end-05-svd-peripherals.md) go in any order; 05
waits for a decision it states. The workstream's terms and rules are at the end.

## Problem

Only raw bytes and ELF were read. Intel HEX, Motorola S-record and UF2, the usual distribution formats for AVR, PIC
and many vendor tools, were not. They are now, but the kit analysis still decides no such image but a Cortex-M one.

## What to build

Acquire converts `.hex`, `.srec`/`.s19`/`.mot` and `.uf2` inputs to `image.bin` plus `load_address` (the lowest
address). Parsers are standard library only, in one new module under `_toolchain/`.

- These formats do not name the processor, so a run may name an `architecture` option (`cortex-m`, `avr`, `msp430`)
  that the conversion record carries and the kit analysis uses for the converted image: `avr` and `msp430` load with
  `BinaryLoader` and that processor's language at `load_address`. Each is seeded from its own reset vector.
- AVR resets to address 0 unless the boot reset fuse (`BOOTRST`) moves reset to the start of the boot section, so a
  run with `architecture: avr` may also name `reset_address` (default `0`): the entry there is seeded as the reset
  program, and the image must cover it. When `reset_address` is not 0 and the image also covers address 0 (an
  application plus bootloader image), the vector table at 0 is seeded as a `later` program; a bootloader-only image
  needs only its reset address.
- MSP430 is seeded from the 16-bit little-endian word at `0xFFFE`, so the image must cover `0xFFFE` to `0xFFFF`.
- An image that lacks its architecture's reset vector is `undecided`, and the reason names the missing address.
  Without the option, today's Cortex-M check applies and anything else stays `undecided`.
- Conversion refuses overlapping records. A gap larger than 1 MiB separates two regions, and the image is the one that
  holds the start address, or else the largest. Until 2027-01-01 such a gap was refused. That refused every UF2 file
  that `picotool` makes for an RP2350, whose first block goes to the end of the flash, and files that place the chip's
  settings far from its program. The original file is kept as an artifact with its hash; the conversion record names
  the format.
- Conversion refuses a file that is cut short: an Intel HEX file without its end record, a UF2 file with fewer blocks
  than its blocks say it has, or an S-record file with fewer data records than a count in it says stand before it. An
  S-record file without a count or a last record is accepted, since the format demands neither.

## Behaviours to test first

- F1. An Intel HEX file with extended linear address records becomes the expected bytes and `load_address`.
- F2. A record with a wrong checksum is refused, naming the line.
- F2b. A file that is cut short is refused, a UF2 file also where the blocks for one of its chip families are not
  whole (`test_01_A6_…`).
- F3. S-record S1/S2/S3 data records; an S0 header is kept in the conversion record.
- F4. UF2 blocks out of order are assembled; a family id is recorded.
- F5. A gap larger than 1 MiB separates two regions. The record names both, and the image is the region that holds the
  start address, or else the largest. Interpretation gets the other one beside it (`test_02_S9_…`).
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

## Terms of the workstream

- **Program**: one vector table and the code reachable from it. A dump may hold several.
- **Seed**: an address the analysis disassembles and makes a function at before auto-analysis.

## Rules for the workstream

Tickets 04 and 05 keep them too.

- Synthetic images built in tests. The default suite never runs Ghidra; real-Ghidra checks go in the native lane.
- `skills_revision` / `toolchain_revision` digests change with the scripts; update pinned digests only where a test
  requires it.
- Report an effect on the pass rate only from a draw of its own (ADR 0013 decision 6); until there is one, report none.
