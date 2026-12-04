# Name peripherals from an SVD file

Status: needs-triage

Seams: configurator (run options, kit analysis), analysis kit (a new prescript).

## Problem

Workers cannot tell from the code which peripheral carries the host interface, because peripheral registers are
bare addresses.

## What to build

[Spec](../spec.md) interface 6, once the decision in the spec is made. The prescript creates memory blocks and labels
for each peripheral and register; the index lists, per function, the peripherals it touches.

## Behaviours to test first

- S1. An SVD file named in the options is hashed into the decision and the analysis key.
- S2. The index's entry for a function that reads `0x40013804` lists `USART1.DR` (synthetic SVD and image).
- S3. A malformed SVD file leaves the analysis made without names and says why.
