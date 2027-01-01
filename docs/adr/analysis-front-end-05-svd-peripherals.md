# Name peripherals from an SVD file

Status: needs-triage

Seams: configurator (run options, kit analysis), analysis kit (a new prescript).

Workstream `analysis-front-end`; its terms and rules are in
[ticket 03](analysis-front-end-03-firmware-file-formats.md).

## Problem

Workers cannot tell from the code which peripheral carries the host interface, because peripheral registers are
bare addresses: without an SVD file a worker sees `DAT_40013804`, not `USART1.DR`.

## Decision needed

Whether SVD files are operator-supplied only (recommended: no network fetch, no bundling, the operator owns the
right to the file) or fetched from a pinned registry like `datasheets.json`.

## What to build

Once the decision is made: an operator may name an SVD file in the run's options; the analysis applies it to name
peripheral blocks and registers, and the decision records its hash. The prescript creates memory blocks and labels
for each peripheral and register; the index lists, per function, the peripherals it touches.

## Behaviours to test first

- S1. An SVD file named in the options is hashed into the decision and the analysis key.
- S2. The index's entry for a function that reads `0x40013804` lists `USART1.DR` (synthetic SVD and image).
- S3. A malformed SVD file leaves the analysis made without names and says why.
