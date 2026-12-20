# Register map from documents

Status: needs-triage
Blocked by: 04, 07

Seams: toolchain (`DEVICE_FIRST.md`, a brief `REGISTER_MAP.md`, a workspace script `register_check.py` beside
`validate.py`), configurator (stage notes), `CONTEXT.md` (Register map).

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 8, for a map written from supplementary documents. A document is a claim about the device.
The map records each claim before the device is asked, with the notation the document printed and the rule that turned
it into a wire address, so a later request can show the claim wrong.

## Behaviours to test first

`tests/test_interpret_tasks.py` and `tests/test_input_paths.py`, with a made-up register document:

- R1. `registers.json` is refused, naming the item, for an unknown table, an address beyond 65535, two items of one
  table that overlap, a `count` that does not fit its `type`, and an item without `source`.
- R2. The rule is one of a fixed list, and applying it to `as_written` gives the item's table and address: "40001" under
  the five-digit rule is `holding` 0, "30010" is `input` 9, and "0x0100" under the hexadecimal rule is 256. An item
  whose address disagrees with its own notation is refused.
- R3. Two items of one table and one source under different rules are reported.
- R4. `register_check` reports a `modbus` step that starts or ends inside an item, and one that reads across addresses
  the map does not list.
- R5. It reports an output whose decoder disagrees with its item in type, `byteorder`, `word_swap`, `scale` or unit.
- R6. It lists the items no operation serves, and apart from them those left out for a `hazard`.
- R7. It reports an operation that serves a `hazard` item the mission does not name.
- R8. It reports a request longer than the map's `registers_per_read`.
- R9. In device-first interpretation the stage notes hold the hash of `registers.json` as it stood before the first
  request beyond identity. A later change to an item names the transcript entry that caused it.
