# Acquire: identify, scan and sweep

Status: needs-triage
Blocked by: 04, 08

Seams: toolchain (`_toolchain/acquire.py`, `resources/toolchain/protocols.json`, `tools.json`), the profile (functions
17 and 43).

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 9: three tools, read-only and opt-in, each for a port the operator names, as
`acquire_bus_scan` and `acquire_register_sweep` are. They send read functions only and never address unit 0.

## Behaviours to test first

`tests/test_acquisition_pipeline.py`, on scripted devices:

- A1. `acquire_modbus_identify` sends function 43 with `mei` 14 (`01 2b 0e 01 00 70 77`) and function 17
  (`01 11 c0 2c`), and keeps both replies whole as identity evidence.
- A2. Exception 01 (`01 ab 01 9e f0`, `01 91 01 8c 50`) and silence are recorded as "not served". Neither is a failure
  of the tool.
- A3. The profile reads the objects of a function 43 reply (vendor name, product code, revision) and follows "more
  follows" up to a bound. It keeps a function 17 reply as bytes, since the standard leaves its content to the device.
- A4. `acquire_modbus_scan` listens first. When another host's frames are on the line it reports the units and functions
  it saw and sends nothing.
- A5. On a quiet line it tries the documents' link settings, then the operator's list, one read request each, and
  records every try. A valid reply or an exception reply ends the scan: either shows that a unit is there.
- A6. The scan is refused without the operator's opt-in, without an explicit port, beyond its bound on combinations, and
  on a port another run leases.
- A7. `acquire_modbus_sweep` reads functions 1 to 4 over the windows the operator bounds. It splits a refused block to
  find where the device begins to refuse, and reports the ranges that answer for each table.
- A8. Two snapshots separate words that stay from words that change. A device that answers every address gives no edges,
  and the result says so.
- A9. `protocols.json` holds `modbus-rtu` with hash-pinned sources of the two standards and no `match`, since no USB
  string names this protocol. `acquire_protocol_spec` stores them whole.

## Done when

A1 to A9 pass, and a person has taken the two standards' URLs and hashes from the Modbus Organization's own site. The
drafting session could not reach that site and read both standards from a mirror.
