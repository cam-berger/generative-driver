# A reply that is data alone can qualify

Status: needs-triage
Blocked by: none

Seams: runtime (`qualify.binary_fault`, `qualify.operation_suite`, `engine.validate_model`), `INTERFACE_MODEL.md`.

## Problem

Measured in the [experiment](../../.scratch/modbus-rtu/experiment/README.md): of six correct `frame` reads with a checked CRC, five fail the
qualifier with the guard gaps `unrelated` and `mutate`. An invented framed device with no Modbus in it fails the same
way (`toy_dataonly.py`). There are two causes.

- `mutate:<pinned>` changes the last pinned byte, and `_reframe` then rebuilds the frame from its body. When that byte
  lies in the header (the sync bytes or the length field), the rebuilt frame is the positive reply again, and the engine
  is blamed for accepting it.
- `unrelated` changes the first content byte and keeps the frame well formed. A reply whose content is data alone has no
  response code to pin, so no model can refuse the changed frame.

Qualification is a note and not a gate ("both are notes", `supplied/stages.py`), so the cost is a worker's effort on a
guard that cannot be written, and a correct operation recorded as not qualified. No test in `tests/` names a binary
fault (`corrupt_check`, `bad_sync`, `bad_length`) or a `mutate` case today, which may be why the first cause went
unseen.

## What to build

The first cause is a defect and is corrected whatever the owner decides. The second is the owner's choice: let a model
say that a reply holds no response code, and qualify it with that stated, or keep failing such operations. This ticket
describes the first option.

A step's `expect` may hold `"no_response_code": true` (the name is open). The model then states the uncertainty
`reply_not_discriminated` on the operation, and the tool renders it as a `Warning:` line: a stale reply of the same
shape would be decoded as this one.

## Behaviours to test first

A new `tests/test_qualify_frames.py`, with the invented framed device of the experiment and its two reads (one reply
repeats the opcode, the other is data alone):

- Q1. A `mutate` case whose changed byte lies in the header that `_reframe` rebuilds is not applicable, and its note
  says that `bad_sync` and `bad_length` cover those bytes. It is no guard gap.
- Q2. With `no_response_code: true`, `unrelated` is not applicable to that step, the operation's result holds
  `undiscriminated: true`, and an operation whose other cases pass qualifies.
- Q3. `validate_model` refuses the flag on a step whose `expect` pins a byte of the reply's content, and on an operation
  that does not state `reply_not_discriminated`. Each refusal names the step.
- Q4. The tool of an operation with the flag carries the warning.
- Q5. Without the flag, every fixture qualifies or fails as it does today, except the cases Q1 makes not applicable.
