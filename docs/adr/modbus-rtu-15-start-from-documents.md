# A graded start from documents

Status: needs-triage
Blocked by: ADR 0017 accepted; 11

Seams: client interface (`client_interface`, `docs/client-interface.md` and its next version), service,
`supplied/stages` (an interpret stage that is device first), `device_first`, `supplementary_documents`.

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 11. A supplied run needs firmware today (`device`, `firmware` and `mission` "come
together"), and ADR 0009 says a run on a supplied device "always has an image". A register-map device that comes with a
manual and closed firmware can then only run as a generic run, whose verdict is the kit's own. This ticket lets the
evaluator grade it.

The supplied interpret stage gains the device-first path that generic runs have. The worker reaches the device through
the descriptor's binding and runs read operations only, as device-first interpretation does today.

## Behaviours to test first

`tests/test_client_interface.py`, `tests/test_supplied_runs.py` and `tests/test_supplied_stages.py`:

- G1. `start` with `device`, `documents`, `mission` and the token's hash, and no `firmware`, is accepted. With
  `firmware` and `documents` it is accepted. With neither it is refused, as today.
- G2. Each document is `{path, sha256}`. The service hashes each as it hashes the firmware and refuses a mismatch, a
  missing file, and a list beyond its bound in number or bytes.
- G3. Without `firmware`, the descriptor holds no `firmware_sha256`, and one that holds it is refused.
- G4. Interpretation runs device first with the documents laid out as supplementary documents. A `write` or `actuate`
  operation does not run before probe.
- G5. With `firmware` and `documents`, interpretation is firmware first as today, and the documents are supplementary
  documents.
- G6. The run ends `completed` and waits for the evaluator's verdict. `status` and the verdict name what the kit was
  given: `firmware`, `documents` or `both`.
- G7. A `start` with firmware and no documents behaves as it does in version 5.
- G8. No answer and no evaluation token reaches the interpret worker's inputs.
