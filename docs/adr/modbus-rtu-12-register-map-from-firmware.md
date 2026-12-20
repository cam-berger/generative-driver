# Register map from firmware

Status: needs-triage
Blocked by: 04; `interface-triage` 06

Seams: `resources/toolchain/libraries.json` (`library-registry/1`), brief `INVENTORY_LIBRARY.md`, `interpret_tasks`,
`HANDLER.md`.

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 8, for a map read from an image. ADR 0014's workstream `interface-triage` inventories a protocol
library as "one command per callback entry". For a library that serves a register map, that gives every device the same
few entries, one for each table. The unit becomes the address range a callback accepts.

A registry entry for such a library holds, for each table it serves, a hint to the callback and the library's address
bias. A library with a zero bias states zero; the field is never left out.

## Behaviours to test first

Synthetic exports and a made-up library entry, as the rules of `interface-triage` require:

- F1. A registry entry that names a table without an address bias is refused when the registry loads.
- F2. With kind `protocol_library` and such an entry, the inventory task receives each table's callback excerpt and its
  bias, and writes rows of `register-map/1`, not commands.
- F3. A scripted inventory in which the holding callback accepts application addresses 500 to 519 under a bias of 1
  gives rows at wire addresses 499 to 518.
- F4. The same callback's range check gives one `rejects` row for the table, with the exception code the entry maps the
  callback's error to, and the row's tests are wire addresses 498 and 519.
- F5. A handler task covers one range the callback treats alike, with that branch as its code excerpt. The number of
  tasks follows the callback's branches, not the number of registers.
- F6. The stage notes record the entry, the bias and where in the image each hint matched.
- F7. At probe, the edge reads of ticket 10 test the bias: data at wire addresses 499 and 518 agrees with a bias of 1,
  and a device that refuses 499 is a departure that names the bias. With that ticket's opt-in, exception 02 at 498 and
  519 completes the test.
