# The profile seam and the `modbus` step

Status: needs-triage
Blocked by: ADR 0017 accepted; 01; `interface-model-8` 01

Seams: runtime (a profile module, `engine.validate_model`, `engine.execute`, `transports.validate_channel`, `faults`),
`INTERFACE_MODEL.md`, `CONTEXT.md` (Profile, Wire address).

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interfaces 1 and 2 for functions 1 to 6, 15 and 16. The link fields are ticket 08, declared functions
ticket 05, and functions 17 and 43 ticket 13. The profile is written from the two standards, with the section of each
rule cited beside it.

## Behaviours to test first

A new `tests/test_modbus_profile.py`, on a scripted stream and a made-up register-map device beside
`tests/toy_protocols.py`:

- P1. `validate_model` refuses a profile the runtime does not hold, naming it and the profiles it holds. It refuses
  `protocol` in a `/7` model.
- P2. On a profile channel an `exchange` step is refused. On a channel without a profile a `modbus` step is refused.
  `delay` is accepted on both.
- P3. Function 3, address 2, quantity 1 for unit 1 sends `01 03 00 02 00 01 25 ca`. The reply `01 03 02 00 fa 38 07`
  gives the capture `00 fa`, and an `integer` output at offset 0 with scale 0.1 reads 25.0.
- P4. The exception reply `01 83 02 c0 f1` ends the call as a rejection: the entry holds `device_rejected: true` and
  `exception: 2`, and `answer_of` reads `rejects`. A write's `01 86 02 c3 a1` does the same when it arrives, not at the
  deadline.
- P5. With no byte before the deadline the error is `timeout`, the entry is `attempted` with an empty `rx_hex`, and
  `answer_of` reads `silent` once the identity is verified.
- P6. A reply with a bad CRC is error `integrity`. A reply from another unit, with another function code, with a byte
  count that does not fit the request, or with an echo that differs from the request is error `protocol`. Each carries
  `fault: host`, and `answer_of` reads no answer.
- P7. Function 6 sends `01 06 00 02 01 13 68 57` and accepts its echo. Function 16 with two registers sends
  `01 10 00 10 00 02 04 41 ac 00 00 26 be` and accepts `01 10 00 10 00 02 40 0d`. Functions 5 and 15 are covered in the
  same way.
- P8. Validation refuses a unit outside 1 to 247; a quantity beyond the standard's limit for its function (125 registers
  or 2000 bits in a read, 123 registers or 1968 bits in a write); `values` whose length disagrees with the quantity; a
  `check` part in `values`; and an `address` over a parameter whose bounds let the request pass 65535.
- P9. With `ranges` for a table, `validate_model` refuses a step whose address and quantity do not lie within one range,
  and a step over a parameter whose bounds do not keep it within one range. A call outside the parameter's bounds is
  refused before any I/O, as today.
- P10. A reply delivered one byte at a time, and in two parts split inside the CRC, gives the same result as one
  delivered whole.
- P11. An entry holds the whole frames as `tx_hex` and `rx_hex`, and `modbus: {function, address, quantity}`. A probe
  record of `modbus` steps replays byte for byte.
- P12. An identity operation of `modbus` steps with `expect` verifies. One without `expect` is refused unless the
  operation states the uncertainty `identity_by_address`; the tool of each `write` and `actuate` operation of that model
  then repeats the warning.
- P13. Every `/7` fixture runs unchanged.
