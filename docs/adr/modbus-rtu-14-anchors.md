# Anchors in the ledger and the verdict

Status: needs-triage
Blocked by: ADR 0017 accepted; `honest-ledger` 02

Seams: runtime (`engine.validate_model`), configurator (`verdict.self_evidence`, `device_evidence.emitted_ledger` and
`_device_diff`, stage notes, the record of a device dispatch), `supplied/instrument_evidence`, `DEVICE_FIRST.md`,
`INTERFACE_MODEL.md` (the code `not_confirmed_on_device`), client interface (`coverage`), `CONTEXT.md` (Anchor).

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 10, for every model on every channel. A well-formed reply shows that a request was framed
correctly and nothing about what the bytes mean. An anchor is a prediction the device could have failed, made from
something other than the device's own reply, that the configurator itself saw the device meet. It is computed from the
configurator's records, never from a worker's report or from the text of a provenance entry.

Not in this ticket, and open in ADR 0017: a reading the operator of a generic run states, and a range of values as a
fifth anchor.

## Behaviours to test first

`tests/test_configurator.py` and `tests/test_behaviour_ledger.py`, scripted workers; N14 in
`tests/test_driver_contract.py`:

- N1. An output that names an instrument, compared within the mission's tolerance on a live call: `reference`.
- N2. An output decoded only from bytes a step's `expect` pins, with its one value stated as an `enum` of one member or
  as bounds no further apart than one millionth of the larger one's magnitude, where the run's first live exchange with
  that request already ran under both and succeeded: `pinned`.
- N3. The same output where an earlier live exchange sent that request without the `expect` or without the stated value,
  or failed under them: `none`. The record of a dispatch holds the expectation and the value rule each exchange ran
  under, so the order can be read back.
- N4. An output through which an `agreed` row's effect was read back: `readback`.
- N5. Any other output: `none`. Of several anchors the strongest stands, in the order `reference`, `pinned`, `readback`,
  `none`.
- N6. `coverage.outputs` lists the anchor of each output, and `coverage.outputs_unconfirmed` those with neither
  `reference` nor `pinned`. A posted evaluator verdict keeps its `equivalent` and gains both.
- N7. `equivalent` is computed as ADR 0016 says. No anchor changes it.
- N8. The probe and ground notes name the unconfirmed outputs in one open question, the first five by name and the rest
  by count.
- N9. In a device-first run, when ground is observed, an unconfirmed output without the uncertainty
  `not_confirmed_on_device` is one `anchor` entry of the device diff. It starts a repair once. If it is still there
  afterwards it is an open question and the run goes on.
- N10. The tool of an output with that uncertainty shows its `Warning:` line, rendered from the model as any uncertainty
  is.
- N11. The notes name a confirmed output that still carries the uncertainty.
- N12. A run with firmware starts no repair for a missing uncertainty.
- N13. An output whose bytes are pinned and whose value is not stated, or is stated with wider bounds or as an `enum` of
  more than one member, or whose pinned bytes are all `00` or all `ff`: `none`. The bytes `0001` stated as
  `enum: [1, 256]`, which either byte order meets, give `none`.
- N14. `validate_model` refuses a model whose pinned bytes decode outside the output's `value` rule, naming the output.
  A float pinned as `41ac0000` and stated as 21.5, decoded with `word_swap` set, gives 2.36e-41 and is refused before
  any I/O.
