# A rejection line ends a line read

Status: claimed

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

## Comments

- 2026-11-28, implementing agent: behaviour 4 is done. Behaviours 1–3 are not: they reverse an accepted rule, so they
  wait for the user.
  - The rule: commit `625f55a` (2026-10-27, `tests/test_rejection_framing.py`) made a rejection count only as a
    complete reply. A rejection line without its completion line stays `timeout`, entry `attempted`, no
    `device_rejected`, and `validate_candidate` refuses `max_lines: 1` with a `reject_line_prefix` unless the
    rejection line is its own completion. It protects firmware that sends an error line and then a completion line
    from a model that would leave the completion line in the stream for the next exchange.
  - Done without changing it (`test_pilot01_B1`–`B4`): a timed-out exchange keeps the bytes it received in `rx_hex`;
    when a complete line among them is a declared rejection the `timeout` message says so; `INTERFACE_MODEL.md` and
    the interpret skill say how to model a one-line rejection today, by ending the read on what the rejection and
    completion lines share (`line_token` or `line_prefix`) with `max_lines` 1.
  - Not covered: firmware whose one-line rejection shares no leading text with its completion line, as `ERR` for
    `OK`. It still waits out the deadline and fails `timeout`, now with its bytes and a message naming the rejection.
  - Decision needed: should a rejection line that arrives without its completion line count as a device rejection,
    and `max_lines: 1` stand for a one-line reply (behaviours 1–3), replacing the 2026-10-27 rule?
- 2026-11-28, user: reverse the accepted rule and replace it, if the change is robust.
- 2026-11-28, implementing agent: behaviours 1–5 are done; the 2026-10-27 rule is reversed.
  - Why the reversal holds. A failed operation closes its transport, and a serial channel drops stale input when it
    opens, so a completion line left behind by a rejection is not read as the next reply. With `max_lines` of 2 or
    more the reader still takes a completion line that follows the rejection (behaviour 5). What is left is a model
    that declares fewer lines than the firmware sends, an ordinary model defect: `behaviour_check` now reports a
    row whose reply the model leaves partly unread (`test_pilot01_B10`).
  - The tests are in `tests/test_rejection_framing.py` (`test_pilot01_B1`–`B9`), over a made-up line device on a
    local socket and the scripted stream, not in `tests/test_engine_protocols.py`.
  - Interface: `exchange(tx, rx, timeout_ms, rejects=())`. The engine passes `rejects` for a `lines` step; every
    runtime, scripted, replay and recording transport accepts it and only the stream reader uses it. The recorder
    does not store it, so earlier recordings replay unchanged.
  - Removed: `validate_candidate`. Its only rule was the `max_lines` refusal, so `validate.py`, `model_validate`,
    qualification, the interpret tasks and the managed gateway now call `validate_model`. The `timeout` message that
    named a rejection line is gone with the case it described; a timed-out exchange still keeps its bytes.
  - Removed tests: the two that repaired a model for the `max_lines` defect, which no longer exists.
  - Chosen: after a rejection line the deadline ends the read with the lines received, so a model that allows more
    lines than the firmware sends waits out `timeout_ms` once per rejection, and then reports the rejection.
  - Not changed: a connection the device closes after its rejection line still fails `disconnect`.
- 2026-11-28, implementing agent: review of PR 50. Bytes that arrive as the deadline passes are kept: the reader
  buffers them before it checks the deadline, so a rejection among them counts and a timeout records them
  (`test_pilot01_B12`). The interpret skill now says a rejection line is the answer and where the read ends.
- 2026-11-28, implementing agent: second review of PR 50. Only a rejection is taken past the deadline: a completion
  line that arrives as the deadline passes is still a timeout, with its bytes (`test_pilot01_B13`).
- 2026-11-28, implementing agent: `main` took PR 49, a second implementation of this ticket. PR 50 merges `main` and
  keeps this one; see the comments of ticket 02.
- 2026-11-28, implementing agent: fourth review of PR 50, four findings on this ticket, all fixed with tests.
  - A rejection line that fills `max_bytes` is the reply, though `max_lines` allows more: nothing can follow it
    (`test_pilot01_B15`).
  - A transport that fails to close after a failed exchange still reports that failure and its bytes; the failed
    close is a note on it (`B16`).
  - A USB frame that completes as the deadline passes is kept with the timeout (`B17`).
  - Qualification sends the rejection line alone where the rejection and the completion line together exceed
    `max_bytes` (`B18`).
