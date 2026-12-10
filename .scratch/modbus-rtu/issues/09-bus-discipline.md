# Bus discipline

Status: needs-triage
Blocked by: 08

Seams: runtime (the profile, `transports._Stream`, `behaviour.answer_of`), `INTERFACE_MODEL.md` (it lists "automatic
reconnect/retry" as unsupported), `docs/support.md`.

## What to build

The rest of [spec](../spec.md) interface 5: what the profile does on the line before, during and after a request. A
frame on this bus is delimited by silence and carries no transaction number, so a late reply can be taken for the next
one.

Most USB adapters switch direction themselves; `rts` and `local_echo` are for those that do not.

## Behaviours to test first

`tests/test_modbus_profile.py`, on a scripted stream with a scripted clock:

- B1. Input pending before a request is read and discarded, the entry holds it as `discarded_hex`, and the reply that
  follows is read as usual.
- B2. The request leaves no sooner than the idle gap after the last byte seen: 4.01 ms at 9600 baud (3.5 characters of
  11 bits) and 1.75 ms at 115200 baud. `idle_gap_ms: 10` waits 10 ms. On `tcp`, where no baud rate is known, the gap is
  1.75 ms unless `idle_gap_ms` says more.
- B3. The frame leaves in one write.
- B4. With `read_retries: 2`, a read whose first try is silent and whose second is answered succeeds. Each try is an
  entry, and the result holds `tries: 2`.
- B5. A try that fails `integrity` or `protocol` is repeated as a silent one is.
- B6. Functions 5, 6, 15 and 16 and a declared function are sent once whatever `read_retries` says. Silence after one
  leaves an uncertain effect, as today.
- B7. `answer_of` reads `silent` only when every try was silent.
- B8. With `local_echo`, the profile reads back the bytes it sent before the reply and keeps them out of `rx_hex`. Other
  bytes in their place are a `protocol` error.
- B9. With `rts`, the port opens in the serial library's RS-485 mode. Where the platform has none, the binding is
  refused with code `binding` before any I/O.

## Done when

B1 to B9 pass on scripted transports, and a person records one run on a physical RS-485 adapter and device at two baud
rates, with and without `read_retries`. Until that record exists, `docs/support.md` says that the idle gap, direction
control and echo handling have scripted evidence only.
