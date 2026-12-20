# Conformance record at probe

Status: needs-triage
Blocked by: 04, 06. The two identification requests need 13.

Seams: runtime (the profile), toolchain (a tool `modbus_conformance` for probe and for device-first interpretation),
configurator (probe handoff checks, stage notes, verdict), probe brief.

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 7. The profile assumes the standard; this record says how far one device keeps it. A
departure is a fact about the device and never a defect of the model.

The reads just outside a declared range touch addresses no document describes. They run only where the operator has
opted in, as for `acquire_register_sweep`; ADR 0017 lists this as an open point.

## Behaviours to test first

`tests/test_modbus_profile.py` and `tests/test_configurator.py`, on scripted devices:

- C1. The tool takes the model and nothing else. Its requests follow from the channel and the identity operation, every
  one is a read function, and it needs no effect grant.
- C2. On a device that keeps the standard, `protocol-conformance/1` lists each request with what was expected and what
  was observed, and no departure. It records the latency of the identity reply.
- C3. A device that answers a frame whose CRC is inverted: a departure. It is the one that matters most: a device that
  does not check a read's CRC may not check a write's either. The record states the departure and no more, since a read
  cannot show how the device treats a write.
- C4. A device that stays silent for function 17 or for function 43 with `mei` 14: a departure, and the answer `silent`
  is offered for the behaviour table.
- C5. A device that refuses the first or the last address of a declared range: a departure that names the range, and an
  open question for ground, because the documents and the device disagree about what exists.
- C6. With the opt-in, a device that returns data just outside a declared range: a departure that names the address.
  Without the opt-in those requests are not sent, and the record says so. A side with no address (below 0 or above
  65535) or inside another declared range is not asked either, and the record says which. The tool's requests are the
  kit's own and pass the range refusal that binds the model's steps (ADR 0017 interface 1).
- C7. The record is an artifact of the probe handoff, hashed and bound to the model that wrote it. The handoff's
  configurator check `conformance` reads `recorded`, `not_run` or the number of departures; `not_run` is an open
  question and stops nothing.
- C8. The emit handoff carries the record's hash and its departures, so the final verdict names them. The package's five
  files do not change.
