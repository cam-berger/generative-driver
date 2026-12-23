# Emulated device provider for real firmware

Status: needs-triage
Blocked by: ADR 0013 accepted

Seams: client interface (control endpoint). Lives with the benchmark.

## What to build

[ADR 0013](0013-how-a-generality-claim-is-measured.md#workstream-generality-eval) interface 1, for Renode first.
The benchmark already serves its generated devices through the client interface; this does the same for an image the
generator did not make. One provider process per run; it never sees the evaluation token's plaintext beyond what the
client interface already allows.

## Behaviours to test first

Against the kit's `client_interface` and a tiny Cortex-M echo firmware built for the test:

- D1. `status` reports healthy, the session id and a TCP binding.
- D2. Bytes written to the binding reach the emulated UART only between `set_running(true)` and
  `set_running(false)`.
- D3. `observe` returns the declared readings with units.
- D4. `replace` yields a new session at the snapshot's initial state, with `initial_state_verified: true`.
- D5. A full kit run with the `replay` executor reaches `completed` on the provider.

## Comments

- 2026-12-10, planning agent: in cell D the binding carries binary frames. Renode's socket terminal starts in telnet
  mode, which doubles `0xFF` on write and reads `0xFF` as a command, so the provider has to create it with telnet mode
  off. This is read in Renode's source and was not run (`docs/research/2026-12-10-modbus-rtu.md`, section 6). A
  behaviour to add: D6, a frame that holds `0xFF` reaches the emulated UART and comes back unchanged.
