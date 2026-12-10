# The kit analysis loads the images real devices ship

Status: resolved (02); ready-for-agent (the open parts of 01, 03 and 04); needs-triage (05)

Corrections and extensions to the kit analysis. No ADR: the kit analysis's contract (`kit-analysis-index/1`, the
decision record) only gains fields. Seams: configurator (kit analysis), toolchain (acquire), analysis kit scripts.

## Problem

This is the tree as found on 2026-12-03, when the work was planned. Ticket 02's entry in
[resolved work](../resolved.md#analysis-front-end-ticket-02) and the `Done:` line of each open ticket say what has
changed since.

The kit analysis decides how to load an image in `kit_analysis._decide`:

- **Raw images** must be Cortex-M with a decisive vector table at file offset 0 (`_raw`). Anything else is
  `undecided`, and the worker runs Ghidra itself with no seeding.
- **Seeding** (`SeedCortexM.java`) disassembles from the reset vector only. Interrupt handlers are reachable only
  through the vector table, so firmware that handles its host interface in an interrupt, as most I2C and SPI
  peripheral-role firmware does, may never be decompiled.
- **Bootloaders.** A flash dump with a bootloader at the start, which `acquire_stm32_flash` reads from
  `0x08000000`, contains the application behind a computed jump. `image_map_check.find_vector_tables` finds tables
  only in the first 64 KiB (`SCAN_LIMIT`), and the second program is never seeded.
- **File formats.** Only raw bytes and ELF are read. Intel HEX, Motorola S-record and UF2, the usual distribution
  formats for AVR, PIC and many vendor tools, are not.
- **Machines.** `ELF_LANGUAGES` mapped ARM, AArch64 and Xtensa only. It now maps RISC-V too, which came with the
  esp-riscv-images workstream (`.scratch/resolved.md`), and AVR (83) and MSP430 (105), from ticket 04.
- **Peripherals** are unnamed: without an SVD file a worker sees `DAT_40013804`, not `USART1.DR`.

## Terms

- **Program**: one vector table and the code reachable from it. A dump may hold several.
- **Seed**: an address the analysis disassembles and makes a function at before auto-analysis.

## Interfaces

1. The decision record gains `programs`: a list of `{vector_file_offset, load_base, seeds, role}` with `role`
   `first` or `later`. The prescript's arguments are the vector-table addresses, never handler addresses; the script
   derives the seeds from each table's entries. The configurator computes `seeds` from the same tables by the same
   rule for the record, and a native-lane test checks that the two agree.
2. `SeedCortexM.java` takes a list of vector-table addresses (one argument per table) and seeds every non-zero, odd, in-image entry of each
   table (reset, faults, and each IRQ), not only reset. It labels them `vector_<n>` unless named.
3. `image_map_check` scans the whole image past 64 KiB for vector tables at 128-byte alignment, the smallest
   alignment the Armv7-M and Armv8-M `VTOR` allows, so a table aligned to 256 bytes for a device with few interrupts
   is found. Finer alignment admits more false positives, so a later table is reported only when it is coherent with
   the best mapping: an 8-byte-aligned SRAM stack pointer, a Thumb reset vector inside the image, and at least three
   further non-zero handlers inside the image. The scan is bounded by `MAX_WORDS`. A table with a valid stack pointer
   and reset vector but fewer handlers (a sparse table, such as one with a single bus interrupt) is not seeded
   automatically; it is listed under `later_candidates` with its offsets, and the operator may name it in the run's
   `vector_tables` option, whose tables are seeded as `later` programs and recorded as operator-named.
4. Acquire converts `.hex`, `.srec`/`.s19`/`.mot` and `.uf2` inputs to `interpret-input.bin` plus
   `load_address` (the lowest address). These formats do not name the processor, so a run may name an
   `architecture` option (`cortex-m`, `avr`, `msp430`) that the conversion record carries and the kit analysis uses
   for the converted image: `avr` and `msp430` load with `BinaryLoader` and that processor's language at
   `load_address`. Each is seeded from its own reset vector. AVR resets to address 0 unless the boot reset fuse
   (`BOOTRST`) moves reset to the start of the boot section, so a run with `architecture: avr` may also name
   `reset_address` (default `0`): the entry there is seeded as the reset program, and the image must cover it. When
   `reset_address` is not 0 and the image also covers address 0 (an application plus bootloader image), the vector
   table at 0 is seeded as a `later` program; a bootloader-only image needs only its reset address. MSP430 from the 16-bit little-endian
   word at `0xFFFE`, so the image must cover `0xFFFE` to `0xFFFF`. An image that lacks its architecture's reset
   vector is `undecided`, and the reason names the missing address. Without the option, today's Cortex-M check
   applies and anything else stays `undecided`. Conversion refuses gaps larger than 1 MiB and overlapping records. The original file
   is kept as an artifact with its hash; the conversion record names the format.
5. `ELF_LANGUAGES` adds AVR (83) and MSP430 (105) with the installed Ghidra's language ids.
6. (Ticket 05.) An operator may name an SVD file in the run's options; the analysis applies it to name peripheral
   blocks and registers, and the decision records its hash.

## Tickets

1. [Seed every vector](issues/01-seed-every-vector.md)
2. Find and seed a later program: resolved, see [resolved work](../resolved.md#analysis-front-end-ticket-02)
3. [Read Intel HEX, S-record and UF2](issues/03-firmware-file-formats.md)
4. [Map AVR and MSP430 ELFs](issues/04-more-elf-machines.md)
5. [Name peripherals from an SVD file](issues/05-svd-peripherals.md)

Order: 01, 02, 03, 04 in any order after 01; 05 needs a decision (below).

## Decision needed for 05

Whether SVD files are operator-supplied only (recommended: no network fetch, no bundling, the operator owns the
right to the file) or fetched from a pinned registry like `datasheets.json`.

## Rules for this work

- Synthetic images built in tests. The default suite never runs Ghidra; real-Ghidra checks go in the native lane.
- `skills_revision` / `toolchain_revision` digests change with the scripts; update pinned digests only where a test
  requires it.
- Report the effect on a development-set cell of ADR 0013 when one exists; until then, report none.
