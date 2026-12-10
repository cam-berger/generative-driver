# A simulated register-map device with planted disagreements

Status: needs-triage
Blocked by: ADR 0013 accepted. A graded run on it needs 15.

Seams: client interface (control endpoint). Lives with the benchmark, beside the provider of `.scratch/generality-eval`
ticket 01.

## What to build

A provider for one simulated Modbus RTU device, for cell P of ticket 01.

- **The map** is drawn from a seed: tables, items, types, word orders, scales, access, the writes that are range-checked
  and the address notation its document uses. The map is the answer key and stays in the evaluator's vault.
- **The device** serves the map through an independent Modbus implementation, never the kit's profile, as RTU frames on
  a TCP socket. A fault of the profile then cannot hide behind the same fault in the device.
- **The document** is rendered from the map as a register table in the drawn notation, with one planted disagreement or
  none: an address notation that is off by one, a word order stated wrongly, a scale wrong by a factor of ten, or an
  item the document lists and the device does not serve.
- **Instrument readings** (`observe`) are the true values of the items the mission names, so a `reference` anchor is
  possible and a planted error is observable.

## Behaviours to test first

Against the kit's `client_interface`:

- S1. `status` reports healthy, the session id and a TCP binding; `observe` returns the declared readings with units;
  `replace` restores the initial register contents and verifies them.
- S2. A seed gives the same map, device and document on every draw. With no plant, every item of the document agrees
  with the device.
- S3. Each plant changes one thing, and the answer key names the item and the kind of plant.
- S4. The device refuses an address outside its map with exception 02 and a range-checked write with exception 03.
- S5. The provider imports no module of `interface_runtime`.
- S6. With ticket 15, a run started from the document with the `replay` executor reaches `completed` on the provider.
