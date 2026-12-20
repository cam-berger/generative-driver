# Word order and 64-bit values

Status: needs-triage
Blocked by: `interface-model-8` 01

Seams: runtime (`engine` decoders and TX formats, `meanings.NUMERIC_DECODERS`), `INTERFACE_MODEL.md`.

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 4. It needs no profile: a value that spans 16-bit words in either order occurs on any
channel.

## Behaviours to test first

`tests/test_engine_protocols.py`:

- O1. A `float32` reads 21.5 from each arrangement of interface 4's table: `41 ac 00 00` (`big`), `00 00 41 ac` (`big`
  with `word_swap`), `00 00 ac 41` (`little`) and `ac 41 00 00` (`little` with `word_swap`).
- O2. Without `word_swap`, `00 00 41 ac` reads 2.36e-41 as it does today. The experiment recorded this value.
- O3. A `float64` reads 1234.5678 from `40 93 4a 45 6d 5c fa ad`, and from `fa ad 6d 5c 4a 45 40 93` with `word_swap`.
- O4. A signed `integer` of size 4 with `byteorder` `big` and `word_swap` reads -2 from `ff fe ff ff`. `word_swap` on a
  size of 1 or 2 is refused.
- O5. A TX `arg` part with format `f32be` and `word_swap` sends 21.5 as `00 00 41 ac`. `u64be`, `i64le` and `f64be`
  encode, and their bounds are checked as those of the 32-bit formats are.
- O6. A value written through a `word_swap` part and read back through a `word_swap` decoder is the value written.
- O7. `float64` is a numeric decoder: it takes a unit, a scale and a `value` rule as `float32` does.
- O8. `word_swap`, `float64` and the 64-bit formats are refused in a `/7` model.

`INTERFACE_MODEL.md` says that JSON clients differ on integers beyond 2^53.
