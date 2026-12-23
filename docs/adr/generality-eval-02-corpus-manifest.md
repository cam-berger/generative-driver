# Corpus of real firmware

Status: ready-for-human

Seams: benchmark corpus.

## What to build

[ADR 0013](0013-how-a-generality-claim-is-measured.md#workstream-generality-eval) interface 2, for cells A to D and N,
in this order:

1. **Criteria**, with a closing date: the public sources searched, the cells' axis values, an interface a host drives,
   and that the image boots in the emulator and answers one request. They ask for nothing that only the kit needs, such
   as a read that can serve as its identity request: an image without one stays on the list, and if it is drawn, the
   kit's failure counts.
2. **The list** of every image that meets them, each with its hash, its licence and whether its source is public. It is
   committed with its own hash before any image is chosen.
3. **The entries**, for the images a release draws from the list (ticket 03). Confirm that the licence permits the use
   and record where the image came from, or its pinned source revision, toolchain and flags. Write a mission whose
   tasks the firmware serves. Write the answer key from the source code, or from the vendor's documents and tools where
   the source is closed, never from a run of the kit. Then admit the device (ADR 0013 decision 9).

Six images that all pass put the lower end at 0.54, and 17 put it at 0.80. So one list over the four cells says more
than three images in each.

## Done when

The list is committed with its hash, and every drawn image answers one request through the provider of ticket 01 and is
admitted.

## Comments

- 2026-12-10, planning agent: the library ADR 0013 names as cell D's first candidate shaped the design of ADR 0017
  (Proposed), so it is a development entry. `modbus-rtu` ticket 01 asks someone other than the designer to
  choose and seal the cell's test entries, and proposes cells H, K and P and an axis for what the kit was given.
- 2026-12-23, planning agent: the firmware published with the embedded-fuzzing papers is a place to start the list. One
  survey ([FirmReBugger, arXiv 2601.15774](https://arxiv.org/abs/2601.15774)) analysed 50 binaries from nine of them,
  P2IM and uEmu among them. Not checked: how many have an interface a host drives, how many answer in Renode or QEMU
  without a peripheral model made for fuzzing, and their licences. Cell D now names no candidate; `modbus-rtu` ticket 01
  has its criteria.
