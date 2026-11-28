# A rejection line ends a line read

Status: ready-for-agent

Seam: runtime/package.

## Problem

A `lines` exchange completes only on its `end` line (`src/interface_runtime/transports.py:266`, `_line_end`). The
step's `reject_line_prefix` is looked at after the read returns (`src/interface_runtime/engine.py:881`). Firmware that
answers a refused command with one line in place of its completion line, as `SET FAIL` in place of `SET DONE`,
therefore never completes the read. The exchange waits out `timeout_ms`, the error is `timeout`, and the transcript
entry keeps `rx_hex: ""`: the caller is told the device was silent.

The kit steers models into this. `validate_candidate` (`src/interface_runtime/qualify.py:71`) requires `max_lines` of
at least 2 so a rejection line can be followed by a separate completion line, and qualification's `error` fault always
supplies that completion line (`qualify.py:51`, `:222`, `:686`). Only firmware that sends both lines works.

In the pilot this failed 11 steps on one device and 4 on another once ticket 02's cause was removed. It costs every
text-line device, real ones included, a full timeout per rejected command.

## Behaviour

1. In a `lines` exchange, a complete line that starts with one of the step's `reject_line_prefix` entries is a device
   rejection. Once one is received the exchange never ends as `timeout`.
2. The read then ends at the first of: the `end` line, `max_lines` complete lines, the deadline. It returns the bytes
   through the last complete line. The transcript entry is `completed`, with `rx_hex` and `device_rejected: true`, and
   the result is the `execution_error` "response expectation mismatch" an `until` read gives today.
3. `max_lines` means the most lines the firmware sends in one reply, error replies included. A model may set
   `max_lines: 1` with a `reject_line_prefix`; `validate_candidate` accepts it, and qualification's `error` fault
   supplies no more lines than `max_lines`. With `max_lines: 1` a rejection returns at once.
4. An exchange that does time out records the bytes it received in the entry's `rx_hex`. Status stays `attempted` and
   the error stays `timeout`. Silence still gives `rx_hex: ""`.
5. Firmware that sends a rejection line and then its completion line behaves as today: both lines are consumed and the
   next exchange starts clean.

## Interface

`exchange(tx, rx, timeout_ms)` takes `rx` only, so the stream reader cannot see the reject list. Pass it from the
engine as an optional argument that every transport accepts and only the stream `lines` reader uses. Scripted and
replay transports take it too. The model format does not change.

## Red tests

In `tests/test_engine_protocols.py`, over a scripted stream, with `end: {line_equals: "READY"}` and
`reject_line_prefix: ["ERR:"]`:

- `max_lines: 2`, device sends `ERR: no\n` only: today `timeout` with empty `rx_hex`; want `completed`,
  `device_rejected`, `rx_hex` of that line, error code `execution_error`.
- `max_lines: 1`, same reply: the same result without reading to the deadline (the scripted stream fails the test on a
  further read).
- `ERR: no\nREADY\n`: both lines in `rx_hex`, `device_rejected`, next exchange clean.
- Device sends `REA` and stops: `timeout`, entry `attempted`, `rx_hex` is `524541`.
- A `lines` model with `max_lines: 1` and a reject prefix passes `validate_candidate` and its `error` fault case.

## Also change

- `src/generative_driver/resources/docs/INTERFACE_MODEL.md`, the `reject_line_prefix` and `lines` paragraphs (near
  lines 82 and 113–117): say what `max_lines` means and that a rejection line ends the reply.
- `resources/toolchain/skills/interpret-interface/SKILL.md`, "Line replies": set `max_lines` to what the firmware
  sends; one-line replies take 1.

## Done when

The red tests pass, the engine, package and qualification suites pass, and a `lines` step no longer needs two lines to
declare a rejection.
