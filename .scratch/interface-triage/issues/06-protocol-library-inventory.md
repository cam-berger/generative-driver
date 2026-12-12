# Protocol-library inventory and registry

Status: needs-triage
Blocked by: 03

Seams: `resources/toolchain/libraries.json` (`library-registry/1`), brief `INVENTORY_LIBRARY.md`.

## What to build

A registry entry per library: `{markers, framing, callback_table_hint, documents}`. Start with FreeMODBUS only;
each further library is its own ticket with a corpus entry that uses it.

## Behaviours to test first

- L1. A synthetic export carrying FreeMODBUS markers proposes `protocol_library` with the entry named.
- L2. The inventory task receives the entry's framing and callback-table hint.
- L3. A registry entry without markers is refused when the registry loads.

## Comments

- 2026-12-10, planning agent: ADR 0017 (Proposed) changes the unit of this inventory for a library that serves a
  register map: the address ranges each callback accepts, not the callbacks, with the library's address bias in its
  registry entry. `.scratch/modbus-rtu` ticket 12 holds the behaviours. The library named above shaped that design, so
  it is development material: a development entry of a cell and never a test entry
  (`docs/research/2026-12-10-modbus-rtu.md`, section 8).
