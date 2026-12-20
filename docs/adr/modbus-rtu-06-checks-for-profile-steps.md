# Qualifier and behaviour check for profile steps

Status: needs-triage
Blocked by: 04

Seams: runtime (`qualify`, `behaviour.behaviour_check`), `interface-replies/3`, the interpret and device-first briefs.

## What to build

[ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) interface 6. A worker states the data a device returns, or the exception code, and the kit builds the
frames. A worker never restates the standard's frame in `replies.json` or in a row.

`interface-replies/3` adds two reply forms for a `modbus` step: `{"data_hex": ...}` and `{"exception": code}`. For a
write, `data_hex` is empty and the kit builds the echo.

## Behaviours to test first

`tests/test_modbus_profile.py` and `tests/test_behaviour_table.py`:

- K1. The model of the experiment, restated with `modbus` steps and `/3` replies, qualifies every operation. Stated as
  `interface-model/7` frames, two of eight qualify.
- K2. For a `modbus` step the qualifier applies an exception reply, another unit, another function code, a wrong byte
  count, a bad CRC, a truncated reply, a timeout and a disconnect, and the engine accepts none of them as the positive
  reply. The positive reply passes at every chunk size.
- K3. For a step with `expect`, a reply whose pinned data is changed and whose CRC is recomputed is refused. For a step
  without `expect`, `unrelated` is not applicable, and the result holds `undiscriminated: ["address"]` once for the
  channel. The same holds for the bytes a `prefix_hex` leaves unpinned: a reply that keeps the pinned prefix and changes
  the rest is accepted, as it must be, and the result holds the statement.
- K4. `behaviour_check` reads `rejects` from a row whose replies hold `{"exception": 2}` and `silent` from a row with no
  reply. Both exception rows of the experiment are implemented.
- K5. `{"hex": ...}` for a `modbus` step is refused, naming the two forms.
- K6. The result's `scope` says that the kit built the frames from the stated data, so the result shows guards and
  decoding against that data and nothing about the device's framing.
- K7. The briefs' sentence "until every operation with replies qualifies" holds for a correct register read.
