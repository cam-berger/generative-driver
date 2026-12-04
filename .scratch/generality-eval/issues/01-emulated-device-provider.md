# Emulated device provider

Status: needs-triage
Blocked by: ADR 0013 accepted

Seams: client interface (control endpoint). Lives with the benchmark.

## What to build

[Spec](../spec.md) interface 1, for Renode first. One provider process per run; it never sees the evaluation token's
plaintext beyond what the client interface already allows.

## Behaviours to test first

Against the kit's `client_interface` and a tiny Cortex-M echo firmware built for the test:

- D1. `status` reports healthy, the session id and a TCP binding.
- D2. Bytes written to the binding reach the emulated UART only between `set_running(true)` and
  `set_running(false)`.
- D3. `observe` returns the declared readings with units.
- D4. `replace` yields a new session at the snapshot's initial state, with `initial_state_verified: true`.
- D5. A full kit run with the `replay` executor reaches `completed` on the provider.
