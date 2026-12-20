# The effect follows the function code

Status: needs-triage
Blocked by: 04

Seams: runtime (the profile, `engine.validate_model`), `docs/support.md`, `INTERFACE_MODEL.md`.

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 3. The label a model gives an operation is checked against the requests it sends, and a
function code the profile does not know is stated as data and is never a read.

## Behaviours to test first

`tests/test_modbus_profile.py`:

- E1. `validate_model` refuses a `read` operation that holds function 5, 6, 15 or 16, naming the step. The same steps in
  a `write` or `actuate` operation are accepted.
- E2. An operation of read functions alone may be labelled `write` or `actuate`, as a read that changes the device must
  be. Its requests are then sent once whatever `read_retries` says (ticket 09, B6).
- E3. A step with a function code that is neither one of `/1` nor declared in the channel is refused by name.
- E4. A declared function (66, with a request of at most four bytes and a reply of four) is accepted only in a `write`
  or `actuate` operation. Its request is unit, function code, `data` and CRC, its reply is read by the declared length,
  and its exception reply reads `rejects`.
- E5. Declaring a function code that `/1` implements, or one outside 1 to 127, is refused.
- E6. A call of an operation with a declared function needs its effect grant and is refused without it before any I/O.
- E7. `docs/support.md` says that on a profile channel a `read` operation sends only requests the standard defines as
  reads, and that this does not show the device was left unchanged.
