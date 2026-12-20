# Link settings from the binding

Status: needs-triage
Blocked by: 04

Seams: runtime (`transports.validate_binding`, `transports.open_transport`, the profile), configurator
(`binding_identity`, `supplied/evaluate.adapt_model`), `README.md` of a package (`_toolchain/readme.BINDINGS`).

## What to build

The settings half of [ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 5: `unit`, `baudrate`, `parity`, `stopbits`. The unit address and the
serial settings are set where a device is installed, so one package has to serve devices that differ in them. Related:
`supplied-transports` ticket 01, which rewrites the same wiring function.

## Behaviours to test first

`tests/test_modbus_profile.py`, `tests/test_serial_transport.py` and `tests/test_supplied_stages.py`:

- L1. With `link: {"unit": 5}` the model's read for unit 1 is sent as `05 03 00 02 00 01 24 4e`, and only unit 5's reply
  is accepted.
- L2. `link.baudrate`, `parity` and `stopbits` replace the channel's values when the port opens. A `tcp` binding that
  holds one of them is refused.
- L3. A `link` on a channel without a profile, an unknown key, unit 0 and unit 248 are refused with code `binding`
  before the port opens.
- L4. `binding_identity` gives the same lease with and without `link`, so two runs on one port exclude each other
  whatever their units.
- L5. `adapt_model` keeps the channel's `protocol` when it wires a `uart` model to a TCP binding. Today it replaces the
  channel with `{"type": "tcp"}`.
- L6. One package drives two devices that differ in unit address with no file of the package changed.
- L7. Each result names the link in effect (unit, baud rate, parity, stop bits), so a record shows which unit answered.
- L8. A profile channel whose `bytesize` is not 8 is refused.
- L9. The package's README shows the binding with its `link` fields.
