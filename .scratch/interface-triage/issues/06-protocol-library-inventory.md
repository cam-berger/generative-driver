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
