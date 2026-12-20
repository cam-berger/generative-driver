# Corpus manifest and first cells

Status: ready-for-human

Seams: benchmark corpus.

## What to build

[ADR 0013](0013-how-a-generality-claim-is-measured.md#workstream-generality-eval) interface 2, and entries for cells A to D and N. For each image: confirm its licence permits use,
build or obtain it reproducibly (pinned source revision, toolchain and flags in the recipe), write a mission whose
tasks the firmware actually serves, and write the answer key from the source code, not from a kit run.

## Done when

Each of cells A to D and N has at least three entries whose emulator recipe boots and answers one identity request
through the provider of ticket 01.

## Comments

- 2026-12-10, planning agent: the library ADR 0013 names as cell D's first candidate shaped the design of ADR 0017
  (Proposed), so it is a development entry. `modbus-rtu` ticket 01 asks someone other than the designer to
  choose and seal the cell's test entries, and proposes cells H, K and P and an axis for what the kit was given.
